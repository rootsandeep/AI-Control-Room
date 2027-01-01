"""A record of everything that happened, built so that edits are noticeable.

Each entry contains a fingerprint (hash) of the entry before it. Changing or
removing an old entry breaks every fingerprint after it. This detects edits; it
does not stop someone with full database access from rebuilding the whole chain.
"""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from control_room.models import AuditEvent, now

START = "0" * 64


def fingerprint(previous: str, at, actor: str, event: str, details: dict) -> str:
    content = json.dumps([previous, at.isoformat(), actor, event, details], sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()


def record(session: Session, actor: str, event: str, **details) -> None:
    """Add an entry. The caller must hold the control state lock."""
    previous = session.scalar(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)) or START
    at = now()
    session.add(
        AuditEvent(
            at=at,
            actor=actor,
            event=event,
            details=details,
            previous_hash=previous,
            hash=fingerprint(previous, at, actor, event, details),
        )
    )
    session.flush()


def first_broken_entry(session: Session) -> int | None:
    """Return the id of the first entry that does not match, or None if all do."""
    previous = START
    for entry in session.scalars(select(AuditEvent).order_by(AuditEvent.id)):
        expected = fingerprint(previous, entry.at, entry.actor, entry.event, entry.details)
        if entry.previous_hash != previous or entry.hash != expected:
            return entry.id
        previous = entry.hash
    return None
