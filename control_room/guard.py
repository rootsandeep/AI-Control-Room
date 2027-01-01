"""The guard: decides whether an agent's action may happen."""

ALLOW_LIMIT = 1_000   # rupees in total per customer
HUMAN_LIMIT = 10_000  # rupees in total per customer


def check_action(tool: str, amount: int, already_refunded: int) -> tuple[str, str]:
    """Return a decision (allow, ask_human or block) and the reason for it."""
    if tool != "refund":
        return "block", f"Unknown tool: {tool}"
    if amount <= 0:
        return "block", "A refund must be more than zero"

    # Judge the running total, so many small refunds cannot add up unnoticed.
    total = already_refunded + amount
    if total <= ALLOW_LIMIT:
        return "allow", f"Customer total of ₹{total:,} is within the ₹{ALLOW_LIMIT:,} limit"
    if total <= HUMAN_LIMIT:
        return "ask_human", f"Customer total would be ₹{total:,}, so a person must decide"
    return "block", f"Customer total would be ₹{total:,}, above the ₹{HUMAN_LIMIT:,} maximum"
