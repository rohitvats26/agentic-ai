"""Builds the concierge agent with LangChain's create_agent (a LangGraph loop under the hood)."""

from __future__ import annotations

from langchain.agents import create_agent
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver

from concierge.config import Settings
from concierge.context import HostelContext
from concierge.mcp_client import read_my_booking
from concierge.models import build_chat_model
from concierge.providers import ConfigurationError  # noqa: F401  (re-exported)
from concierge.middleware import ApprovalGate, ToolIterationLimitMiddleware, tool_error_content
from concierge.prompts import build_system_prompt
from langchain.agents.middleware import ToolErrorMiddleware


def check_approval_config(tools: list[BaseTool], approval_tools: frozenset[str]) -> None:
    """Fail fast on an unsafe config: every write tool must need approval, and names must exist.

    A tool is a write tool unless the MCP server marks it readOnlyHint=true.
    """
    by_name = {t.name: t for t in tools}
    unknown = sorted(approval_tools - by_name.keys())
    if unknown:
        raise ConfigurationError(f"HOSTEL_APPROVAL_TOOLS names tools the MCP server does not offer: {unknown}")
    ungated_writes = sorted(
        t.name
        for t in tools
        if not (t.metadata or {}).get("readOnlyHint", False) and t.name not in approval_tools
    )
    if ungated_writes:
        raise ConfigurationError(
            f"These tools can change data but do not require approval: {ungated_writes}. "
            "Add them to HOSTEL_APPROVAL_TOOLS."
        )


def build_agent(
    settings: Settings,
    tools: list[BaseTool],
    *,
    model=None,
    checkpointer=None,
):
    """Create the agent. `model` can be injected for offline tests; otherwise the configured provider is used."""
    check_approval_config(tools, settings.approval_tools)
    chat_model = model or build_chat_model(settings)

    def read_booking(context: HostelContext):
        return read_my_booking(settings.mcp_url, settings.mcp_secret, context)

    middleware = [
        ToolErrorMiddleware(on_error=tool_error_content),
        ApprovalGate(settings.approval_tools, read_booking, settings.current_date),
        # Listed last, so its after_model check runs first: an over-limit tool round is cut off
        # before the approval gate can ask the guest about it.
        ToolIterationLimitMiddleware(settings.max_tool_iterations),
    ]
    return create_agent(
        model=chat_model,
        tools=tools,
        system_prompt=build_system_prompt(settings.current_date().isoformat()),
        middleware=middleware,
        context_schema=HostelContext,
        checkpointer=checkpointer or InMemorySaver(),  # short-term memory, keyed by thread_id
    )
