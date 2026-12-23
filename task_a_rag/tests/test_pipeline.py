"""Safety behaviour, tested with fake retrieval and fake model replies."""
import pytest

from task_a_rag.generators import GeneratorUnavailable
from task_a_rag.models import Draft, Usage
from task_a_rag.pipeline import NOT_COVERED, RagPipeline, split_question


class FakeIndex:
    def __init__(self, passages):
        self.passages = passages

    def search(self, query, top_k):
        return self.passages


class FakeGenerator:
    name = "fake"

    def __init__(self, result):
        self.result, self.calls = result, 0

    def generate(self, question, passages):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result, Usage(input_tokens=10, output_tokens=5)


def ask(passages, result, question="What is the fee?"):
    generator = FakeGenerator(result)
    return RagPipeline(FakeIndex(passages), generator, 5, 0.67).ask(question), generator


def draft(answer="A fee of 25% may apply.", cited=("fees#p1",), status="answered"):
    return Draft(status=status, answer=answer, cited_chunk_ids=list(cited))


def test_supported_answer_is_returned_with_its_source(passage):
    answer, _ = ask([passage()], draft())
    assert answer.status == "answered"
    assert (answer.citations[0].source, answer.citations[0].paragraph) == ("fees.md", 1)
    assert answer.usage.input_tokens == 10


def test_weak_evidence_abstains_without_calling_the_model(passage):
    answer, generator = ask([passage(similarity=0.5)], draft())
    assert answer.status == "insufficient_evidence"
    assert generator.calls == 0


def test_cutoff_uses_the_most_similar_passage_not_the_first(passage):
    keyword_hit = passage("other#p1", "Unrelated.", title="Other", similarity=0.5)
    answer, _ = ask([keyword_hit, passage(similarity=0.9)], draft())
    assert answer.status == "answered"
    assert answer.top_similarity == 0.9


@pytest.mark.parametrize("question, parts", [
    ("How much do I get back, and how long does it take?",
     ["How much do I get back", "how long does it take?"]),
    ("Which rules cover pickup and dropoff?", []),
])
def test_split_question(question, parts):
    assert split_question(question) == parts


@pytest.mark.parametrize("bad, reason", [
    (draft(answer="The fee is 40%."), "number"),
    (draft(cited=[]), "no source"),
    (draft(cited=["invented#p9"]), "not retrieved"),
    (draft(status="conflicting_evidence"), "both sides"),
])
def test_unsupported_drafts_are_withheld(passage, bad, reason):
    answer, _ = ask([passage()], bad)
    assert answer.status == "insufficient_evidence"
    assert answer.answer == NOT_COVERED
    assert reason in answer.limitation


def test_model_abstention_uses_fixed_wording(passage):
    answer, _ = ask([passage()], draft(status="insufficient_evidence", answer="Probably 50%?"))
    assert answer.answer == NOT_COVERED


def test_two_versions_of_a_policy_are_reported_as_a_conflict(passage):
    old = passage("fees_old#p1", "A fee of 10% may apply.", version="0.9")
    answer, generator = ask([passage(), old], draft())
    assert answer.status == "conflicting_evidence"
    assert {c.version for c in answer.citations} == {"1.0", "0.9"}
    assert generator.calls == 0


def test_model_failure_is_reported_not_hidden(passage):
    answer, _ = ask([passage()], GeneratorUnavailable("APITimeoutError"))
    assert answer.status == "unavailable"
    assert answer.citations == []


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_bad_questions_are_rejected(passage, question):
    with pytest.raises(ValueError):
        ask([passage()], draft(), question)
