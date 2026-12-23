"""Indicative refund rules from Cancellation Policy v3.0. Plain code: no LLM does this maths."""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from .models import Booking, RefundEstimate

RULES_VERSION = "3.0"
LATE_FEE = Decimal("0.25")  # may apply 4 to 24 hours before pickup


def calculate_refund(booking: Booking, policy_version: str | None, now: datetime) -> RefundEstimate:
    hours = (booking.pickup_at - now).total_seconds() / 3600

    def result(outcome, explanation, low=None, high=None):
        def money(value):
            return None if value is None else value.quantize(Decimal("0.01"), ROUND_HALF_UP)
        return RefundEstimate(booking_id=booking.booking_id, outcome=outcome,
                              hours_before_pickup=round(hours, 2), explanation=explanation,
                              refund_min_bdt=money(low), refund_max_bdt=money(high),
                              calculated_at=now)

    def operator(reason):
        return result("needs_operator", reason + " An operator must confirm the amount.")

    if policy_version != RULES_VERSION:
        return operator("The current cancellation policy could not be matched to the refund rules.")
    if booking.booking_status != "confirmed" or hours <= 0:
        return operator("This booking is not an upcoming confirmed booking.")
    if booking.contract_snapshot_id:
        return operator("This booking has its own contract terms, which override the standard rules.")
    if booking.payment_status == "partial":
        return operator("This booking is partly paid and the amount paid is not on record.")
    if booking.payment_status == "refunded":
        return operator("This booking is still confirmed but already marked as refunded.")
    if booking.payment_status == "unpaid":
        fee = "" if hours > 24 else " A cancellation fee may still apply."
        return result("estimate", "Nothing has been prepaid, so there is nothing to refund." + fee,
                      Decimal(0), Decimal(0))

    fare = booking.fare_amount_bdt
    if hours > 24:
        return result("estimate", "More than 24 hours before pickup: full refund of the prepaid "
                      "amount, excluding any separately disclosed third-party fees.", fare, fare)
    if hours >= 4:  # exactly 24 hours is not "more than 24", so it belongs here
        return result("estimate", "4 to 24 hours before pickup: a fee of 25% of the fare may apply.",
                      fare * (1 - LATE_FEE), fare)
    return result("estimate", "Less than 4 hours before pickup: a fee of up to 100% of the fare "
                  "may apply.", Decimal(0), fare)
