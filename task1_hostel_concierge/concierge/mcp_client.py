"""The agent's MCP client: discovers the server's tools and attaches the guest's identity to each call.

Tool names, descriptions and schemas all come from the server; nothing is redefined here.
Identity is supplied per call from the runtime context, never by the model.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, cast

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest, ToolCallInterceptor

from concierge.context import HostelContext
from hostel_core.identity import Identity, issue_token
from hostel_core.models import ToolResult

logger = logging.getLogger(__name__)

SERVER_NAME = "hostel"
READ_TOOL = "get_my_booking"
# Tool discovery is not a guest action, so it uses a placeholder identity that can list tools only.
DISCOVERY_IDENTITY = Identity(guest_id="TOOL-DISCOVERY", room="-")


class McpSetupError(RuntimeError):
    """The hostel MCP server is not configured or cannot be reached."""


class McpCallError(RuntimeError):
    """A call to the hostel MCP server failed (connection, protocol or server error)."""


class MissingContextError(RuntimeError):
    """A tool was about to run without a logged-in guest context."""


def _unwrap(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup):  # anyio wraps transport errors in a task group
        exc = exc.exceptions[0]
    return exc


def describe_failure(exc: BaseException) -> str:
    exc = _unwrap(exc)
    return f"{type(exc).__name__}: {exc}".splitlines()[0]


def _client(url: str, secret: str, identity: Identity, with_interceptor: bool = False) -> MultiServerMCPClient:
    connection = {
        "transport": "streamable_http",
        "url": url,
        "headers": {"Authorization": f"Bearer {issue_token(identity, secret)}"},
    }
    kwargs: dict[str, Any] = {}
    if with_interceptor:
        kwargs["tool_interceptors"] = [_act_as_signed_in_guest(secret)]
    return MultiServerMCPClient({SERVER_NAME: connection}, **kwargs)


def _act_as_signed_in_guest(secret: str) -> ToolCallInterceptor:
    """Interceptor: every tool call carries the application's guest identity, never a model-chosen one."""

    async def interceptor(request: MCPToolCallRequest, handler):
        runtime = cast("ToolRuntime[HostelContext] | None", request.runtime)
        context = getattr(runtime, "context", None)
        if context is None or not context.guest_id or not context.room:
            raise MissingContextError("No logged-in guest context is available for this tool call.")
        token = issue_token(Identity(context.guest_id, context.room), secret)
        return await handler(request.override(headers={"Authorization": f"Bearer {token}"}))

    return interceptor


def _allow_sync_calls(tool: BaseTool) -> BaseTool:
    """Adapter tools are async-only, but this app drives the agent synchronously."""
    if not isinstance(tool, StructuredTool) or tool.func or not tool.coroutine:
        return tool
    call = tool.coroutine

    # The parameter must be named `runtime` so LangGraph keeps injecting it.
    def run(runtime: ToolRuntime, **arguments: Any) -> Any:
        return asyncio.run(call(runtime=runtime, **arguments))

    tool.func = run
    return tool


def load_booking_tools(url: str, secret: str) -> list[BaseTool]:
    """Discover the server's tools. Raises McpSetupError with a readable reason on failure."""
    if not secret:
        raise McpSetupError("HOSTEL_MCP_SECRET is not set. It must match the MCP server's secret.")
    client = _client(url, secret, DISCOVERY_IDENTITY, with_interceptor=True)
    try:
        tools = asyncio.run(client.get_tools())
    except Exception as exc:
        raise McpSetupError(
            f"Cannot load tools from the hostel MCP server at {url} ({describe_failure(exc)}). "
            "Check that it is running (python -m hostel_mcp) and that HOSTEL_MCP_SECRET matches."
        ) from exc
    return [_allow_sync_calls(tool) for tool in tools]


def read_my_booking(url: str, secret: str, context: HostelContext) -> ToolResult:
    """Call the read-only tool as the logged-in guest (used by the booking panel and approval gate)."""
    if not context.guest_id or not context.room:
        raise MissingContextError("No logged-in guest context is available.")
    client = _client(url, secret, Identity(context.guest_id, context.room))

    async def fetch() -> ToolResult:
        async with client.session(SERVER_NAME) as session:
            result = await session.call_tool(READ_TOOL, {})
        text = "".join(block.text for block in result.content if getattr(block, "type", "") == "text")
        if result.isError:
            raise McpCallError(text or "The booking tool reported an error.")
        return ToolResult.model_validate_json(text)

    try:
        return asyncio.run(fetch())
    except McpCallError:
        raise
    except Exception as exc:
        raise McpCallError(f"Booking service unavailable ({describe_failure(exc)}).") from exc
