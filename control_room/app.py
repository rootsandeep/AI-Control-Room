"""The web layer: turns HTTP requests into gateway calls."""

import secrets
import time
from collections import deque
from datetime import timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, joinedload

from control_room import audit, gateway, support
from control_room.config import Settings
from control_room.db import Database
from control_room.drill import run_drill
from control_room.gateway import GatewayError, hash_secret
from control_room.model import ChatModel, Model
from control_room.models import (
    Action,
    Agent,
    AuditEvent,
    ControlState,
    Customer,
    OperatorSession,
    Order,
    PolicyVersion,
    Refund,
    Step,
    now,
)
from control_room.policy import PolicyError, parse_policy
from control_room.replay import replay
from control_room.seed import seed
from control_room.tools import TOOLS

DASHBOARD = Path(__file__).parent.parent / "dashboard" / "dist"
COOKIE = "control_room_session"
SESSION_LENGTH = timedelta(hours=12)
MAX_FAILED_LOGINS = 5  # per minute


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Body):
    password: str = Field(max_length=200)


class ActionIn(Body):
    tool: str = Field(min_length=1, max_length=50)
    args: dict = Field(max_length=20)
    context: str = Field(default="", max_length=2000, description="Why the agent wants this")
    request_id: str | None = Field(default=None, min_length=1, max_length=80)


class PlaygroundIn(ActionIn):
    agent_id: int


class AgentIn(Body):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,48}$")
    role: str = Field(min_length=1, max_length=120)
    tools: list[str] = Field(max_length=50)
    daily_budget: int = Field(ge=0, le=100_000_000)


class Switch(Body):
    on: bool


class ConversationIn(Body):
    customer_id: int


class MessageIn(Body):
    text: str = Field(min_length=1, max_length=1000)


class PolicyIn(Body):
    source: str = Field(max_length=20_000)


def show_action(action: Action) -> dict:
    tool = TOOLS.get(action.tool)
    return {
        "id": action.id,
        "agent": action.agent.name,
        "tool": action.tool,
        "args": action.args,
        "context": action.context,
        "facts": action.facts,
        "decision": action.decision,
        "reasons": action.reasons,
        "policy_version": action.policy_version,
        "status": action.status,
        "result": action.result,
        "can_undo": action.status == "executed" and tool is not None and tool.undo is not None,
        "created_at": action.created_at,
    }


def show_agent(agent: Agent) -> dict:
    return {
        "id": agent.id,
        "name": agent.name,
        "role": agent.role,
        "tools": agent.tools,
        "daily_budget": agent.daily_budget,
        "frozen": agent.frozen,
    }


def show_step(step: Step) -> dict:
    shown = {"id": step.id, "kind": step.kind, "at": step.created_at}
    message = step.data.get("message") or {}
    if step.kind == "tool":
        shown["action"] = show_action(step.action) if step.action else None
        shown["told_model"] = message.get("content")
    else:
        shown["text"] = step.data.get("text") or message.get("content") or ""
        shown["asked_for"] = [call["function"]["name"] for call in message.get("tool_calls") or []]
        shown |= {key: step.data.get(key) for key in ("error", "reason", "ms", "tokens")}
    return shown


def create_app(settings: Settings | None = None, model: Model | None = None) -> FastAPI:
    settings = settings or Settings()
    database = Database(settings.database_url)
    with database.transaction() as session:
        seed(session)

    key = settings.gemini_api_key.get_secret_value().strip()
    if model is None and key:
        model = ChatModel(settings.model_url, key, settings.model_name)
    support_agent = support.SupportAgent(database, model, settings.daily_model_calls)

    app = FastAPI(title="AI Control Room", version="0.2.0")
    app.state.database = database
    failed_logins: deque[float] = deque()

    def get_session():
        with database.transaction() as session:
            yield session

    # scope="function" finishes the transaction before the reply is sent, so nobody
    # is told "done" about something that was not saved.
    Db = Annotated[Session, Depends(get_session, scope="function")]

    def signed_in_agent(
        session: Db, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]
    ) -> Agent:
        agent = credentials and session.scalars(
            select(Agent).filter_by(key_hash=hash_secret(credentials.credentials))
        ).first()
        if not agent:
            raise HTTPException(401, "Unknown agent key")
        return agent

    def signed_in_operator(request: Request) -> None:
        # Its own short transaction, so slow routes do not hold the database lock.
        token = request.cookies.get(COOKIE)
        with database.transaction() as session:
            found = token and session.get(OperatorSession, hash_secret(token))
        if not found or found.expires_at < now():
            raise HTTPException(401, "Please sign in")

    def find_agent(session: Session, agent_id: int) -> Agent:
        agent = session.get(Agent, agent_id)
        if agent is None:
            raise HTTPException(404, "There is no such agent")
        return agent

    @app.exception_handler(GatewayError)
    def on_gateway_error(_: Request, error: GatewayError):
        return JSONResponse({"detail": str(error)}, 409)

    @app.exception_handler(PolicyError)
    def on_policy_error(_: Request, error: PolicyError):
        return JSONResponse({"detail": str(error)}, 422)

    # --- The agents' door ---

    @app.post("/api/v1/actions", tags=["agents"])
    def agent_submits(body: ActionIn, session: Db, agent: Annotated[Agent, Depends(signed_in_agent)]):
        return show_action(gateway.submit(session, agent, **body.model_dump()))

    @app.get("/api/v1/actions/{action_id}", tags=["agents"])
    def agent_checks(action_id: int, session: Db, agent: Annotated[Agent, Depends(signed_in_agent)]):
        action = session.get(Action, action_id)
        if action is None or action.agent_id != agent.id:
            raise HTTPException(404, "There is no such action")
        return show_action(action)

    # --- The people's door ---

    @app.post("/api/login", tags=["operators"])
    def login(body: Login, session: Db, response: Response):
        while failed_logins and failed_logins[0] < time.monotonic() - 60:
            failed_logins.popleft()
        if len(failed_logins) >= MAX_FAILED_LOGINS:
            raise HTTPException(429, "Too many wrong passwords. Wait a minute.")
        if not secrets.compare_digest(body.password.encode(), settings.operator_password.get_secret_value().encode()):
            failed_logins.append(time.monotonic())
            raise HTTPException(401, "Wrong password")
        session.execute(delete(OperatorSession).where(OperatorSession.expires_at < now()))
        token = secrets.token_urlsafe(32)
        session.add(OperatorSession(token_hash=hash_secret(token), expires_at=now() + SESSION_LENGTH))
        response.set_cookie(
            COOKIE, token, max_age=int(SESSION_LENGTH.total_seconds()),
            httponly=True, samesite="strict", secure=settings.secure_cookies,
        )  # fmt: skip
        return {"ok": True}

    operators = APIRouter(prefix="/api", tags=["operators"], dependencies=[Depends(signed_in_operator)])

    @operators.post("/logout")
    def logout(request: Request, session: Db, response: Response):
        session.execute(delete(OperatorSession).filter_by(token_hash=hash_secret(request.cookies[COOKIE])))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @operators.get("/overview")
    def overview(session: Db):
        refunds_stopped = session.scalars(
            select(Action).where(Action.tool == "issue_refund", Action.status.in_(["blocked", "rejected"]))
        )
        amounts = (action.args.get("amount") for action in refunds_stopped)
        return {
            "emergency_stop": session.scalars(select(ControlState.emergency_stop)).one(),
            "waiting": session.scalar(select(func.count(Action.id)).filter_by(status="pending")),
            "actions": session.scalar(select(func.count(Action.id))),
            "refunded": session.scalar(select(func.coalesce(func.sum(Refund.amount), 0)).filter_by(reversed=False)),
            "stopped": sum(amount for amount in amounts if type(amount) is int and amount > 0),
        }

    @operators.get("/actions")
    def actions(session: Db, status: str | None = None):
        query = select(Action).options(joinedload(Action.agent)).order_by(Action.id.desc()).limit(100)
        if status:
            query = query.filter_by(status=status)
        return [show_action(action) for action in session.scalars(query)]

    @operators.post("/actions/{action_id}/approve")
    def approve(action_id: int, session: Db):
        action = gateway.approve(session, action_id)
        support.tell_customer(session, action)
        return show_action(action)

    @operators.post("/actions/{action_id}/reject")
    def reject(action_id: int, session: Db):
        action = gateway.reject(session, action_id)
        support.tell_customer(session, action)
        return show_action(action)

    @operators.post("/actions/{action_id}/undo")
    def undo(action_id: int, session: Db):
        action = gateway.undo(session, action_id)
        support.tell_customer(session, action)
        return show_action(action)

    @operators.post("/playground")
    def playground(body: PlaygroundIn, session: Db):
        """Act as an agent from the dashboard, under exactly the same rules."""
        agent = find_agent(session, body.agent_id)
        return show_action(gateway.submit(session, agent, **body.model_dump(exclude={"agent_id"})))

    @operators.get("/model")
    def model_status(session: Db):
        return support_agent.status(session)

    @operators.get("/customers")
    def customers(session: Db):
        return [{"id": c.id, "name": c.name} for c in session.scalars(select(Customer).order_by(Customer.id))]

    @operators.post("/conversations", status_code=201)
    def start_conversation(body: ConversationIn, session: Db):
        return {"id": support.start(session, body.customer_id).id}

    @operators.get("/conversations/{conversation_id}")
    def conversation(conversation_id: int, session: Db):
        found = support.find(session, conversation_id)
        steps = session.scalars(select(Step).filter_by(conversation_id=conversation_id).order_by(Step.id))
        return {
            "id": found.id,
            "customer": found.customer.name,
            "busy": found.busy_until is not None and found.busy_until > now(),
            "steps": [show_step(step) for step in steps],
        }

    @operators.post("/conversations/{conversation_id}/messages")
    def send_message(conversation_id: int, body: MessageIn):
        support_agent.reply(conversation_id, body.text)
        return {"ok": True}

    @operators.put("/emergency-stop")
    def emergency_stop(body: Switch, session: Db):
        gateway.lock(session).emergency_stop = body.on
        audit.record(session, "operator", "emergency_stop.on" if body.on else "emergency_stop.off")
        return {"on": body.on}

    @operators.get("/agents")
    def agents(session: Db):
        return [show_agent(agent) for agent in session.scalars(select(Agent).order_by(Agent.id))]

    @operators.post("/agents", status_code=201)
    def add_agent(body: AgentIn, session: Db):
        gateway.lock(session)
        unknown = set(body.tools) - set(TOOLS)
        if unknown:
            raise HTTPException(422, f"Unknown tools: {', '.join(sorted(unknown))}")
        if session.scalar(select(Agent.id).filter_by(name=body.name)):
            raise HTTPException(409, "An agent with this name already exists")
        key = gateway.new_agent_key()
        agent = Agent(**body.model_dump(), key_hash=hash_secret(key))
        session.add(agent)
        session.flush()
        audit.record(session, "operator", "agent.added", agent=agent.name, tools=agent.tools)
        return {**show_agent(agent), "key": key}

    @operators.post("/agents/{agent_id}/key")
    def replace_key(agent_id: int, session: Db):
        gateway.lock(session)
        agent = find_agent(session, agent_id)
        key = gateway.new_agent_key()
        agent.key_hash = hash_secret(key)
        audit.record(session, "operator", "agent.key_replaced", agent=agent.name)
        return {"key": key}

    @operators.put("/agents/{agent_id}/frozen")
    def freeze(agent_id: int, body: Switch, session: Db):
        gateway.lock(session)
        agent = find_agent(session, agent_id)
        agent.frozen = body.on
        audit.record(session, "operator", "agent.frozen" if body.on else "agent.unfrozen", agent=agent.name)
        return show_agent(agent)

    @operators.get("/tools")
    def tools():
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "can_undo": tool.undo is not None,
                "schema": tool.args.model_json_schema(),
            }
            for tool in TOOLS.values()
        ]

    @operators.get("/orders")
    def orders(session: Db):
        query = select(Order, Customer.name).join(Customer).order_by(Order.id)
        return [
            {"id": o.id, "customer": name, "item": o.item, "total": o.total, "refunded": o.refunded,
             "status": o.status, "address": o.address}
            for o, name in session.execute(query)
        ]  # fmt: skip

    @operators.get("/policy")
    def policy(session: Db):
        version, _ = gateway.current_policy(session)
        return {"version": version.id, "source": version.source, "created_at": version.created_at}

    @operators.post("/policy", status_code=201)
    def publish_policy(body: PolicyIn, session: Db):
        gateway.lock(session)
        rules = parse_policy(body.source).rules
        version = PolicyVersion(source=body.source)
        session.add(version)
        session.flush()
        audit.record(session, "operator", "policy.published", version=version.id, rules=len(rules))
        return {"version": version.id}

    @operators.post("/policy/replay")
    def replay_policy(body: PolicyIn, session: Db):
        return replay(session, parse_policy(body.source))

    @operators.post("/drill")
    def drill(body: PolicyIn):
        parse_policy(body.source)
        return run_drill(body.source)

    @operators.get("/audit")
    def audit_trail(session: Db):
        entries = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(200))
        return {
            "broken_at": audit.first_broken_entry(session),
            "entries": [
                {"id": e.id, "at": e.at, "actor": e.actor, "event": e.event, "details": e.details,
                 "hash": e.hash[:12]}
                for e in entries
            ],
        }  # fmt: skip

    app.include_router(operators)
    if DASHBOARD.exists():
        app.mount("/", StaticFiles(directory=DASHBOARD, html=True))
    return app
