"""The sample bookings follow the current date, so the demo never looks out of date."""

import json
from datetime import date

from hostel_core.paths import GUESTS_FILE
from hostel_mcp.config import parse_today
from hostel_mcp.repository import BookingRepository

ANCHOR = date(2026, 11, 20)


def _dates(repo, guest_id="G-1001"):
    booking = repo.get(guest_id)
    return booking.check_in_date, booking.checkout_date, booking.status


def test_working_copy_is_shifted_so_the_seed_day_becomes_today(tmp_path):
    repo = BookingRepository(tmp_path / "b.json", GUESTS_FILE, today=date(2027, 1, 10))
    assert _dates(repo) == (date(2027, 1, 8), date(2027, 1, 12), "checked-in")  # still "day 3 of 4"
    assert repo.get("G-1003").check_in_date == date(2027, 1, 10)                  # the guest arriving today still arrives today
    assert repo.get("G-1005").status == "checked-out"


def test_no_shift_when_today_is_the_seed_day_or_unknown(tmp_path):
    same = BookingRepository(tmp_path / "a.json", GUESTS_FILE, today=ANCHOR)
    assert _dates(same) == (date(2026, 11, 18), date(2026, 11, 22), "checked-in")
    plain = BookingRepository(tmp_path / "p.json", GUESTS_FILE)                  # tests / old callers: seed copied as is
    assert _dates(plain) == (date(2026, 11, 18), date(2026, 11, 22), "checked-in")
    assert "seeded_for" not in json.loads((tmp_path / "p.json").read_text())


def test_working_copy_is_reseeded_when_the_day_changes_but_kept_within_a_day(tmp_path):
    path = tmp_path / "b.json"
    day1 = BookingRepository(path, GUESTS_FILE, today=date(2026, 12, 1))
    booking = day1.get("G-1001")
    day1.save(booking.model_copy(update={"status": "checked-out"}))
    assert BookingRepository(path, GUESTS_FILE, today=date(2026, 12, 1)).get("G-1001").status == "checked-out"  # same day: edits kept
    next_day = BookingRepository(path, GUESTS_FILE, today=date(2026, 12, 2))
    assert _dates(next_day) == (date(2026, 11, 30), date(2026, 12, 4), "checked-in")                              # new day: fresh, shifted


def test_saving_keeps_the_seeded_for_marker(tmp_path):
    path = tmp_path / "b.json"
    repo = BookingRepository(path, GUESTS_FILE, today=date(2026, 12, 1))
    repo.save(repo.get("G-1001").model_copy(update={"checkin_time": "10:00"}))
    assert json.loads(path.read_text())["seeded_for"] == "2026-12-01"


def test_an_old_working_copy_without_the_marker_is_refreshed_only_when_a_date_is_known(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(GUESTS_FILE.read_text())                                      # what earlier versions left behind
    assert _dates(BookingRepository(path, GUESTS_FILE)) == (date(2026, 11, 18), date(2026, 11, 22), "checked-in")
    assert _dates(BookingRepository(path, GUESTS_FILE, today=date(2026, 12, 1))) == (date(2026, 11, 29), date(2026, 12, 3), "checked-in")


def test_hostel_today_blank_or_auto_means_the_real_date():
    assert parse_today("") is None and parse_today("auto") is None and parse_today(" Today ") is None
    assert parse_today("2026-11-20") == ANCHOR
