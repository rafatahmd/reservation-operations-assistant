"""Checks that are possible without labels.

1. Time split: learn from the oldest 70%, score the newest 30%. Is the flag rate stable?
2. Planted anomalies: change one feature of ordinary bookings. Are they caught?
3. Isolation Forest given the same review workload, for comparison.
4. Flag rate by group, to look for bias.
"""
import json
import math
from collections import defaultdict
from dataclasses import asdict, replace

import numpy as np
from sklearn.ensemble import IsolationForest

from .data import ROOT, Booking, build_features
from .detector import HIGH, REVIEW, AnomalyDetector, psi

SEED = 7
PLANTED = {
    "4 changes": {"change_count": 4}, "8 changes": {"change_count": 8},
    "2 cancel requests": {"cancel_request_count": 2}, "4 cancel requests": {"cancel_request_count": 4},
    "fare x1.6": {"fare_deviation": math.log(1.6)}, "fare x3": {"fare_deviation": math.log(3)},
    "3 bookings in 7 days": {"bookings_last_7_days": 3}, "6 bookings in 7 days": {"bookings_last_7_days": 6},
    "60% past trips cancelled": {"past_cancel_ratio": 0.6},
}


def _percent(flags) -> float:
    return round(100 * float(np.mean(list(flags))), 1)


def run(bookings: list[Booking]) -> dict:
    cut = int(len(bookings) * 0.7)
    old, new = bookings[:cut], bookings[cut:]
    detector = AnomalyDetector.fit(old)
    features = build_features(bookings, detector.fares)  # looks backwards only
    old_f, new_f = ([features[b.booking_id] for b in part] for part in (old, new))

    def flagged(f):
        return detector.score_features(f)[0] >= REVIEW

    def matrix(rows):
        return np.array([[v or 0.0 for v in asdict(f).values()] for f in rows])  # no history -> 0
    forest = IsolationForest(n_estimators=300, random_state=SEED).fit(matrix(old_f))
    old_rate = np.mean([flagged(f) for f in old_f])
    cutoff = np.quantile(forest.score_samples(matrix(old_f)), old_rate)  # same workload as ours

    def forest_flags(rows):
        return forest.score_samples(matrix(rows)) <= cutoff

    ordinary = [f for f in new_f if detector.score_features(f)[0] == 0]
    picks = np.random.default_rng(SEED).choice(len(ordinary), 100, replace=False)
    planted = {}
    for name, change in PLANTED.items():
        rows = [replace(ordinary[i], **change) for i in picks]
        planted[name] = {"rarity_score": _percent(map(flagged, rows)),
                         "isolation_forest": _percent(forest_flags(rows))}

    ours, theirs = np.array([flagged(f) for f in new_f]), forest_flags(new_f)
    accounts = {c["customer_id"]: c["account_type"] for c in json.loads(
        (ROOT / "candidate-pack" / "data" / "customers.json").read_text(encoding="utf-8"))}
    by_id = {b.booking_id: b for b in bookings}
    groups = defaultdict(list)
    for r in AnomalyDetector.fit(bookings).score(bookings):
        b = by_id[r.booking_id]
        for key in (f"account: {accounts[b.customer_id]}", f"channel: {b.channel}", f"pickup: {b.pickup_city}"):
            groups[key].append(r.level != "normal")

    def values(rows, name):
        return [v for f in rows if (v := getattr(f, name)) is not None]

    return {
        "threshold_choice_flagged_new_percent": {
            str(t): _percent(detector.score_features(f)[0] >= t for f in new_f) for t in (1.0, REVIEW, 1.6, HIGH)},
        "time_split": {"reference_bookings": len(old), "new_bookings": len(new),
                       "flagged_reference_percent": _percent(map(flagged, old_f)),
                       "flagged_new_percent": _percent(ours)},
        "planted_anomalies_caught_percent": planted,
        "agreement_with_isolation_forest": {
            "rarity_score_flags": int(ours.sum()), "isolation_forest_flags": int(theirs.sum()),
            "flagged_by_both": int((ours & theirs).sum())},
        "drift_psi": {name: round(psi(values(old_f, name), values(new_f, name)), 3)
                      for name in asdict(old_f[0])},
        "flag_rate_by_group": {k: {"bookings": len(v), "flagged_percent": _percent(v)}
                               for k, v in sorted(groups.items())},
    }
