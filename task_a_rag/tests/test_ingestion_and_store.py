import pytest

from task_a_rag.config import Settings
from task_a_rag.ingestion import PolicyFormatError, chunk_policies, load_policies, parse_policy
from task_a_rag.store import PolicyIndex

SAMPLE = "# Pets\nVersion: 1.0 | Effective: 2026-01-01 | Owner: Ops\nFirst rule. Second rule.\nThird rule."


def test_loads_all_supplied_policies_with_metadata():
    docs = load_policies(Settings(_env_file=None).policy_dir)
    assert len(docs) == 15
    cancellation = next(d for d in docs if d.source == "02_cancellation_policy.md")
    assert (cancellation.version, str(cancellation.effective)) == ("3.0", "2026-02-01")


def test_chunking_is_reproducible_and_keeps_all_text():
    docs = load_policies(Settings(_env_file=None).policy_dir)
    chunks = chunk_policies(docs, 600)
    assert chunks == chunk_policies(docs, 600)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert [c.text for c in chunks] == [p for d in docs for p in d.paragraphs]


def test_long_paragraph_splits_between_sentences():
    chunks = chunk_policies([parse_policy("pets.md", SAMPLE)], max_chars=15)
    assert [(c.chunk_id, c.text) for c in chunks] == [
        ("pets#p1.1", "First rule."), ("pets#p1.2", "Second rule."), ("pets#p2", "Third rule.")]


@pytest.mark.parametrize("text", ["", "# Title only", "# T\nno metadata\nbody"])
def test_malformed_policy_is_rejected(text):
    with pytest.raises(PolicyFormatError):
        parse_policy("bad.md", text)


def test_index_is_reused_then_rebuilt_when_a_policy_changes(tmp_path, embedder):
    index = PolicyIndex(tmp_path, embedder)
    old = chunk_policies([parse_policy("pets.md", SAMPLE)], 600)
    new = chunk_policies([parse_policy("pets.md", SAMPLE.replace("Third", "Changed"))], 600)
    assert index.build(old) is True
    assert index.build(old) is False
    assert index.build(new) is True
    texts = [r.chunk.text for r in index.search("rule", 10)]
    assert "Changed rule." in texts and "Third rule." not in texts
