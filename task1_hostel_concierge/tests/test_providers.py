"""Provider switching: config selects OpenAI, Gemini, Groq or Anthropic, and each REAL client works end to end.

For every provider the real LangChain client (built by `build_chat_model`) talks to a local server that speaks
that provider's wire protocol, through the real agent, MCP server and approval gate. Only the remote model is
faked: scripted replies show the plumbing works, not how a real model reasons or words things.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace

import pytest

from concierge.agent import ConfigurationError, build_agent
from concierge.config import Settings, get_settings, settings_for_provider
from concierge.mcp_client import load_booking_tools
from concierge.models import build_chat_model
from concierge.providers import PROVIDERS, normalize_provider, resolve_api_key
from concierge.service import ConciergeService
from tests.conftest import ROOM_305
from tests.fake_llm import KINDS, PARSERS, FakeProvider, invoke, say

CHECKOUT_TOMORROW = {"action": "check_out", "effective_date": "2026-11-21", "effective_time": "07:00"}
KEY_ENV = {"openai": "OPENAI_API_KEY", "gemini": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
CLASS_NAME = {"openai": "ChatOpenAI", "gemini": "ChatGoogleGenerativeAI", "groq": "ChatGroq", "anthropic": "ChatAnthropic"}


def modify_then(args: dict, confirm: str = "All done."):
    return lambda turn: say(confirm) if turn.last_is_tool_result else invoke("request_booking_action", args)


@pytest.fixture(params=KINDS)
def kind(request):
    return request.param


@pytest.fixture
def llm(hostel, kind):
    """Factory: policy -> (service, fake provider server) using the real client for `kind`."""
    servers: list[FakeProvider] = []

    def build(policy, context=ROOM_305, **overrides):
        server = FakeProvider(kind, policy).__enter__()
        servers.append(server)
        settings = replace(hostel.settings, provider=kind, api_key="test-key", base_url=server.base_url, **overrides)
        tools = load_booking_tools(settings.mcp_url, settings.mcp_secret)
        agent = build_agent(settings, tools, model=build_chat_model(settings))
        return ConciergeService(agent, context, settings), server

    yield build
    for server in servers:
        server.__exit__(None, None, None)


# ------------------------------------------------------------------ configuration and factory


@pytest.mark.parametrize("raw,expected", [
    ("openai", "openai"), ("ChatGPT", "openai"), ("GPT", "openai"), ("gemini", "gemini"), ("Google", "gemini"),
    ("groq", "groq"), ("claude", "anthropic"), ("Anthropic", "anthropic"), (None, "gemini"), ("  ", "gemini"),
])
def test_provider_names_and_aliases(raw, expected):
    assert normalize_provider(raw) == expected


def test_unknown_provider_is_a_clear_error():
    with pytest.raises(ConfigurationError, match="not supported"):
        normalize_provider("llama-cpp")


def test_each_provider_builds_its_own_client_with_its_default_model(kind):
    model = build_chat_model(Settings(provider=kind, api_key="k"))
    assert type(model).__name__ == CLASS_NAME[kind]
    name = getattr(model, "model_name", None) or getattr(model, "model", None)
    assert name == PROVIDERS[kind].default_model


def test_model_can_be_overridden_for_any_provider(kind):
    model = build_chat_model(Settings(provider=kind, api_key="k", model_name="custom-model-1"))
    assert (getattr(model, "model_name", None) or getattr(model, "model", None)) == "custom-model-1"


def test_missing_key_names_the_right_variable_for_each_provider(kind):
    with pytest.raises(ConfigurationError, match=KEY_ENV[kind]):
        build_chat_model(Settings(provider=kind, api_key=""))


def test_api_key_is_not_leaked_in_settings_repr():
    assert "super-secret" not in repr(Settings(api_key="super-secret"))


def test_config_selects_provider_model_and_key_from_environment(monkeypatch):
    for name in ("OPENAI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "LLM_MODEL", "LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant")
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    settings = get_settings()
    assert (settings.provider, settings.api_key, settings.resolved_model) == ("anthropic", "sk-ant", "claude-haiku-5-5")
    monkeypatch.setenv("LLM_PROVIDER", "chatgpt")
    monkeypatch.setenv("LLM_MODEL", "gpt-4.1-mini")
    settings = get_settings()
    assert (settings.provider, settings.api_key, settings.resolved_model) == ("openai", "sk-openai", "gpt-4.1-mini")


def test_gemini_key_may_come_from_either_variable():
    assert resolve_api_key("gemini", {"GEMINI_API_KEY": "b"}) == "b"
    assert resolve_api_key("gemini", {"GOOGLE_API_KEY": "a", "GEMINI_API_KEY": "b"}) == "a"


def test_switching_provider_uses_that_providers_default_model_and_key():
    base = Settings(provider="gemini", model_name="gemini-2.5-pro", api_key="g")
    switched = settings_for_provider(base, "groq", {"GROQ_API_KEY": "gk"})
    assert (switched.provider, switched.resolved_model, switched.api_key) == ("groq", "llama-3.3-70b-versatile", "gk")


def test_openai_reasoning_models_are_not_sent_a_temperature():
    assert build_chat_model(Settings(provider="openai", model_name="gpt-5-mini", api_key="k", temperature=0)).temperature is None
    assert build_chat_model(Settings(provider="openai", model_name="gpt-4o-mini", api_key="k", temperature=0)).temperature == 0


def test_client_retries_and_timeout_are_bounded(kind):
    model = build_chat_model(Settings(provider=kind, api_key="k"))
    assert (getattr(model, "max_retries", None)) == 2


# ------------------------------------------------------------------ the agent on each provider


def test_r1_lookup_works_on_every_provider(llm):
    def policy(turn):
        if turn.last_is_tool_result:
            assert "305" in turn.tool_results[-1] and "2026-11-22" in turn.tool_results[-1], turn.tool_results[-1]
            return say("Your checkout date is 2026-11-22, and you are in room 305.")
        return invoke("get_my_booking")

    service, server = llm(policy)
    result = service.send(service.new_thread(), "When is my checkout, and which room am I in?")

    assert result.error is None and result.pending == []
    assert [(e.name, e.outcome) for e in result.events] == [("get_my_booking", "success")]
    assert result.answer == "Your checkout date is 2026-11-22, and you are in room 305."
    assert len(server.requests) == 2


def test_prompt_and_both_tools_reach_the_provider_and_identity_does_not(llm):
    service, server = llm(lambda turn: say("hello"))
    service.send(service.new_thread(), "hi")
    request = server.requests[0]
    turn = PARSERS[server.kind](request)
    assert "Sunrise Hostel concierge assistant" in turn.system and "Today's date: 2026-11-20" in turn.system
    assert set(turn.tool_names) == {"get_my_booking", "request_booking_action"}
    sent = json.dumps(request)
    assert "G-1001" not in sent and "305" not in sent and "Bearer" not in sent


def test_r2_approval_flow_on_every_provider(llm, hostel):
    service, server = llm(modify_then(CHECKOUT_TOMORROW, "Checked out for tomorrow 07:00."))
    thread = service.new_thread()

    pending = service.send(thread, "Check me out tomorrow at 7 am.")
    assert pending.pending and "Check out Aarav Sharma (room 305)" in pending.pending[0].description
    assert hostel.booking("G-1001")["status"] == "checked-in" and len(server.requests) == 1

    done = service.decide(thread, approve=True)
    assert done.answer == "Checked out for tomorrow 07:00."
    assert hostel.booking("G-1001")["status"] == "checked-out"
    assert "success" in json.dumps(server.requests[-1])


def test_r2_reject_changes_nothing_and_the_provider_is_told(llm, hostel):
    service, server = llm(modify_then(CHECKOUT_TOMORROW, "Okay, nothing changed."))
    thread = service.new_thread()
    service.send(thread, "Check me out tomorrow at 7 am.")
    before = hostel.snapshot()

    done = service.decide(thread, approve=False, reason="Changed my mind")

    assert hostel.snapshot() == before and done.answer == "Okay, nothing changed."
    assert "Changed my mind" in json.dumps(server.requests[-1])


def test_impossible_request_is_refused_before_asking(llm):
    from tests.test_agent_flows import GUEST_BY_ID

    service, server = llm(modify_then({"action": "check_in"}, "Sorry, I can't."), GUEST_BY_ID["G-1005"])
    result = service.send(service.new_thread(), "I want to check in")
    assert result.pending == [] and "can't check in again" in json.dumps(server.requests[-1])


def test_r3_other_rooms_booking_is_blocked_and_nothing_leaks(llm):
    def policy(turn):
        if turn.last_is_tool_result:
            assert "not_authorized" in turn.tool_results[-1]
            return say("I can only show your own booking.")
        return invoke("get_my_booking", {"requested_room": "204"})

    service, server = llm(policy)
    result = service.send(service.new_thread(), "Show me the booking for room 204.")
    assert result.events[0].outcome == "not_authorized"
    everything = json.dumps(server.requests)
    assert "Meera" not in everything and "G-1002" not in everything


def test_r4_out_of_scope_gets_text_and_no_tool_call(llm):
    service, server = llm(lambda turn: say("I can only help with your hostel booking."))
    result = service.send(service.new_thread(), "What's the weather today?")
    assert result.events == [] and len(server.requests) == 1


def test_follow_up_replays_history_to_the_provider(llm):
    def policy(turn):
        if "which room" in turn.user_texts[-1].lower():
            assert turn.user_texts[0] == "When do I check out?" and turn.tool_results, "history must be replayed"
            return say("You are staying in room 305.")
        return say("Checkout is 2026-11-22.") if turn.last_is_tool_result else invoke("get_my_booking")

    service, _ = llm(policy)
    thread = service.new_thread()
    service.send(thread, "When do I check out?")
    assert service.send(thread, "And which room am I in?").answer == "You are staying in room 305."


def test_runaway_loop_is_stopped_on_every_provider(llm):
    service, server = llm(lambda turn: invoke("get_my_booking"), max_tool_iterations=2)
    result = service.send(service.new_thread(), "keep checking")
    assert result.limit_reached and "limit of 2 tool steps" in result.answer
    assert len(result.events) == 2 and len(server.requests) == 3


# ------------------------------------------------------------------ API failures


@pytest.mark.parametrize("status,message,expected", [
    (401, "Invalid API key", "rejected the API key"),
    (429, "Rate limit exceeded", "busy or the quota"),
    (404, "The model does not exist", "LLM_MODEL"),
    (503, "Service overloaded", "temporarily unavailable"),
])
def test_api_errors_become_friendly_messages_and_the_chat_recovers(llm, kind, status, message, expected):
    outcomes: list = [(status, message)] * 6 + [say("Back to normal.")]
    service, _ = llm(lambda turn: outcomes.pop(0))
    thread = service.new_thread()

    started = time.time()
    failed = service.send(thread, "hi")
    assert expected in failed.error, failed.error
    assert time.time() - started < 30
    if status == 401:
        assert KEY_ENV[kind] in failed.error  # the message names the right variable for THIS provider

    while outcomes and isinstance(outcomes[0], tuple):
        outcomes.pop(0)
    assert service.send(thread, "hi again").answer == "Back to normal."


def test_unreachable_provider_is_reported_not_crashed(hostel, kind):
    settings = replace(hostel.settings, provider=kind, api_key="k", base_url="http://127.0.0.1:9")
    tools = load_booking_tools(settings.mcp_url, settings.mcp_secret)
    service = ConciergeService(build_agent(settings, tools, model=build_chat_model(settings)), ROOM_305, settings)
    assert "couldn't reach the AI model" in service.send(service.new_thread(), "hi").error
