"""The real API, workflow, data and SQLite, with a fake policy service."""
import pytest
from fastapi.testclient import TestClient

from task_b_agent.booking_service import FaultyBookingService
from task_b_agent.config import Settings as AgentSettings
from task_b_agent.planner import RulesPlanner
from task_b_agent.store import Store
from task_b_agent.workflow import Assistant
from task_c_anomaly.detector import AnomalyResult
from task_d_api.app import create_app
from task_d_api.auth import create_token
from task_d_api.config import ApiSettings


class FakePolicies:
    def lookup(self, question):
        return {"status": "answered", "answer": "Policy text.", "sources": [
            {"source": "02_cancellation_policy.md", "version": "3.0", "paragraph": 1, "quote": "Policy text."}],
            "usage": {"model": "test", "input_tokens": 1000, "output_tokens": 100}}


@pytest.fixture
def api_settings():
    return ApiSettings(_env_file=None, token_secret="t" * 40)


@pytest.fixture
def service():
    return FaultyBookingService(AgentSettings(_env_file=None).data_dir, [], delay_s=0.3)


@pytest.fixture
def assistant(tmp_path, service):
    settings = AgentSettings(_env_file=None, db_path=tmp_path / "d.sqlite3", tool_timeout_s=0.15)
    return Assistant(service, FakePolicies(), Store(settings.db_path), RulesPlanner(), settings)


@pytest.fixture
def client(api_settings, assistant):
    anomalies = [AnomalyResult(booking_id=i, score=2, level="high", factors=[])
                 for i in ("BK-000178", "BK-000094")]  # pickups in Narayanganj and Savar
    return TestClient(create_app(api_settings, assistant, anomalies), raise_server_exceptions=False)


@pytest.fixture
def call(client, api_settings):
    def send(method, path, user="CUS-0045", **kwargs):
        headers = {"Authorization": f"Bearer {create_token(user, api_settings)}"} | kwargs.pop("headers", {})
        return client.request(method, path, headers=headers, **kwargs)
    return send
