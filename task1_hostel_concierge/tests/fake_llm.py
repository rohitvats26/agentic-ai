"""One local server that speaks the real wire protocols of OpenAI, Groq, Anthropic and Gemini.

Tests script the model with a neutral `policy(turn)`; this module translates each provider's request into a
neutral `Turn` and each reply back into that provider's response format. That lets the REAL LangChain client for
each provider (built by `concierge.models.build_chat_model`) run through the whole agent, MCP server and approval
gate with no keys and no network. It is a test double: it shows the plumbing works, not how a real model reasons.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KINDS = ("openai", "groq", "anthropic", "gemini")


@dataclass
class Turn:
    """Protocol-neutral view of one model request."""

    system: str = ""
    user_texts: list[str] = field(default_factory=list)
    tool_results: list[str] = field(default_factory=list)  # every tool result sent so far
    last_is_tool_result: bool = False
    tool_names: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


Reply = "list[tuple] | tuple[int, str]"  # [("text", s) | ("call", name, args)] or (http_status, message)
Policy = Callable[[Turn], "list[tuple] | tuple[int, str]"]


def say(value: str) -> list[tuple]:
    return [("text", value)]


def invoke(name: str, args: dict | None = None) -> list[tuple]:
    return [("call", name, args or {})]


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(
        b.get("text", "") if isinstance(b, dict) and b.get("type") in ("text", "output_text") else
        _text_of(b.get("content", "")) if isinstance(b, dict) and b.get("type") == "tool_result" else
        (b if isinstance(b, str) else "")
        for b in (content or [])
    )


# ---------------------------------------------------------------- request parsers
def parse_openai(body: dict) -> Turn:
    turn = Turn(raw=body)
    for m in body.get("messages", []):
        role, text = m.get("role"), _text_of(m.get("content"))
        if role in ("system", "developer"):
            turn.system += text
        elif role == "user":
            turn.user_texts.append(text)
        elif role == "tool":
            turn.tool_results.append(text)
    msgs = body.get("messages", [])
    turn.last_is_tool_result = bool(msgs) and msgs[-1].get("role") == "tool"
    turn.tool_names = [t["function"]["name"] for t in body.get("tools", []) or []]
    return turn


def parse_anthropic(body: dict) -> Turn:
    turn = Turn(raw=body, system=_text_of(body.get("system", "")))
    for m in body.get("messages", []):
        blocks = m.get("content")
        blocks = [{"type": "text", "text": blocks}] if isinstance(blocks, str) else blocks
        for b in blocks:
            if b.get("type") == "tool_result":
                turn.tool_results.append(_text_of(b.get("content", "")))
        if m.get("role") == "user" and any(b.get("type") == "text" for b in blocks):
            turn.user_texts.append(_text_of([b for b in blocks if b.get("type") == "text"]))
    last = (body.get("messages") or [{}])[-1]
    last_blocks = last.get("content") if isinstance(last.get("content"), list) else []
    turn.last_is_tool_result = any(b.get("type") == "tool_result" for b in last_blocks)
    turn.tool_names = [t["name"] for t in body.get("tools", []) or []]
    return turn


def parse_gemini(body: dict) -> Turn:
    turn = Turn(raw=body)
    turn.system = "".join(p.get("text", "") for p in (body.get("systemInstruction") or {}).get("parts", []))
    contents = body.get("contents", [])
    for c in contents:
        for part in c.get("parts", []):
            if "functionResponse" in part:
                turn.tool_results.append(json.dumps(part["functionResponse"]))
            elif "text" in part and c.get("role") == "user":
                turn.user_texts.append(part["text"])
    last = (contents or [{}])[-1].get("parts", [])
    turn.last_is_tool_result = any("functionResponse" in p for p in last)
    turn.tool_names = [d["name"] for t in body.get("tools", []) or [] for d in t.get("functionDeclarations", [])]
    return turn


PARSERS = {"openai": parse_openai, "groq": parse_openai, "anthropic": parse_anthropic, "gemini": parse_gemini}


# ---------------------------------------------------------------- response builders
def build_openai(reply: list[tuple], body: dict, n: int) -> dict:
    texts = [r[1] for r in reply if r[0] == "text"]
    calls = [{"id": f"call_{n}_{i}", "type": "function", "function": {"name": r[1], "arguments": json.dumps(r[2])}}
             for i, r in enumerate(x for x in reply if x[0] == "call")]
    message: dict = {"role": "assistant", "content": "".join(texts) or None}
    if calls:
        message["tool_calls"] = calls
    return {"id": f"chatcmpl-{n}", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "fake"),
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if calls else "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


def build_anthropic(reply: list[tuple], body: dict, n: int) -> dict:
    content: list[dict] = []
    for i, r in enumerate(reply):
        content.append({"type": "text", "text": r[1]} if r[0] == "text"
                       else {"type": "tool_use", "id": f"toolu_{n}_{i}", "name": r[1], "input": r[2]})
    return {"id": f"msg_{n}", "type": "message", "role": "assistant", "model": body.get("model", "fake"), "content": content,
            "stop_reason": "tool_use" if any(r[0] == "call" for r in reply) else "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}


def build_gemini(reply: list[tuple], body: dict, n: int) -> dict:
    parts = [{"text": r[1]} if r[0] == "text" else {"functionCall": {"name": r[1], "args": r[2]}} for r in reply]
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP", "index": 0}],
            "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2}, "modelVersion": "fake"}


BUILDERS = {"openai": build_openai, "groq": build_openai, "anthropic": build_anthropic, "gemini": build_gemini}


def error_body(kind: str, status: int, message: str) -> dict:
    if kind == "anthropic":
        return {"type": "error", "error": {"type": "api_error", "message": message}}
    if kind == "gemini":
        return {"error": {"code": status, "message": message, "status": "ERROR"}}
    return {"error": {"message": message, "type": "error", "code": str(status)}}


class FakeProvider:
    def __init__(self, kind: str, policy: Policy) -> None:
        assert kind in KINDS
        self.kind, self.policy = kind, policy
        self.requests: list[dict] = []
        self.paths: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
                outer.requests.append(body)
                outer.paths.append(self.path)
                outcome = outer.policy(PARSERS[kind](body))
                if isinstance(outcome, tuple):
                    status, payload = outcome[0], error_body(kind, outcome[0], outcome[1])
                else:
                    status, payload = 200, BUILDERS[kind](outcome, body, len(outer.requests))
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        """What to give the client as base_url (OpenAI's SDK expects the /v1 prefix; the others add their own)."""
        return f"{self.url}/v1" if self.kind == "openai" else self.url

    def __enter__(self) -> "FakeProvider":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
