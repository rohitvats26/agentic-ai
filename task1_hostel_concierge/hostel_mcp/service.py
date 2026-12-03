"""Business logic behind the two MCP tools: authorization first, then the booking rules."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from hostel_core.identity import Identity, claims_match
from hostel_core.models import ToolResult
from hostel_core.rules import apply_action, validate_action
from hostel_mcp.repository import BookingRepository

NOT_YOURS = (
    "I can only show and change your own booking. I can't access another guest's or "
    "another room's details."
)


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


class BookingService:
    def __init__(self, repository: BookingRepository, today: Callable[[], date]) -> None:
        self.repository = repository
        self.today = today

    def _authorize(
        self, identity: Identity, requested_room: str | None, requested_guest_id: str | None
    ) -> ToolResult | None:
        """The identity comes from the signed token. Anything the model passes is only a *claim*
        about which booking the guest is asking for, and is checked against that identity."""
        if claims_match(identity, requested_room, requested_guest_id):
            return None
        return ToolResult(outcome="not_authorized", message=NOT_YOURS)

    def _own_booking(self, identity: Identity):
        booking = self.repository.get(identity.guest_id)
        if booking is None:
            return None, ToolResult(
                outcome="not_found", message="I couldn't find a booking for your account."
            )
        if booking.room != identity.room:
            # The session's room disagrees with the booking record: refuse rather than guess.
            return None, ToolResult(
                outcome="not_authorized",
                message="Your session details don't match your booking record, so I can't proceed.",
            )
        return booking, None

    def get_my_booking(
        self, identity: Identity, requested_room: str | None, requested_guest_id: str | None
    ) -> ToolResult:
        if (denied := self._authorize(identity, requested_room, requested_guest_id)) is not None:
            return denied
        booking, failure = self._own_booking(identity)
        if failure is not None:
            return failure
        return ToolResult(outcome="success", message="Booking found.", booking=booking)

    def request_booking_action(
        self,
        identity: Identity,
        action: str,
        effective_date: str | None,
        effective_time: str | None,
        requested_room: str | None,
        requested_guest_id: str | None,
    ) -> ToolResult:
        if (denied := self._authorize(identity, requested_room, requested_guest_id)) is not None:
            return denied
        booking, failure = self._own_booking(identity)
        if failure is not None:
            return failure
        validation = validate_action(
            booking, action, _clean(effective_date), _clean(effective_time), self.today()
        )
        if not validation.ok:
            return ToolResult(outcome=validation.outcome, message=validation.message, booking=booking)
        updated = apply_action(booking, validation)
        self.repository.save(updated)
        verb = "checked in" if updated.status == "checked-in" else "checked out"
        when = validation.effective_date.strftime("%a %d %b %Y")
        if validation.effective_time:
            when += f" at {validation.effective_time}"
        return ToolResult(
            outcome="success",
            message=f"Done: {updated.name} is {verb} (room {updated.room}), effective {when}.",
            booking=updated,
        )
