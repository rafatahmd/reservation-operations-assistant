from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from task_b_agent.models import Booking
from task_b_agent.refund import calculate_refund

NOW = datetime(2026, 10, 1, 9, tzinfo=timezone.utc)


def estimate(hours, version="3.0", **changes):
    fields = dict(booking_id="BK-000001", customer_id="C", pickup_at=NOW + timedelta(hours=hours),
                  pickup_city="Dhaka", dropoff_city="Dhaka", vehicle_class="suv",
                  booking_status="confirmed", fare_amount_bdt="1000", payment_status="paid")
    return calculate_refund(Booking(**fields | changes), version, NOW)


@pytest.mark.parametrize("hours, low, high", [
    (24.01, 1000, 1000), (24, 750, 1000), (4, 750, 1000), (3.99, 0, 1000)])
def test_time_bands_and_their_boundaries(hours, low, high):
    result = estimate(hours)
    assert (result.refund_min_bdt, result.refund_max_bdt) == (low, high)


def test_unpaid_booking_has_nothing_to_refund():
    assert estimate(48, payment_status="unpaid").refund_max_bdt == 0


def test_money_is_rounded_to_two_places():
    assert estimate(10, fare_amount_bdt="1550.93").refund_min_bdt == Decimal("1163.20")


@pytest.mark.parametrize("case", [
    dict(contract_snapshot_id="CON-005"), dict(payment_status="partial"), dict(payment_status="refunded"),
    dict(booking_status="completed"), dict(version=None), dict(version="4.0"),
])
def test_no_figure_is_given_when_the_rules_do_not_settle_it(case):
    result = estimate(48, **case)
    assert result.outcome == "needs_operator"
    assert result.refund_min_bdt is None
