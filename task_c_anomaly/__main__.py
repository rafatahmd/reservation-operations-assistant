"""Command line: python -m task_c_anomaly {inspect,top,score,eval}"""
import argparse
import json
from collections import Counter

import numpy as np

from .data import ROOT, FareModel, load_bookings, record_problems
from .detector import NOTE, AnomalyDetector


def inspect(bookings) -> None:
    fares = FareModel.fit(bookings)
    ratio = np.array([b.fare_amount_bdt / fares.expected(b.distance_km) for b in bookings])
    hours = Counter(b.pickup_at.hour for b in bookings)
    changes, cancels = ([getattr(b, k) for b in bookings] for k in ("change_count", "cancel_request_count"))
    per_customer = Counter(b.customer_id for b in bookings)
    print(f"Bookings: {len(bookings)}, customers: {len(per_customer)}, "
          f"median bookings per customer: {np.median(list(per_customer.values())):.0f}")
    print(f"Change count:    {dict(sorted(Counter(changes).items()))}")
    print(f"Cancel requests: {dict(sorted(Counter(cancels).items()))}")
    print(f"Correlation between the two: {np.corrcoef(changes, cancels)[0, 1]:.2f}")
    print(f"Expected fare: BDT {fares.base:.0f} + {fares.rate:.1f} per km. "
          f"Actual fares are {ratio.min():.2f} to {ratio.max():.2f} times that.")
    print(f"Pickups per hour of day (UTC): {min(hours.values())} to {max(hours.values())}")
    ahead = [(b.pickup_at - b.created_at).total_seconds() / 3600 for b in bookings]
    print(f"Hours booked ahead: {min(ahead):.0f} to {max(ahead):.0f}")
    print(f"Contradictory records: {dict(Counter(p for b in bookings for p in record_problems(b)))}")


def show(r) -> None:
    print(f"{r.booking_id}  score {r.score:.2f}  {r.level.upper()}")
    for f in r.factors:
        print(f"    +{f.points:.2f}  {f.explanation}")
    for p in r.record_problems:
        print(f"    record problem: {p}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m task_c_anomaly", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inspect", help="what the dataset looks like")
    sub.add_parser("top", help="the most unusual bookings").add_argument("-n", type=int, default=10)
    one = sub.add_parser("score", help="score one booking")
    one.add_argument("booking_id")
    one.add_argument("--json", action="store_true")
    sub.add_parser("eval", help="run the evaluation and save the results")
    args = parser.parse_args()

    bookings = load_bookings()
    if args.command == "inspect":
        return inspect(bookings)
    if args.command == "eval":
        from .evaluate import run
        report = json.dumps(run(bookings), indent=2)
        out = ROOT / "task_c_anomaly" / "evaluation" / "results.json"
        out.write_text(report + "\n", encoding="utf-8")
        return print(f"{report}\nSaved {out}")

    results = AnomalyDetector.fit(bookings).score(bookings)
    if args.command == "top":
        levels = Counter(r.level for r in results)
        reasons = Counter(f.feature for r in results if r.level != "normal" for f in r.factors)
        print(f"{levels['high']} high, {levels['review']} review, {levels['normal']} normal. "
              f"Reasons: {dict(reasons)}\n{NOTE}\n")
        for r in results[: args.n]:
            show(r)
        return None
    result = next((r for r in results if r.booking_id == args.booking_id.upper()), None)
    if result is None:
        parser.exit(1, f"No booking {args.booking_id}\n")
    return print(result.model_dump_json(indent=2)) if args.json else show(result)


if __name__ == "__main__":
    main()
