"""Environment-backed configuration for the MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from hostel_core.identity import MIN_SECRET_LENGTH
from hostel_core.paths import GUESTS_FILE, RUNTIME_FILE

ROOT_DIR = Path(__file__).resolve().parents[1]
SEED_DATA = GUESTS_FILE
DEFAULT_DATA = RUNTIME_FILE


@dataclass(frozen=True)
class ServerSettings:
    secret: str
    data_path: Path = DEFAULT_DATA
    seed_path: Path = SEED_DATA
    today: date | None = None  # fixed "today" for reproducible demos; None means the real date
    host: str = "127.0.0.1"
    port: int = 9100

    def current_date(self) -> date:
        return self.today or date.today()


def parse_today(raw: str | None) -> date | None:
    """HOSTEL_TODAY: an ISO date pins the demo clock; blank, `auto` or `today` means the real date."""
    raw = (raw or "").strip()
    return None if raw.lower() in ("", "auto", "today", "now") else date.fromisoformat(raw)


def get_server_settings() -> ServerSettings:
    load_dotenv(ROOT_DIR / ".env")
    secret = os.getenv("HOSTEL_MCP_SECRET", "").strip()
    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(f"HOSTEL_MCP_SECRET must be set to at least {MIN_SECRET_LENGTH} characters.")
    return ServerSettings(
        secret=secret,
        data_path=Path(os.getenv("HOSTEL_DATA_PATH") or DEFAULT_DATA).expanduser(),
        today=parse_today(os.getenv("HOSTEL_TODAY")),
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "9100")),
    )
