"""Rarity scoring: how unusual is each feature compared with past bookings?

points for a feature = -log10(share of reference bookings at least this extreme)
    1 in 10 -> 1.0      1 in 100 -> 2.0      1 in 1,000 -> 3.0
score = sum of the points. A feature earns points only above its minimum ("gate"),
so ordinary variation never adds up to a flag.
"""
from bisect import bisect_left
from dataclasses import asdict
from math import log10
from typing import Literal

import numpy as np
from pydantic import BaseModel

from .data import Booking, FareModel, Features, build_features, record_problems

REVIEW = 1.3  # about as rare as 1 booking in 20
HIGH = 2.0  # about as rare as 1 booking in 100
GATES = {"change_count": 3, "cancel_request_count": 2, "bookings_last_7_days": 3, "past_cancel_ratio": 0.5}
FARE_ROBUST_Z = 3.5  # the usual cut-off for the median-based outlier test
NOTE = "Unusual activity for a person to review. This is not a finding of fraud."


class Factor(BaseModel):
    feature: str
    value: float
    points: float
    explanation: str


class AnomalyResult(BaseModel):
    booking_id: str
    score: float
    level: Literal["normal", "review", "high"]
    factors: list[Factor]
    record_problems: list[str] = []
    note: str = NOTE


def _explain(feature: str, value: float, share: float) -> str:
    group = "bookings by customers with enough history" if feature == "past_cancel_ratio" else "bookings"
    rarity = f"only {share:.1%} of reference {group} are this high"
    return {
        "change_count": f"changed {value:.0f} times; {rarity}",
        "cancel_request_count": f"{value:.0f} cancellation requests; {rarity}",
        "bookings_last_7_days": f"{value:.0f} bookings by this customer within 7 days; {rarity}",
        "past_cancel_ratio": f"{value:.0%} of this customer's past trips were cancelled; {rarity}",
        "fare_deviation": f"fare differs from the usual price for this distance by a factor of {np.exp(value):.1f}",
    }[feature]


class AnomalyDetector:
    def __init__(self, fares: FareModel, reference: dict[str, list[float]], gates: dict[str, float]):
        self.fares, self._reference, self.gates = fares, reference, gates

    @classmethod
    def fit(cls, bookings: list[Booking]) -> "AnomalyDetector":
        if len(bookings) < 100:
            raise ValueError("Need at least 100 reference bookings to say what is unusual")
        fares = FareModel.fit(bookings)
        rows = [asdict(f) for f in build_features(bookings, fares).values()]
        reference = {name: sorted(r[name] for r in rows if r[name] is not None) for name in rows[0]}
        # deviation is already an absolute value, so its median is the median absolute deviation
        fare_gate = FARE_ROBUST_Z * float(np.median(reference["fare_deviation"])) / 0.6745
        return cls(fares, reference, {**GATES, "fare_deviation": fare_gate})

    def rarity(self, feature: str, value: float) -> float:
        """Share of reference bookings at least this extreme. Never zero, even for new extremes.

        The cancellation ratio is compared only with customers who also have enough history.
        Otherwise simply being a repeat customer would look rare.
        """
        values = self._reference[feature]
        return (len(values) - bisect_left(values, value) + 1) / (len(values) + 1)

    def score_features(self, features: Features) -> tuple[float, list[Factor]]:
        factors = []
        for name, value in asdict(features).items():
            if value is not None and value >= self.gates[name]:
                share = self.rarity(name, value)
                factors.append(Factor(feature=name, value=round(value, 3), points=round(-log10(share), 2),
                                      explanation=_explain(name, value, share)))
        factors.sort(key=lambda f: -f.points)
        return round(sum(f.points for f in factors), 2), factors

    def score(self, bookings: list[Booking]) -> list[AnomalyResult]:
        """Score bookings, highest first. Pass full history, since two features depend on it."""
        features = build_features(bookings, self.fares)
        results = []
        for b in bookings:
            score, factors = self.score_features(features[b.booking_id])
            level = "high" if score >= HIGH else "review" if score >= REVIEW else "normal"
            results.append(AnomalyResult(booking_id=b.booking_id, score=score, level=level,
                                         factors=factors, record_problems=record_problems(b)))
        return sorted(results, key=lambda r: (-r.score, r.booking_id))


def psi(reference: list[float], current: list[float]) -> float:
    """Population stability index: how far a distribution has drifted. Over 0.25 is a large shift."""
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, 11)))  # keeps the minimum, so zeros get their own group

    def shares(values):
        counts = np.bincount(np.searchsorted(edges, values, side="left"), minlength=len(edges) + 1)
        return (counts + 0.5) / (len(values) + 0.5 * len(counts))
    old, new = shares(reference), shares(current)
    return float(np.sum((new - old) * np.log(new / old)))
