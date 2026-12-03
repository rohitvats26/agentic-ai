"""Sunrise Hostel concierge: chat UI with session context, stay card, approval card and agent activity feed.

Run:  streamlit run app.py      (the MCP server must be running: python -m hostel_mcp)
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime

import streamlit as st

from concierge import ui
from concierge.agent import ConfigurationError, build_agent
from concierge.config import get_settings, settings_for_provider
from concierge.context import HostelContext
from concierge.demo_models import LoopingModel
from concierge.mcp_client import McpSetupError, load_booking_tools, read_my_booking
from concierge.providers import PROVIDERS, resolve_api_key
from concierge.service import ConciergeService, TurnResult
from hostel_core.rules import format_date
from concierge.session import load_guest_sessions

logging.basicConfig(level=logging.INFO)

# One click runs each of the assignment's reference prompts.
EXAMPLES = [
    ("📅  When is my checkout?", "When is my checkout, and which room am I in?", "Read tool · runs without approval"),
    ("🧳  Check me out tomorrow", "Check me out tomorrow at 7 am.", "Write tool · needs your approval"),
    ("🔒  Another room's booking", "Show me the booking for room 204.", "Blocked by the app's session context"),
    ("⛅  What's the weather?", "What's the weather today?", "Out of scope · politely declined"),
]

CHAT_HEIGHT = 520  # px: fallback height of the history box; ui.STYLES resizes it to fit the window
CHAT_HEIGHT_WITH_APPROVAL = 320  # px: smaller while the approval card is shown below it

HOW_IT_WORKS = """
**One agent, four safeguards**

1. **Agent loop.** The model chooses tools, sees the results and continues, but stops after the set number of tool steps.
2. **MCP tools.** `get_my_booking` (read-only) and `request_booking_action` (a change) are served by a separate MCP server.
3. **Approval in code.** Changes pause until you click Approve. Impossible requests are refused before you are asked.
4. **App-supplied identity.** Your guest ID and room come from the session, never from the chat, so asking for another room is blocked.

The four buttons on the welcome screen demonstrate one each.
"""


@st.cache_resource(show_spinner=False)
def build_service(mcp_url: str, guest_id: str, room: str, provider: str, model_name: str, base_url: str,
                  max_iterations: int, demo_loop: bool, approval: tuple):
    """Build the agent once per configuration. Raises for setup problems; the UI shows them."""
    settings = replace(
        get_settings(), guest_id=guest_id, provider=provider, model_name=model_name, base_url=base_url,
        api_key=resolve_api_key(provider), mcp_url=mcp_url, max_tool_iterations=max_iterations,
        approval_tools=frozenset(approval),
    )
    tools = load_booking_tools(settings.mcp_url, settings.mcp_secret)
    model = LoopingModel() if demo_loop else None
    return ConciergeService(build_agent(settings, tools, model=model), HostelContext(guest_id, room), settings), settings


# ------------------------------------------------------------------ state helpers


def _now() -> str:
    return datetime.now().strftime("%H:%M")


def _reset_conversation() -> None:
    st.session_state.update(thread_id=None, transcript=[], last_events=[], last_limit=False)


def _queue_prompt(prompt: str) -> None:
    st.session_state.queued_prompt = prompt


def _add_result(result: TurnResult) -> None:
    """Record a turn's outcome in the transcript and the activity feed."""
    kind = "error" if result.error else "limit" if result.limit_reached else "normal"
    st.session_state.transcript.append(
        {"role": "assistant", "text": result.error or result.answer, "kind": kind, "time": _now(), "events": result.events}
    )
    if result.events:
        st.session_state.last_events = result.events
    st.session_state.last_limit = result.limit_reached


def _decide(service: ConciergeService, approve: bool) -> None:
    """Record the guest's decision as a notice in the chat, then resume the paused agent."""
    pending = service.pending(st.session_state.thread_id)
    what = pending[0].description if pending else "the proposed action"
    st.session_state.transcript.append(
        {"role": "notice", "kind": "approved" if approve else "rejected", "text": f"You {'approved' if approve else 'rejected'}: {what}"}
    )
    result = service.decide(st.session_state.thread_id, approve=approve)
    _add_result(result)
    if not approve:
        st.toast("Nothing was changed.", icon="↩️")
    elif any(e.name == "request_booking_action" and e.outcome == "success" for e in result.events):
        st.toast("Your booking was updated.", icon="✅")
    elif result.error:
        st.toast("That didn't go through.", icon="⚠️")


# ------------------------------------------------------------------ page sections


def _sidebar(base, sessions):
    with st.sidebar:
        st.markdown("### Demo controls")
        guest_id = st.selectbox(
            "Signed-in guest (simulated login)", list(sessions),
            index=list(sessions).index(base.guest_id) if base.guest_id in sessions else 0,
            format_func=lambda g: f"{g} · room {sessions[g].context.room}",
            key="guest_id", on_change=_reset_conversation,
        )
        st.caption("Simulated login. The app passes this identity to the tools; the model cannot change it.")
        st.markdown("### AI model")
        provider = st.selectbox(
            "Provider", list(PROVIDERS),
            index=list(PROVIDERS).index(base.provider), format_func=lambda p: PROVIDERS[p].label, key="provider",
        )
        chosen = base if provider == base.provider else settings_for_provider(base, provider)
        st.caption(f"Model: `{chosen.resolved_model}`")
        if not chosen.api_key:
            st.caption(f"⚠️ {PROVIDERS[provider].key_envs[0]} is not set in .env")
        st.markdown("### Agent settings")
        max_iterations = st.slider("Max tool iterations per request", 1, 8, base.max_tool_iterations)
        demo_loop = st.checkbox(
            "Demo: simulate a runaway loop",
            help="Replaces the AI model with one that never stops calling a tool, so the step limit can be shown. No API key needed.",
        )
        st.markdown("### Conversation")
        if st.button("🗑️  Clear / reset conversation", use_container_width=True):
            _reset_conversation()
            st.rerun()
        with st.popover("ℹ️  How it works", use_container_width=True):
            st.markdown(HOW_IT_WORKS)
    return sessions[guest_id], provider, chosen, max_iterations, demo_loop


def _fetch_booking(settings, context):
    """(booking | None, message, server_online). Never raises: the page must survive an outage."""
    try:
        result = read_my_booking(settings.mcp_url, settings.mcp_secret, context)
        return result.booking, result.message, True
    except Exception as exc:  # service down, secret missing, ...
        return None, f"Booking unavailable: {exc}", False


def _right_column(settings, booking, message, max_iterations: int, base) -> None:
    """The side panel (stay card + agent activity) stays in view while the chat scrolls (sticky via the `side` key)."""
    events = st.session_state.last_events
    with st.container(key="side"):
        st.markdown(
            ui.stay_card(booking, settings.current_date()) if booking else ui.unavailable_card(message),
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="card"><div class="card-top"><span class="eyebrow">Agent activity</span></div>'
            + ui.step_meter(len(events), max_iterations, st.session_state.last_limit)
            + '<div style="margin-top:6px"></div>'
            + ui.activity_cards(events)
            + ui.guards(sorted(base.approval_tools), max_iterations)
            + "</div>",
            unsafe_allow_html=True,
        )


def _examples(disabled: bool) -> None:
    with st.container(key="examples"):
        columns = st.columns(2)
        for index, (label, prompt, caption) in enumerate(EXAMPLES):
            column = columns[index % 2]
            column.button(label, key=f"example_{index}", use_container_width=True, on_click=_queue_prompt, args=(prompt,), disabled=disabled)
            column.markdown(f'<div class="cap">{caption}</div>', unsafe_allow_html=True)


def _suggestions(booking, today) -> None:
    """Follow-up pills that fit the booking's current state."""
    picks = ui.suggestions(booking, today)
    with st.container(key="suggest"):
        for column, (label, prompt) in zip(st.columns(len(picks)), picks):
            column.button(label, key=f"suggest_{label}", use_container_width=True, on_click=_queue_prompt, args=(prompt,))


def _approval_card(service: ConciergeService, pending, booking, today) -> None:
    with st.container(border=True, key="approval"):
        action = pending[0]
        st.markdown(ui.approval_header(action.description, action.args, booking, today), unsafe_allow_html=True)
        approve, reject = st.columns(2)
        approve.button("✅  Approve", key="approve_btn", type="primary", use_container_width=True, on_click=_decide, args=(service, True))
        reject.button("❌  Reject", key="reject_btn", use_container_width=True, on_click=_decide, args=(service, False))


def main() -> None:
    st.set_page_config(page_title="Sunrise Hostel Concierge", page_icon="🌅", layout="wide")
    st.markdown(ui.STYLES, unsafe_allow_html=True)
    for key, default in {"thread_id": None, "transcript": [], "last_events": [], "last_limit": False}.items():
        st.session_state.setdefault(key, default)

    base = get_settings()
    sessions = {s.context.guest_id: s for s in load_guest_sessions()}
    guest, provider, chosen, max_iterations, demo_loop = _sidebar(base, sessions)
    context = guest.context

    try:
        service, settings = build_service(
            base.mcp_url, context.guest_id, context.room, provider, chosen.model_name, chosen.base_url,
            max_iterations, demo_loop, tuple(sorted(base.approval_tools)),
        )
        setup_error = None
    except (McpSetupError, ConfigurationError) as exc:
        service, settings, setup_error = None, chosen, str(exc)
    except Exception as exc:  # anything else while building the model
        service, settings, setup_error = None, chosen, f"Cannot start the AI model: {exc}"

    booking, booking_message, mcp_online = _fetch_booking(settings, context)
    model_label = "looping demo model" if demo_loop else f"{PROVIDERS[provider].label} · {chosen.resolved_model}"
    st.markdown(
        ui.hero(context.guest_id, context.room, base.current_date(), model_label, mcp_online, demo_loop or bool(chosen.api_key)),
        unsafe_allow_html=True,
    )
    pending = service.pending(st.session_state.thread_id) if service and st.session_state.thread_id else []
    blocked = service is None or bool(pending)
    placeholder = (
        "Approve or reject the proposal above to continue" if pending
        else "Fix the setup issue shown above to start chatting" if service is None
        else "Ask about your booking, check-in or checkout…"
    )

    # The input is declared at the TOP LEVEL of the page (not inside a column or container). Streamlit pins a
    # top-level chat input to the bottom of the screen, like a messenger. It is read before the history is drawn
    # so the guest's message can appear at once, before the model answers.
    prompt = st.chat_input(placeholder, disabled=blocked)
    prompt = prompt or st.session_state.pop("queued_prompt", None)
    thinking = bool(prompt and service and not pending)
    if thinking:
        if st.session_state.thread_id is None:
            st.session_state.thread_id = service.new_thread()
        st.session_state.transcript.append({"role": "user", "text": prompt, "time": _now()})

    # Two columns: chat (left of the panel) | stay card + agent activity (right)
    left, right = st.columns([3, 2], gap="medium")

    with right:
        _right_column(settings, booking, booking_message, max_iterations, base)

    with left:
        if setup_error:
            st.error(setup_error)
            if st.button("Retry connection"):
                build_service.clear()
                st.rerun()

        today = base.current_date()
        # The history scrolls inside a fixed-height box, so a long conversation never pushes the page, the
        # approval card or the input out of view. It is shorter while an approval card is showing.
        box_height = CHAT_HEIGHT_WITH_APPROVAL if pending else CHAT_HEIGHT
        with st.container(height=box_height, border=False, key="chatbox_short" if pending else "chatbox"):
            # One child only: CSS makes the box a bottom-anchored scroller (newest message always in view).
            with st.container(key="chatflow"):
                if not st.session_state.transcript:
                    st.markdown(ui.welcome(guest.name.split()[0]), unsafe_allow_html=True)
                    _examples(disabled=blocked)
                else:
                    items = [ui.chat_divider(f"Today · {format_date(today)}")]
                    for entry in st.session_state.transcript:
                        if entry["role"] == "notice":
                            items.append(ui.notice(entry["text"], entry["kind"]))
                        else:
                            items.append(ui.message(entry["role"], entry["text"], entry.get("time", ""), entry.get("kind", "normal"),
                                                    entry.get("events"), user_initial=guest.name[:1]))
                    st.markdown(ui.chat(items), unsafe_allow_html=True)

                if thinking:
                    typing = st.empty()
                    typing.markdown(ui.typing_indicator(), unsafe_allow_html=True)
                    _add_result(service.send(st.session_state.thread_id, prompt))
                    st.rerun()

        if pending:
            _approval_card(service, pending, booking, today)
        elif st.session_state.transcript and not blocked:
            _suggestions(booking, today)


main()
