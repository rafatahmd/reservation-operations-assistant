"""Real booking data and a real SQLite file, with a fake policy service (Task A isn't needed)."""
import pytest

from task_b_agent.booking_service import FaultyBookingService
from task_b_agent.config import Settings
from task_b_agent.planner import RulesPlanner
from task_b_agent.store import Store
from task_b_agent.workflow import Assistant


class FakePolicies:
    def __init__(self):
        self.version, self.calls = "3.0", 0

    def lookup(self, question):
        self.calls += 1
        return {"status": "answered", "answer": "Policy text.", "sources": [
            {"source": "02_cancellation_policy.md", "version": self.version, "paragraph": 1, "quote": "Policy text."}]}


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, db_path=tmp_path / "b.sqlite3", tool_timeout_s=0.15)


@pytest.fixture
def policies():
    return FakePolicies()


@pytest.fixture
def service(settings):
    return FaultyBookingService(settings.data_dir, [], delay_s=0.3)


@pytest.fixture
def bot(settings, service, policies):
    return Assistant(service, policies, Store(settings.db_path), RulesPlanner(), settings)


@pytest.fixture
def user(service):
    return service.get_principal
