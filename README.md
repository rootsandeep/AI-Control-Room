# AI Control Room (working name)

One place to watch, control and repair a company's AI agents.

**Working now:** a gateway checks each refund request, remembers every decision,
and shows it on a live page. You play the agent; a real AI comes next. All money
is fake. There is no login yet, so run it only on your own computer.

## Run it
Needs [uv](https://docs.astral.sh/uv/).

    uv run uvicorn control_room.app:create_app --factory

Open http://localhost:8000. To run the tests: `uv run pytest`

## More
- [Blueprint](docs/blueprint.md): what we are building, and in what order
