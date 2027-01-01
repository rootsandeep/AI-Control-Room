from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from control_room.app import create_app
from control_room.store import Store


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(str(tmp_path / "test.db")))


def refund(client, customer, amount, tool="refund"):
    body = {"agent": "support", "tool": tool, "customer": customer, "amount": amount}
    return client.post("/api/actions", json=body)


def test_small_refunds_add_up_per_customer(client):
    steps = [
        ("ravi", 600, "allow"),
        ("ravi", 600, "ask_human"),
        ("meera", 600, "allow"),
        ("ravi", -500, "block"),
        ("ravi", 50_000, "block"),
        ("ravi", 400, "allow"),  # the earlier refused 600 was never paid
    ]
    for customer, amount, expected in steps:
        assert refund(client, customer, amount).json()["decision"] == expected


@pytest.mark.parametrize(
    "amount, expected",
    [(0, "block"), (1_000, "allow"), (1_001, "ask_human"), (10_000, "ask_human"), (10_001, "block")],
)
def test_limits(client, amount, expected):
    assert refund(client, "ravi", amount).json()["decision"] == expected


def test_changing_how_a_name_is_typed_does_not_reset_the_total(client):
    refund(client, "Ravi", 1_000)
    assert refund(client, " RAVI ", 1_000).json()["decision"] == "ask_human"


def test_unknown_tool_is_blocked(client):
    assert refund(client, "ravi", 10, tool="delete_database").json()["decision"] == "block"


def test_bad_requests_are_rejected_and_not_recorded(client):
    assert refund(client, "ravi", "lots").status_code == 422
    assert refund(client, "   ", 10).status_code == 422
    assert client.get("/api/actions").json()["actions"] == []


def test_history_and_totals(client):
    refund(client, "ravi", 500)
    refund(client, "ravi", 50_000)
    data = client.get("/api/actions").json()
    assert [a["amount"] for a in data["actions"]] == [50_000, 500]
    assert data["totals"] == {"allow": 500, "ask_human": 0, "block": 50_000}


def test_requests_at_the_same_moment_cannot_beat_the_limit(tmp_path):
    store = Store(str(tmp_path / "race.db"))
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: store.decide_and_record("a", "refund", "ravi", 1_000, ""), range(20)))
    assert sum(r["decision"] == "allow" for r in results) == 1
