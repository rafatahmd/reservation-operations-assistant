"""Load bookings and turn them into features."""
import csv
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import AwareDatetime, BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent
BOOKINGS_CSV = ROOT / "candidate-pack" / "data" / "bookings.csv"
MIN_SETTLED = 3  # a cancellation ratio from fewer trips would be meaningless


class Booking(BaseModel):
    booking_id: str
    customer_id: str
    created_at: AwareDatetime
    pickup_at: AwareDatetime
    pickup_city: str
    channel: str
    booking_status: Literal["confirmed", "completed", "cancelled", "in_progress"]
    payment_status: Literal["paid", "unpaid", "refunded", "partial"]
    fare_amount_bdt: float = Field(gt=0)
    distance_km: float = Field(gt=0)
    change_count: int = Field(ge=0)
    cancel_request_count: int = Field(ge=0)

    @model_validator(mode="after")
    def pickup_follows_creation(self):
        if self.pickup_at < self.created_at:
            raise ValueError("pickup_at is before created_at")
        return self


def load_bookings(path: Path = BOOKINGS_CSV) -> list[Booking]:
    """Oldest first. A bad row raises an error instead of being skipped silently."""
    with open(path, newline="", encoding="utf-8") as f:
        bookings = [Booking.model_validate(row) for row in csv.DictReader(f)]
    if len({b.booking_id for b in bookings}) != len(bookings):
        raise ValueError("Duplicate booking IDs")
    return sorted(bookings, key=lambda b: (b.created_at, b.booking_id))


@dataclass(frozen=True)
class FareModel:
    """Expected fare = base + rate x distance."""
    base: float
    rate: float

    @classmethod
    def fit(cls, bookings: list[Booking]) -> "FareModel":
        # A line through the medians of 10 distance groups: a few extreme fares can't drag it.
        distance = np.array([b.distance_km for b in bookings])
        fare = np.array([b.fare_amount_bdt for b in bookings])
        groups = np.array_split(np.argsort(distance, kind="stable"), 10)
        rate, base = np.polyfit([np.median(distance[g]) for g in groups],
                                [np.median(fare[g]) for g in groups], 1)
        return cls(float(base), float(rate))

    def expected(self, distance_km: float) -> float:
        return max(self.base + self.rate * distance_km, 1.0)


@dataclass(frozen=True)
class Features:
    change_count: float
    cancel_request_count: float
    fare_deviation: float  # |log(fare / expected fare)|: twice and half the price count equally
    bookings_last_7_days: float  # by this customer, including this one
    past_cancel_ratio: float | None  # among trips already over; None if there are too few


def build_features(bookings: list[Booking], fares: FareModel) -> dict[str, Features]:
    """History uses only what was knowable when each booking was made.

    An earlier trip counts towards the cancellation ratio only once its pickup
    time has passed. Before that, its final status would be information from the future.
    """
    by_customer: dict[str, list[Booking]] = defaultdict(list)
    for b in bookings:
        by_customer[b.customer_id].append(b)

    features = {}
    for b in bookings:
        earlier = [o for o in by_customer[b.customer_id] if o.created_at < b.created_at]
        recent = [o for o in earlier if o.created_at > b.created_at - timedelta(days=7)]
        settled = [o for o in earlier if o.pickup_at <= b.created_at]
        cancelled = sum(o.booking_status == "cancelled" for o in settled)
        features[b.booking_id] = Features(
            change_count=b.change_count,
            cancel_request_count=b.cancel_request_count,
            fare_deviation=abs(math.log(b.fare_amount_bdt / fares.expected(b.distance_km))),
            bookings_last_7_days=len(recent) + 1,
            past_cancel_ratio=cancelled / len(settled) if len(settled) >= MIN_SETTLED else None,
        )
    return features


def record_problems(b: Booking) -> list[str]:
    """Contradictions in the record. Reported beside the score, never added to it."""
    problems = []
    if b.payment_status == "refunded" and b.booking_status != "cancelled":
        problems.append(f"marked refunded but the booking is {b.booking_status.replace('_', ' ')}")
    return problems
