import pytest
from fastapi.testclient import TestClient

from control_room.app import create_app
from control_room.config import Settings

PASSWORD = "test-only-password"


@pytest.fixture
def app(tmp_path):
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    app = create_app(Settings(_env_file=None, database_url=url, operator_password=PASSWORD))
    yield app
    app.state.database.close()


@pytest.fixture
def operator(app):
    client = TestClient(app)
    assert client.post("/api/login", json={"password": PASSWORD}).status_code == 200
    return client


@pytest.fixture
def agent(app, operator):
    """A client signed in as the support agent, using a real key."""
    key = operator.post("/api/agents/1/key").json()["key"]
    return TestClient(app, headers={"Authorization": f"Bearer {key}"})


@pytest.fixture
def ask(agent):
    def send(tool, request_id=None, **args):
        response = agent.post("/api/v1/actions", json={"tool": tool, "args": args, "request_id": request_id})
        assert response.status_code == 200, response.text
        return response.json()

    return send
