"""OpenAI-compatible mock LLM endpoint for Provider Registry + MCP tests.

No network, no real API keys. It returns a deterministic chat completion, or a
scripted tool_call when tools are supplied, so Agno agents can complete a full
tool loop against Agno's OpenAILike / DeepSeek (base_url override) adapters.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass
class MockLLMState:
    reply_text: str = "pong"
    tool_call_name: str | None = None
    tool_call_arguments: dict[str, Any] = field(default_factory=lambda: {"query": "invoice"})
    fail_status: int | None = None
    fail_message: str = "mock upstream failure"
    requests: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        with self.lock:
            self.reply_text = "pong"
            self.tool_call_name = None
            self.tool_call_arguments = {"query": "invoice"}
            self.fail_status = None
            self.fail_message = "mock upstream failure"
            self.requests.clear()


class _MockLLMHandler(BaseHTTPRequestHandler):
    server_version = "MockLLM/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def state(self) -> MockLLMState:
        return self.server.state  # type: ignore[attr-defined]

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") in {"/v1/models", "/models"}:
            self._send_json(
                200,
                {"object": "list", "data": [{"id": "mock-model", "object": "model"}]},
            )
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") not in {"/v1/chat/completions", "/chat/completions"}:
            self._send_json(404, {"error": {"message": f"unknown path {self.path}"}})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json(400, {"error": {"message": "invalid json"}})
            return

        state = self.state
        messages = payload.get("messages", [])
        tools = payload.get("tools") or []
        auth = self.headers.get("Authorization", "")
        record = {
            "path": self.path,
            "model": payload.get("model"),
            "message_roles": [m.get("role") for m in messages],
            "tool_names": [
                (t.get("function") or {}).get("name") for t in tools if isinstance(t, dict)
            ],
            "has_auth_header": auth.startswith("Bearer "),
        }
        with state.lock:
            state.requests.append(record)
            fail_status = state.fail_status
            fail_message = state.fail_message
            reply_text = state.reply_text
            scripted_tool = state.tool_call_name
            scripted_args = dict(state.tool_call_arguments)

        if fail_status is not None:
            self._send_json(
                fail_status,
                {"error": {"message": fail_message, "type": "mock_error", "code": "mock_error"}},
            )
            return

        created = int(time.time())
        model_name = payload.get("model") or "mock-model"
        has_tool_result = any(m.get("role") == "tool" for m in messages)

        if tools and scripted_tool and not has_tool_result:
            available = [(t.get("function") or {}).get("name") for t in tools if isinstance(t, dict)]
            chosen = scripted_tool if scripted_tool in available else available[0]
            tool_call = {
                "id": "call_mock_1",
                "type": "function",
                "function": {"name": chosen, "arguments": json.dumps(scripted_args)},
            }
            self._send_json(
                200,
                {
                    "id": "chatcmpl-mock-1",
                    "object": "chat.completion",
                    "created": created,
                    "model": model_name,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": None, "tool_calls": [tool_call]},
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
                },
            )
            return

        self._send_json(
            200,
            {
                "id": "chatcmpl-mock-2",
                "object": "chat.completion",
                "created": created,
                "model": model_name,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": reply_text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
        )


class MockLLMServer:
    def __init__(self) -> None:
        self.state = MockLLMState()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MockLLMHandler)
        self.httpd.state = self.state  # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/v1"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> "MockLLMServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> "MockLLMServer":
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop()
