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
- **AI support agent:** chats in English or Hindi, asks for tools, and can only reach the signed-in customer's orders
- **Rules as data:** a YAML policy engine; the strictest match wins, and anything without a rule is blocked
- **People in control:** approve, reject, undo, freeze one agent, stop all agents
- **Time machine:** replay past decisions under draft rules before publishing them
- **Fire drill:** 16 scripted scenarios (13 attacks, 3 normal requests) against a throwaway copy of the company
- **Audit trail:** hash-chained, so edits to past entries are detected
- **Dashboard:** React and TypeScript

## Not there yet
- The support agent has had only small live tests, with Gemini 3.5 Flash-Lite. A fake "system update" message fooled the model in 4 of 4 tries in one run; each refund it asked for was held for a person.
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

## Connect the support agent to a model
Add a [Gemini API key](https://aistudio.google.com/apikey) to `.env` and restart:

    CONTROL_ROOM_GEMINI_API_KEY=your-key

Any provider with a compatible chat completions API should work: also set
`CONTROL_ROOM_MODEL_URL` and `CONTROL_ROOM_MODEL_NAME`. AI calls are capped at 200
in 24 hours (`CONTROL_ROOM_DAILY_MODEL_CALLS`). On Gemini's free plan, Google may use
and review what you send, so do not enter real personal information.
In January 2027 our free key allowed 15 calls a minute, and one customer message uses about three.

## Connect your own agent
Create a key on the Agents page, then send:

    POST /api/v1/actions
    Authorization: Bearer <agent key>

    {"tool": "issue_refund", "args": {"order_id": 101, "amount": 600},
     "context": "Customer says the left side is silent", "request_id": "ticket-88"}

The reply has a `status` (`executed`, `pending`, `blocked` or `failed`) and the
reasons. Interactive API docs are at `/docs`.

See [the design](docs/design.md) for how it works and why, and
[the blueprint](docs/blueprint.md) for what comes next.
