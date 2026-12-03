"""Small helpers shared by test modules."""

from __future__ import annotations

import json

from langchain_core.messages import ToolMessage

from concierge.demo_models import ai, tool_call


def last_tool_json(messages) -> dict:
    """Parse the JSON result of the most recent tool message in a conversation."""
    from concierge.service import content_as_text

    message = next(m for m in reversed(messages) if isinstance(m, ToolMessage))
    return json.loads(content_as_text(message.content))


def call_then_answer(name: str, args: dict | None = None, answer: str = "OK"):
    """Policy: make one tool call, then reply with `answer` once the result is back."""

    def policy(messages):
        if isinstance(messages[-1], ToolMessage):
            return ai(answer)
        return ai("", tool_call(name, args))

    return policy


def say(text: str):
    """Policy: always reply with plain text and never call a tool."""
    return lambda messages: ai(text)


def call_tool(hostel, identity, name: str, args: dict | None = None, token: str | None = None):
    """Call an MCP tool directly as `identity`; returns the raw MCP result (bypasses the agent)."""
    import asyncio

    from concierge.mcp_client import SERVER_NAME, _client

    client = _client(hostel.settings.mcp_url, hostel.settings.mcp_secret, identity)

    async def go():
        async with client.session(SERVER_NAME) as session:
            return await session.call_tool(name, args or {})

    return asyncio.run(go())


def tool_json(raw) -> dict:
    return json.loads("".join(block.text for block in raw.content))
