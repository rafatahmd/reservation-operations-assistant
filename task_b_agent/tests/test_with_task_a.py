"""Tasks A and B together, with the real embedding model."""
import pytest

from task_a_rag.config import Settings as RagSettings
from task_a_rag.pipeline import RagPipeline
from task_b_agent.planner import RulesPlanner
from task_b_agent.store import Store
from task_b_agent.tools import RagPolicyProvider
from task_b_agent.workflow import Assistant

pytestmark = pytest.mark.model


def test_cancellation_uses_the_real_policy(service, settings, tmp_path, user):
    rag = RagPipeline.from_settings(RagSettings(_env_file=None, index_dir=tmp_path / "index"))
    slow = settings.model_copy(update={"tool_timeout_s": 5})
    bot = Assistant(service, RagPolicyProvider(rag), Store(settings.db_path), RulesPlanner(), slow)
    reply = bot.handle(user("CUS-0045"), "Cancel BK-000178")
    assert reply.status == "awaiting_input"
    assert reply.estimate.outcome == "estimate"
    # The rule that justifies this estimate (31 hours ahead) must be the one cited.
    assert any("more than 24 hours" in s.quote for s in reply.sources)
