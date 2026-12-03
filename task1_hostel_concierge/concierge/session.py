"""The simulated login session.

A real hostel app would get the guest id and room from its login system. Here the "login" is a
choice among the mock guests; it is a workshop stand-in, not authentication. What matters is that
the choice produces a HostelContext that the application, not the model, controls.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from concierge.config import SEED_DATA
from concierge.context import HostelContext


@dataclass(frozen=True)
class GuestSession:
    context: HostelContext
    name: str


def load_guest_sessions(seed_path: Path = SEED_DATA) -> list[GuestSession]:
    raw = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    return [
        GuestSession(HostelContext(guest_id=g["guest_id"], room=g["room"]), g["name"])
        for g in raw["guests"]
    ]


def find_session(guest_id: str, seed_path: Path = SEED_DATA) -> GuestSession | None:
    return next((s for s in load_guest_sessions(seed_path) if s.context.guest_id == guest_id), None)
