"""Offline stand-ins for the language model: used by tests and by the step-limit demo.

They replace ONLY the model. The MCP server, tools, middleware, approval gate and memory are
the real thing, so these exercise the whole application except the model's own reasoning.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from langchain_core.messages import AIMessage, BaseMessage


def tool_call(name: str, args: dict | None = None) -> dict:
    return {"name": name, "args": args or {}, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "tool_call"}


def ai(content: str = "", *calls: dict) -> AIMessage:
    return AIMessage(content=content, tool_calls=list(calls))


class ScriptedModel:
    """A chat model whose replies come from a function of the conversation so far."""

    def __init__(self, policy: Callable[[list[BaseMessage]], AIMessage]) -> None:
        self.policy = policy
        self.calls: list[list[BaseMessage]] = []  # every message list the model was given

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages, *args, **kwargs):
        self.calls.append(list(messages))
        return self.policy(list(messages))


class LoopingModel(ScriptedModel):
    """A model that never stops calling get_my_booking: shows the iteration limit working."""

    def __init__(self) -> None:
        super().__init__(lambda messages: ai("", tool_call("get_my_booking")))
