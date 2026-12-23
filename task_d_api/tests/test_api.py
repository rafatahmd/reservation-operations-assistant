import json
import logging

import jwt
import pytest
import yaml
from pydantic import ValidationError

from task_d_api.auth import AUDIENCE, create_token
from task_d_api.config import ROOT, ApiSettings

BOOKING = "/bookings/BK-000178"
REVIEW = f"{BOOKING}/cancellation-review"
CHANGE = f"{BOOKING}/change-proposal"
KEY = {"idempotency_key": "cancel-0001"}


# ---- contract ----
def test_every_supplied_endpoint_and_status_code_exists(client):
    supplied = yaml.safe_load((ROOT / "candidate-pack/api/mock_api_openapi.yaml").read_text())
    ours = client.get("/openapi.json").json()["paths"]
    for path, methods in supplied["paths"].items():
        for method, spec in methods.items():
            assert set(spec["responses"]) <= set(ours[path][method]["responses"]), (method, path)


# ---- authentication ----
def test_health_is_public_and_the_rest_is_not(client):
    assert client.get("/health").json() == {"status": "ok"}
    response = client.get(BOOKING)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_bad_tokens_are_rejected(client, api_settings):
    good = {"sub": "CUS-0045", "aud": AUDIENCE, "exp": 9999999999}
    secret = api_settings.token_secret.get_secret_value()
    tokens = [
        "nonsense",
        create_token("CUS-0045", api_settings, minutes=-1),  # expired
        create_token("nobody", api_settings),  # not a known user
        jwt.encode(good, "x" * 40, algorithm="HS256"),  # signed with another secret
        jwt.encode(good, None, algorithm="none"),  # unsigned
        jwt.encode({**good, "aud": "other"}, secret, algorithm="HS256"),
        jwt.encode({"sub": "CUS-0045", "aud": AUDIENCE}, secret, algorithm="HS256"),  # never expires
    ]
    codes = [client.get(BOOKING, headers={"Authorization": f"Bearer {t}"}).status_code for t in tokens]
    assert codes == [401] * len(tokens)


def test_role_claims_in_a_token_are_ignored(client, api_settings):
    claims = {"sub": "CUS-0045", "aud": AUDIENCE, "exp": 9999999999, "role": "approver"}
    token = jwt.encode(claims, api_settings.token_secret.get_secret_value(), algorithm="HS256")
    assert client.get("/approvals", headers={"Authorization": f"Bearer {token}"}).status_code == 403


@pytest.mark.parametrize("secret", [None, "short"])
def test_server_needs_a_strong_secret(secret, monkeypatch):
    monkeypatch.delenv("API_TOKEN_SECRET", raising=False)
    with pytest.raises(ValidationError):
        ApiSettings(_env_file=None, **({"token_secret": secret} if secret else {}))


# ---- authorization ----
def test_owner_sees_the_booking(call):
    body = call("GET", BOOKING).json()
    assert (body["booking_status"], body["fare_amount_bdt"]) == ("confirmed", "1550.92")
    assert "customer_id" not in body


def test_missing_and_forbidden_look_the_same_except_to_full_access_staff(call):
    def result(path, user):
        r = call("GET", path, user)
        return r.status_code, r.json()["error"]["message"]
    for user, other in (("CUS-0045", "BK-000003"), ("staff-dhaka", "BK-000094")):
        assert result(f"/bookings/{other}", user) == result("/bookings/BK-999999", user)
        assert result(f"/bookings/{other}", user)[0] == 403
    assert result("/bookings/BK-999999", "ops-lead")[0] == 404


@pytest.mark.parametrize("method, path, body", [
    ("POST", "/bookings/BK-000003/cancellation-review", KEY),
    ("POST", "/bookings/BK-000003/change-proposal", {"new_pickup_address": "x", "reason": "y"}),
    ("GET", "/bookings/BK-000003/events", None), ("GET", "/bookings/BK-000178/anomaly", None),
    ("GET", "/anomalies", None), ("GET", "/approvals", None), ("GET", "/metrics", None),
    ("POST", "/approvals/APR-1/decision", {"decision": "approve"}),
    ("GET", "/assistant/workflows/WF-1", None),
])
def test_customers_are_kept_out(call, method, path, body):
    assert call(method, path, json=body).status_code == 403


def test_anomaly_list_is_limited_to_the_callers_cities(call):
    def ids(user):
        return [a["booking_id"] for a in call("GET", "/anomalies", user).json()["results"]]
    assert ids("staff-dhaka") == ["BK-000178"]
    assert ids("ops-lead") == ["BK-000178", "BK-000094"]


# ---- cancellation and change ----
def test_review_is_pending_idempotent_and_changes_nothing(call, service, assistant):
    before = service.fetch("BK-000178")
    first, second = call("POST", REVIEW, json=KEY), call("POST", REVIEW, json=KEY)
    assert (first.status_code, first.json()["status"]) == (202, "pending_approval")
    assert first.json() == second.json()
    assert len(assistant.store.list_approvals()) == 1
    assert service.fetch("BK-000178") == before


def test_change_proposal(call, service):
    before = service.fetch("BK-000178")
    r = call("POST", CHANGE, json={"new_pickup_at": "2026-10-03T10:00:00+00:00", "reason": "Later flight"})
    assert r.status_code == 201
    assert r.json()["proposal_id"] and r.json()["requires_human_approval"] is True
    assert service.fetch("BK-000178") == before


def test_already_cancelled_booking_is_a_conflict(call):
    r = call("POST", "/bookings/BK-000015/cancellation-review", "CUS-0100", json=KEY)
    assert r.status_code == 409


def test_full_approval_flow_with_audit_events(call):
    approval = call("POST", REVIEW, json=KEY).json()["approval_id"]
    assert [a["approval_id"] for a in call("GET", "/approvals", "ops-lead").json()] == [approval]
    decision = f"/approvals/{approval}/decision"
    assert call("POST", decision, "ops-lead", json={"decision": "approve"}).json()["status"] == "approved"
    assert call("POST", decision, "ops-lead", json={"decision": "reject"}).status_code == 409
    events = call("GET", f"{BOOKING}/events").json()
    assert events[-1]["event"] == "approval_decided"
    assert events[-1]["actor"] == "staff"  # the customer doesn't see who decided
    assert call("GET", f"{BOOKING}/events", "ops-lead").json()[-1]["actor"] == "ops-lead"


def test_chat_flow(call):
    first = call("POST", "/assistant/messages", json={"message": "Cancel BK-000178"}).json()
    assert first["status"] == "awaiting_input"
    second = call("POST", "/assistant/messages", json={"message": "yes", "workflow_id": first["workflow_id"]})
    assert second.json()["status"] == "pending_approval"


# ---- bad input and failures ----
@pytest.mark.parametrize("path, body", [
    (REVIEW, {}), (REVIEW, {"idempotency_key": "short"}), (REVIEW, {**KEY, "role": "approver"}),
    (CHANGE, {"reason": "x"}), (CHANGE, {"new_pickup_at": "2020-01-01T00:00:00+00:00", "reason": "x"}),
    (CHANGE, {"new_pickup_at": "2026-10-03T10:00:00", "reason": "no timezone"}),
    ("/assistant/messages", {"message": "   "}), ("/assistant/messages", {"message": "x" * 1001}),
    ("/bookings/178/cancellation-review", KEY),
])
def test_invalid_requests(call, path, body):
    r = call("POST", path, json=body)
    assert r.status_code == 422
    assert r.json()["error"]["fields"]


def test_validation_errors_do_not_echo_values(call):
    assert "4111111111111111" not in call("POST", REVIEW, json={"card": 1, "idempotency_key": "4111111111111111 "}).text


@pytest.mark.parametrize("fault", ["timeout", "malformed", "error"])
def test_outage_gives_503_and_the_same_key_continues(call, service, assistant, fault):
    service.faults = ["ok", "ok", fault, fault]
    failed = call("POST", REVIEW, json=KEY)
    assert failed.status_code == 503
    assert failed.headers["Retry-After"] == "5"
    assert call("POST", REVIEW, json=KEY).status_code == 202
    assert len(assistant.store.list_approvals()) == 1


def test_unexpected_errors_are_hidden(call, assistant):
    def crash(*args):
        raise RuntimeError("secret detail")
    assistant.get = crash
    r = call("GET", "/assistant/workflows/WF-1")
    assert (r.status_code, r.json()["error"]["code"]) == (500, "internal_error")
    assert "secret detail" not in r.text


# ---- observability ----
def test_request_id_links_response_log_and_audit(call, assistant, caplog):
    caplog.set_level(logging.INFO)
    r = call("POST", REVIEW, json={**KEY, "reason": "private words"}, headers={"X-Request-ID": "trace-12345"})
    assert r.headers["X-Request-ID"] == "trace-12345"
    entry = next(json.loads(m) for m in caplog.messages if '"event": "request"' in m)
    assert (entry["request_id"], entry["route"]) == ("trace-12345", "POST /bookings/{booking_id}/cancellation-review")
    events = assistant.store.audit_events(r.json()["workflow_id"])
    assert {e["correlation_id"] for e in events} == {"trace-12345"}
    assert "private words" not in caplog.text and "Bearer" not in caplog.text


def test_unsafe_request_id_is_replaced(call):
    assert call("GET", "/health", headers={"X-Request-ID": "a b<script>"}).headers["X-Request-ID"] != "a b<script>"


def test_metrics_report_latency_tokens_and_cost(call):
    call("POST", "/assistant/messages", json={"message": "What is the wait time?"})
    body = call("GET", "/metrics", "ops-lead").json()
    assert body["routes"]["POST /assistant/messages"]["requests"] == 1
    assert body["llm"] == {"calls": 1, "input_tokens": 1000, "output_tokens": 100, "estimated_cost_usd": 0.006}


# ---- streaming ----
def read_events(response):
    blocks = [b.split("\n") for b in response.text.strip().split("\n\n")]
    return [(name.removeprefix("event: "), json.loads(data.removeprefix("data: "))) for name, data in blocks]


def test_stream_sends_steps_then_text_then_the_full_reply(call, service):
    service.faults = ["error"]
    r = call("POST", "/assistant/messages/stream", json={"message": "Cancel BK-000178"})
    assert r.headers["content-type"].startswith("text/event-stream")
    events = read_events(r)
    steps = [(d["tool"], d["state"]) for name, d in events if name == "step"]
    assert steps[:4] == [("search_booking", "started"), ("search_booking", "retrying"),
                         ("search_booking", "done"), ("get_booking_status", "started")]
    name, reply = events[-1]
    assert name == "done" and reply["awaiting_confirmation"] is True
    assert "".join(d["text"] for name, d in events if name == "delta") == reply["message"]


def test_no_text_is_streamed_before_the_work_is_finished():
    from task_b_agent.models import AgentReply
    from task_d_api.streaming import stream_reply

    finished = []

    def work(on_event):
        on_event("step", {"tool": "get_booking_policy", "state": "started"})
        finished.append(True)
        return AgentReply(workflow_id="WF-1", status="completed", message="Checked answer")
    stream = stream_reply(work, "r1", word_delay_s=0)
    names = [(e.split("\n")[0], bool(finished)) for e in stream]
    assert all(done for name, done in names if name == "event: delta")


def test_plain_api_never_sends_the_inner_workings(call):
    r = call("POST", "/assistant/messages/stream", json={"message": "Cancel BK-000178"})
    assert {name for name, _ in read_events(r)} == {"step", "delta", "done"}


def test_stream_reports_errors_without_details(call, assistant):
    denied = call("POST", "/assistant/messages/stream", json={"message": "yes", "workflow_id": "WF-nope"})
    assert read_events(denied)[-1][1]["code"] == "forbidden"

    def crash(*args, **kwargs):
        raise RuntimeError("secret detail")
    assistant.handle = crash
    broken = call("POST", "/assistant/messages/stream", json={"message": "hello"})
    assert read_events(broken)[-1][1]["code"] == "internal_error"
    assert "secret detail" not in broken.text


def test_stream_needs_a_token(client):
    assert client.post("/assistant/messages/stream", json={"message": "hi"}).status_code == 401
