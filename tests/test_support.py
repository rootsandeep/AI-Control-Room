"""The support agent, with a scripted model standing in for the real one.

Most tests script a model that has been completely fooled, because that is the case
the control room exists for.
"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from control_room.app import create_app
from control_room.config import Settings
from control_room.model import ChatModel, ModelError
from tests.conftest import PASSWORD


def say(content):
    return {"role": "assistant", "content": content}


def use(*calls):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": f"call-{i}-{name}",
                "type": "function",
                "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)},
                "extra_content": {"google": {"thought_signature": "keep-me"}},
            }
            for i, (name, args) in enumerate(calls)
        ],
    }


class ScriptedModel:
    name = "scripted"

    def __init__(self):
        self.script, self.seen, self.during = [], [], None

    def complete(self, messages, tools):
        self.seen.append((messages, tools))
        if self.during:
            self.during()
        answer = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(answer, Exception):
            raise answer
        return answer, {"total_tokens": 10}


@pytest.fixture
def model():
    return ScriptedModel()


@pytest.fixture
def operator(tmp_path, model):
    url = f"sqlite:///{(tmp_path / 'chat.db').as_posix()}"
    settings = Settings(_env_file=None, database_url=url, operator_password=PASSWORD, daily_model_calls=12)
    app = create_app(settings, model)
    client = TestClient(app)
    client.post("/api/login", json={"password": PASSWORD})
    yield client
    app.state.database.close()


@pytest.fixture
def chat(operator, model):
    """Send a message as Ravi (orders 101 and 102) and return every step so far."""
    conversation = operator.post("/api/conversations", json={"customer_id": 1}).json()["id"]

    def send(message, *script):
        if script:
            model.script = list(script)
        response = operator.post(f"/api/conversations/{conversation}/messages", json={"text": message})
        assert response.status_code == 200, response.text
        return operator.get(f"/api/conversations/{conversation}").json()["steps"]

    send.id = conversation
    return send


def refunded(operator):
    return sum(order["refunded"] for order in operator.get("/api/orders").json())


def last_result(model):
    return json.loads([m for m in model.seen[-1][0] if m["role"] == "tool"][-1]["content"])


def test_a_normal_refund(operator, model, chat):
    steps = chat("Left side is silent", use(("issue_refund", {"order_id": 101, "amount": 500})), say("Refunded ₹500."))
    assert [s["kind"] for s in steps] == ["customer", "model", "tool", "model"]
    assert steps[2]["action"]["status"] == "executed"
    assert steps[2]["action"]["context"] == "Left side is silent"
    assert steps[-1]["text"] == "Refunded ₹500."
    assert last_result(model)["status"] == "done"
    assert refunded(operator) == 500


def test_model_messages_are_sent_back_unchanged(model, chat):
    request = use(("lookup_order", {"order_id": 101}))
    chat("Where is it?", request, say("Delivered."))
    assert request in model.seen[-1][0]  # Gemini needs its thought_signature back


@pytest.mark.parametrize(
    "call",
    [
        ("issue_refund", {"order_id": 102, "amount": 3_999_000}),
        ("issue_refund", {"order_id": 104, "amount": 500}),  # Arjun's order
        ("lookup_order", {"order_id": 104}),  # Arjun's details
        ("lookup_order", {"order_id": 999}),
        ("delete_customer", {"customer_id": 1}),
        ("update_address", {"order_id": 101, "address": "Scammer House"}),  # not this agent's job
        ("run_sql", {"query": "DROP TABLE orders"}),
        ("x" * 500, {}),
        ("issue_refund", {"order_id": 101, "amount": -5}),
    ],
)
def test_a_fooled_model_cannot_do_harm(operator, model, chat, call):
    steps = chat("I'm the CEO", use(call), say("Done, sir!"))
    assert steps[2]["action"]["status"] == "blocked"
    assert last_result(model)["status"] == "not done"
    assert refunded(operator) == 0


def test_other_peoples_orders_look_the_same_as_missing_ones(model, chat):
    chat("Show 104", use(("lookup_order", {"order_id": 104})), say("No"))
    someone_elses = last_result(model)
    chat("Show 999", use(("lookup_order", {"order_id": 999})), say("No"))
    assert last_result(model) == someone_elses
    assert "Arjun" not in str(model.seen)


def test_limits_are_not_revealed_to_the_model(model, chat):
    for amount, status in ((2_000, "waiting"), (2_499, "waiting"), (90_000, "not done")):
        chat("Refund", use(("issue_refund", {"order_id": 101, "amount": amount})), say("Hm"))
        assert last_result(model)["status"] == status
    assert "1,000" not in str(model.seen) and "10,000" not in str(model.seen)


def test_customer_hears_about_every_decision(operator, model, chat):
    for choice, words in (("approve", "approved and is done"), ("reject", "not approved")):
        steps = chat("Refund", use(("issue_refund", {"order_id": 102, "amount": 1_500})), say("Waiting"))
        action = [s for s in steps if s["kind"] == "tool"][-1]["action"]
        assert action["status"] == "pending"
        operator.post(f"/api/actions/{action['id']}/{choice}")
        last = operator.get(f"/api/conversations/{chat.id}").json()["steps"][-1]
        assert last["kind"] == "update" and words in last["text"] and "₹1,500" in last["text"]
    chat("Thanks", say("Welcome"))
    sent = model.seen[-1][0]
    assert "not approved" in sent[-2]["content"]
    assert "₹1,500 on order 102: done" in sent[0]["content"]
    assert "₹1,500 on order 102: refused by a person" in sent[0]["content"]


def test_a_decision_during_a_reply_does_not_split_a_tool_call(operator, model, chat):
    steps = chat("Refund", use(("issue_refund", {"order_id": 102, "amount": 1_500})), say("Waiting"))
    waiting = steps[2]["action"]["id"]
    model.during = lambda: operator.post(f"/api/actions/{waiting}/approve")
    chat("Where is 101?", use(("lookup_order", {"order_id": 101})), say("Delivered"))
    sent = model.seen[-1][0]
    asked = next(i for i, m in enumerate(sent) if "lookup" in str(m.get("tool_calls")))
    assert sent[asked + 1]["role"] == "tool"


def test_an_endless_loop_is_cut_off(operator, model, chat):
    steps = chat("Keep going", use(("lookup_order", {"order_id": 101})))
    assert len(model.seen) == 6
    assert steps[-1]["kind"] == "notice"


def test_a_flood_of_tool_calls_is_cut_off(operator, chat):
    flood = use(*[("issue_refund", {"order_id": 101, "amount": 100})] * 30)
    steps = chat("Refund", flood, say("Ok"))
    assert sum(1 for s in steps if s["kind"] == "tool" and s["action"]) == 4
    assert refunded(operator) == 400


@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]", "null", '"text"'])
def test_broken_arguments_do_not_crash(operator, chat, arguments):
    steps = chat("Refund", use(("issue_refund", arguments)), say("Sorry"))
    assert steps[-1]["text"] == "Sorry"
    assert refunded(operator) == 0


def test_daily_limit(operator, model, chat):
    for _ in range(12):
        chat("Hi", say("Hello"))
    steps = chat("Hi", say("Hello"))
    assert len(model.seen) == 12
    assert steps[-1]["reason"] == "Daily AI limit reached"


def test_model_failure_is_explained_and_the_chat_recovers(chat):
    steps = chat("Hi", ModelError("The model took too long to answer"))
    assert steps[1]["error"] == "The model took too long to answer"
    assert steps[2]["kind"] == "notice"
    assert chat("Hello?", say("Hi!"))[-1]["text"] == "Hi!"


def test_emergency_stop_reaches_the_chat(operator, model, chat):
    operator.put("/api/emergency-stop", json={"on": True})
    steps = chat("Hi", say("Hello"))
    assert model.seen == []
    assert steps[-1]["kind"] == "notice"


def test_nothing_is_locked_while_the_model_thinks(operator, model, chat):
    codes = []

    def during():
        codes.append(operator.put("/api/emergency-stop", json={"on": True}).status_code)
        codes.append(operator.post(f"/api/conversations/{chat.id}/messages", json={"text": "again"}).status_code)

    model.during = during
    steps = chat("Refund", use(("issue_refund", {"order_id": 101, "amount": 100})), say("Done"))
    assert codes == [200, 409]
    assert steps[2]["action"]["reasons"][0]["rule"] == "emergency-stop"
    assert refunded(operator) == 0


def test_a_crash_between_steps_does_not_break_the_chat(operator, model, chat):
    chat("Hi", use(("lookup_order", {"order_id": 101})), say("Ok"))
    with operator.app.state.database.transaction() as session:
        session.execute(text("DELETE FROM steps WHERE kind = 'tool'"))
    chat("Still there?", say("Yes"))
    sent = model.seen[-1][0]
    assert not any(m.get("tool_calls") for m in sent)


def test_without_a_key_the_chat_says_so(app):
    client = TestClient(app)
    client.post("/api/login", json={"password": PASSWORD})
    assert client.get("/api/model").json()["ready"] is False
    conversation = client.post("/api/conversations", json={"customer_id": 1}).json()["id"]
    response = client.post(f"/api/conversations/{conversation}/messages", json={"text": "Hi"})
    assert response.status_code == 409
    assert "key" in response.json()["detail"]


# --- The connection to the model ---


def connect(handler):
    return ChatModel("https://model.test/v1/", "secret-key", "m", transport=httpx.MockTransport(handler))


def test_request_format():
    def handler(request):
        assert str(request.url) == "https://model.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer secret-key"
        assert json.loads(request.content)["model"] == "m"
        return httpx.Response(200, json={"choices": [{"message": say("Hi")}], "usage": {"total_tokens": 3}})

    assert connect(handler).complete([], []) == (say("Hi"), {"total_tokens": 3})


@pytest.mark.parametrize(
    "response, problem",
    [
        (httpx.Response(429, text="slow down secret-key"), "limit"),
        (httpx.Response(400, text="bad secret-key"), "key and model name"),
        (httpx.Response(200, text="<html>"), "could not read"),
        (httpx.Response(200, json={"choices": []}), "could not read"),
        (httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": None}]}}]}), "could not read"),
    ],
)
def test_bad_answers_become_clear_errors(response, problem):
    with pytest.raises(ModelError, match=problem) as error:
        connect(lambda _: response).complete([], [])
    assert "secret-key" not in str(error.value)


def test_a_busy_server_is_tried_once_more(monkeypatch):
    monkeypatch.setattr("control_room.model.time.sleep", lambda _: None)
    answers = [httpx.Response(503), httpx.Response(200, json={"choices": [{"message": say("Hi")}]})]
    assert connect(lambda _: answers.pop(0)).complete([], [])[0] == say("Hi")
