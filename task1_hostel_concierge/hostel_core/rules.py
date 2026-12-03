"""Booking state machine: pure functions, no I/O, no framework imports.

Used in two places with the same logic:
  * the MCP server, as the authoritative check right before data changes;
  * the agent application, as a pre-approval check so a guest is never asked to approve
    something that is certain to be refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from hostel_core.models import Booking

CHECK_IN = "check_in"
CHECK_OUT = "check_out"
ACTIONS = (CHECK_IN, CHECK_OUT)

_ACTION_ALIASES = {
    "check_in": CHECK_IN,
    "checkin": CHECK_IN,
    "check_out": CHECK_OUT,
    "checkout": CHECK_OUT,
}
_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

ValidationOutcome = Literal["ok", "invalid_state", "invalid_action", "invalid_request"]


@dataclass(frozen=True)
class Validation:
    """Result of checking a requested action against a booking."""

    outcome: ValidationOutcome
    message: str
    action: str | None = None
    effective_date: date | None = None
    effective_time: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome == "ok"


def format_date(value: date) -> str:
    return value.strftime("%a %d %b %Y")


def normalize_action(raw: str | None) -> str | None:
    key = re.sub(r"[\s\-]+", "_", (raw or "").strip().lower())
    return _ACTION_ALIASES.get(key)


def _refuse(outcome: ValidationOutcome, message: str) -> Validation:
    return Validation(outcome=outcome, message=message)


def validate_action(
    booking: Booking,
    action: str | None,
    effective_date: str | None,
    effective_time: str | None,
    today: date,
) -> Validation:
    """Decide whether `action` may be applied to `booking` today, and normalise its details."""
    normalized = normalize_action(action)
    if normalized is None:
        return _refuse(
            "invalid_action",
            f"'{action}' is not an action I can perform. I can only check you in or check you out.",
        )

    if effective_time is not None and not _TIME_PATTERN.match(effective_time):
        return _refuse(
            "invalid_request",
            f"I couldn't read the time '{effective_time}'. Please give it as HH:MM, e.g. 07:00.",
        )

    requested_date: date | None = None
    if effective_date is not None:
        try:
            requested_date = date.fromisoformat(effective_date)
        except ValueError:
            return _refuse(
                "invalid_request",
                f"I couldn't read the date '{effective_date}'. Please give it as YYYY-MM-DD.",
            )

    if normalized == CHECK_IN:
        return _validate_check_in(booking, requested_date, effective_time, today)
    return _validate_check_out(booking, requested_date, effective_time, today)


def _validate_check_in(
    booking: Booking, requested_date: date | None, effective_time: str | None, today: date
) -> Validation:
    if booking.status == "checked-in":
        return _refuse("invalid_state", f"You are already checked in to room {booking.room}.")
    if booking.status == "checked-out":
        return _refuse(
            "invalid_state",
            "Your booking is already checked out, so you can't check in again. "
            "Please contact the front desk about a new booking.",
        )
    if today < booking.check_in_date:
        return _refuse(
            "invalid_state",
            f"Check-in opens on {format_date(booking.check_in_date)}; today is {format_date(today)}.",
        )
    if today > booking.checkout_date:
        return _refuse(
            "invalid_state",
            f"Your booking ended on {format_date(booking.checkout_date)}, so it can't be checked in.",
        )
    if requested_date is not None and requested_date != today:
        return _refuse(
            "invalid_request",
            f"Check-in can only be recorded for today ({format_date(today)}), not {format_date(requested_date)}.",
        )
    return Validation("ok", "Check-in is allowed.", CHECK_IN, today, effective_time)


def _validate_check_out(
    booking: Booking, requested_date: date | None, effective_time: str | None, today: date
) -> Validation:
    if booking.status == "booked":
        return _refuse(
            "invalid_state",
            "You haven't checked in yet, so I can't check you out. Check-in has to happen first.",
        )
    if booking.status == "checked-out":
        return _refuse("invalid_state", "You are already checked out.")
    target = requested_date or today
    if target < today:
        return _refuse(
            "invalid_request", f"Checkout can't be set in the past ({format_date(target)})."
        )
    if target > booking.checkout_date:
        return _refuse(
            "invalid_state",
            f"Your booking ends on {format_date(booking.checkout_date)}, so I can't schedule "
            "checkout later than that. Please speak to the front desk to extend your stay.",
        )
    return Validation("ok", "Checkout is allowed.", CHECK_OUT, target, effective_time)


def apply_action(booking: Booking, validation: Validation) -> Booking:
    """Return the booking as it should look after a validated action."""
    if not validation.ok:
        raise ValueError("Cannot apply an action that failed validation.")
    if validation.action == CHECK_IN:
        return booking.model_copy(update={"status": "checked-in", "checkin_time": validation.effective_time})
    return booking.model_copy(
        update={
            "status": "checked-out",
            "checkout_date": validation.effective_date,
            "checkout_time": validation.effective_time,
        }
    )


def describe_proposal(booking: Booking, validation: Validation) -> str:
    """Plain-language summary of a validated action, shown to the guest for approval."""
    when = format_date(validation.effective_date) if validation.effective_date else "today"
    if validation.effective_time:
        when += f" at {validation.effective_time}"
    verb = "Check in" if validation.action == CHECK_IN else "Check out"
    return f"{verb} {booking.name} (room {booking.room}) on {when}."
