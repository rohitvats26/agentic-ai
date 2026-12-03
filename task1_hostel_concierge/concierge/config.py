"""Environment-backed configuration for the concierge application."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from hostel_core.paths import GUESTS_FILE
from concierge.providers import DEFAULT_PROVIDER, PROVIDERS, normalize_provider, resolve_api_key

ROOT_DIR = Path(__file__).resolve().parents[1]
SEED_DATA = GUESTS_FILE
DEFAULT_MCP_URL = "http://127.0.0.1:9100/mcp"
DEFAULT_APPROVAL_TOOLS = ("request_booking_action",)


@dataclass(frozen=True)
class Settings:
    """Configuration injected at the application boundary."""

    guest_id: str = "G-1001"
    provider: str = DEFAULT_PROVIDER  # openai | gemini | groq | anthropic (see providers.py)
    model_name: str = ""  # empty means the provider's default model
    temperature: float = 0.0
    base_url: str = ""  # optional: proxy or OpenAI-compatible endpoint
    api_key: str = field(default="", repr=False)  # secret for the chosen provider: never printed
    max_tool_iterations: int = 4
    approval_tools: frozenset[str] = frozenset(DEFAULT_APPROVAL_TOOLS)
    mcp_url: str = DEFAULT_MCP_URL
    mcp_secret: str = ""
    today: date | None = None  # fixed "today" for reproducible demos; None means the real date

    @property
    def resolved_model(self) -> str:
        return self.model_name or PROVIDERS[self.provider].default_model

    def current_date(self) -> date:
        return self.today or date.today()


def settings_for_provider(base: "Settings", provider: str, env=None) -> "Settings":
    """The same settings but for another provider: its own default model and API key."""
    from dataclasses import replace

    provider = normalize_provider(provider)
    return replace(base, provider=provider, model_name="", api_key=resolve_api_key(provider, env))


def get_settings() -> Settings:
    load_dotenv(ROOT_DIR / ".env")
    raw_today = os.getenv("HOSTEL_TODAY", "").strip()
    tools = os.getenv("HOSTEL_APPROVAL_TOOLS", ",".join(DEFAULT_APPROVAL_TOOLS))
    provider = normalize_provider(os.getenv("LLM_PROVIDER"))
    return Settings(
        guest_id=os.getenv("HOSTEL_GUEST_ID", "G-1001").strip().upper(),
        provider=provider,
        model_name=(os.getenv("LLM_MODEL") or "").strip(),
        temperature=float(os.getenv("LLM_TEMPERATURE", "0")),
        base_url=(os.getenv("LLM_BASE_URL") or "").strip(),
        api_key=resolve_api_key(provider),
        max_tool_iterations=max(1, int(os.getenv("HOSTEL_MAX_TOOL_ITERATIONS", "4"))),
        approval_tools=frozenset(t.strip() for t in tools.split(",") if t.strip()),
        mcp_url=(os.getenv("HOSTEL_MCP_URL") or DEFAULT_MCP_URL).strip(),
        mcp_secret=os.getenv("HOSTEL_MCP_SECRET", "").strip(),
        today=None if raw_today.lower() in ("", "auto", "today", "now") else date.fromisoformat(raw_today),
    )
