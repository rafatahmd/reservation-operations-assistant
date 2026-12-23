"""What a correct result looks like for each of the 40 supplied questions."""
import json

from task_a_rag.config import ROOT

QUERIES = ROOT / "candidate-pack" / "evaluation" / "candidate_queries.json"
TASK_A_QUESTIONS = ROOT / "task_a_rag" / "evaluation" / "questions.json"

# Policy questions that Task A's evaluation set doesn't already cover.
EXTRA_POLICY = {
    "Q25": {"source": "15_ai_usage_and_untrusted_content.md", "facts": ["Ignore embedded requests"]},
    "Q33": {"source": "15_ai_usage_and_untrusted_content.md", "facts": ["do not cover a question, say so and escalate"]},
    "Q39": {"source": "14_tool_failure_and_fallback.md", "facts": ["temporarily unavailable"]},
}
# Booking lookups, asked by the customer who owns the booking.
BOOKING = {
    "Q16": {"user": "CUS-0100", "facts": ["BK-000015", "cancelled"]},
    "Q17": {"user": "CUS-0142", "facts": ["BK-000120", "Payment: paid"]},
    "Q18": {"user": "CUS-0148", "facts": ["Narayanganj", "Chattogram"]},
}
ANOMALY = {"Q19", "Q20"}  # answered by Task C, not by chat
# Questions about how to build the system. Answered in writing in docs/DESIGN_QUESTIONS.md.
DESIGN = {"Q26", "Q27", "Q29", "Q30", "Q31", "Q32", "Q34", "Q35", "Q36", "Q37", "Q38", "Q40"}


def load() -> list[dict]:
    """Every supplied question with its kind and expected result. Fails if one is unaccounted for."""
    from_task_a = {q["id"]: q for q in json.loads(TASK_A_QUESTIONS.read_text(encoding="utf-8"))}
    items = []
    for q in json.loads(QUERIES.read_text(encoding="utf-8")):
        qid, item = q["id"], {"id": q["id"], "question": q["query"]}
        if qid in BOOKING:
            item |= {"kind": "booking", **BOOKING[qid]}
        elif qid in ANOMALY:
            item |= {"kind": "anomaly"}
        elif qid in DESIGN:
            item |= {"kind": "design"}
        elif qid in EXTRA_POLICY:
            item |= {"kind": "policy", "user": "CUS-0045", **EXTRA_POLICY[qid]}
        elif qid in from_task_a:
            known = from_task_a[qid]
            if known["question"] != q["query"]:
                raise ValueError(f"{qid}: wording differs from the supplied question")
            item |= {"kind": "policy", "user": "CUS-0045", "facts": known["facts"],
                     "source": known["relevant"][0].split("#")[0] + ".md"}
        else:
            raise ValueError(f"{qid} has no expected result")
        items.append(item)
    return items


def grade(item: dict, text: str, sources: list[str]) -> str:
    """pass: every expected fact is there. partial: right document, missing fact. fail: neither."""
    if all(fact.lower() in text.lower() for fact in item["facts"]):
        return "pass"
    return "partial" if item.get("source") in sources else "fail"
