"""Signed guest identity: the application issues it, the MCP server verifies it.

The identity (guest id + room) travels in a short-lived bearer token created by the
application. The model never sees the token and cannot write to it.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass

import jwt

MIN_SECRET_LENGTH = 32
TOKEN_TTL_SECONDS = 60


class AuthError(Exception):
    """The request carries no valid guest identity."""


@dataclass(frozen=True)
class Identity:
    guest_id: str
    room: str


def issue_token(identity: Identity, secret: str, ttl: int = TOKEN_TTL_SECONDS) -> str:
    claims = {"sub": identity.guest_id, "room": identity.room, "exp": int(time.time()) + ttl}
    return jwt.encode(claims, secret, algorithm="HS256")


def verify_token(token: str, secret: str) -> Identity:
    try:
        claims = jwt.decode(
            token, secret, algorithms=["HS256"], options={"require": ["exp", "sub", "room"]}
        )
    except jwt.PyJWTError as exc:
        raise AuthError("Invalid or expired token.") from exc
    guest_id, room = claims["sub"], claims["room"]
    if not (isinstance(guest_id, str) and guest_id.strip() and isinstance(room, str) and room.strip()):
        raise AuthError("Token has no guest identity.")
    return Identity(guest_id=guest_id.strip().upper(), room=room.strip())


def identity_from_headers(headers: Mapping[str, str], secret: str) -> Identity:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthError("Missing bearer token.")
    return verify_token(token.strip(), secret)


def claims_match(identity: Identity, requested_room: str | None, requested_guest_id: str | None) -> bool:
    """True if what the guest *asked about* is their own booking.

    `requested_*` values come from the model (i.e. from what the guest typed) and are only claims.
    They are compared with the identity in the signed token and never replace it.
    """
    room, guest_id = (requested_room or "").strip(), (requested_guest_id or "").strip()
    if room and room != identity.room:
        return False
    if guest_id and guest_id.upper() != identity.guest_id:
        return False
    return True
