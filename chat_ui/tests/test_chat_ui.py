import json

import pytest
from fastapi.testclient import TestClient

from chat_ui.server import DEMO_USERS, STATIC, add_chat
from task_b_agent.booking_service import BookingService
from task_b_agent.config import Settings as AgentSettings
from task_b_agent.planner import RulesPlanner
from task_b_agent.store import Store
from task_b_agent.workflow import Assistant
from task_d_api.app import create_app
from task_d_api.config import ApiSettings


@pytest.fixture
def apps(tmp_path):
    """The plain API, and the same API with the chat added."""
    settings = ApiSettings(_env_file=None, token_secret="t" * 40)
    agent = AgentSettings(_env_file=None, db_path=tmp_path / "ui.sqlite3")
    bot = Assistant(BookingService(agent.data_dir), None, Store(agent.db_path), RulesPlanner(), agent)
    return (TestClient(create_app(settings, bot, [])),
            TestClient(add_chat(create_app(settings, bot, [], trace=True), settings)))


def test_page_and_assets_are_served_with_a_strict_policy(apps):
    _, chat = apps
    page = chat.get("/")
    assert "Reservation assistant" in page.text
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]
    assert chat.get("/chat/app.js").status_code == chat.get("/chat/inside.js").status_code == 200
    assert chat.get("/chat/style.css").status_code == 200
    assert chat.get("/chat/server.py").status_code == 404


def test_every_demo_user_can_sign_in(apps):
    _, chat = apps
    assert [u["user_id"] for u in chat.get("/demo/users").json()] == list(DEMO_USERS)
    for user in DEMO_USERS:
        token = chat.post("/demo/login", json={"user_id": user}).json()["token"]
        r = chat.post("/assistant/messages", json={"message": "hello"}, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200


def test_login_is_limited_to_demo_users_and_missing_from_the_plain_api(apps):
    plain, chat = apps
    assert chat.post("/demo/login", json={"user_id": "CUS-0001"}).status_code == 403
    assert plain.post("/demo/login", json={"user_id": "CUS-0045"}).status_code == 404


def test_page_never_inserts_raw_html():
    script = "".join((STATIC / name).read_text(encoding="utf-8") for name in ("app.js", "inside.js"))
    assert not any(risky in script for risky in (".innerHTML", "insertAdjacentHTML", "document.write", "eval("))


def chat_stream(chat, user, message):
    token = chat.post("/demo/login", json={"user_id": user}).json()["token"]
    r = chat.post("/assistant/messages/stream", json={"message": message}, headers={"Authorization": f"Bearer {token}"})
    blocks = [b.split("\n") for b in r.text.strip().split("\n\n")]
    return [(name.removeprefix("event: "), json.loads(data.removeprefix("data: "))) for name, data in blocks]


def test_demo_stream_shows_the_inner_workings(apps):
    events = [d for name, d in chat_stream(apps[1], "CUS-0045", "Show BK-000178") if name == "trace"]
    assert [d["stage"] for d in events] == ["signed_in", "understood", "plan", "tool", "tool"]
    assert events[1]["intent"] == "booking_info" and events[1]["booking_ids"] == ["BK-000178"]
    assert events[3]["output"]["bookings"][0]["booking_id"] == "BK-000178"


def test_inner_workings_do_not_reveal_whether_a_booking_exists(apps):
    def tool_events(booking_id):
        events = chat_stream(apps[1], "CUS-0003", f"Show {booking_id}")
        return [{k: v for k, v in d.items() if k not in ("ms", "at_ms")} for _, d in events if d.get("stage") == "tool"]
    someone_elses, missing = tool_events("BK-000178"), tool_events("BK-999999")
    assert someone_elses == missing and someone_elses[0]["outcome"] == "no_access"
