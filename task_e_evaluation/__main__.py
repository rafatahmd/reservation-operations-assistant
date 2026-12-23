"""Command line: python -m task_e_evaluation"""
from collections import Counter

from .report import HERE, write


def main() -> None:
    results = write()
    for name, t in results["tests"].items():
        print(f"{name:<20} {t['tests']} tests, {t['failed']} failed")
    asked = [q for q in results["supplied_questions"] if "verdict" in q]
    print(f"Supplied questions asked: {len(asked)} {dict(Counter(q['verdict'] for q in asked))}")
    for q in asked:
        if q["verdict"] != "pass":
            print(f"  {q['verdict']:<8}{q['id']} {q['question']}  -> {', '.join(q['sources']) or q['status']}")
    print(f"Saved {HERE / 'REPORT.md'}")
    raise SystemExit(any(t["failed"] for t in results["tests"].values()))


if __name__ == "__main__":
    main()
