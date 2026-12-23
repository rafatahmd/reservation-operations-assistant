"""Command line: python -m task_a_rag {ingest,search,ask,demo,eval}"""
import argparse
import json
import logging

from .config import ROOT, Settings
from .evaluate import run
from .models import RagAnswer
from .pipeline import RagPipeline

SPLITS = ["dev", "test", "holdout"]
DEMO = [
    ("1. Directly answerable", "What is the complimentary airport wait time?"),
    ("2. Needs several passages",
     "If I cancel 30 hours before pickup, how much do I get back and how long until the money arrives?"),
    ("3. Not in the policy pack", "Can I bring my dog in the car?"),
]


def show(answer: RagAnswer) -> None:
    print(f"Q: {answer.question}\nStatus: {answer.status}  (generator: {answer.generator}, "
          f"top similarity: {answer.top_similarity}, {answer.latency_ms} ms)")
    print(answer.answer)
    if answer.limitation:
        print(f"Limitation: {answer.limitation}")
    for c in answer.citations:
        print(f"  Source: {c.source}, paragraph {c.paragraph} (v{c.version})")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m task_a_rag", description=__doc__)
    parser.add_argument("--generator", choices=["extractive", "claude"], help="override RAG_GENERATOR")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ingest", help="build the vector index")
    for name in ("search", "ask"):
        cmd = sub.add_parser(name)
        cmd.add_argument("question")
        if name == "ask":
            cmd.add_argument("--json", action="store_true", help="print the full JSON response")
    sub.add_parser("demo", help="the three demonstrations required by the brief")
    evaluation = sub.add_parser("eval", help="score the pipeline")
    evaluation.add_argument("--split", choices=SPLITS,
                            help="score one split only; results are saved when all are scored")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    settings = Settings(**({"generator": args.generator} if args.generator else {}))
    pipeline = RagPipeline.from_settings(settings)

    try:
        if args.command == "ingest":
            print(f"Index ready in {settings.index_dir}")
        elif args.command == "search":
            for p in pipeline.search(args.question):
                print(f"{p.similarity:.3f}  {p.chunk.chunk_id}\n       {p.chunk.text}")
        elif args.command == "ask":
            answer = pipeline.ask(args.question)
            print(answer.model_dump_json(indent=2)) if args.json else show(answer)
        elif args.command == "demo":
            for label, question in DEMO:
                print(f"=== {label}")
                show(pipeline.ask(question))
        elif args.command == "eval":
            report = run(pipeline, [args.split] if args.split else SPLITS)
            out = ROOT / "task_a_rag" / "evaluation" / f"results_{settings.generator}.json"
            print(json.dumps(report["summary"], indent=2))
            for r in report["rows"]:
                if not r["status_ok"] or r.get("fact_coverage", 1) < 1:
                    print(f"MISS {r['split']:7} {r['id']}: expected {r['expected']}, got {r['actual']}, "
                          f"facts {r.get('fact_coverage', '-')}, similarity {r['top_similarity']}")
            if not args.split:
                out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                               encoding="utf-8")
                print(f"Saved {out}")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
