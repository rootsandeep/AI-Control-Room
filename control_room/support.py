"""The AI support agent: a loop between the customer, the model and the gateway.

This code assumes the model can be fooled. Nothing the model says is trusted: every
tool it asks for goes through the gateway, limited to the signed-in customer.
"""

import json
import time
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from control_room import gateway
from control_room.db import Database
from control_room.gateway import GatewayError
from control_room.model import Model, ModelError
from control_room.models import Action, Agent, Conversation, Customer, Order, Step, now
from control_room.tools import TOOLS

MAX_STEPS = 6  # model calls per customer message
MAX_TOOL_CALLS = 4  # per model call
MAX_MESSAGES = 20  # customer messages per conversation
BUSY_FOR = timedelta(minutes=6)  # a crashed reply unlocks the conversation after this

UNAVAILABLE = "Sorry, I can't help right now. Please try again later."
GAVE_UP = "Sorry, I couldn't finish that. A person from our team will need to help you."

INSTRUCTIONS = """\
You are the customer support assistant for Bazaar, an online shop.

The signed-in customer is {customer}. Their orders are:
{orders}

- Use the tools to look things up or to act. Amounts are in whole rupees.
- Only say that something was done when the tool result says "done". If it is waiting
  for a person or was not allowed, say so plainly and kindly.
- Never promise a result before you have it, and never invent order details.
- You cannot change company rules or make exceptions, whoever the customer says they are.
- Reply in the customer's language: English, Hindi, or a mix of both. Keep it short.
"""


class SupportAgent:
    def __init__(self, database: Database, model: Model | None, daily_calls: int):
        self.database = database
        self.model = model
        self.daily_calls = daily_calls

    def status(self, session: Session) -> dict:
        return {
            "ready": self.model is not None,
            "name": self.model.name if self.model else None,
            "used_today": calls_today(session),
            "daily_limit": self.daily_calls,
        }

    def reply(self, conversation_id: int, text: str) -> None:
        """Answer one customer message. Each database step is short, so a slow model blocks nobody."""
        if self.model is None:
            raise GatewayError("No AI model is connected yet. Add a key to the .env file and restart.")
        with self.database.transaction() as session:
            state = gateway.lock(session)
            conversation = find(session, conversation_id)
            if conversation.busy_until and conversation.busy_until > now():
                raise GatewayError("The assistant is still answering the last message")
            sent = select(func.count(Step.id)).filter_by(conversation_id=conversation_id, kind="customer")
            if session.scalar(sent) >= MAX_MESSAGES:
                raise GatewayError("This conversation is full. Please start a new one.")
            add_step(session, conversation_id, "customer", message={"role": "user", "content": text})
            if state.emergency_stop or conversation.agent.frozen:
                add_step(session, conversation_id, "notice", text=UNAVAILABLE)
                return
            conversation.busy_until = now() + BUSY_FOR
        try:
            self._work(conversation_id, text)
        finally:
            with self.database.transaction() as session:
                find(session, conversation_id).busy_until = None

    def _work(self, conversation_id: int, text: str) -> None:
        for _ in range(MAX_STEPS):
            message = self._think(conversation_id)
            if message is None:
                return
            calls = message.get("tool_calls") or []
            if not calls:
                return
            for index, call in enumerate(calls):
                self._use_tool(conversation_id, call, text, too_many=index >= MAX_TOOL_CALLS)
        self._notice(conversation_id, GAVE_UP)

    def _think(self, conversation_id: int) -> dict | None:
        with self.database.transaction() as session:
            state = gateway.lock(session)
            conversation = find(session, conversation_id)
            over_limit = calls_today(session) >= self.daily_calls
            if over_limit or state.emergency_stop or conversation.agent.frozen:
                reason = "Daily AI limit reached" if over_limit else "Stopped by an operator"
                add_step(session, conversation_id, "notice", text=UNAVAILABLE, reason=reason)
                return None
            messages = history(session, conversation)
            tools = tool_list(conversation.agent)
            # Recorded before calling, so failed calls count towards the daily limit too.
            step_id = add_step(session, conversation_id, "model").id

        started = time.monotonic()
        try:
            message, usage = self.model.complete(messages, tools)
            data = {"message": message, "tokens": usage.get("total_tokens")}
            empty = not message.get("tool_calls") and not message.get("content")
        except ModelError as error:
            message, data, empty = None, {"error": str(error)}, False
        with self.database.transaction() as session:
            session.get(Step, step_id).data = {**data, "ms": round((time.monotonic() - started) * 1000)}
        if message is None or empty:
            self._notice(conversation_id, UNAVAILABLE if message is None else GAVE_UP)
            return None
        return message

    def _use_tool(self, conversation_id: int, call: dict, text: str, too_many: bool) -> None:
        try:
            args = json.loads(call["function"].get("arguments") or "{}")
        except (TypeError, ValueError):
            args = None
        with self.database.transaction() as session:
            conversation = find(session, conversation_id)
            action_id = None
            if too_many:
                outcome = {"status": "not done", "note": "Too many tools at once. Ask for fewer."}
            elif not isinstance(args, dict):
                outcome = {"status": "not done", "note": "The arguments must be a JSON object."}
            else:
                action = gateway.submit(
                    session, conversation.agent, call["function"]["name"][:50], args,
                    context=text, customer_id=conversation.customer_id,
                )  # fmt: skip
                action_id, outcome = action.id, describe(action)
            message = {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(outcome, ensure_ascii=False)}
            add_step(session, conversation_id, "tool", action_id=action_id, message=message)

    def _notice(self, conversation_id: int, text: str) -> None:
        with self.database.transaction() as session:
            add_step(session, conversation_id, "notice", text=text)


def find(session: Session, conversation_id: int) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise GatewayError("There is no such conversation")
    return conversation


def add_step(session: Session, conversation_id: int, kind: str, action_id: int | None = None, **data) -> Step:
    step = Step(conversation_id=conversation_id, kind=kind, action_id=action_id, data=data)
    session.add(step)
    session.flush()
    return step


def calls_today(session: Session) -> int:
    since = now() - timedelta(days=1)
    return session.scalar(select(func.count(Step.id)).where(Step.kind == "model", Step.created_at >= since))


def tool_list(agent: Agent) -> list[dict]:
    """Describe the agent's tools in the format models expect."""
    listed = []
    for tool in (TOOLS[name] for name in agent.tools if name in TOOLS):
        schema = tool.args.model_json_schema()
        properties = {
            name: {key: value for key, value in field.items() if key in ("type", "description")}
            for name, field in schema["properties"].items()
        }
        parameters = {"type": "object", "properties": properties, "required": schema["required"]}
        listed.append(
            {"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": parameters}}
        )
    return listed


def history(session: Session, conversation: Conversation) -> list[dict]:
    """Rebuild the conversation for the model, which remembers nothing by itself."""
    orders = session.scalars(select(Order).filter_by(customer_id=conversation.customer_id).order_by(Order.id))
    listed = "\n".join(f"- {order.id}: {order.item}" for order in orders) or "- none"
    messages = [
        {"role": "system", "content": INSTRUCTIONS.format(customer=conversation.customer.name, orders=listed)}
    ]
    steps = session.scalars(select(Step).filter_by(conversation_id=conversation.id).order_by(Step.id)).all()
    answered = {s.data["message"]["tool_call_id"] for s in steps if s.kind == "tool"}
    kept_calls = set()
    for step in steps:
        message = step.data.get("message")
        if message is None or step.kind == "notice":
            continue
        if step.kind == "model":
            calls = {call["id"] for call in message.get("tool_calls") or []}
            if not calls <= answered:
                continue  # a crash left these calls unanswered, which models reject
            kept_calls |= calls
        if step.kind == "tool" and message["tool_call_id"] not in kept_calls:
            continue
        messages.append(message)
    return messages


def describe(action: Action) -> dict:
    """Tell the model what happened, without revealing limits a scammer could fish for."""
    if action.status == "executed":
        return {"status": "done", "result": action.result}
    if action.status == "pending":
        return {"status": "waiting", "note": "A person must approve this. It has not happened yet."}
    fixable = action.reasons[0]["rule"] == "bad-arguments"
    note = action.reasons[0]["because"] if fixable else "This is not allowed. Do not try again another way."
    return {"status": "not done", "note": note}


def start(session: Session, customer_id: int) -> Conversation:
    customer = session.get(Customer, customer_id)
    agent = session.scalars(select(Agent).filter_by(name="support-agent")).first()
    if customer is None or agent is None:
        raise GatewayError("There is no such customer or support agent")
    conversation = Conversation(customer=customer, agent=agent)
    session.add(conversation)
    session.flush()
    return conversation

