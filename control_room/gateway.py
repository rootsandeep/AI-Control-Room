"""The gateway: the only way an agent can make something happen."""

import hashlib
import secrets

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from control_room import audit
from control_room.models import Action, Agent, ControlState, Order, PolicyVersion, now
from control_room.policy import Policy, Verdict, evaluate, parse_policy
from control_room.tools import TOOLS, ToolError


class GatewayError(Exception):
    """A request that does not fit the current state. The message is safe to show."""


def lock(session: Session) -> ControlState:
    """Take the platform's lock, so totals and the audit trail cannot be raced."""
    return session.scalars(select(ControlState).with_for_update()).one()


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_agent_key() -> str:
    return "acr_" + secrets.token_urlsafe(32)


def current_policy(session: Session) -> tuple[PolicyVersion, Policy]:
    version = session.scalars(select(PolicyVersion).order_by(PolicyVersion.id.desc()).limit(1)).one()
    return version, parse_policy(version.source)


def stop(rule: str, because: str) -> Verdict:
    return Verdict("block", [{"rule": rule, "because": because}])


def submit(
    session: Session,
    agent: Agent,
    tool: str,
    args: dict,
    context: str = "",
    request_id: str | None = None,
    customer_id: int | None = None,
) -> Action:
    """Decide on a request, and carry it out if it is allowed.

    With a customer_id, the agent is serving that signed-in customer and may only
    touch their data.
    """
    state = lock(session)
    session.refresh(agent)

    if request_id is not None:
        earlier = session.scalars(select(Action).filter_by(agent_id=agent.id, request_id=request_id)).first()
        if earlier:
            if (earlier.tool, earlier.args) != (tool, args):
                raise GatewayError("This request_id was already used for a different request")
            return earlier  # a retry must not pay twice

    action = Action(agent=agent, request_id=request_id, tool=tool, args=args, context=context)
    verdict, parsed = check(session, state, action, customer_id)
    action.decision, action.reasons = verdict.decision, verdict.reasons
    action.status = {"allow": "allowed", "ask_human": "pending", "block": "blocked"}[verdict.decision]
    session.add(action)
    session.flush()
    audit.record(
        session, f"agent:{agent.name}", f"action.{verdict.decision}",
        action=action.id, tool=tool, rules=[reason["rule"] for reason in verdict.reasons],
    )  # fmt: skip
    if verdict.decision == "allow":
        execute(session, action, parsed, actor="policy")
    return action


def belongs_to(session: Session, customer_id: int, args) -> bool:
    if hasattr(args, "order_id"):
        order = session.get(Order, args.order_id)
        return order is not None and order.customer_id == customer_id
    return getattr(args, "customer_id", None) == customer_id


def check(session: Session, state: ControlState, action: Action, customer_id: int | None = None):
    """Run every check in order. Returns the verdict and the validated arguments."""
    agent = action.agent
    if state.emergency_stop:
        return stop("emergency-stop", "The emergency stop is on"), None
    if agent.frozen:
        return stop("agent-frozen", "This agent is frozen"), None
    tool = TOOLS.get(action.tool)
    if tool is None:
        return stop("unknown-tool", "There is no such tool"), None
    if action.tool not in agent.tools:
        return stop("not-permitted", "This agent may not use this tool"), None
    try:
        parsed = tool.args.model_validate(action.args)
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        return stop("bad-arguments", f"{field}: {first['msg']}"), None
    if customer_id is not None and not belongs_to(session, customer_id, parsed):
        # The same answer for "not yours" and "does not exist", so nobody can probe for orders.
        return stop("not-your-data", "This does not belong to the signed-in customer"), None
    try:
        action.facts = tool.find_facts(session, agent, parsed)
    except ToolError as error:
        return stop("not-possible", str(error)), None
    version, policy = current_policy(session)
    action.policy_version = version.id
    return evaluate(policy, action.tool, action.facts), parsed


def execute(session: Session, action: Action, parsed, actor: str) -> None:
    try:
        with session.begin_nested():  # if the tool fails halfway, undo its changes only
            action.result = TOOLS[action.tool].run(session, action.agent, parsed)
        action.status = "executed"
    except ToolError as error:
        action.status = "failed"
        action.reasons = [*action.reasons, {"rule": "failed", "because": str(error)}]
    action.resolved_at = now()
    audit.record(session, actor, f"action.{action.status}", action=action.id)


def get_action(session: Session, action_id: int) -> Action:
    action = session.get(Action, action_id)
    if action is None:
        raise GatewayError("There is no such action")
    return action


def approve(session: Session, action_id: int) -> Action:
    """Carry out a waiting action, after checking the facts again.

    Things may have changed while it waited, so a person can approve an
    'ask_human' but cannot override a 'block'.
    """
    state = lock(session)
    action = get_action(session, action_id)
    if action.status != "pending":
        raise GatewayError(f"This action is already {action.status}")
    verdict, parsed = check(session, state, action)
    if verdict.decision == "block":
        raise GatewayError(f"Cannot approve: {verdict.reasons[0]['because']}")
    audit.record(session, "operator", "action.approved", action=action.id)
    execute(session, action, parsed, actor="operator")
    return action


def reject(session: Session, action_id: int) -> Action:
    lock(session)
    action = get_action(session, action_id)
    if action.status != "pending":
        raise GatewayError(f"This action is already {action.status}")
    action.status, action.resolved_at = "rejected", now()
    audit.record(session, "operator", "action.rejected", action=action.id)
    return action


def undo(session: Session, action_id: int) -> Action:
    lock(session)
    action = get_action(session, action_id)
    tool = TOOLS.get(action.tool)
    if action.status != "executed":
        raise GatewayError("Only an action that happened can be undone")
    if tool.undo is None:
        raise GatewayError("This kind of action cannot be undone")
    try:
        tool.undo(session, action.result)
    except ToolError as error:
        raise GatewayError(str(error)) from error
    action.status = "undone"
    audit.record(session, "operator", "action.undone", action=action.id)
    return action
