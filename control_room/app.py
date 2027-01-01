"""The gateway: agents send actions here before anything happens."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from control_room.store import Store

PAGE = Path(__file__).parent / "static" / "index.html"


class ActionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    agent: str = Field(min_length=1, max_length=50)
    tool: str = Field(min_length=1, max_length=50)
    customer: str = Field(min_length=1, max_length=50)
    amount: int = Field(strict=True, ge=-1_000_000_000, le=1_000_000_000)
    message: str = Field(default="", max_length=500)


def create_app(db_path: str = "control_room.db") -> FastAPI:
    app = FastAPI(title="AI Control Room")
    store = Store(db_path)

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(PAGE)

    @app.post("/api/actions")
    def submit_action(request: ActionRequest):
        return store.decide_and_record(**request.model_dump())

    @app.get("/api/actions")
    def list_actions():
        return {"actions": store.recent(), "totals": store.totals()}

    return app
