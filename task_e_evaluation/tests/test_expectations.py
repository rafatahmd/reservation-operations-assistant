from collections import Counter

import pytest

from task_a_rag.config import ROOT, Settings
from task_a_rag.ingestion import load_policies
from task_e_evaluation.expectations import grade, load


def test_all_40_supplied_questions_are_accounted_for():
    assert Counter(i["kind"] for i in load()) == {"policy": 23, "booking": 3, "anomaly": 2, "design": 12}


def test_expected_policy_facts_really_are_in_the_named_document():
    text = {d.source: " ".join(d.paragraphs) for d in load_policies(Settings(_env_file=None).policy_dir)}
    for item in load():
        if item["kind"] == "policy":
            assert all(f.lower() in text[item["source"]].lower() for f in item["facts"]), item["id"]


def test_every_design_question_has_a_written_answer():
    answers = (ROOT / "docs" / "DESIGN_QUESTIONS.md").read_text(encoding="utf-8")
    assert all(f"## {i['id']}" in answers for i in load() if i["kind"] == "design")


@pytest.mark.parametrize("text, sources, verdict", [
    ("It takes 60 MINUTES.", [], "pass"), ("No idea.", ["wait.md"], "partial"), ("No idea.", ["other.md"], "fail")])
def test_grading(text, sources, verdict):
    assert grade({"facts": ["60 minutes"], "source": "wait.md"}, text, sources) == verdict
