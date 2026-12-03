"""UI tests with Streamlit's AppTest, against a real MCP server and the offline looping model."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from tests.conftest import ROOT_DIR, SECRET, start_hostel

APP = str(ROOT_DIR / "app.py")


@pytest.fixture
def ui(tmp_path, monkeypatch):
    running = start_hostel(tmp_path)
    monkeypatch.setenv("HOSTEL_MCP_URL", running.settings.mcp_url)
    monkeypatch.setenv("HOSTEL_MCP_SECRET", SECRET)
    monkeypatch.setenv("HOSTEL_TODAY", "2026-11-20")
    monkeypatch.setenv("HOSTEL_GUEST_ID", "G-1001")
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "LLM_PROVIDER", "LLM_MODEL", "LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    st.cache_resource.clear()
    yield running
    st.cache_resource.clear()
    running.stop()


def texts(at):
    return " ".join(m.value for m in at.markdown) + " " + " ".join(e.value for e in at.error) + " " + " ".join(w.value for w in at.warning)


def test_ui_shows_session_context_and_the_guests_own_booking(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    page = texts(at)
    assert "G-1001" in page and "305" in page and "Aarav Sharma" in page and "checked-in" in page


def test_ui_step_limit_demo_shows_a_warning_and_the_tool_trace(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.slider[0].set_value(2).run()
    at.chat_input[0].set_value("look up my booking forever").run()
    assert not at.exception
    page = texts(at)
    assert "limit of 2 tool steps" in page and "Step limit reached" in page and 'class="bubble limit"' in page
    assert "get_my_booking" in texts(at)


def test_ui_clear_resets_the_conversation(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("loop").run()
    assert at.session_state.transcript
    next(b for b in at.button if "Clear" in b.label).click().run()
    assert at.session_state.transcript == [] and at.session_state.thread_id is None


def test_ui_switching_guest_changes_context_and_booking_and_resets_chat(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.selectbox[0].select("G-1002").run()
    page = texts(at)
    assert "204" in page and "Meera Iyer" in page and "Aarav" not in page


def test_ui_without_api_key_shows_a_setup_error_instead_of_crashing(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert any("GOOGLE_API_KEY" in e.value for e in at.error)
    assert at.chat_input[0].disabled


def test_ui_with_the_mcp_server_down_shows_a_clear_error_instead_of_crashing(ui):
    ui.stop()
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert any("Cannot load tools" in e.value or "unavailable" in e.value.lower() for e in at.error)


def _checkout_model(monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.test_agent_flows import CHECKOUT_TOMORROW, modify_policy

    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(modify_policy(CHECKOUT_TOMORROW, "Checked out for tomorrow 07:00.")))


def test_ui_approval_card_approve_updates_the_booking(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()

    labels = [b.label for b in at.button]
    assert any("Approve" in l for l in labels) and any("Reject" in l for l in labels)
    assert "Check out Aarav Sharma (room 305)" in texts(at)
    assert at.chat_input[0].disabled  # no new messages while a decision is pending
    assert ui.booking("G-1001")["status"] == "checked-in"

    next(b for b in at.button if "Approve" in b.label).click().run()
    assert ui.booking("G-1001")["status"] == "checked-out"
    assert "Checked out for tomorrow 07:00." in texts(at) and "checked-out" in texts(at)


def test_ui_approval_card_reject_leaves_the_booking_alone(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    before = ui.snapshot()
    next(b for b in at.button if "Reject" in b.label).click().run()
    assert ui.snapshot() == before and not at.exception
    assert not any("Approve" in b.label for b in at.button)  # card is gone


def test_ui_example_button_runs_the_reference_prompt_and_shows_the_approval_card(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    next(b for b in at.button if "Check me out tomorrow" in b.label).click().run()
    assert not at.exception
    assert any("Approve" in b.label for b in at.button)
    assert at.session_state.transcript[0]["text"] == "Check me out tomorrow at 7 am."


def test_ui_activity_feed_marks_a_cross_room_request_as_blocked(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.helpers import call_then_answer

    monkeypatch.setattr(
        "concierge.demo_models.LoopingModel",
        lambda: ScriptedModel(call_then_answer("get_my_booking", {"requested_room": "204"}, "I can only show your own booking.")),
    )
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    next(b for b in at.button if "Another room" in b.label).click().run()
    page = texts(at)
    assert ">BLOCKED<" in page and "I can only show your own booking." in " ".join(m["text"] for m in at.session_state.transcript)
    assert "Meera" not in page


def test_ui_rejected_action_is_labelled_in_the_activity_feed(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    next(b for b in at.button if "Reject" in b.label).click().run()
    assert ">REJECTED<" in texts(at)


def test_ui_refused_request_is_labelled_refused_and_no_approval_card_appears(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.test_agent_flows import modify_policy

    monkeypatch.setenv("HOSTEL_GUEST_ID", "G-1005")
    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(modify_policy({"action": "check_in"}, "Sorry, I can't.")))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("I want to check in").run()
    assert ">REFUSED<" in texts(at) and not any("Approve" in b.label for b in at.button)


def test_ui_provider_default_comes_from_config_and_shows_in_the_header(ui, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception and at.selectbox[1].value == "anthropic"
    page = texts(at)
    assert "Anthropic Claude · claude-haiku-5-5" in page and "no API key" not in page
    assert not at.chat_input[0].disabled


def test_ui_switching_provider_changes_model_and_names_the_missing_key(ui, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert at.selectbox[1].value == "gemini" and any("GOOGLE_API_KEY" in e.value for e in at.error)

    at.selectbox[1].select("groq").run()
    assert not at.exception and not at.error
    assert "Groq · llama-3.3-70b-versatile" in texts(at) and not at.chat_input[0].disabled

    at.selectbox[1].select("openai").run()
    assert any("OPENAI_API_KEY" in e.value for e in at.error) and at.chat_input[0].disabled
    assert "OpenAI (ChatGPT) · gpt-4o-mini" in texts(at) and "no API key" in texts(at)


def test_ui_header_shows_the_server_status(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "MCP server online" in texts(at)
    ui.stop()
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "MCP server offline" in texts(at)


def test_ui_stay_card_and_capabilities_are_shown(ui):
    page = texts(AppTest.from_file(APP, default_timeout=30).run())
    assert "What I can do right now" in page and "already checked in" in page
    assert "Booked" in page and "Checked in" in page and "Checked out" in page


def test_ui_approval_card_shows_the_before_and_after_preview(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    page = texts(at)
    assert "diff-row" in page and "Sat 21 Nov 2026 07:00" in page


# ------------------------------------------------------------------ redesigned chat


def test_ui_chat_shows_bubbles_with_time_and_tool_chips(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.helpers import call_then_answer

    monkeypatch.setattr("concierge.demo_models.LoopingModel",
                        lambda: ScriptedModel(call_then_answer("get_my_booking", answer="Your checkout is **2026-11-22**.")))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("When is my checkout?").run()
    page = texts(at)
    assert 'class="msg user"' in page and 'class="msg assistant"' in page
    assert "When is my checkout?" in page and "<b>Sun 22 Nov 2026</b>" in page
    assert "Today · Fri 20 Nov 2026" in page and "Booking lookup · OK" in page
    assert all(m.get("time") for m in at.session_state.transcript)


def test_ui_the_guests_message_is_in_the_transcript_before_the_reply(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    roles = [m["role"] for m in at.session_state.transcript]
    assert roles[0] == "user" and roles[1] == "assistant"


def test_ui_decisions_appear_as_notices_in_the_chat(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    next(b for b in at.button if "Approve" in b.label).click().run()
    page = texts(at)
    assert 'class="notice approved"' in page and "You approved: Check out Aarav Sharma (room 305)" in page
    assert [m["role"] for m in at.session_state.transcript] == ["user", "assistant", "notice", "assistant"]


def test_ui_rejection_notice(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    next(b for b in at.button if "Reject" in b.label).click().run()
    assert 'class="notice rejected"' in texts(at) and "You rejected:" in texts(at)


def test_ui_model_failure_shows_an_error_bubble_not_a_crash(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel

    def boom(messages):
        raise RuntimeError("boom")

    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(boom))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("hello").run()
    page = texts(at)
    assert not at.exception and 'class="bubble error"' in page and "Something went wrong" in page and "Nothing was changed" in page


def test_ui_contextual_suggestions_appear_after_the_first_message_and_can_be_clicked(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.helpers import say

    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(say("Sure.")))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    assert not any("suggest_" in (b.key or "") for b in at.button)
    at.chat_input[0].set_value("hello").run()
    pills = [b for b in at.button if (b.key or "").startswith("suggest_")]
    assert [b.label for b in pills] == ["📅 My checkout", "🧳 Check me out tomorrow", "🔒 Try another room"]

    next(b for b in pills if "Try another room" in b.label).click().run()
    assert at.session_state.transcript[-2]["text"] == "Show me the booking for room 204."


def test_ui_input_placeholder_explains_the_pending_state(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "Fix the setup issue" in at.chat_input[0].placeholder  # no API key configured
    at.checkbox[0].check().run()
    assert "Ask about your booking" in at.chat_input[0].placeholder
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    assert "Approve or reject" in at.chat_input[0].placeholder


def test_ui_uses_no_script_frames_scrolling_is_pure_css():
    source = open(APP).read()
    assert "components.html" not in source and "st.iframe" not in source


# ------------------------------------------------------------------ polish: toasts, captions, help


def test_ui_welcome_prompts_say_what_each_one_demonstrates(ui):
    page = texts(AppTest.from_file(APP, default_timeout=30).run())
    for caption in ["Read tool · runs without approval", "Write tool · needs your approval",
                    "Blocked by the app's session context", "Out of scope · politely declined"]:
        assert caption in page, caption


def test_ui_how_it_works_help_is_available(ui):
    page = texts(AppTest.from_file(APP, default_timeout=30).run())
    assert "One agent, four safeguards" in page and "Approval in code" in page and "App-supplied identity" in page


def test_ui_toast_confirms_an_approved_change(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    next(b for b in at.button if "Approve" in b.label).click().run()
    assert any("Your booking was updated." in t.value for t in at.toast)


def test_ui_toast_confirms_that_a_rejection_changed_nothing(ui, monkeypatch):
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()
    next(b for b in at.button if "Reject" in b.label).click().run()
    assert any("Nothing was changed." in t.value for t in at.toast)


def test_ui_no_toast_for_ordinary_messages(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.helpers import say

    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(say("Hi!")))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("hello").run()
    assert not at.toast


# ------------------------------------------------------------------ messenger layout: pinned input, scrollable history


def _descendants(block):
    for child in block.children.values():
        yield child
        if hasattr(child, "children"):
            yield from _descendants(child)


def _block(at, key: str):
    """The layout block created with st.container(key=...)."""
    return next(b for b in _descendants(at.main) if hasattr(b, "proto") and str(getattr(b.proto, "id", "")).endswith(f"-{key}"))


def _is_inside(block, element) -> bool:
    return any(d is element for d in _descendants(block))


def test_ui_chat_input_is_pinned_to_the_bottom_not_inside_a_column(ui):
    """Streamlit pins only a TOP-LEVEL chat input to the bottom of the screen (a messenger-style input).
    Inside a column or container it would render inline, mid-page: the earlier bug."""
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert len(at.chat_input) == 1
    assert not any(type(d).__name__ == "ChatInput" for d in _descendants(at.main)), "input is nested in the page body"


def test_ui_chat_history_lives_in_a_fixed_height_scrollable_box(ui):
    at = AppTest.from_file(APP, default_timeout=30).run()
    box = _block(at, "chatbox")
    assert box.proto.height_config.pixel_height == 520  # a fixed height makes the box scroll instead of growing


def test_ui_a_long_conversation_stays_inside_the_scroll_box(ui, monkeypatch):
    from concierge.demo_models import ScriptedModel
    from tests.helpers import say

    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(say("Sure thing.")))
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.checkbox[0].check().run()
    for number in range(1, 13):
        at.chat_input[0].set_value(f"message number {number}").run()
    assert len(at.session_state.transcript) == 24 and not at.exception

    box = _block(at, "chatbox")
    history = [d for d in _descendants(box) if type(d).__name__ == "Markdown" and 'role="log"' in d.value]
    assert len(history) == 1 and "message number 1<" in history[0].value and "message number 12<" in history[0].value
    # the page body keeps the same shape however long the chat is: header, styles, two columns
    assert [type(c).__name__ for c in at.main.children.values()] == ["Markdown", "Markdown", "Block"]
    assert len(at.chat_input) == 1 and not at.chat_input[0].disabled  # the input is still there and usable


def test_ui_suggestions_and_approval_card_sit_outside_the_scroll_box(ui, monkeypatch):
    """They must stay visible while the history scrolls, so they live between the box and the input."""
    _checkout_model(monkeypatch)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("Check me out tomorrow at 7 am.").run()

    box = _block(at, "chatbox_short")
    assert box.proto.height_config.pixel_height == 320  # shorter while the approval card is showing
    approve = next(b for b in at.button if "Approve" in b.label)
    assert not _is_inside(box, approve)
    assert _is_inside(_block(at, "approval"), approve)


def test_ui_chat_box_has_one_child_so_css_can_pin_it_to_the_newest_message(ui, monkeypatch):
    """The box is a column-reverse scroller (see ui.STYLES); that only works with exactly one child, `chatflow`."""
    from concierge.demo_models import ScriptedModel
    from tests.helpers import say

    monkeypatch.setattr("concierge.demo_models.LoopingModel", lambda: ScriptedModel(say("Hi!")))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.checkbox[0].check().run()
    at.chat_input[0].set_value("hello").run()
    box = _block(at, "chatbox")
    flow = _block(at, "chatflow")
    assert _is_inside(box, flow) and all(not hasattr(c, "children") or c is flow or _is_inside(flow, c) for c in box.children.values())
    assert len(box.children) == 1
    assert not any('id="chat-end"' in getattr(m, "value", "") for m in at.markdown)  # the old script anchor is gone
