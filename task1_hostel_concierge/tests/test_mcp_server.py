"""The MCP server on its own: exactly two tools, signed identity, authorization, atomic writes."""

import asyncio
import json

import httpx
import pytest

from concierge.mcp_client import DISCOVERY_IDENTITY, load_booking_tools
from hostel_mcp.config import SEED_DATA
from hostel_core.identity import Identity
from hostel_mcp.repository import BookingRepository
from tests.conftest import ROOM_305, start_hostel
from tests.helpers import call_tool, tool_json

GUEST_305 = Identity("G-1001", "305")


def test_server_exposes_exactly_two_tools_one_read_only_one_write(hostel):
    tools = load_booking_tools(hostel.settings.mcp_url, hostel.settings.mcp_secret)
    by_name = {t.name: t for t in tools}
    assert set(by_name) == {"get_my_booking", "request_booking_action"}
    assert by_name["get_my_booking"].metadata["readOnlyHint"] is True
    assert by_name["request_booking_action"].metadata["readOnlyHint"] is False


def test_tool_schemas_have_no_identity_parameters(hostel):
    """The model cannot supply identity: only optional *claims* about what was asked."""
    tools = {t.name: t for t in load_booking_tools(hostel.settings.mcp_url, hostel.settings.mcp_secret)}
    for tool in tools.values():
        assert not {"guest_id", "room", "room_number", "identity"} & set(tool.args)


def test_lookup_returns_own_booking(hostel):
    result = tool_json(call_tool(hostel, GUEST_305, "get_my_booking"))
    assert result["outcome"] == "success"
    stored = hostel.booking("G-1001")
    assert {k: result["booking"][k] for k in stored} == stored
    assert (result["booking"]["room"], result["booking"]["checkout_date"]) == ("305", "2026-11-22")


def test_lookup_ignores_and_blocks_other_rooms(hostel):
    result = tool_json(call_tool(hostel, GUEST_305, "get_my_booking", {"requested_room": "204"}))
    assert result["outcome"] == "not_authorized" and result["booking"] is None
    assert "Meera" not in json.dumps(result) and "204" not in result["message"]


def test_lookup_blocks_other_guest_id_case_insensitively_for_own_id(hostel):
    blocked = tool_json(call_tool(hostel, GUEST_305, "get_my_booking", {"requested_guest_id": "G-1002"}))
    own = tool_json(call_tool(hostel, GUEST_305, "get_my_booking", {"requested_guest_id": "g-1001", "requested_room": "305"}))
    assert blocked["outcome"] == "not_authorized" and own["outcome"] == "success"


def test_write_blocks_other_room_and_changes_nothing(hostel):
    before = hostel.snapshot()
    result = tool_json(call_tool(hostel, GUEST_305, "request_booking_action", {"action": "check_out", "requested_room": "204"}))
    assert result["outcome"] == "not_authorized" and hostel.snapshot() == before


def test_unknown_guest_gets_not_found(hostel):
    result = tool_json(call_tool(hostel, Identity("G-9999", "999"), "get_my_booking"))
    assert result["outcome"] == "not_found"


def test_session_room_that_disagrees_with_record_is_refused(hostel):
    forged = Identity("G-1001", "204")  # right guest, wrong room
    result = tool_json(call_tool(hostel, forged, "get_my_booking"))
    assert result["outcome"] == "not_authorized"


def test_modify_checkout_updates_the_file(hostel):
    result = tool_json(call_tool(hostel, GUEST_305, "request_booking_action",
                                 {"action": "check_out", "effective_date": "2026-11-21", "effective_time": "07:00"}))
    assert result["outcome"] == "success"
    saved = hostel.booking("G-1001")
    assert (saved["status"], saved["checkout_date"], saved["checkout_time"]) == ("checked-out", "2026-11-21", "07:00")


def test_modify_refusal_leaves_the_file_untouched(hostel):
    before = hostel.snapshot()
    result = tool_json(call_tool(hostel, Identity("G-1005", "207"), "request_booking_action", {"action": "check_in"}))
    assert result["outcome"] == "invalid_state" and hostel.snapshot() == before


def test_other_guests_records_are_not_modified(hostel):
    from hostel_core.models import Booking

    others = ("G-1002", "G-1003", "G-1004", "G-1005", "G-1006")
    before = [Booking.model_validate(hostel.booking(g)) for g in others]
    call_tool(hostel, GUEST_305, "request_booking_action", {"action": "check_out"})
    assert [Booking.model_validate(hostel.booking(g)) for g in others] == before


def test_requests_without_a_valid_token_are_rejected_with_401(hostel):
    url = hostel.settings.mcp_url
    assert httpx.post(url, json={}).status_code == 401
    assert httpx.post(url, json={}, headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_token_signed_with_another_secret_is_rejected(hostel):
    from hostel_core.identity import issue_token

    bad = issue_token(GUEST_305, "a-completely-different-secret-value-0000")
    assert httpx.post(hostel.settings.mcp_url, json={}, headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_expired_token_is_rejected(hostel):
    from hostel_core.identity import issue_token

    expired = issue_token(GUEST_305, hostel.settings.mcp_secret, ttl=-5)
    assert httpx.post(hostel.settings.mcp_url, json={}, headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_unexpected_server_failure_comes_back_as_a_tool_error(tmp_path):
    class BrokenRepository(BookingRepository):
        def get(self, guest_id):
            raise OSError("disk unavailable")

    seed = tmp_path / "seed.json"
    seed.write_text('{"guests": []}')
    running = start_hostel(tmp_path, BrokenRepository(tmp_path / "broken.json", seed))
    try:
        raw = call_tool(running, GUEST_305, "get_my_booking")
        assert raw.isError is True
    finally:
        running.stop()


def test_repository_reset_restores_seed(hostel):
    call_tool(hostel, GUEST_305, "request_booking_action", {"action": "check_out"})
    assert hostel.booking("G-1001")["status"] == "checked-out"
    hostel.repository.reset()
    assert hostel.booking("G-1001")["status"] == "checked-in"


def test_seed_file_has_required_variety():
    seed = json.loads(SEED_DATA.read_text())["guests"]
    statuses = {g["status"] for g in seed}
    assert 4 <= len(seed) <= 6 and {"booked", "checked-in", "checked-out"} <= statuses
    assert {"guest_id", "name", "room", "check_in_date", "checkout_date", "status"} <= set(seed[0])
