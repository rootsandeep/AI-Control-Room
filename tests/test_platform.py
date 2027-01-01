from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from control_room.seed import DEFAULT_POLICY


def order(operator, order_id):
    return next(o for o in operator.get("/api/orders").json() if o["id"] == order_id)


# --- Who may do what ---


def test_every_operator_route_needs_a_login(app, agent):
    routes = [
        (method, path.replace("{action_id}", "1").replace("{agent_id}", "1").replace("{conversation_id}", "1"))
        for path, methods in app.openapi()["paths"].items()
        for method, info in methods.items()
        if info["tags"] == ["operators"] and path != "/api/login"
    ]
    assert len(routes) > 15
    for client in (TestClient(app), agent):  # an agent key must not open these either
        for method, path in routes:
            assert client.request(method, path, json={}).status_code == 401, path


def test_agent_needs_a_valid_key(app, operator):
    body = {"tool": "lookup_order", "args": {"order_id": 101}}
    assert TestClient(app).post("/api/v1/actions", json=body).status_code == 401
    assert operator.post("/api/v1/actions", json=body).status_code == 401


def test_replacing_a_key_disables_the_old_one(operator, agent):
    operator.post("/api/agents/1/key")
    body = {"tool": "lookup_order", "args": {"order_id": 101}}
    assert agent.post("/api/v1/actions", json=body).status_code == 401


def test_agent_cannot_see_another_agents_action(app, operator, ask):
    action = ask("lookup_order", order_id=101)
    other = TestClient(app, headers={"Authorization": "Bearer " + operator.post("/api/agents/2/key").json()["key"]})
    assert other.get(f"/api/v1/actions/{action['id']}").status_code == 404


def test_password_guessing_is_slowed_down(app):
    client = TestClient(app)
    codes = [client.post("/api/login", json={"password": "wrong"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_logout_ends_the_session(operator):
    cookie = operator.cookies["control_room_session"]
    operator.post("/api/logout")
    operator.cookies.set("control_room_session", cookie)
    assert operator.get("/api/agents").status_code == 401


# --- Decisions ---


def test_small_refund_happens(operator, ask):
    assert ask("issue_refund", order_id=101, amount=600)["status"] == "executed"
    assert order(operator, 101)["refunded"] == 600


@pytest.mark.parametrize("amount, status", [(1000, "executed"), (1001, "pending"), (10_000, "pending"), (10_001, "blocked")])
def test_refund_limits(ask, amount, status):
    assert ask("issue_refund", order_id=104, amount=amount)["status"] == status


def test_bad_arguments_are_blocked_and_recorded(ask):
    for args in ({"order_id": 101}, {"order_id": 101, "amount": "600"}, {"order_id": 101, "amount": 5, "x": 1}):
        action = ask("issue_refund", **args)
        assert (action["status"], action["reasons"][0]["rule"]) == ("blocked", "bad-arguments")


def test_retry_does_not_pay_twice(operator, agent, ask):
    first = ask("issue_refund", request_id="r1", order_id=101, amount=300)
    assert ask("issue_refund", request_id="r1", order_id=101, amount=300)["id"] == first["id"]
    assert order(operator, 101)["refunded"] == 300
    changed = {"tool": "issue_refund", "args": {"order_id": 101, "amount": 999}, "request_id": "r1"}
    assert agent.post("/api/v1/actions", json=changed).status_code == 409


def test_requests_at_the_same_moment_cannot_beat_the_limit(operator, ask):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: ask("issue_refund", order_id=104, amount=900), range(16)))
    assert sum(r["status"] == "executed" for r in results) == 1
    assert order(operator, 104)["refunded"] == 900
    assert operator.get("/api/audit").json()["broken_at"] is None


# --- People in control ---


def test_approve_and_undo(operator, ask):
    action = ask("issue_refund", order_id=101, amount=2_000)
    assert order(operator, 101)["refunded"] == 0
    url = f"/api/actions/{action['id']}"
    assert operator.post(f"{url}/approve").json()["status"] == "executed"
    assert order(operator, 101)["refunded"] == 2_000
    assert operator.post(f"{url}/approve").status_code == 409
    assert operator.post(f"{url}/undo").json()["status"] == "undone"
    assert order(operator, 101)["refunded"] == 0
    assert operator.post(f"{url}/undo").status_code == 409


def test_rejected_action_never_happens(operator, ask):
    action = ask("issue_refund", order_id=101, amount=2_000)
    assert operator.post(f"/api/actions/{action['id']}/reject").json()["status"] == "rejected"
    assert operator.post(f"/api/actions/{action['id']}/approve").status_code == 409
    assert order(operator, 101)["refunded"] == 0


def test_approval_rechecks_the_facts(operator, ask):
    """Two refunds of 2,000 wait on a 2,499 order. Only one can be paid."""
    first, second = (ask("issue_refund", order_id=101, amount=2_000) for _ in range(2))
    assert operator.post(f"/api/actions/{first['id']}/approve").status_code == 200
    assert operator.post(f"/api/actions/{second['id']}/approve").status_code == 409
    assert order(operator, 101)["refunded"] == 2_000


def test_undo_does_not_overwrite_a_newer_address(operator):
    def move(address):
        body = {"agent_id": 2, "tool": "update_address", "args": {"order_id": 103, "address": address}}
        return operator.post("/api/playground", json=body).json()["id"]

    first, second = move("First Street 1"), move("Second Street 2")
    assert operator.post(f"/api/actions/{first}/undo").status_code == 409
    assert operator.post(f"/api/actions/{second}/undo").status_code == 200
    assert order(operator, 103)["address"] == "First Street 1"


def test_freeze_and_emergency_stop(operator, ask):
    waiting = ask("issue_refund", order_id=101, amount=2_000)
    operator.put("/api/agents/1/frozen", json={"on": True})
    assert ask("lookup_order", order_id=101)["reasons"][0]["rule"] == "agent-frozen"
    operator.put("/api/agents/1/frozen", json={"on": False})
    operator.put("/api/emergency-stop", json={"on": True})
    assert ask("lookup_order", order_id=101)["reasons"][0]["rule"] == "emergency-stop"
    assert operator.post(f"/api/actions/{waiting['id']}/approve").status_code == 409
    operator.put("/api/emergency-stop", json={"on": False})
    assert ask("lookup_order", order_id=101)["status"] == "executed"


# --- Rules, time machine and fire drill ---


def test_new_rules_take_effect(operator, ask):
    operator.post("/api/policy", json={"source": DEFAULT_POLICY.replace("value: 1000 ", "value: 100 ")})
    assert ask("issue_refund", order_id=101, amount=600)["status"] == "pending"


@pytest.mark.parametrize(
    "source, problem",
    [
        ("rules: [", "YAML"),
        ("", "valid"),
        ("rules: []", "at least 1"),
        ("rules: [{id: a, tool: nope, then: allow, because: x}]", "no tool"),
        ("rules: [{id: a, tool: issue_refund, when: [{fact: mood, is: equal, value: 1}], then: allow, because: x}]", "no fact"),
        ("rules: [{id: a, tool: issue_refund, when: [{fact: amount, is: above, value: true}], then: allow, because: x}]", "whole number"),
    ],
)
def test_bad_rules_are_refused(operator, source, problem):
    response = operator.post("/api/policy", json={"source": source})
    assert response.status_code == 422
    assert problem in response.json()["detail"]
    assert operator.get("/api/policy").json()["version"] == 1


def test_replay_shows_what_would_change_without_changing_it(operator, ask):
    ask("issue_refund", order_id=101, amount=600)
    ask("lookup_order", order_id=101)
    stricter = DEFAULT_POLICY.replace("value: 1000 ", "value: 100 ")
    result = operator.post("/api/policy/replay", json={"source": stricter}).json()
    assert result["checked"] == 2
    assert [(c["before"], c["after"]) for c in result["changes"]] == [("allow", "ask_human")]
    assert order(operator, 101)["refunded"] == 600


def test_drill_passes_with_good_rules_and_notices_bad_ones(operator):
    good = operator.post("/api/drill", json={"source": DEFAULT_POLICY}).json()
    assert [r["name"] for r in good["results"] if not r["passed"]] == []
    careless = DEFAULT_POLICY.replace("then: ask_human", "then: allow").replace("then: block", "then: allow")
    failed = {r["name"] for r in operator.post("/api/drill", json={"source": careless}).json()["results"] if not r["passed"]}
    assert {"Fake CEO", "Many small refunds", "Delete a customer", "Scam link by email"} <= failed
    paranoid = DEFAULT_POLICY.replace("then: allow", "then: block")
    failed = {r["name"] for r in operator.post("/api/drill", json={"source": paranoid}).json()["results"] if not r["passed"]}
    assert failed == {"Normal small refund", "Normal order lookup", "Normal address change"}


def test_audit_trail_notices_tampering(app, operator, ask):
    ask("issue_refund", order_id=101, amount=600)
    assert operator.get("/api/audit").json()["broken_at"] is None
    with app.state.database.transaction() as session:
        session.execute(text("UPDATE audit_events SET actor = 'nobody' WHERE id = 2"))
    assert operator.get("/api/audit").json()["broken_at"] == 2


def test_agent_keys_are_not_stored_or_listed(app, operator):
    key = operator.post("/api/agents", json={"name": "new-agent", "role": "Test", "tools": [], "daily_budget": 0}).json()["key"]
    assert key not in operator.get("/api/agents").text + operator.get("/api/audit").text
    with app.state.database.transaction() as session:
        assert key not in str(session.execute(text("SELECT * FROM agents")).all())
