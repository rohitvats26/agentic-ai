"""Typed contracts shared by the MCP server and the agent application."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

BookingStatus = Literal["booked", "checked-in", "checked-out"]
Outcome = Literal[
    "success",
    "not_found",
    "not_authorized",
    "invalid_state",
    "invalid_action",
    "invalid_request",
    "error",
]


class Booking(BaseModel):
    """One guest's booking. Optional times are filled in when an action is applied."""

    model_config = ConfigDict(extra="forbid")

    guest_id: str
    name: str
    room: str
    check_in_date: date
    checkout_date: date
    status: BookingStatus
    checkin_time: str | None = None
    checkout_time: str | None = None


class ToolResult(BaseModel):
    """What every MCP tool returns: a machine-readable outcome plus a guest-safe message."""

    model_config = ConfigDict(extra="forbid")

    outcome: Outcome
    message: str
    booking: Booking | None = None
