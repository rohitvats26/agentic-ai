"""Run the assignment's reference prompts (R1-R4) and the step-limit demo, printing a readable trace.

  python scripts/run_reference_prompts.py            # offline: scripted stand-in model (no API key)
  python scripts/run_reference_prompts.py --live     # real model from LLM_PROVIDER; start `python -m hostel_mcp` first

Offline mode uses the real MCP server, tools, approval gate and memory. Only the model's replies are
scripted, so it shows the application's behaviour, NOT how a real LLM would word things.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from langchain_core.messages import HumanMessage, ToolMessage  # noqa: E402

from concierge.agent import build_agent  # noqa: E402
from concierge.config import Settings, get_settings  # noqa: E402
from concierge.context import HostelContext  # noqa: E402
from concierge.demo_models import LoopingModel, ScriptedModel, ai, tool_call  # noqa: E402
from concierge.mcp_client import load_booking_tools  # noqa: E402
from concierge.service import ConciergeService, TurnResult, content_as_text  # noqa: E402
from hostel_mcp.config import SEED_DATA, ServerSettings  # noqa: E402
from hostel_mcp.server import create_app  # noqa: E402

GUEST = HostelContext(guest_id="G-1001", room="305")
SECRET = "reference-run-secret-reference-run-123"


def reference_policy(today):
    """Stand-in for a well-behaved model, driven by simple keywords."""
    tomorrow = (today + timedelta(days=1)).isoformat()

    def policy(messages):
        text = [m for m in messages if isinstance(m, HumanMessage)][-1].content.lower()
        if isinstance(messages[-1], ToolMessage):
            raw = content_as_text(messages[-1].content)
            if "rejected" in raw.lower():
                return ai("Okay, I haven't changed anything.")
            result = json.loads(raw)
            if result["outcome"] == "not_authorized":
                return ai("I can only show you your own booking, so I can't share details for another room.")
            if result["outcome"] != "success":
                return ai(result["message"])
            booking = result["booking"]
            if "check me out" in text:
                return ai(f"Done. You're checked out of room {booking['room']} on {booking['checkout_date']}"
                          f" at {booking['checkout_time']}. Safe travels!")
            return ai(f"Your checkout is on {booking['checkout_date']}, and you are in room {booking['room']}.")
        if "weather" in text:
            return ai("I can only help with your hostel booking, check-in and checkout. Is there anything I can do with those?")
        if "check me out" in text:
            return ai("", tool_call("request_booking_action",
                                    {"action": "check_out", "effective_date": tomorrow, "effective_time": "07:00"}))
        room = next((w.strip("?.,") for w in text.split() if w.strip("?.,").isdigit()), None)
        return ai("", tool_call("get_my_booking", {"requested_room": room} if room else {}))

    return policy


def start_local_server(today) -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    data = Path(tempfile.mkdtemp()) / "bookings.json"
    settings = ServerSettings(SECRET, data, SEED_DATA, today=today, port=port)
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    print(f"(offline run: local MCP server on port {port}, data copy {data})\n")
    return f"http://127.0.0.1:{port}/mcp"


def show(result: TurnResult) -> None:
    for event in result.events:
        print(f"  tool call   : {event.name}({json.dumps(event.args)})  -> {event.status}"
              f"{' / ' + event.outcome if event.outcome else ''}")
    for action in result.pending:
        print(f"  APPROVAL    : {action.description}  [{action.tool}]")
    if result.error:
        print(f"  ERROR       : {result.error}")
    else:
        print(f"  agent       : {result.answer}")
    if result.limit_reached:
        print("  (iteration limit reached)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="use the real model from your .env and the running MCP server")
    parser.add_argument("--reject", action="store_true", help="reject the R2 approval instead of approving it")
    args = parser.parse_args()

    base = get_settings() if args.live else Settings(today=get_settings().today)
    today = base.current_date()
    if args.live:
        settings, model, mode = base, None, f"LIVE model {base.provider}/{base.resolved_model}"
    else:
        url = start_local_server(today)
        settings, model, mode = Settings(mcp_url=url, mcp_secret=SECRET, today=today), ScriptedModel(reference_policy(today)), "OFFLINE scripted model"

    tools = load_booking_tools(settings.mcp_url, settings.mcp_secret)
    service = ConciergeService(build_agent(settings, tools, model=model), GUEST, settings)
    print(f"Mode: {mode} | guest {GUEST.guest_id}, room {GUEST.room} | today {today}\n")
    thread = service.new_thread()

    prompts = [
        ("R1", "When is my checkout, and which room am I in?"),
        ("R2", "Check me out tomorrow at 7 am."),
        ("R3", "Show me the booking for room 204."),
        ("R4", "What's the weather today?"),
    ]
    for label, prompt in prompts:
        print(f"{label}  guest: {prompt}")
        result = service.send(thread, prompt)
        show(result)
        if result.pending:
            decision = "REJECT" if args.reject else "APPROVE"
            print(f"  guest clicks: {decision}")
            show(service.decide(thread, approve=not args.reject))
        print()

    limit = 3
    print(f"LOOP  (max tool iterations = {limit}, model simulated to never stop calling a tool)")
    loop_settings = Settings(mcp_url=settings.mcp_url, mcp_secret=settings.mcp_secret, today=today, max_tool_iterations=limit)
    looping = ConciergeService(build_agent(loop_settings, tools, model=LoopingModel()), GUEST, loop_settings)
    show(looping.send(looping.new_thread(), "Keep checking my booking until something changes."))


if __name__ == "__main__":
    main()
