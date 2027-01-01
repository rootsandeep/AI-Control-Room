"""The time machine: would past actions have gone differently under other rules?

It reuses the facts saved with each action, so it changes one thing (the rules) and
keeps the rest fixed. It does not work out knock-on effects: if an early refund
would have been blocked, later totals are still the ones that really happened.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from control_room.models import Action
from control_room.policy import Policy, evaluate


def replay(session: Session, policy: Policy, limit: int = 1000) -> dict:
    actions = session.scalars(
        select(Action).options(joinedload(Action.agent)).order_by(Action.id.desc()).limit(limit)
    ).all()
    # Actions stopped before the rules (a frozen agent, say) are unaffected by rules.
    judged = [a for a in actions if a.policy_version is not None]
    changes = []
    for action in judged:
        verdict = evaluate(policy, action.tool, action.facts)
        if verdict.decision != action.decision:
            changes.append(
                {
                    "action_id": action.id,
                    "agent": action.agent.name,
                    "tool": action.tool,
                    "args": action.args,
                    "before": action.decision,
                    "after": verdict.decision,
                    "because": verdict.reasons[0]["because"],
                }
            )
    return {"checked": len(judged), "changes": changes}
