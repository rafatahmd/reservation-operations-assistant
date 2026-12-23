"""Real embedding model over the supplied policies (offline answers)."""
import pytest

pytestmark = pytest.mark.model


def test_direct_question(real_pipeline):
    answer = real_pipeline.ask("What is the complimentary airport wait time?")
    assert answer.status == "answered"
    assert "60 minutes" in answer.answer
    assert answer.citations[0].source == "05_wait_time.md"


def test_question_needing_several_policies(real_pipeline):
    answer = real_pipeline.ask("If I cancel 30 hours before pickup, how much do I get back "
                               "and how long until the money arrives?")
    assert {"02_cancellation_policy.md", "03_refund_policy.md"} <= {c.source for c in answer.citations}


def test_question_outside_the_pack(real_pipeline):
    answer = real_pipeline.ask("Can I bring my dog in the car?")
    assert answer.status == "insufficient_evidence"
    assert answer.citations == []
