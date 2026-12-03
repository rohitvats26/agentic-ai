"""Pure tests for the HTML the UI renders (no Streamlit, no server)."""

from datetime import date

from concierge import ui
from concierge.service import ToolEvent
from hostel_core.models import Booking

TODAY = date(2026, 11, 20)


def booking(**changes) -> Booking:
    data = dict(guest_id="G-1001", name="Aarav Sharma", room="305", check_in_date="2026-11-18",
                checkout_date="2026-11-22", status="checked-in")
    return Booking(**{**data, **changes})


def event(outcome="", status="success", result="", name="get_my_booking", args=None) -> ToolEvent:
    return ToolEvent(name=name, args=args or {}, result=result, status=status, outcome=outcome)


def step_states(html: str) -> list[str]:
    """CSS state of the three journey steps, in order ('' means upcoming)."""
    import re

    return [m.strip() for m in re.findall(r'<div class="step( [a-z]+)?"(?: aria-current="step")?>', html)]


# ------------------------------------------------------------------ stay card


def test_stay_card_shows_room_status_dates_and_day_count():
    html = ui.stay_card(booking(), TODAY)
    assert ">305<" in html and "checked-in" in html and "pill-in" in html
    assert "Wed 18 Nov 2026" in html and "Sun 22 Nov 2026" in html and "day 3 of 4" in html


def test_journey_shows_where_the_booking_is_for_each_status():
    assert step_states(ui.journey("booked")) == ["now", "", ""]
    assert step_states(ui.journey("checked-in")) == ["done", "now", ""]
    assert step_states(ui.journey("checked-out")) == ["done", "done", "done"]


def test_stay_card_notes_for_arriving_and_finished_stays():
    assert "arriving Sat 28 Nov 2026" in ui.stay_card(booking(status="booked", check_in_date="2026-11-28", checkout_date="2026-12-01"), TODAY)
    assert "stay complete" in ui.stay_card(booking(status="checked-out"), TODAY)


def test_stay_card_shows_recorded_checkout_time():
    assert "07:00" in ui.stay_card(booking(status="checked-out", checkout_time="07:00"), TODAY)


def test_what_i_can_do_follows_the_booking_rules():
    checked_in = ui.can_do(booking(), TODAY)
    assert "already checked in" in checked_in and "Available now" in checked_in  # check-in refused, check-out offered
    arriving_today = ui.can_do(booking(status="booked", check_in_date="2026-11-20", checkout_date="2026-11-23"), TODAY)
    assert "Available now" in arriving_today and "haven&#x27;t checked in yet" in arriving_today
    done = ui.can_do(booking(status="checked-out"), TODAY)
    assert "Available now" not in done and "can&#x27;t check in again" in done and "already checked out" in done
    future = ui.can_do(booking(status="booked", check_in_date="2026-11-28", checkout_date="2026-12-01"), TODAY)
    assert "opens on" in future


# ------------------------------------------------------------------ header


def test_hero_shows_session_context_and_connection_status():
    html = ui.hero("G-1001", "305", TODAY, "Google Gemini · gemini-2.5-flash", True, True)
    for part in ["G-1001", "305", "Fri 20 Nov 2026", "MCP server online", "Google Gemini · gemini-2.5-flash", "dot-ok"]:
        assert part in html
    assert "no API key" not in html


def test_hero_flags_an_offline_server_and_a_missing_key():
    html = ui.hero("G-1001", "305", TODAY, "Anthropic Claude · claude-haiku-5-5", False, False)
    assert "MCP server offline" in html and "dot-bad" in html and "no API key" in html and "dot-warn" in html


# ------------------------------------------------------------------ activity


def test_each_outcome_gets_the_right_badge():
    cases = [
        (event("success"), "OK"), (event("not_authorized"), "BLOCKED"), (event("invalid_state"), "REFUSED"),
        (event("not_found"), "REFUSED"), (event("", "error", "User rejected the tool call"), "REJECTED"),
        (event("", "error", "The tool failed"), "FAILED"), (event("", "pending"), "PENDING"),
    ]
    for item, label in cases:
        assert f">{label}<" in ui.activity_cards([item]), label


def test_tool_calls_are_numbered_in_order():
    html = ui.activity_cards([event("success"), event("not_authorized"), event("invalid_state")])
    assert html.index('evt-n">1<') < html.index('evt-n">2<') < html.index('evt-n">3<')


def test_activity_card_shows_the_message_not_raw_json():
    html = ui.activity_cards([event("not_authorized", result='{"outcome": "not_authorized", "message": "Only your own booking."}')])
    assert "Only your own booking." in html and "outcome" not in html


def test_activity_feed_has_a_friendly_empty_state():
    assert "No tool calls yet" in ui.activity_cards([])


def test_step_meter_caps_at_the_limit_and_flags_a_hit():
    assert "3 of 3" in ui.step_meter(5, 3, True) and "meter-fill hit" in ui.step_meter(3, 3, True)
    assert "meter-fill hit" not in ui.step_meter(1, 3, False)


# ------------------------------------------------------------------ approval


CHECKOUT = {"action": "check_out", "effective_date": "2026-11-21", "effective_time": "07:00"}


def test_approval_header_lists_action_date_and_time():
    html = ui.approval_header("Check out Aarav (room 305).", CHECKOUT)
    for part in ["Approval needed", "Check out", "2026-11-21", "07:00", "Nothing changes until you approve"]:
        assert part in html


def test_approval_preview_shows_before_and_after():
    html = ui.approval_header("Check out.", CHECKOUT, booking(), TODAY)
    assert "checked-in" in html and "checked-out" in html
    assert "Sun 22 Nov 2026" in html and "Sat 21 Nov 2026 07:00" in html and "diff-row" in html


def test_approval_preview_for_a_check_in():
    html = ui.approval_header("Check in.", {"action": "check_in", "effective_time": "14:30"},
                              booking(status="booked", check_in_date="2026-11-20", checkout_date="2026-11-23"), TODAY)
    assert "booked" in html and "checked-in" in html and "14:30" in html


def test_approval_preview_is_omitted_when_the_action_would_be_refused():
    assert "diff-row" not in ui.approval_header("x", {"action": "check_in"}, booking(status="checked-out"), TODAY)


# ------------------------------------------------------------------ safety of the markup


def test_components_escape_hostile_text():
    evil = '<script>alert("x")</script>'
    pieces = [
        ui.stay_card(booking(name=evil), TODAY),
        ui.activity_cards([event(result=evil, args={"requested_room": evil}, name=evil)]),
        ui.approval_header(evil, {"action": evil, "effective_date": evil}, booking(), TODAY),
        ui.welcome(evil),
        ui.hero(evil, evil, TODAY, evil, True, True),
        ui.unavailable_card(evil),
        ui.guards([evil], 3),
    ]
    for html in pieces:
        assert "<script>" not in html and "&lt;script&gt;" in html


def test_components_are_single_unindented_blocks_so_markdown_does_not_break_them():
    for html in [ui.stay_card(booking(), TODAY), ui.activity_cards([event()]), ui.hero("G", "1", TODAY, "m", True, True),
                 ui.step_meter(1, 3, False), ui.approval_header("x", CHECKOUT, booking(), TODAY), ui.welcome("A")]:
        assert "\n" not in html


# ------------------------------------------------------------------ chat


def test_render_text_supports_a_safe_markdown_subset():
    html = ui.render_text("Your **checkout** is `2026-11-22`.\n- Room 305\n- Dorm A\nBye")
    assert "<b>checkout</b>" in html and "<code>2026-11-22</code>" in html
    assert "<ul><li>Room 305</li><li>Dorm A</li></ul>" in html and html.endswith("Bye")
    assert "\n" not in html


def test_render_text_escapes_markup_before_formatting():
    html = ui.render_text('<script>alert(1)</script> **<img src=x onerror=y>** `<b>`')
    assert "<script>" not in html and "<img" not in html and "&lt;script&gt;" in html
    assert "<b>&lt;img" in html  # bold is applied to the *escaped* text


def test_render_text_handles_empty_and_trailing_blank_lines():
    assert ui.render_text("") == "" and not ui.render_text("hello\n\n").endswith("<br>")


def test_user_and_assistant_messages_differ_in_side_avatar_and_meta():
    user = ui.message("user", "hi", "09:41", user_initial="aarav")
    bot = ui.message("assistant", "hello", "09:42")
    assert 'class="msg user"' in user and ">A<" in user and "09:41" in user
    assert 'class="msg assistant"' in bot and "🌅" in bot and "09:42" in bot


def test_error_and_limit_messages_get_their_own_style_and_tag():
    error = ui.message("assistant", "The AI model rejected the API key.", kind="error")
    limit = ui.message("assistant", "I stopped after 3 tool steps.", kind="limit")
    assert 'class="bubble error"' in error and "Something went wrong" in error
    assert 'class="bubble limit"' in limit and "Step limit reached" in limit
    assert "tag" not in ui.message("assistant", "ok")


def test_tool_chips_name_the_tool_and_its_outcome():
    chips = ui.tool_chips([
        event("success"),
        event("not_authorized"),
        event("invalid_state", name="request_booking_action", args={"action": "check_in"}),
        event("", "error", "User rejected the tool call", name="request_booking_action", args={"action": "check_out"}),
    ])
    for text in ["Booking lookup · OK", "Booking lookup · BLOCKED", "Check-in request · REFUSED", "Check-out request · REJECTED"]:
        assert text in chips
    assert "tc-ok" in chips and "tc-block" in chips and "tc-warn" in chips and "tc-idle" in chips


def test_message_with_events_shows_chips_in_the_meta_line():
    html = ui.message("assistant", "Done", "09:42", events=[event("success")])
    assert "meta-line" in html and "Booking lookup · OK" in html


def test_message_text_cannot_inject_markup():
    html = ui.message("assistant", '<script>alert("x")</script>', "09:00", events=[event(name="<i>x</i>")])
    assert "<script>" not in html and "<i>x</i>" not in html


def test_notice_typing_divider_and_wrapper():
    assert "approved" in ui.notice("You approved: Check out.", "approved") and "✅" in ui.notice("x", "approved")
    assert "rejected" in ui.notice("You rejected: x", "rejected") and "✖" in ui.notice("x", "rejected")
    assert html_count(ui.typing_indicator(), 'class="d"') == 3
    assert "Today · Fri 20 Nov 2026" in ui.chat_divider("Today · Fri 20 Nov 2026")
    wrapped = ui.chat(["<p>a</p>", "<p>b</p>"])
    assert wrapped.startswith('<div class="chat"') and "<p>a</p><p>b</p></div>" in wrapped
    for html in [ui.typing_indicator(), ui.chat(["x"]), ui.notice("x"), ui.message("user", "a\nb", "1")]:
        assert "\n" not in html


def html_count(html: str, needle: str) -> int:
    return html.count(needle)


def test_suggestions_fit_the_booking_state():
    labels = lambda b: [text for text, _ in ui.suggestions(b, TODAY)]  # noqa: E731
    in_house = labels(booking())
    assert "🧳 Check me out tomorrow" in in_house and "🔑 Check me in" not in in_house
    arriving = labels(booking(status="booked", check_in_date="2026-11-20", checkout_date="2026-11-23"))
    assert "🔑 Check me in" in arriving and "🧳 Check me out tomorrow" not in arriving
    future = labels(booking(status="booked", check_in_date="2026-11-28", checkout_date="2026-12-01"))
    assert "🔑 Check me in" not in future and "🧳 Check me out tomorrow" not in future
    done = labels(booking(status="checked-out"))
    assert done == ["📅 My checkout", "🔒 Try another room"]
    assert ui.suggestions(None, TODAY) == [("📅 My booking", "Show me my booking.")]


def test_error_and_limit_styles_are_specific_enough_to_override_the_default_bubble():
    """Regression: '.bubble.error' alone lost to '.msg.assistant .bubble', so errors rendered white."""
    assert ".msg.assistant .bubble.error {" in ui.STYLES and ".msg.assistant .bubble.limit {" in ui.STYLES
    assert ".bubble.error {" not in ui.STYLES.replace(".msg.assistant .bubble.error {", "")


# ------------------------------------------------------------------ accessibility and responsiveness


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(foreground: str, background: str) -> float:
    lighter, darker = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_every_text_colour_pair_meets_wcag_aa():
    for fg, bg, minimum, what in ui.CONTRAST_PAIRS:
        ratio = contrast(ui.PALETTE[fg], ui.PALETTE[bg])
        assert ratio >= minimum, f"{what}: {fg} on {bg} is {ratio:.2f}:1, needs {minimum}"


def test_contrast_helper_matches_known_values():
    assert round(contrast("#000000", "#ffffff"), 1) == 21.0 and round(contrast("#ffffff", "#ffffff"), 1) == 1.0
    assert contrast("#ff9d3b", "#ffffff") < 3  # the old bright orange would fail: why white text uses the deep palette


def test_white_text_surfaces_use_only_the_deep_palette_not_the_bright_sun_colours():
    import re

    for selector in [r"\.msg\.user \.bubble \{[^}]*", r"\.hero \{[^}]*", r"\.step\.now \.c \{[^}]*"]:
        rule = re.search(selector, ui.STYLES).group(0)
        assert "var(--deep" in rule and "var(--sun" not in rule, rule


def test_palette_is_the_single_source_of_the_css_variables():
    for name, value in ui.PALETTE.items():
        assert f"--{name.replace('_', '-')}: {value};" in ui.STYLES


def test_screen_reader_roles_and_labels():
    assert 'role="log"' in ui.chat(["x"]) and 'aria-live="polite"' in ui.chat(["x"])
    assert 'role="status"' in ui.typing_indicator() and "typing" in ui.typing_indicator()
    assert 'role="status"' in ui.notice("x")
    assert 'role="banner"' in ui.hero("G", "1", TODAY, "m", True, True)
    assert 'aria-hidden="true"' in ui.message("user", "hi")  # decorative avatar is hidden
    assert 'class="sr">You: ' in ui.message("user", "hi") and 'class="sr">Concierge: ' in ui.message("assistant", "hi")
    meter = ui.step_meter(2, 4, False)
    assert 'role="progressbar"' in meter and 'aria-valuenow="2"' in meter and 'aria-valuemax="4"' in meter
    assert html_count(ui.journey("checked-in"), 'aria-current="step"') == 1


def test_stylesheet_supports_keyboard_focus_reduced_motion_and_small_screens():
    css = ui.STYLES
    assert ":focus-visible" in css and "outline: 3px solid" in css
    assert "prefers-reduced-motion: reduce" in css and "animation: none" in css
    assert "@media (max-width: 900px)" in css and "@media (max-width: 600px)" in css


def test_side_panel_scrolls_internally_so_it_is_never_taller_than_the_screen():
    rule = ui.STYLES[ui.STYLES.index(".st-key-side {"):].split("}")[0]
    assert "height: calc(100vh - 124px)" in rule and "overflow-y: auto" in rule  # fits the window, scrolls inside itself
    small = ui.STYLES[ui.STYLES.index("@media (max-width: 900px)"):]
    assert ".st-key-side { position: static; height: auto" in small  # stacked layout: normal flow on narrow screens


def test_header_is_a_single_compact_row_with_all_status_chips():
    html = ui.hero("G-1001", "305", TODAY, "OpenAI (ChatGPT) · gpt-4o-mini", True, True)
    assert html.count('class="chip"') == 5 and "hero-status" not in html and "\n" not in html


def test_stay_card_has_one_card_with_the_capabilities_section_inside():
    html = ui.stay_card(booking(), TODAY)
    assert html.count('class="card"') == 1 and 'class="sec"' in html and "What I can do right now" in html


def test_text_is_never_made_invisible_by_a_gradient_clip_trick():
    """Regression: the room number used transparent gradient-clipped text and vanished where unsupported."""
    assert "-webkit-text-fill-color: transparent" not in ui.STYLES and "background-clip: text" not in ui.STYLES


# ---- replies show dates the same way as the rest of the page ----
def test_prettify_dates_reformats_valid_iso_dates_only():
    from concierge.ui import prettify_dates

    assert prettify_dates("Checkout is 2026-11-22.") == "Checkout is Sun 22 Nov 2026."
    assert prettify_dates("ref 2026-13-45 stays") == "ref 2026-13-45 stays"  # not a real date: untouched


def test_assistant_bubbles_prettify_dates_but_the_guests_own_text_is_left_as_typed():
    from concierge.ui import message

    assert "Sun 22 Nov 2026" in message("assistant", "Your checkout is on 2026-11-22.")
    assert "2026-11-22" in message("user", "I leave on 2026-11-22")


def test_styles_pin_the_chat_to_the_newest_message_and_hide_the_deploy_button():
    from concierge.ui import STYLES

    assert "column-reverse" in STYLES and ".st-key-chatflow" in STYLES  # bottom-anchored scroller, no script needed
    assert "stAppDeployButton" in STYLES


def test_chat_input_is_given_the_chat_columns_width():
    """The side panel is fixed-width; the pinned input's right padding must equal panel width + gap (+ page padding)."""
    css = ui.STYLES
    assert "flex: 0 0 340px" in css and "padding-right: calc(1.6rem + 340px + 16px)" in css
    assert "st-key-activity" not in css  # one side panel (stay card + activity), not a separate column


def test_chat_input_focus_uses_one_clean_ring_not_a_square_outline_inside_it():
    css = ui.STYLES
    assert 'stChatInput"] textarea:focus-visible' in css and "outline: none !important" in css
    assert '[data-testid="stChatInput"]:focus-within { box-shadow:' in css


def test_side_panel_runs_the_full_window_height_without_adding_page_scroll():
    css = ui.STYLES
    assert "height: calc(100dvh - 124px)" in css                                  # from under the header to the window bottom
    assert 'stLayoutWrapper"]:has(> .st-key-side) { height: 40px' in css          # tiny in-flow height: the page does not scroll
    assert "flex: 0 0 auto !important; }" in css                                  # chat wrapper no longer keeps Streamlit's 520px basis
