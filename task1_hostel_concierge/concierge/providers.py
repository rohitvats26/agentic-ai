"""Which language-model providers the concierge can use, and how config selects one.

Pure data and helpers: no LangChain imports, so config can use it without cost. The actual model objects
are built in `concierge/models.py`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


class ConfigurationError(RuntimeError):
    """The agent cannot be built safely with the given settings."""


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    key_envs: tuple[str, ...]  # environment variables checked for the API key, in order
    default_model: str
    key_help: str


PROVIDERS: dict[str, Provider] = {
    "openai": Provider("openai", "OpenAI (ChatGPT)", ("OPENAI_API_KEY",), "gpt-4o-mini",
                       "https://platform.openai.com/api-keys"),
    "gemini": Provider("gemini", "Google Gemini", ("GOOGLE_API_KEY", "GEMINI_API_KEY"), "gemini-2.5-flash",
                       "https://aistudio.google.com/apikey"),
    "groq": Provider("groq", "Groq", ("GROQ_API_KEY",), "llama-3.3-70b-versatile",
                     "https://console.groq.com/keys"),
    "anthropic": Provider("anthropic", "Anthropic Claude", ("ANTHROPIC_API_KEY",), "claude-haiku-5-5",
                          "https://console.anthropic.com/settings/keys"),
}
DEFAULT_PROVIDER = "gemini"

_ALIASES = {
    "chatgpt": "openai", "gpt": "openai", "openai": "openai",
    "google": "gemini", "gemini": "gemini", "google-genai": "gemini",
    "groq": "groq",
    "claude": "anthropic", "anthropic": "anthropic",
}


def normalize_provider(raw: str | None) -> str:
    """Accepts openai/chatgpt, gemini/google, groq, anthropic/claude (any case)."""
    key = (raw or "").strip().lower() or DEFAULT_PROVIDER
    if key not in _ALIASES:
        raise ConfigurationError(
            f"LLM_PROVIDER '{raw}' is not supported. Choose one of: openai (chatgpt), gemini, groq, anthropic (claude)."
        )
    return _ALIASES[key]


def resolve_api_key(provider: str, env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    for name in PROVIDERS[provider].key_envs:
        value = (env.get(name) or "").strip()
        if value:
            return value
    return ""


def missing_key_message(provider: str) -> str:
    spec = PROVIDERS[provider]
    return (
        f"{spec.key_envs[0]} is not set for provider '{provider}' ({spec.label}). Get a key at {spec.key_help} "
        "and put it in .env, or tick the demo-loop option in the sidebar."
    )
