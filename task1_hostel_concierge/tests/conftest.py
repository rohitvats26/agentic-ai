"""Shared fixtures: a real MCP server on a free local port with an isolated booking file."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest
import uvicorn

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from concierge.agent import build_agent  # noqa: E402
from concierge.config import Settings  # noqa: E402
from concierge.context import HostelContext  # noqa: E402
from concierge.mcp_client import load_booking_tools  # noqa: E402
from concierge.service import ConciergeService  # noqa: E402
from hostel_mcp.config import SEED_DATA, ServerSettings  # noqa: E402
from hostel_mcp.repository import BookingRepository  # noqa: E402
from hostel_mcp.server import create_app  # noqa: E402

SECRET = "test-secret-test-secret-test-secret-123"
TODAY = date(2026, 11, 20)
ROOM_305 = HostelContext(guest_id="G-1001", room="305")  # the logged-in guest in the reference prompts


@dataclass
class RunningHostel:
    """The real MCP server plus the settings an agent needs to talk to it."""

    settings: Settings
    server_settings: ServerSettings
    repository: BookingRepository
    server: uvicorn.Server
    thread: threading.Thread

    @property
    def data_path(self) -> Path:
        return self.server_settings.data_path

    def booking(self, guest_id: str) -> dict:
        """Read a booking straight from the data file, to assert on what really changed."""
        for guest in json.loads(self.data_path.read_text())["guests"]:
            if guest["guest_id"] == guest_id:
                return guest
        raise KeyError(guest_id)

    def snapshot(self) -> str:
        return self.data_path.read_text()

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


def start_hostel(directory: Path, repository: BookingRepository | None = None, **overrides) -> RunningHostel:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server_settings = ServerSettings(
        secret=SECRET, data_path=directory / "bookings.json", seed_path=SEED_DATA, today=TODAY, port=port
    )
    repository = repository or BookingRepository(server_settings.data_path, server_settings.seed_path)
    app = create_app(server_settings, repository)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    settings = Settings(
        mcp_url=f"http://127.0.0.1:{port}/mcp", mcp_secret=SECRET, today=TODAY, **overrides
    )
    return RunningHostel(settings, server_settings, repository, server, thread)


@pytest.fixture
def hostel(tmp_path: Path):
    running = start_hostel(tmp_path)
    yield running
    running.stop()


def build_service(running: RunningHostel, model, context: HostelContext = ROOM_305, **setting_overrides):
    """Build a ConciergeService (real agent, real MCP tools) around `model` for `context`."""
    from dataclasses import replace

    settings = replace(running.settings, **setting_overrides)
    tools = load_booking_tools(settings.mcp_url, settings.mcp_secret)
    return ConciergeService(build_agent(settings, tools, model=model), context, settings)


@pytest.fixture
def make_service(hostel: RunningHostel):
    def build(model, context: HostelContext = ROOM_305, **setting_overrides) -> ConciergeService:
        return build_service(hostel, model, context, **setting_overrides)

    return build
