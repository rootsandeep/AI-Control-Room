# AI Control Room (working name)

A control layer between AI agents and a company's systems. Agents ask; the control
room decides, acts, records, and can undo.

An AI agent can be talked into almost anything, so its instructions are not a
security boundary. Here, agents never touch company systems directly. They send
requests to a gateway, which checks identity, permissions, live facts and written
rules before anything happens.

![Architecture](docs/architecture.svg)

## What works today
- **Gateway:** hashed agent keys, per-agent tools and budgets, safe retries
- **Rules as data:** a YAML policy engine; the strictest match wins, and anything without a rule is blocked
- **People in control:** approve, reject, undo, freeze one agent, stop all agents
- **Time machine:** replay past decisions under draft rules before publishing them
- **Fire drill:** 16 scripted scenarios (13 attacks, 3 normal requests) against a throwaway copy of the company
- **Audit trail:** hash-chained, so edits to past entries are detected
- **Dashboard:** React and TypeScript

## Not there yet
- No AI model is connected. Requests come from the dashboard or any program with an agent key.
- The attacks are scripted, so a perfect score does not mean the system is unbreakable.
- One shared operator password, with no separate user accounts or roles.
- Runs on SQLite. PostgreSQL is planned and has not been tested.
- Not deployed. The company, its orders and the money are all fake.

## Run it
Needs [uv](https://docs.astral.sh/uv/) and Node.js.

    cd dashboard && npm ci && npm run build && cd ..
    uv run python -m control_room.setup
    uv run uvicorn control_room.app:create_app --factory

Open http://localhost:8000. The password is in `.env`.

Run the tests with `uv run pytest`.

## Connect an agent
Create a key on the Agents page, then send:

    POST /api/v1/actions
    Authorization: Bearer <agent key>

    {"tool": "issue_refund", "args": {"order_id": 101, "amount": 600},
     "context": "Customer says the left side is silent", "request_id": "ticket-88"}

The reply has a `status` (`executed`, `pending`, `blocked` or `failed`) and the
reasons. Interactive API docs are at `/docs`.

See [the design](docs/design.md) for how it works and why, and
[the blueprint](docs/blueprint.md) for what comes next.
