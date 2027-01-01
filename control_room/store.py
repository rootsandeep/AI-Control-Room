"""The recorder: saves every action and decision in a SQLite database file."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from control_room.guard import check_action

SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    agent TEXT NOT NULL,
    tool TEXT NOT NULL,
    customer TEXT NOT NULL,
    amount INTEGER NOT NULL,
    message TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL
)
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        with closing(self._connect()) as db:
            db.execute(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def decide_and_record(self, agent: str, tool: str, customer: str, amount: int, message: str) -> dict:
        customer = customer.strip().lower()  # "Ravi" and "ravi " are one person
        with closing(self._connect()) as db:
            # Lock first: otherwise two requests at the same moment could both
            # read the old total and both be allowed.
            db.execute("BEGIN IMMEDIATE")
            refunded = db.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM actions "
                "WHERE customer = ? AND tool = 'refund' AND decision = 'allow'",
                (customer,),
            ).fetchone()[0]
            decision, reason = check_action(tool, amount, refunded)
            row = db.execute(
                "INSERT INTO actions (created_at, agent, tool, customer, amount, message, decision, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING *",
                (datetime.now(timezone.utc).isoformat(), agent, tool, customer, amount, message, decision, reason),
            ).fetchone()
            db.execute("COMMIT")
            return dict(row)

    def recent(self, limit: int = 50) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM actions ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(row) for row in rows]

    def totals(self) -> dict[str, int]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT decision, SUM(amount) AS total FROM actions "
                "WHERE tool = 'refund' AND amount > 0 GROUP BY decision"
            )
            found = {row["decision"]: row["total"] for row in rows}
        return {name: found.get(name, 0) for name in ("allow", "ask_human", "block")}
