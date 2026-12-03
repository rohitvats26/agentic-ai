"""Runs chat turns against the agent and turns every outcome into a plain TurnResult.

This is the only layer the UI talks to. It never lets an exception escape a turn:
model/API failures, MCP outages and missing context all come back as `TurnResult.error`.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import anthropic
import groq
import httpx
import openai
from google.genai import errors as genai_errors
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from concierge.context import HostelContext
from concierge.mcp_client import McpCallError, MissingContextError, describe_failure
from concierge.middleware import LIMIT_REACHED_FLAG
from concierge.providers import PROVIDERS

logger = logging.getLogger(__name__)

FALLBACK_ANSWER = "I couldn't complete that request. Please try again."
AWAITING_APPROVAL = "Please review the proposed action below. Nothing changes until you approve it."


@dataclass(frozen=True)
class ToolEvent:
    """One tool call the agent made, with what came back."""

    name: str
    args: dict[str, Any]
    result: str = ""
    status: str = "pending"  # success | error | pending
    outcome: str = ""  # outcome field from the tool's JSON result, if any


@dataclass(frozen=True)
class PendingApproval:
    """An action the agent proposed that is waiting for the guest's decision."""

    tool: str
    args: dict[str, Any]
    description: str


@dataclass
class TurnResult:
    answer: str = ""
    pending: list[PendingApproval] = field(default_factory=list)
    events: list[ToolEvent] = field(default_factory=list)
    limit_reached: bool = False
    error: str | None = None


def content_as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(part["text"]) if isinstance(part, dict) and part.get("type") == "text" else
            part if isinstance(part, str) else ""
            for part in content
        ]
        text = "\n".join(p for p in parts if p)
        return text or json.dumps(content, ensure_ascii=False, default=str)
    return str(content)


def _outcome_of(text: str) -> str:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return ""
    return str(value.get("outcome", "")) if isinstance(value, dict) else ""


def extract_events(messages: list) -> list[ToolEvent]:
    """Pair each tool call of the current request with its result, in order."""
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    turn = messages[last_human + 1 :]
    results = {m.tool_call_id: m for m in turn if isinstance(m, ToolMessage)}
    events: list[ToolEvent] = []
    for message in turn:
        if not isinstance(message, AIMessage):
            continue
        for call in message.tool_calls:
            reply = results.get(call["id"])
            text = content_as_text(reply.content) if reply else ""
            events.append(
                ToolEvent(
                    name=call["name"],
                    args=dict(call["args"]),
                    result=text,
                    status=("pending" if reply is None else "error" if reply.status == "error" else "success"),
                    outcome=_outcome_of(text),
                )
            )
    return events


def _causes(exc: BaseException):
    """The exception and everything it was raised from (provider clients wrap API errors)."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


# Every provider SDK has its own exception types, but each carries an HTTP status code.
_STATUS_ERRORS = (openai.APIStatusError, anthropic.APIStatusError, groq.APIStatusError)
_CONNECTION_ERRORS = (
    openai.APIConnectionError, anthropic.APIConnectionError, groq.APIConnectionError,  # include timeouts
    httpx.TransportError, ConnectionError, TimeoutError,
)


def _status_of(cause: BaseException) -> int | None:
    if isinstance(cause, _STATUS_ERRORS):
        return cause.status_code
    if isinstance(cause, genai_errors.APIError):
        return cause.code
    return None


def friendly_model_error(exc: Exception, key_env: str = "the API key setting", model_env: str = "LLM_MODEL") -> str:
    """One guest-safe line for a failed model/API call (details go to the log)."""
    for cause in _causes(exc):
        code = _status_of(cause)
        if code is not None:
            text = str(cause).lower()
            if code in (401, 403) or (code == 400 and "api key" in text):
                return f"The AI model rejected the API key. Please check {key_env} and try again."
            if code in (402, 429):
                return "The AI model is busy or the quota is used up. Please try again in a moment."
            if code == 404:
                return f"The configured AI model was not found. Please check {model_env}."
            if code >= 500:
                return "The AI model is temporarily unavailable. Please try again in a moment."
            return f"The AI model returned an error (HTTP {code}). Please try again."
        if isinstance(cause, _CONNECTION_ERRORS):
            return "I couldn't reach the AI model. Please check the connection and try again."
    return "Something went wrong while I was working on that. Nothing was changed; please try again."


class ConciergeService:
    """Conversation turns for one logged-in guest."""

    def __init__(self, agent: Any, context: HostelContext, settings: Any = None) -> None:
        self.agent = agent
        self.context = context
        # Names used in error messages so they point at the setting that actually matters.
        self.key_env = PROVIDERS[settings.provider].key_envs[0] if settings else "the API key setting"
        self.model_env = "LLM_MODEL"

    # -- conversation
    @staticmethod
    def new_thread() -> str:
        """A new thread_id means a fresh short-term memory (used for Clear / reset)."""
        return uuid.uuid4().hex

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    def send(self, thread_id: str, text: str) -> TurnResult:
        if not self.context or not self.context.guest_id or not self.context.room:
            return TurnResult(error="No logged-in guest session, so I can't help yet. Please sign in.")
        if self.pending(thread_id):
            return TurnResult(error="Please approve or reject the pending action first.")
        return self._run(
            thread_id, {"messages": [HumanMessage(content=text)]}
        )

    def pending(self, thread_id: str) -> list[PendingApproval]:
        try:
            state = self.agent.get_state(self._config(thread_id))
        except Exception:  # an unknown thread simply has nothing pending
            return []
        approvals: list[PendingApproval] = []
        for interrupt in state.interrupts:
            for request in interrupt.value.get("action_requests", []):
                approvals.append(
                    PendingApproval(request["name"], dict(request["args"]), request.get("description", ""))
                )
        return approvals

    def decide(self, thread_id: str, approve: bool, reason: str = "") -> TurnResult:
        """Resume a paused run with the guest's decision. Only approve=True lets the tool run."""
        pending = self.pending(thread_id)
        if not pending:
            return TurnResult(error="There is no pending action to approve or reject.")
        decision: dict[str, Any] = (
            {"type": "approve"}
            if approve
            else {"type": "reject", "message": reason or "The guest rejected this action."}
        )
        return self._run(thread_id, Command(resume={"decisions": [decision for _ in pending]}))

    # -- internals
    def _run(self, thread_id: str, payload: Any) -> TurnResult:
        try:
            result = self.agent.invoke(payload, config=self._config(thread_id), context=self.context)
        except MissingContextError as exc:
            return TurnResult(error=str(exc))
        except McpCallError as exc:
            logger.exception("MCP failure during turn")
            return TurnResult(error=str(exc))
        except Exception as exc:
            logger.exception("Agent turn failed: %s", describe_failure(exc))
            return TurnResult(error=friendly_model_error(exc, self.key_env, self.model_env))
        return self._to_turn_result(thread_id, result)

    def _to_turn_result(self, thread_id: str, result: dict[str, Any]) -> TurnResult:
        messages = list(result["messages"])
        events = extract_events(messages)
        pending = self.pending(thread_id)
        if pending:
            return TurnResult(answer=AWAITING_APPROVAL, pending=pending, events=events)
        final = messages[-1] if messages else None
        if isinstance(final, AIMessage) and not final.tool_calls:
            limit = bool(final.additional_kwargs.get(LIMIT_REACHED_FLAG))
            return TurnResult(
                answer=content_as_text(final.content) or FALLBACK_ANSWER, events=events, limit_reached=limit
            )
        return TurnResult(answer=FALLBACK_ANSWER, events=events)

