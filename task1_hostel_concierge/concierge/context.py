"""Trusted per-run context supplied by the application, never by the model."""

from dataclasses import dataclass


@dataclass(frozen=True)
class HostelContext:
    """Who is logged in. Tools and the approval gate read this; the model cannot set or change it."""

    guest_id: str
    room: str
