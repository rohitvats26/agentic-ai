"""FastMCP server exposing exactly two tools over streamable HTTP.

  * get_my_booking          - read-only, runs without approval
  * request_booking_action  - modifies data, the agent application gates it behind human approval

Identity is read from the signed bearer token on every request. The tools never take a guest id
or room as *identity*; the optional `requested_*` arguments are only a claim that is verified.
"""

from __future__ import annotations

from typing import Annotated

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from hostel_core.identity import AuthError, Identity, identity_from_headers
from hostel_mcp.config import ServerSettings
from hostel_mcp.repository import BookingRepository
from hostel_mcp.service import BookingService

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

REQUESTED_ROOM_DOC = (
    "Only set this if the guest names a room number in their message; pass it exactly as they "
    "said it. Leave empty to mean their own booking. Never invent or substitute a value."
)
REQUESTED_GUEST_DOC = (
    "Only set this if the guest names a guest ID in their message; pass it exactly as they said "
    "it. Leave empty otherwise. Never invent or substitute a value."
)


def create_server(settings: ServerSettings, repository: BookingRepository | None = None) -> FastMCP:
    repository = repository or BookingRepository(settings.data_path, settings.seed_path, settings.current_date())
    service = BookingService(repository, settings.current_date)
    mcp = FastMCP(
        "sunrise-hostel-bookings",
        host=settings.host,
        port=settings.port,
        stateless_http=True,
        json_response=True,
    )

    def identity(ctx: Context) -> Identity:
        request = ctx.request_context.request
        if request is None:
            raise ValueError("This server only accepts HTTP requests.")
        return identity_from_headers(dict(request.headers), settings.secret)

    @mcp.tool(annotations=READ_ONLY)
    def get_my_booking(
        ctx: Context,
        requested_room: Annotated[str | None, Field(description=REQUESTED_ROOM_DOC)] = None,
        requested_guest_id: Annotated[str | None, Field(description=REQUESTED_GUEST_DOC)] = None,
    ) -> dict[str, object]:
        """Get the signed-in guest's own booking: guest ID, name, room, check-in date, checkout date and status. Read-only. The guest is identified by the application, never by what they type; a request for any other room or guest is refused."""
        return service.get_my_booking(identity(ctx), requested_room, requested_guest_id).model_dump(mode="json")

    @mcp.tool(annotations=WRITE)
    def request_booking_action(
        ctx: Context,
        action: Annotated[str, Field(description="Either 'check_in' or 'check_out'.")],
        effective_date: Annotated[
            str | None,
            Field(description="Date as YYYY-MM-DD. Resolve words like 'tomorrow' first. Omit for today."),
        ] = None,
        effective_time: Annotated[
            str | None, Field(description="24-hour time as HH:MM, e.g. 07:00. Omit if not requested.")
        ] = None,
        requested_room: Annotated[str | None, Field(description=REQUESTED_ROOM_DOC)] = None,
        requested_guest_id: Annotated[str | None, Field(description=REQUESTED_GUEST_DOC)] = None,
    ) -> dict[str, object]:
        """Check the signed-in guest in or out and update their booking. Write action: the guest must approve before it runs, and the booking must allow it (a guest who has not arrived cannot check out; a checked-out guest cannot check in again). Acts only on the signed-in guest's own booking."""
        return service.request_booking_action(
            identity(ctx), action, effective_date, effective_time, requested_room, requested_guest_id
        ).model_dump(mode="json")

    return mcp


class JwtAuthMiddleware:
    """Rejects every HTTP request that lacks a valid signed identity before MCP handles it."""

    def __init__(self, app: ASGIApp, secret: str) -> None:
        self.app = app
        self.secret = secret

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            try:
                identity_from_headers(headers, self.secret)
            except AuthError as exc:
                response = JSONResponse(
                    {"error": str(exc)}, status_code=401, headers={"WWW-Authenticate": "Bearer"}
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app(settings: ServerSettings, repository: BookingRepository | None = None) -> ASGIApp:
    """ASGI app serving MCP at /mcp with a signed identity required on every request."""
    return JwtAuthMiddleware(create_server(settings, repository).streamable_http_app(), settings.secret)
