import csv
import math
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from task_c_anomaly.data import (BOOKINGS_CSV, Booking, FareModel, Features, build_features, load_bookings,
                                 record_problems)
from task_c_anomaly.detector import HIGH, REVIEW, AnomalyDetector, psi

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
FARES = FareModel(base=800, rate=80)
NORMAL = Features(change_count=0, cancel_request_count=0, fare_deviation=0.1, bookings_last_7_days=1,
                  past_cancel_ratio=None)


def booking(number, day=0.0, trip_day=None, **changes):
    created = T0 + timedelta(days=day)
    fields = dict(booking_id=f"BK-{number:06d}", customer_id="CUS-1", created_at=created,
                  pickup_at=T0 + timedelta(days=day + 2 if trip_day is None else trip_day),
                  pickup_city="Dhaka", channel="web", booking_status="completed", payment_status="paid",
                  fare_amount_bdt=1600, distance_km=10, change_count=0, cancel_request_count=0)
    return Booking(**fields | changes)


@pytest.fixture(scope="module")
def bookings():
    return load_bookings()


@pytest.fixture(scope="module")
def detector(bookings):
    return AnomalyDetector.fit(bookings)


# ---- data ----
def test_loads_all_bookings_in_time_order(bookings):
    assert len(bookings) == 1000
    assert all(a.created_at <= b.created_at for a, b in zip(bookings, bookings[1:]))


@pytest.mark.parametrize("bad", [
    {"fare_amount_bdt": "-5"}, {"distance_km": "0"}, {"booking_status": "lost"},
    {"pickup_at": "2020-01-01T00:00:00+00:00"}])
def test_bad_rows_are_rejected(tmp_path, bad):
    with open(BOOKINGS_CSV, newline="", encoding="utf-8") as f:
        row = next(csv.DictReader(f)) | bad
    path = tmp_path / "bad.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, row.keys())
        writer.writeheader()
        writer.writerow(row)
    with pytest.raises(ValidationError):
        load_bookings(path)


def test_fare_model_is_not_dragged_by_extreme_fares():
    clean = [booking(i, distance_km=1 + i % 50, fare_amount_bdt=800 + 80 * (1 + i % 50)) for i in range(200)]
    dirty = [b.model_copy(update={"fare_amount_bdt": 1e6}) if i % 40 == 0 else b for i, b in enumerate(clean)]
    assert FareModel.fit(dirty).expected(20) == pytest.approx(2400, rel=0.05)


# ---- features and leakage ----
def test_cancellation_ratio_ignores_trips_not_yet_over():
    history = [booking(i, day=i, booking_status="cancelled") for i in range(3)]
    unfinished = booking(3, day=3, trip_day=90, booking_status="cancelled")
    current = booking(4, day=60)
    assert build_features([*history, current], FARES)[current.booking_id].past_cancel_ratio == 1.0
    later = booking(5, day=61)
    kept = [b.model_copy(update={"booking_status": "completed"}) for b in history]
    assert build_features([*kept, unfinished, later], FARES)[later.booking_id].past_cancel_ratio == 0.0


def test_too_little_history_gives_no_ratio():
    rows = [booking(1, day=0, booking_status="cancelled"), booking(2, day=30)]
    assert build_features(rows, FARES)["BK-000002"].past_cancel_ratio is None


def test_booking_frequency_counts_backwards_only():
    rows = [booking(1, day=0), booking(2, day=1), booking(3, day=2), booking(4, day=20)]
    counts = [f.bookings_last_7_days for f in build_features(rows, FARES).values()]
    assert counts == [1, 2, 3, 1]


def test_future_bookings_never_change_a_score(bookings):
    fares = FareModel.fit(bookings)
    full, partial = build_features(bookings, fares), build_features(bookings[:500], fares)
    assert all(full[key] == value for key, value in partial.items())


# ---- scoring ----
def test_ordinary_booking_scores_zero(detector):
    assert detector.score_features(NORMAL) == (0.0, [])


@pytest.mark.parametrize("change, minimum", [
    ({"change_count": 5}, REVIEW), ({"cancel_request_count": 2}, REVIEW),
    ({"cancel_request_count": 3}, HIGH), ({"fare_deviation": math.log(3)}, HIGH)])
def test_unusual_value_is_flagged_and_explained(detector, change, minimum):
    features = Features(**{**NORMAL.__dict__, **change})
    score, factors = detector.score_features(features)
    assert score >= minimum
    assert [f.feature for f in factors] == list(change)
    assert factors[0].explanation


def test_score_is_the_sum_of_its_factors(bookings, detector):
    results = detector.score(bookings)
    assert all(r.score == pytest.approx(sum(f.points for f in r.factors), abs=0.01) for r in results)
    assert results == detector.score(bookings)  # repeatable


def test_new_extremes_score_at_least_as_high_as_known_ones(detector):
    assert detector.rarity("change_count", 50) <= detector.rarity("change_count", 5)


def test_ratio_is_compared_only_with_customers_who_have_history(bookings, detector):
    with_history = [f for f in build_features(bookings, detector.fares).values() if f.past_cancel_ratio is not None]
    high = sum(f.past_cancel_ratio >= 0.5 for f in with_history)
    assert detector.rarity("past_cancel_ratio", 0.5) == pytest.approx((high + 1) / (len(with_history) + 1))


def test_contradictory_record_is_reported_but_not_scored(detector):
    odd = booking(1, booking_status="confirmed", payment_status="refunded")
    assert record_problems(odd) == ["marked refunded but the booking is confirmed"]
    result = detector.score([odd])[0]
    assert (result.score, result.level) == (0, "normal")
    assert "not a finding of fraud" in result.note


def test_needs_enough_reference_data():
    with pytest.raises(ValueError):
        AnomalyDetector.fit([booking(i) for i in range(20)])


def test_drift_index_notices_a_shift_in_mostly_zero_data():
    reference = [0] * 95 + [1] * 5
    assert psi(reference, reference) == pytest.approx(0)
    assert psi(reference, [0] * 50 + [1] * 50) > 0.25
