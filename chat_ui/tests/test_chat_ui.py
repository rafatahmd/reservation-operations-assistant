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
    return TestClient(create_app(settings, bot, [])), TestClient(add_chat(create_app(settings, bot, []), settings))


def test_page_and_assets_are_served_with_a_strict_policy(apps):
    _, chat = apps
    page = chat.get("/")
    assert "Reservation assistant" in page.text
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]
    assert chat.get("/chat/app.js").status_code == chat.get("/chat/style.css").status_code == 200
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
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    assert not any(risky in script for risky in (".innerHTML", "insertAdjacentHTML", "document.write", "eval("))
