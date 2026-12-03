"""Builds the chat model for the configured provider. Everything else in the app is provider-neutral."""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel

from concierge.config import Settings
from concierge.providers import PROVIDERS, ConfigurationError, missing_key_message

# OpenAI reasoning models reject a temperature setting, so it is only sent to models that accept it.
_NO_TEMPERATURE_PREFIXES = ("o1", "o3", "o4", "gpt-5")
ANTHROPIC_MAX_TOKENS = 1024
MAX_RETRIES = 2  # a chat UI should fail fast; some clients default to many more
REQUEST_TIMEOUT_SECONDS = 60


def build_chat_model(settings: Settings) -> BaseChatModel:
    """Create the model for `settings.provider`. Raises ConfigurationError with a readable fix."""
    provider = settings.provider
    if provider not in PROVIDERS:
        raise ConfigurationError(f"Unknown provider '{provider}'.")
    if not settings.api_key:
        raise ConfigurationError(missing_key_message(provider))
    model = settings.resolved_model
    common = {"model": model, "api_key": settings.api_key, "max_retries": MAX_RETRIES, "timeout": REQUEST_TIMEOUT_SECONDS}
    if settings.base_url:
        common["base_url"] = settings.base_url
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        temperature = {} if model.lower().startswith(_NO_TEMPERATURE_PREFIXES) else {"temperature": settings.temperature}
        return ChatOpenAI(**common, **temperature)
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(**common, temperature=settings.temperature)
    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(**common, temperature=settings.temperature)
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(**common, temperature=settings.temperature, max_tokens=ANTHROPIC_MAX_TOKENS)
