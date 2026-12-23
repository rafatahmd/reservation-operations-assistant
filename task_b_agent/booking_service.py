"""Mock booking service and access control. Read-only: it has no way to change a booking."""
import csv
import json
import time
from datetime import datetime
from pathlib import Path

from .models import Booking, Principal

DHAKA_AREA = frozenset({"Dhaka", "Narayanganj", "Gazipur"})
ALL_CITIES = DHAKA_AREA | {"Savar", "Cumilla", "Chattogram"}
STAFF = {
    "staff-dhaka": Principal(user_id="staff-dhaka", role="support", cities=DHAKA_AREA),
    "ops-lead": Principal(user_id="ops-lead", role="approver", cities=ALL_CITIES),
    "ops-dhaka": Principal(user_id="ops-dhaka", role="approver", cities=DHAKA_AREA),
}


class BookingNotFound(Exception):
    pass


class AccessDenied(Exception):
    pass


class ServiceError(Exception):
    """Temporary failure of the booking service."""


class BookingService:
    def __init__(self, data_dir: Path):
        with open(data_dir / "bookings.csv", newline="", encoding="utf-8") as f:
            self._bookings = {row["booking_id"]: row for row in csv.DictReader(f)}
        customers = json.loads((data_dir / "customers.json").read_text(encoding="utf-8"))
        self._delegates = {c["customer_id"]: set(c["authorized_delegate_ids"]) for c in customers}

    def get_principal(self, user_id: str) -> Principal:
        """Look up a test user. A real system would verify a login here."""
        if user_id in STAFF:
            return STAFF[user_id]
        if user_id in self._delegates:
            return Principal(user_id=user_id, role="customer")
        raise AccessDenied("unknown user")

    def fetch(self, booking_id: str) -> dict:
        """Raw record, as an external API would return it."""
        if booking_id not in self._bookings:
            raise BookingNotFound(booking_id)
        return dict(self._bookings[booking_id])

    def fetch_for_customer(self, customer_id: str) -> list[dict]:
        return [dict(b) for b in self._bookings.values() if b["customer_id"] == customer_id]

    def can_access(self, principal: Principal, booking: Booking) -> bool:
        """Policy 08: the owner, a named delegate, or staff whose scope covers the booking."""
        if principal.role == "customer":
            return (principal.user_id == booking.customer_id
                    or principal.user_id in self._delegates.get(booking.customer_id, ()))
        return booking.pickup_city in principal.cities


class FaultyBookingService(BookingService):
    """For tests and demos: fails in a scripted way, one entry per fetch, then recovers."""

    def __init__(self, data_dir: Path, faults: list[str], delay_s: float):
        super().__init__(data_dir)
        self.faults, self._delay_s = list(faults), delay_s

    def fetch(self, booking_id: str) -> dict:
        fault = self.faults.pop(0) if self.faults else "ok"
        if fault == "timeout":
            time.sleep(self._delay_s)
        elif fault == "error":
            raise ServiceError("simulated outage")
        elif fault == "malformed":
            return {"booking_id": booking_id, "fare_amount_bdt": "not a number"}
        return super().fetch(booking_id)


def is_upcoming(booking: Booking, now: datetime) -> bool:
    return booking.booking_status == "confirmed" and booking.pickup_at > now
