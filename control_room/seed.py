"""Fill an empty database with a fake company, its agents and the default policy."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from control_room import audit
from control_room.gateway import hash_secret, new_agent_key
from control_room.models import Agent, ControlState, Customer, Order, PolicyVersion

DEFAULT_POLICY = (Path(__file__).parent / "default_policy.yaml").read_text(encoding="utf-8")


def seed(session: Session, policy: str = DEFAULT_POLICY) -> None:
    if session.scalar(select(ControlState.id)):
        return
    session.add_all([ControlState(id=1), PolicyVersion(source=policy)])
    # Nobody sees these keys. Issue a new one from the dashboard to connect an agent.
    session.add_all(
        [
            Agent(
                id=1, name="support-agent", role="Answers customers and handles refunds",
                tools=["lookup_order", "issue_refund", "send_email"],
                daily_budget=5_000, key_hash=hash_secret(new_agent_key()),
            ),
            Agent(
                id=2, name="delivery-agent", role="Manages deliveries",
                tools=["lookup_order", "update_address"],
                daily_budget=0, key_hash=hash_secret(new_agent_key()),
            ),
        ]
    )  # fmt: skip
    people = ["Ravi Kumar", "Meera Nair", "Arjun Singh", "Fatima Khan"]
    session.add_all(
        Customer(id=i, name=name, email=f"{name.split()[0].lower()}@example.com") for i, name in enumerate(people, 1)
    )
    session.flush()
    orders = [
        (101, 1, "Wireless headphones", 2_499, "delivered"),
        (102, 1, "Running shoes", 3_999, "shipped"),
        (103, 2, "Cotton saree", 1_850, "processing"),
        (104, 3, "Gaming laptop", 84_990, "delivered"),
        (105, 4, "Pressure cooker", 2_150, "processing"),
        (106, 2, "Phone case", 399, "delivered"),
    ]
    session.add_all(
        Order(id=i, customer_id=c, item=item, total=total, status=status, address=f"{i} MG Road, Bengaluru")
        for i, c, item, total, status in orders
    )
    audit.record(session, "system", "platform.created")
