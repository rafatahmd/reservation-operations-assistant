"""Score retrieval and answers against evaluation/questions.json."""
import json
from pathlib import Path

from .models import Draft, RagAnswer
from .pipeline import RagPipeline, validation_error

HERE = Path(__file__).parent / "evaluation"


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def _grounded(answer: RagAnswer, passages) -> bool:
    draft = Draft(status="answered", answer=answer.answer,
                  cited_chunk_ids=[c.chunk_id for c in answer.citations])
    return validation_error(draft, answer.question, passages) is None


def run(pipeline: RagPipeline, splits: list[str]) -> dict:
    rows = []
    for q in json.loads((HERE / "questions.json").read_text(encoding="utf-8")):
        if q["split"] not in splits:
            continue
        passages = pipeline.search(q["question"])
        ids = [p.chunk.chunk_id for p in passages]
        answer = pipeline.ask(q["question"])
        row = {"id": q["id"], "split": q["split"], "expected": q["expected"],
               "actual": answer.status, "status_ok": answer.status == q["expected"],
               "retrieved": ids, "cited": [c.chunk_id for c in answer.citations],
               "top_similarity": answer.top_similarity, "answer": answer.answer}
        if q["relevant"]:
            ranks = [ids.index(c) + 1 for c in q["relevant"] if c in ids]
            row["recall_at_k"] = len(ranks) / len(q["relevant"])
            row["reciprocal_rank"] = 1 / min(ranks) if ranks else 0.0
            cited = row["cited"]
            row["citation_precision"] = (
                sum(c in q["relevant"] for c in cited) / len(cited) if cited else 0.0)
        if q["facts"]:
            # Facts are looked up in the cited quotes, because Claude may reword its answer.
            quotes = " ".join(c.quote for c in answer.citations).lower()
            row["fact_coverage"] = sum(f.lower() in quotes for f in q["facts"]) / len(q["facts"])
        if answer.status == "answered":
            row["grounded"] = _grounded(answer, passages)
        rows.append(row)

    summary = {}
    for split in splits:
        part = [r for r in rows if r["split"] == split]
        yes = [r for r in part if r["expected"] == "answered"]
        no = [r for r in part if r["expected"] != "answered"]
        summary[split] = {
            "questions": len(part),
            "recall_at_k": _mean([r["recall_at_k"] for r in yes]),
            "mrr": _mean([r["reciprocal_rank"] for r in yes]),
            "answered_when_it_should": f"{sum(r['status_ok'] for r in yes)}/{len(yes)}",
            "abstained_when_it_should": f"{sum(r['status_ok'] for r in no)}/{len(no)}",
            "citation_precision": _mean([r["citation_precision"] for r in yes]),
            "fact_coverage": _mean([r["fact_coverage"] for r in yes]),
            "grounded": _mean([float(r["grounded"]) for r in part if "grounded" in r]),
        }
    return {"summary": summary, "rows": rows}
