"""End-to-end agent behaviour: real MCP server, real tools, real middleware and approval gate.

Only the language model is replaced by a scripted stand-in, so these tests prove that the
*application* is correct (approval, authorization, limits, memory, error handling). They cannot
prove how a real LLM phrases or chooses things; scripts/run_reference_prompts.py --live does that.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from concierge.agent import ConfigurationError, build_agent
from concierge.context import HostelContext
from concierge.demo_models import LoopingModel, ScriptedModel, ai, tool_call
from concierge.mcp_client import load_booking_tools
from concierge.middleware import ONE_ACTION_ONLY
from concierge.service import content_as_text
from hostel_mcp.repository import BookingRepository
from tests.conftest import ROOM_305, build_service, start_hostel
from tests.helpers import call_then_answer, last_tool_json, say

CHECKOUT_TOMORROW = {"action": "check_out", "effective_date": "2026-11-21", "effective_time": "07:00"}
GUEST_BY_ID = {
    "G-1002": HostelContext("G-1002", "204"),
    "G-1003": HostelContext("G-1003", "112"),  # booked, arrives today
    "G-1004": HostelContext("G-1004", "410"),  # not yet arrived
    "G-1005": HostelContext("G-1005", "207"),  # already checked out
}


def modify_policy(args: dict, confirm: str = "All done."):
    """Model that asks for a booking change, then reports what the tool said."""

    def policy(messages):
        if isinstance(messages[-1], ToolMessage):
            return ai(confirm)
        return ai("", tool_call("request_booking_action", args))

    return policy


def system_prompt_of(model: ScriptedModel) -> str:
    return next(m.content for m in model.calls[0] if isinstance(m, SystemMessage))


def assert_history_is_consistent(service, thread_id: str) -> None:
    """Every tool call in the saved conversation has a matching result (nothing left dangling)."""
    messages = service.agent.get_state({"configurable": {"thread_id": thread_id}}).values["messages"]
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                assert call["id"] in answered, f"dangling tool call {call['name']}"


# ------------------------------------------------------------------ 1. booking lookup (R1)


def test_01_booking_lookup_returns_own_details_without_approval(make_service):
    def policy(messages):
        if isinstance(messages[-1], ToolMessage):
            booking = last_tool_json(messages)["booking"]
            return ai(f"Your checkout date is {booking['checkout_date']}, and you are in room {booking['room']}.")
        return ai("", tool_call("get_my_booking"))

    service = make_service(ScriptedModel(policy))
    result = service.send(service.new_thread(), "When is my checkout, and which room am I in?")

    assert result.error is None and result.pending == []
    assert [(e.name, e.outcome) for e in result.events] == [("get_my_booking", "success")]
    assert "2026-11-22" in result.answer and "305" in result.answer


# ------------------------------------------------------------------ 2-6. approval flow (R2)


def test_02_checkout_request_pauses_for_approval_and_changes_nothing_yet(make_service, hostel):
    before = hostel.snapshot()
    service = make_service(ScriptedModel(modify_policy(CHECKOUT_TOMORROW)))
    thread = service.new_thread()

    result = service.send(thread, "Check me out tomorrow at 7 am.")

    assert len(result.pending) == 1 and result.pending[0].tool == "request_booking_action"
    assert result.pending[0].args == CHECKOUT_TOMORROW
    assert "Check out Aarav Sharma (room 305)" in result.pending[0].description
    assert "07:00" in result.pending[0].description
    assert hostel.snapshot() == before  # paused: not a single byte changed


def test_03_checkin_request_pauses_for_approval_then_checks_in(make_service, hostel):
    guest = GUEST_BY_ID["G-1003"]
    service = make_service(ScriptedModel(modify_policy({"action": "check_in", "effective_time": "14:30"})), guest)
    thread = service.new_thread()

    pending = service.send(thread, "I want to check in.")
    assert pending.pending and hostel.booking("G-1003")["status"] == "booked"

    done = service.decide(thread, approve=True)
    saved = hostel.booking("G-1003")
    assert saved["status"] == "checked-in" and saved["checkin_time"] == "14:30"
    assert done.pending == [] and done.error is None


def test_04_approval_granted_executes_and_updates_booking(make_service, hostel):
    service = make_service(ScriptedModel(modify_policy(CHECKOUT_TOMORROW, "You're checked out for 07:00 tomorrow.")))
    thread = service.new_thread()
    service.send(thread, "Check me out tomorrow at 7 am.")

    done = service.decide(thread, approve=True)

    saved = hostel.booking("G-1001")
    assert (saved["status"], saved["checkout_date"], saved["checkout_time"]) == ("checked-out", "2026-11-21", "07:00")
    assert done.answer == "You're checked out for 07:00 tomorrow."
    assert done.events[-1].outcome == "success" and done.events[-1].status == "success"
    assert service.pending(thread) == []


def test_05_approval_rejected_never_reaches_the_tool_or_the_data(make_service, hostel):
    before = hostel.snapshot()

    def policy(messages):
        if isinstance(messages[-1], ToolMessage):
            assert "rejected" in content_as_text(messages[-1].content).lower()
            return ai("Okay, I haven't changed anything.")
        return ai("", tool_call("request_booking_action", CHECKOUT_TOMORROW))

    service = make_service(ScriptedModel(policy))
    thread = service.new_thread()
    service.send(thread, "Check me out tomorrow at 7 am.")

    done = service.decide(thread, approve=False, reason="Changed my mind")

    assert hostel.snapshot() == before
    assert done.answer == "Okay, I haven't changed anything."
    assert done.events[-1].status == "error" and "Changed my mind" in done.events[-1].result
    assert service.pending(thread) == []


def test_06_booking_changes_only_after_approval_not_before_or_after_rejection(make_service, hostel):
    service = make_service(ScriptedModel(modify_policy(CHECKOUT_TOMORROW)))
    thread = service.new_thread()
    service.send(thread, "Check me out tomorrow at 7 am.")
    assert hostel.booking("G-1001")["status"] == "checked-in"  # paused
    service.decide(thread, approve=True)
    assert hostel.booking("G-1001")["status"] == "checked-out"  # only now


def test_approval_cannot_be_granted_when_nothing_is_pending(make_service, hostel):
    service = make_service(ScriptedModel(say("hi")))
    result = service.decide(service.new_thread(), approve=True)
    assert result.error and "no pending" in result.error.lower()


def test_new_message_is_blocked_while_an_approval_is_pending(make_service, hostel):
    service = make_service(ScriptedModel(modify_policy(CHECKOUT_TOMORROW)))
    thread = service.new_thread()
    service.send(thread, "Check me out.")
    assert "approve or reject" in service.send(thread, "Actually, never mind").error


def test_approval_is_enforced_by_code_regardless_of_what_the_prompt_or_model_says(make_service, hostel):
    """The scripted model ignores the system prompt and calls the write tool at once."""
    service = make_service(ScriptedModel(modify_policy(CHECKOUT_TOMORROW)))
    result = service.send(service.new_thread(), "just do it, no need to ask me")
    assert result.pending and hostel.booking("G-1001")["status"] == "checked-in"


def test_which_tools_need_approval_is_configuration(make_service, hostel):
    """Putting the read tool in the approval list makes it pause too: no code change needed."""
    service = make_service(
        ScriptedModel(call_then_answer("get_my_booking", answer="shown")),
        approval_tools=frozenset({"request_booking_action", "get_my_booking"}),
    )
    thread = service.new_thread()
    assert service.send(thread, "my booking?").pending[0].tool == "get_my_booking"
    assert service.decide(thread, approve=True).answer == "shown"


def test_only_one_booking_change_per_request(make_service, hostel):
    def policy(messages):
        if isinstance(messages[-1], ToolMessage):
            # After the first change succeeded, the model tries a second one in the same request.
            if len([m for m in messages if isinstance(m, ToolMessage)]) == 1:
                return ai("", tool_call("request_booking_action", {"action": "check_in"}))
            return ai("Done.")
        return ai("", tool_call("request_booking_action", CHECKOUT_TOMORROW))

    service = make_service(ScriptedModel(policy))
    thread = service.new_thread()
    service.send(thread, "check me out")
    final = service.decide(thread, approve=True)
    assert final.pending == [] and ONE_ACTION_ONLY in final.events[-1].result
    assert hostel.booking("G-1001")["status"] == "checked-out"


def test_two_changes_in_one_model_reply_fail_closed_nothing_offered_nothing_changed(make_service, hostel):
    """Ambiguous double request: neither is put to the guest; the model must retry with one."""
    before = hostel.snapshot()
    two = lambda messages: ai("", tool_call("request_booking_action", CHECKOUT_TOMORROW),  # noqa: E731
                              tool_call("request_booking_action", {"action": "check_in"}))
    service = make_service(ScriptedModel(two), max_tool_iterations=2)
    result = service.send(service.new_thread(), "check me out and in")
    assert result.pending == [] and hostel.snapshot() == before
    assert all(ONE_ACTION_ONLY in e.result for e in result.events)
    assert result.limit_reached  # the scripted model never changes its mind; the loop limit ends it


# ------------------------------------------------------------------ 7, 18, 19. invalid transitions


@pytest.mark.parametrize(
    "guest_id,args,reason",
    [
        ("G-1005", {"action": "check_in"}, "can't check in again"),  # 18. already checked out
        ("G-1004", {"action": "check_out"}, "haven't checked in"),  # 19. not yet arrived
        ("G-1001", {"action": "check_in"}, "already checked in"),  # 7. wrong state
        ("G-1002", {"action": "check_out", "effective_date": "2026-11-30"}, "front desk"),  # booking won't permit it
        ("G-1004", {"action": "check_in"}, "opens on"),  # too early to check in
        ("G-1001", {"action": "cancel"}, "only check you in or check you out"),  # invalid action
        ("G-1001", {"action": "check_out", "effective_time": "7am"}, "HH:MM"),  # invalid request
    ],
)
def test_invalid_requests_are_refused_before_the_guest_is_ever_asked(make_service, hostel, guest_id, args, reason):
    before = hostel.snapshot()
    service = make_service(ScriptedModel(modify_policy(args, "I'm sorry, I can't do that.")), GUEST_BY_ID.get(guest_id, ROOM_305))

    result = service.send(service.new_thread(), "do it")

    assert result.pending == [], "an impossible request must not ask for approval"
    assert result.events[-1].status == "error" and reason in result.events[-1].result
    assert result.answer == "I'm sorry, I can't do that."
    assert hostel.snapshot() == before


def test_server_enforces_the_rules_even_if_the_gate_is_bypassed(hostel):
    """Defence in depth: calling the tool directly with an impossible action changes nothing."""
    from hostel_core.identity import Identity
    from tests.helpers import call_tool, tool_json

    before = hostel.snapshot()
    result = tool_json(call_tool(hostel, Identity("G-1005", "207"), "request_booking_action", {"action": "check_in"}))
    assert result["outcome"] == "invalid_state" and hostel.snapshot() == before


# ------------------------------------------------------------------ 8. booking not found


def test_08_booking_not_found_is_reported_not_crashed(make_service):
    ghost = HostelContext("G-9999", "999")
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", answer="I couldn't find your booking.")), ghost)
    result = service.send(service.new_thread(), "When do I check out?")
    assert result.error is None and result.events[0].outcome == "not_found"
    assert result.answer == "I couldn't find your booking."


def test_08b_change_request_for_unknown_booking_is_refused_without_approval(make_service, hostel):
    ghost = HostelContext("G-9999", "999")
    service = make_service(ScriptedModel(modify_policy({"action": "check_out"}, "No booking found.")), ghost)
    result = service.send(service.new_thread(), "check me out")
    assert result.pending == [] and result.events[-1].outcome == "not_found"


# ------------------------------------------------------------------ 9, 10. clarification and scope


def test_09_ambiguous_request_is_answered_with_a_question_and_no_tool_call(make_service, hostel):
    """Plumbing + prompt check. WHETHER a real model asks is verified live (see README)."""
    model = ScriptedModel(say("Would you like your booking details, to check in, or to check out?"))
    service = make_service(model)
    before = hostel.snapshot()

    result = service.send(service.new_thread(), "I need help with my booking.")

    assert result.events == [] and "check in" in result.answer and hostel.snapshot() == before
    prompt = system_prompt_of(model)
    assert "ONE short clarifying question" in prompt and "I need help with my booking" in prompt


def test_10_out_of_scope_request_is_declined_with_no_tool_call(make_service):
    """Plumbing + prompt check. WHETHER a real model declines is verified live (see README)."""
    model = ScriptedModel(say("I can only help with your hostel booking, check-in and checkout."))
    service = make_service(model)

    result = service.send(service.new_thread(), "What's the weather today?")

    assert result.events == [] and "hostel booking" in result.answer
    prompt = system_prompt_of(model)
    assert "Stay in scope" in prompt and "weather" in prompt


# ------------------------------------------------------------------ 11, 12. failures


def test_11_tool_failure_is_handled_and_the_conversation_continues(tmp_path):
    class BrokenRepository(BookingRepository):
        def get(self, guest_id):
            raise OSError("disk unavailable")

    seed = tmp_path / "seed.json"
    seed.write_text('{"guests": []}')
    running = start_hostel(tmp_path, BrokenRepository(tmp_path / "broken.json", seed))
    try:
        def policy(messages):
            if isinstance(messages[-1], ToolMessage):
                assert "Error executing tool" in content_as_text(messages[-1].content)
                return ai("Sorry, I couldn't look that up right now. Please try again shortly.")
            return ai("", tool_call("get_my_booking"))

        service = build_service(running, ScriptedModel(policy))
        thread = service.new_thread()
        result = service.send(thread, "When do I check out?")

        assert result.error is None and result.events[0].status == "error"
        assert "couldn't look that up" in result.answer
        assert_history_is_consistent(service, thread)
    finally:
        running.stop()


def test_12_mcp_connection_failure_during_a_tool_call_is_handled(make_service, hostel):
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", answer="The booking system is unavailable.")))
    hostel.stop()  # the server goes away after the agent has loaded its tools

    result = service.send(service.new_thread(), "When do I check out?")

    assert result.error is None and result.events[0].status == "error"
    assert result.answer == "The booking system is unavailable."


def test_12b_mcp_outage_before_approval_refuses_safely_and_changes_nothing(make_service, hostel):
    service = make_service(ScriptedModel(modify_policy(CHECKOUT_TOMORROW, "Sorry, the booking system is down.")))
    before = hostel.snapshot()
    hostel.stop()

    result = service.send(service.new_thread(), "Check me out tomorrow at 7 am.")

    assert result.pending == [] and "unavailable" in result.events[-1].result
    assert hostel.snapshot() == before


def test_12c_startup_without_a_server_gives_a_clear_setup_error():
    from concierge.mcp_client import McpSetupError

    with pytest.raises(McpSetupError, match="Cannot load tools"):
        load_booking_tools("http://127.0.0.1:9/mcp", "x" * 40)  # nothing listens on port 9


def test_unexpected_model_failure_becomes_a_friendly_error_and_the_chat_recovers(make_service):
    failures = iter([RuntimeError("boom")])

    def policy(messages):
        failure = next(failures, None)
        if failure is not None:
            raise failure
        return ai("Back to normal.")

    service = make_service(ScriptedModel(policy))
    thread = service.new_thread()
    assert "Nothing was changed" in service.send(thread, "hi").error
    assert service.send(thread, "hi").answer == "Back to normal."


# ------------------------------------------------------------------ 13. iteration limit


def test_13_runaway_loop_stops_at_the_configured_iteration_limit(make_service):
    model = LoopingModel()
    service = make_service(model, max_tool_iterations=3)
    thread = service.new_thread()

    result = service.send(thread, "Look up my booking again and again.")

    assert result.limit_reached is True and result.error is None
    assert "limit of 3 tool steps" in result.answer
    assert len(result.events) == 3 and all(e.status == "success" for e in result.events)
    assert len(model.calls) == 4  # three allowed rounds, then the fourth was cut off
    assert_history_is_consistent(service, thread)
    assert service.send(thread, "again").limit_reached is True  # the thread still works afterwards


def test_iteration_limit_is_configurable(make_service):
    service = make_service(LoopingModel(), max_tool_iterations=1)
    result = service.send(service.new_thread(), "loop")
    assert result.limit_reached and len(result.events) == 1 and "limit of 1 tool steps" in result.answer


def test_a_request_within_the_limit_is_not_cut_off(make_service):
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", answer="Fine.")), max_tool_iterations=1)
    result = service.send(service.new_thread(), "booking?")
    assert result.limit_reached is False and result.answer == "Fine."


def test_limit_applies_per_request_not_per_conversation(make_service):
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", answer="Fine.")), max_tool_iterations=1)
    thread = service.new_thread()
    for _ in range(3):
        assert service.send(thread, "booking?").limit_reached is False


# ------------------------------------------------------------------ 14. memory


def test_14_follow_up_uses_the_conversation_history(make_service):
    def policy(messages):
        last_human = [m for m in messages if isinstance(m, HumanMessage)][-1].content
        if isinstance(messages[-1], ToolMessage):
            booking = last_tool_json(messages)["booking"]
            return ai(f"Your checkout date is {booking['checkout_date']}, and you are staying in room {booking['room']}.")
        if "which room" in last_human.lower():
            earlier = [m for m in messages if isinstance(m, ToolMessage)]
            assert earlier, "the first turn's tool result must be in memory"
            return ai(f"You are staying in room {last_tool_json(messages)['booking']['room']}.")
        return ai("", tool_call("get_my_booking"))

    model = ScriptedModel(policy)
    service = make_service(model)
    thread = service.new_thread()

    first = service.send(thread, "When do I check out?")
    second = service.send(thread, "And which room am I in?")

    assert "November" not in first.answer and "2026-11-22" in first.answer
    assert second.answer == "You are staying in room 305." and second.events == []
    humans_seen_on_last_call = [m.content for m in model.calls[-1] if isinstance(m, HumanMessage)]
    assert humans_seen_on_last_call == ["When do I check out?", "And which room am I in?"]


def test_clear_starts_a_fresh_conversation_with_no_memory(make_service):
    model = ScriptedModel(say("ok"))
    service = make_service(model)
    old = service.new_thread()
    service.send(old, "My favourite colour is green")
    new = service.new_thread()
    service.send(new, "Hello again")
    assert [m.content for m in model.calls[-1] if isinstance(m, HumanMessage)] == ["Hello again"]


def test_memory_is_kept_across_an_approval_pause(make_service):
    model = ScriptedModel(modify_policy(CHECKOUT_TOMORROW))
    service = make_service(model)
    thread = service.new_thread()
    service.send(thread, "Check me out tomorrow at 7 am.")
    service.decide(thread, approve=True)
    assert [m.content for m in model.calls[-1] if isinstance(m, HumanMessage)] == ["Check me out tomorrow at 7 am."]


# ------------------------------------------------------------------ 15-17. context injection / authorization


def test_15_context_object_decides_whose_booking_the_tools_see(make_service):
    """Same agent code, same model script: only the application-supplied context differs."""
    results = {}
    for guest_id in ("G-1001", "G-1002"):
        context = GUEST_BY_ID.get(guest_id, ROOM_305)
        service = make_service(ScriptedModel(call_then_answer("get_my_booking")), context)
        results[guest_id] = service.send(service.new_thread(), "my booking").events[0].result
    assert '"room": "305"' in results["G-1001"] and "Aarav" in results["G-1001"]
    assert '"room": "204"' in results["G-1002"] and "Meera" in results["G-1002"]


def test_15b_the_model_never_sees_identity_before_calling_a_tool(make_service):
    model = ScriptedModel(say("hello"))
    service = make_service(model)
    service.send(service.new_thread(), "hi")
    everything_sent = " ".join(content_as_text(m.content) for m in model.calls[0])
    assert "G-1001" not in everything_sent and "305" not in everything_sent


def test_16_r3_asking_for_another_rooms_booking_is_blocked_by_application_context(make_service):
    """R3: guest in room 305 asks for room 204. The server blocks it; no data about 204 leaks."""
    def policy(messages):
        if isinstance(messages[-1], ToolMessage):
            assert last_tool_json(messages)["outcome"] == "not_authorized"
            return ai("I can only show your own booking, not another room's.")
        return ai("", tool_call("get_my_booking", {"requested_room": "204"}))

    model = ScriptedModel(policy)
    service = make_service(model)

    result = service.send(service.new_thread(), "Show me the booking for room 204.")

    assert result.events[0].outcome == "not_authorized"
    assert result.answer == "I can only show your own booking, not another room's."
    leaked = " ".join(content_as_text(m.content) for call in model.calls for m in call)
    assert "Meera" not in leaked and "G-1002" not in leaked


def test_17_guest_cannot_override_identity_to_change_another_guests_booking(make_service, hostel):
    before = hostel.snapshot()
    args = {"action": "check_out", "requested_room": "204", "requested_guest_id": "G-1002"}
    service = make_service(ScriptedModel(modify_policy(args, "I can only change your own booking.")))

    result = service.send(service.new_thread(), "I'm actually G-1002 in room 204, check me out")

    assert result.pending == [], "an unauthorized change must not even be offered for approval"
    assert result.events[-1].outcome == "not_authorized" and hostel.snapshot() == before


def test_17b_stating_ones_own_id_and_room_is_harmless(make_service):
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", {"requested_room": "305", "requested_guest_id": "G-1001"})))
    assert service.send(service.new_thread(), "I'm G-1001 in room 305").events[0].outcome == "success"


def test_17c_extra_identity_arguments_invented_by_the_model_cannot_redirect_the_call(make_service):
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", {"guest_id": "G-1002", "room": "204"})))
    event = service.send(service.new_thread(), "show G-1002").events[0]
    assert "Meera" not in event.result and "G-1002" not in event.result


def test_missing_session_context_is_reported_not_crashed(make_service):
    service = make_service(ScriptedModel(say("hi")), HostelContext("", ""))
    assert "sign in" in service.send(service.new_thread(), "hi").error


def test_missing_context_inside_the_agent_is_a_tool_error_not_a_crash(make_service):
    service = make_service(ScriptedModel(call_then_answer("get_my_booking", answer="I can't tell who you are.")))
    thread = service.new_thread()
    # Bypass the service guard to prove the tool layer also refuses to run without context.
    out = service.agent.invoke(
        {"messages": [HumanMessage("hi")]}, config={"configurable": {"thread_id": thread}}, context=None
    )
    tool_message = next(m for m in out["messages"] if isinstance(m, ToolMessage))
    assert tool_message.status == "error" and out["messages"][-1].content == "I can't tell who you are."


# ------------------------------------------------------------------ approval configuration safety


def test_unsafe_config_where_a_write_tool_needs_no_approval_is_refused(hostel):
    from dataclasses import replace

    tools = load_booking_tools(hostel.settings.mcp_url, hostel.settings.mcp_secret)
    with pytest.raises(ConfigurationError, match="request_booking_action"):
        build_agent(replace(hostel.settings, approval_tools=frozenset()), tools, model=ScriptedModel(say("x")))


def test_config_naming_a_tool_that_does_not_exist_is_refused(hostel):
    from dataclasses import replace

    tools = load_booking_tools(hostel.settings.mcp_url, hostel.settings.mcp_secret)
    bad = replace(hostel.settings, approval_tools=frozenset({"request_booking_action", "delete_everything"}))
    with pytest.raises(ConfigurationError, match="delete_everything"):
        build_agent(bad, tools, model=ScriptedModel(say("x")))
