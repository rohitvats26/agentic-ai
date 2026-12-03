"""Booking state machine: pure rules, no server needed."""

from datetime import date

import pytest

from hostel_core.models import Booking
from hostel_core.rules import apply_action, normalize_action, validate_action

TODAY = date(2026, 11, 20)


def booking(status: str, check_in="2026-11-18", checkout="2026-11-22") -> Booking:
    return Booking(
        guest_id="G-1", name="Test Guest", room="305", check_in_date=check_in, checkout_date=checkout, status=status
    )


@pytest.mark.parametrize("raw,expected", [
    ("check_in", "check_in"), ("Check-In", "check_in"), ("checkin", "check_in"),
    ("check out", "check_out"), ("CHECKOUT", "check_out"), ("cancel", None), ("", None), (None, None),
])
def test_normalize_action(raw, expected):
    assert normalize_action(raw) == expected


def test_checkout_allowed_for_checked_in_guest_with_future_date_and_time():
    result = validate_action(booking("checked-in"), "check_out", "2026-11-21", "07:00", TODAY)
    assert result.ok and result.effective_date == date(2026, 11, 21) and result.effective_time == "07:00"


def test_checkout_defaults_to_today():
    result = validate_action(booking("checked-in"), "check_out", None, None, TODAY)
    assert result.ok and result.effective_date == TODAY


def test_checked_out_guest_cannot_check_in_again():
    result = validate_action(booking("checked-out"), "check_in", None, None, TODAY)
    assert result.outcome == "invalid_state" and "can't check in again" in result.message


def test_guest_who_has_not_arrived_cannot_check_out():
    result = validate_action(booking("booked", "2026-11-28", "2026-12-01"), "check_out", None, None, TODAY)
    assert result.outcome == "invalid_state" and "haven't checked in" in result.message


def test_checked_in_guest_cannot_check_in_again():
    assert validate_action(booking("checked-in"), "check_in", None, None, TODAY).outcome == "invalid_state"


def test_checked_out_guest_cannot_check_out_again():
    assert validate_action(booking("checked-out"), "check_out", None, None, TODAY).outcome == "invalid_state"


def test_check_in_before_arrival_date_is_refused():
    result = validate_action(booking("booked", "2026-11-28", "2026-12-01"), "check_in", None, None, TODAY)
    assert result.outcome == "invalid_state" and "opens on" in result.message


def test_check_in_on_arrival_day_is_allowed():
    assert validate_action(booking("booked", "2026-11-20", "2026-11-23"), "check_in", None, "14:30", TODAY).ok


def test_check_in_cannot_be_dated_for_another_day():
    result = validate_action(booking("booked", "2026-11-20", "2026-11-23"), "check_in", "2026-11-21", None, TODAY)
    assert result.outcome == "invalid_request"


def test_checkout_later_than_booking_end_is_refused():
    result = validate_action(booking("checked-in"), "check_out", "2026-11-25", None, TODAY)
    assert result.outcome == "invalid_state" and "front desk" in result.message


def test_checkout_in_the_past_is_refused():
    assert validate_action(booking("checked-in"), "check_out", "2026-11-19", None, TODAY).outcome == "invalid_request"


@pytest.mark.parametrize("bad_time", ["7am", "25:00", "07:60", "7:00"])
def test_bad_time_is_refused(bad_time):
    assert validate_action(booking("checked-in"), "check_out", None, bad_time, TODAY).outcome == "invalid_request"


def test_bad_date_is_refused():
    assert validate_action(booking("checked-in"), "check_out", "tomorrow", None, TODAY).outcome == "invalid_request"


def test_unknown_action_is_refused():
    assert validate_action(booking("checked-in"), "cancel", None, None, TODAY).outcome == "invalid_action"


def test_apply_checkout_sets_status_date_and_time():
    result = validate_action(booking("checked-in"), "check_out", "2026-11-21", "07:00", TODAY)
    updated = apply_action(booking("checked-in"), result)
    assert (updated.status, updated.checkout_date, updated.checkout_time) == ("checked-out", date(2026, 11, 21), "07:00")


def test_apply_refuses_unvalidated_action():
    refused = validate_action(booking("checked-out"), "check_in", None, None, TODAY)
    with pytest.raises(ValueError):
        apply_action(booking("checked-out"), refused)
