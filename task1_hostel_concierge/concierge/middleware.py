"""Agent guardrails, all enforced in application code (not in the system prompt).

  * tool_error_content      - turns any tool / MCP failure into a message the model can relay
  * ToolIterationLimitMiddleware - stops the agent loop after N tool rounds per request
  * ApprovalGate            - validates a booking change, then pauses for the guest's approval

Hook order: `after_model` hooks run starting from the LAST middleware in the list, so the
iteration limit (listed last) is checked first, then the approval gate.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    HumanInTheLoopMiddleware,
    ToolCallRequest,
    hook_config,
)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from concierge.context import HostelContext
from concierge.mcp_client import McpCallError, describe_failure
from hostel_core.identity import Identity, claims_match
from hostel_core.models import Booking, ToolResult
from hostel_core.rules import Validation, describe_proposal, validate_action

logger = logging.getLogger(__name__)

LIMIT_REACHED_FLAG = "limit_reached"
LIMIT_MESSAGE = (
    "I stopped because I reached my limit of {limit} tool steps for a single request, "
    "so I couldn't finish. Nothing further was done. Please try a simpler request."
)
BOOKING_ACTION_TOOL = "request_booking_action"  # the tool whose arguments the booking rules understand
ONE_ACTION_ONLY = (
    "Not executed: only one booking change can be handled per request. "
    "Ask the guest what they want to do next."
)


# --------------------------------------------------------------------------- tool failures


def tool_error_content(exc: Exception, request: ToolCallRequest) -> str:
    """Message returned to the model when a tool raises; the run continues instead of crashing."""
    name = request.tool_call["name"]
    logger.warning("Tool %s failed: %s", name, describe_failure(exc))
    return (
        f"The tool '{name}' failed ({type(exc).__name__}), so its result is unknown. "
        "Do not claim the request succeeded. Apologise briefly and suggest the guest try again "
        "shortly or visit the front desk."
    )


# --------------------------------------------------------------------------- iteration limit


def _current_request(messages: list) -> list:
    """Messages produced since the guest's latest message."""
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    return messages[last_human + 1 :]


class ToolIterationLimitMiddleware(AgentMiddleware):
    """Stops the loop when the model asks for more than `max_iterations` rounds of tool calls.

    One iteration = one model reply that requests tools. The model may always make a final
    reply after its last allowed round; only an extra *tool* round is cut off. The cut-off
    reply is replaced by a clear message flagged so the UI can show it as a limit event.
    """

    def __init__(self, max_iterations: int) -> None:
        super().__init__()
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        self.max_iterations = max_iterations

    @hook_config(can_jump_to=["end"])
    def after_model(self, state: AgentState, runtime: Any) -> dict[str, Any] | None:
        messages = list(state["messages"])
        last = messages[-1] if messages else None
        if not isinstance(last, AIMessage) or not last.tool_calls:
            return None
        rounds = sum(1 for m in _current_request(messages) if isinstance(m, AIMessage) and m.tool_calls)
        if rounds <= self.max_iterations:
            return None
        logger.warning("Tool iteration limit (%d) reached", self.max_iterations)
        stopped = last.model_copy(
            update={
                "content": LIMIT_MESSAGE.format(limit=self.max_iterations),
                "tool_calls": [],
                "additional_kwargs": {**last.additional_kwargs, LIMIT_REACHED_FLAG: True},
            }
        )
        return {"messages": [stopped], "jump_to": "end"}


# --------------------------------------------------------------------------- approval gate


ReadBooking = Callable[[HostelContext], ToolResult]


def _refusal(outcome: str, message: str, booking: Booking | None = None) -> str:
    """A refusal shaped exactly like the MCP tool's own result, so the model reads one format."""
    return ToolResult(outcome=outcome, message=message, booking=booking).model_dump_json(indent=2)


class ApprovalGate(HumanInTheLoopMiddleware):
    """Human approval for the configured tools, with validation *before* the guest is asked.

    For each call to a gated tool the gate:
      1. refuses it without asking if it targets another guest/room (authorization),
      2. refuses it without asking if the booking state cannot allow it (validation),
      3. otherwise pauses the run (a LangGraph interrupt) until the guest approves or rejects.

    Only an explicit approval lets the tool node run; a rejection never reaches the tool.
    The MCP server repeats the same checks at execution time, so even a skipped gate cannot
    change data that the rules forbid.
    """

    def __init__(
        self,
        approval_tools: frozenset[str],
        read_booking: ReadBooking,
        today: Callable[[], Any],
    ) -> None:
        super().__init__(
            interrupt_on={
                name: {
                    "allowed_decisions": ["approve", "reject"],
                    "description": self._describe,
                }
                for name in sorted(approval_tools)
            }
        )
        self._read_booking = read_booking
        self._today = today
        self._proposals: dict[str, str] = {}

    # -- proposal text shown on the approval card
    def _describe(self, tool_call: dict, state: Any, runtime: Any) -> str:
        proposal = self._proposals.get(tool_call.get("id", ""))
        if proposal:
            return proposal
        args = tool_call.get("args", {})
        return f"{args.get('action', 'Change booking')} {args.get('effective_date') or ''} {args.get('effective_time') or ''}".strip()

    # -- pre-approval checks
    def _precheck(self, tool_call: dict, context: HostelContext | None) -> str | None:
        """Return a refusal (as tool-result JSON) or None if the call may be put to the guest."""
        if context is None or not context.guest_id or not context.room:
            return _refusal("error", "No logged-in guest context is available, so nothing was changed.")
        args = tool_call.get("args", {})
        identity = Identity(context.guest_id, context.room)
        if not claims_match(identity, args.get("requested_room"), args.get("requested_guest_id")):
            return _refusal(
                "not_authorized",
                "I can only show and change your own booking. I can't access another guest's "
                "or another room's details.",
            )
        if tool_call["name"] != BOOKING_ACTION_TOOL:
            return None  # another gated tool: authorization above is enough; the guest still approves
        try:
            current = self._read_booking(context)
        except McpCallError as exc:
            logger.warning("Pre-approval booking read failed: %s", exc)
            return _refusal("error", "The booking service is unavailable right now, so nothing was changed.")
        if current.outcome != "success" or current.booking is None:
            return _refusal(current.outcome, current.message)
        validation: Validation = validate_action(
            current.booking,
            args.get("action"),
            (args.get("effective_date") or "").strip() or None,
            (args.get("effective_time") or "").strip() or None,
            self._today(),
        )
        if not validation.ok:
            return _refusal(validation.outcome, validation.message, current.booking)
        self._proposals[tool_call["id"]] = describe_proposal(current.booking, validation)
        return None

    def _action_already_succeeded(self, request_messages: list) -> bool:
        """True if a gated tool already ran successfully earlier in this request."""
        gated_ids = {
            tc["id"]
            for m in request_messages
            if isinstance(m, AIMessage)
            for tc in m.tool_calls
            if tc["name"] in self.interrupt_on
        }
        return any(
            isinstance(m, ToolMessage) and m.tool_call_id in gated_ids and m.status != "error"
            for m in request_messages
        )

    def after_model(self, state: AgentState, runtime: Any) -> dict[str, Any] | None:
        messages = list(state["messages"])
        last = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        if last is None or not last.tool_calls:
            return None
        gated = [tc for tc in last.tool_calls if tc["name"] in self.interrupt_on]
        if not gated:
            return super().after_model(state, runtime)

        already_changed = self._action_already_succeeded(_current_request(messages))
        refusals: dict[str, str] = {}
        for index, tool_call in enumerate(gated):
            if already_changed or index > 0:
                refusals[tool_call["id"]] = ONE_ACTION_ONLY
            elif (refusal := self._precheck(tool_call, getattr(runtime, "context", None))) is not None:
                refusals[tool_call["id"]] = refusal

        if not refusals:
            return super().after_model(state, runtime)  # all valid: ask the guest

        # Something was refused: answer every gated call here so none runs and none asks.
        return {
            "messages": [
                ToolMessage(
                    content=refusals.get(tc["id"], ONE_ACTION_ONLY),
                    name=tc["name"],
                    tool_call_id=tc["id"],
                    status="error",
                )
                for tc in gated
            ]
        }
