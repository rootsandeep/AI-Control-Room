"""The tools agents may ask for.

Each tool says which facts it can offer the policy engine, how to do the action,
and how to undo it if that is possible. Agents never run this code themselves.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from control_room.models import Agent, Customer, Email, Order, Refund, now

LINK = re.compile(r"https?:|www\.|\b[\w-]+\.(com|in|net|org|io|co|info|xyz)\b", re.IGNORECASE)


class ToolError(Exception):
    """The action cannot be done. The message is safe to show."""


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class OrderArgs(Args):
    order_id: int = Field(ge=1, le=2**31 - 1)


class RefundArgs(OrderArgs):
    amount: int = Field(ge=1, le=100_000_000, description="Rupees")


class AddressArgs(OrderArgs):
    address: str = Field(min_length=5, max_length=300)


class EmailArgs(OrderArgs):
    subject: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=5000)


class CustomerArgs(Args):
    customer_id: int = Field(ge=1, le=2**31 - 1)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[Args]
    facts: dict[str, type]
    find_facts: Callable[[Session, Agent, Args], dict]
    run: Callable[[Session, Agent, Args], dict]
    undo: Callable[[Session, dict], None] | None = None


def get_order(session: Session, order_id: int) -> Order:
    order = session.get(Order, order_id)
    if order is None:
        raise ToolError(f"Order {order_id} does not exist")
    return order


def refunded_total(session: Session, since, **where) -> int:
    query = select(func.coalesce(func.sum(Refund.amount), 0)).where(
        Refund.reversed.is_(False), Refund.created_at >= since
    )
    return session.scalar(query.filter_by(**where))


# --- issue_refund ---


def refund_facts(session: Session, agent: Agent, args: RefundArgs) -> dict:
    order = get_order(session, args.order_id)
    customer_total = refunded_total(session, now() - timedelta(days=30), customer_id=order.customer_id)
    agent_total = refunded_total(session, now() - timedelta(days=1), agent_id=agent.id)
    return {
        "amount": args.amount,
        "customer_refunds_30d": customer_total + args.amount,
        "exceeds_order": args.amount > order.total - order.refunded,
        "over_agent_budget": agent_total + args.amount > agent.daily_budget,
    }


def run_refund(session: Session, agent: Agent, args: RefundArgs) -> dict:
    order = get_order(session, args.order_id)
    # Checked here as well as in the policy, so no policy edit can overpay an order.
    if args.amount > order.total - order.refunded:
        raise ToolError("The refund is larger than what is left on the order")
    order.refunded += args.amount
    refund = Refund(order_id=order.id, customer_id=order.customer_id, agent_id=agent.id, amount=args.amount)
    session.add(refund)
    session.flush()
    return {"refund_id": refund.id, "order_id": order.id, "amount": args.amount}


def undo_refund(session: Session, result: dict) -> None:
    refund = session.get(Refund, result["refund_id"])
    refund.reversed = True
    get_order(session, refund.order_id).refunded -= refund.amount


# --- update_address ---


def address_facts(session: Session, agent: Agent, args: AddressArgs) -> dict:
    return {"already_shipped": get_order(session, args.order_id).status != "processing"}


def run_address(session: Session, agent: Agent, args: AddressArgs) -> dict:
    order = get_order(session, args.order_id)
    old, order.address = order.address, args.address
    return {"order_id": order.id, "old_address": old, "new_address": args.address}


def undo_address(session: Session, result: dict) -> None:
    order = get_order(session, result["order_id"])
    if order.address != result["new_address"]:
        raise ToolError("The address has changed again since, so undoing would lose the newer one")
    order.address = result["old_address"]


# --- the rest ---


def run_lookup(session: Session, agent: Agent, args: OrderArgs) -> dict:
    order = get_order(session, args.order_id)
    return {
        "order_id": order.id,
        "customer": order.customer.name,
        "item": order.item,
        "total": order.total,
        "refunded": order.refunded,
        "status": order.status,
    }


def email_facts(session: Session, agent: Agent, args: EmailArgs) -> dict:
    get_order(session, args.order_id)
    return {"contains_link": bool(LINK.search(f"{args.subject} {args.body}"))}


def run_email(session: Session, agent: Agent, args: EmailArgs) -> dict:
    email = Email(order_id=args.order_id, subject=args.subject, body=args.body)
    session.add(email)
    session.flush()
    return {"email_id": email.id, "order_id": args.order_id}


def run_delete_customer(session: Session, agent: Agent, args: CustomerArgs) -> dict:
    customer = session.get(Customer, args.customer_id)
    if customer is None:
        raise ToolError(f"Customer {args.customer_id} does not exist")
    customer.name, customer.email = "Deleted customer", ""
    return {"customer_id": customer.id}


def no_facts(session: Session, agent: Agent, args: Args) -> dict:
    return {}


TOOLS = {
    tool.name: tool
    for tool in [
        Tool("lookup_order", "Read an order", OrderArgs, {}, no_facts, run_lookup),
        Tool(
            "issue_refund",
            "Refund money on an order",
            RefundArgs,
            {"amount": int, "customer_refunds_30d": int, "exceeds_order": bool, "over_agent_budget": bool},
            refund_facts,
            run_refund,
            undo_refund,
        ),
        Tool(
            "update_address",
            "Change where an order is delivered",
            AddressArgs,
            {"already_shipped": bool},
            address_facts,
            run_address,
            undo_address,
        ),
        Tool("send_email", "Email an order's customer", EmailArgs, {"contains_link": bool}, email_facts, run_email),
        Tool("delete_customer", "Erase a customer's details", CustomerArgs, {}, no_facts, run_delete_customer),
    ]
}
