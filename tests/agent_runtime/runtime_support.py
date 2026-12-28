"""Offline test support for app.agent_runtime (scripted OpenAI-compatible server).

No real network: all requests go to a loopback HTTP server. The server can
script one or more tool calls followed by a final text reply (or structured
JSON text), and can fail with an arbitrary status/message to exercise error
redaction.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.domain.models import AgentDefinition, Owner, Project, ProviderConfig
from app.domain.workspace import create_project, ensure_owner


@dataclass
class MockLLMState:
    reply_text: str = "pong"
    # Optional distinct final text when tools are exposed (Milo chat turn);
    # keeps the structured triage call (tools=[]) on reply_text.
    chat_reply_text: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    fail_status: int | None = None
    fail_message: str = "mock upstream failure"
    chat_fail_status: int | None = None
    chat_fail_message: str = "mock chat upstream failure"
    requests: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        with self.lock:
            self.reply_text = "pong"
            self.chat_reply_text = None
            self.tool_calls = []
            self.fail_status = None
            self.fail_message = "mock upstream failure"
            self.chat_fail_status = None
            self.chat_fail_message = "mock chat upstream failure"
            self.requests.clear()

    def script_tool(self, name: str, arguments: dict[str, Any]) -> None:
        with self.lock:
            self.tool_calls.append({"name": name, "arguments": arguments})


class _Handler(BaseHTTPRequestHandler):
    server_version = "MockLLM/1.0"

    def log_message(self, format: str, *args: Any) -> None:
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

    def do_GET(self) -> None:
        if self.path.rstrip("/") in {"/v1/models", "/models"}:
            self._send_json(
                200, {"object": "list", "data": [{"id": "mock-model", "object": "model"}]}
            )
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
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
        stream = bool(payload.get("stream"))
        auth = self.headers.get("Authorization", "")
        record = {
            "path": self.path,
            "model": payload.get("model"),
            "message_roles": [m.get("role") for m in messages],
            "tool_names": [
                (t.get("function") or {}).get("name") for t in tools if isinstance(t, dict)
            ],
            "has_auth_header": auth.startswith("Bearer "),
            "headers": {key.lower(): value for key, value in self.headers.items()},
            "stream": stream,
        }
        with state.lock:
            state.requests.append(record)
            fail_status = state.fail_status
            fail_message = state.fail_message
            reply_text = state.reply_text
            chat_reply_text = state.chat_reply_text
            chat_fail_status = state.chat_fail_status
            chat_fail_message = state.chat_fail_message
            scripted = list(state.tool_calls)

        if tools and chat_fail_status is not None:
            self._send_json(
                chat_fail_status,
                {
                    "error": {
                        "message": chat_fail_message,
                        "type": "mock_error",
                        "code": "mock_error",
                    }
                },
            )
            return
        if tools and chat_reply_text is not None:
            reply_text = chat_reply_text

        if fail_status is not None:
            self._send_json(
                fail_status,
                {
                    "error": {
                        "message": fail_message,
                        "type": "mock_error",
                        "code": "mock_error",
                    }
                },
            )
            return

        created = int(time.time())
        model_name = payload.get("model") or "mock-model"
        assistant_tool_turns = sum(
            1
            for message in messages
            if message.get("role") == "assistant" and message.get("tool_calls")
        )
        available = [
            (t.get("function") or {}).get("name") for t in tools if isinstance(t, dict)
        ]
        if tools and assistant_tool_turns < len(scripted):
            turn = scripted[assistant_tool_turns]
            chosen = turn["name"] if turn["name"] in available else available[0]
            tool_call = {
                "id": f"call_mock_{assistant_tool_turns + 1}",
                "type": "function",
                "function": {
                    "name": chosen,
                    "arguments": json.dumps(turn.get("arguments") or {}),
                },
            }
            response_id = f"chatcmpl-mock-{assistant_tool_turns + 1}"
            if stream:
                self._send_stream(
                    response_id=response_id,
                    created=created,
                    model=model_name,
                    tool_call=tool_call,
                    usage={"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
                )
                return
            self._send_json(
                200,
                {
                    "id": response_id,
                    "object": "chat.completion",
                    "created": created,
                    "model": model_name,
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [tool_call],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
                },
            )
            return

        if stream:
            self._send_stream(
                response_id="chatcmpl-mock-final",
                created=created,
                model=model_name,
                text=reply_text,
                usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            )
            return
        self._send_json(
            200,
            {
                "id": "chatcmpl-mock-final",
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

    def _send_stream(
        self,
        *,
        response_id: str,
        created: int,
        model: str,
        text: str | None = None,
        tool_call: dict[str, Any] | None = None,
        usage: dict[str, int] | None = None,
    ) -> None:
        chunks: list[dict[str, Any]] = []

        def chunk(delta: dict[str, Any], finish_reason: str | None = None) -> dict[str, Any]:
            return {
                "id": response_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
            }

        if tool_call is not None:
            chunks.append(chunk({"role": "assistant", "content": None}))
            chunks.append(
                chunk(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": tool_call["id"],
                                "type": "function",
                                "function": {
                                    "name": tool_call["function"]["name"],
                                    "arguments": tool_call["function"]["arguments"],
                                },
                            }
                        ]
                    }
                )
            )
            chunks.append(chunk({}, "tool_calls"))
        else:
            chunks.append(chunk({"role": "assistant", "content": ""}))
            if text:
                # Emit a few deltas so streaming paths see incremental chunks.
                step = max(1, len(text) // 3)
                for start in range(0, len(text), step):
                    chunks.append(chunk({"content": text[start : start + step]}))
            chunks.append(chunk({}, "stop"))
        if usage is not None:
            chunks.append(
                {
                    "id": response_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [],
                    "usage": usage,
                }
            )
        body = "".join(f"data: {json.dumps(item)}\n\n" for item in chunks)
        body += "data: [DONE]\n\n"
        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


class MockLLMServer:
    def __init__(self) -> None:
        self.state = MockLLMState()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.state = self.state  # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/v1"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> MockLLMServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> MockLLMServer:
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop()


def make_owner_and_project(
    session: Session,
    *,
    owner_token_hash: str = "owner_hash_test",
    project_name: str = "Test Project",
) -> tuple[Owner, Project]:
    owner, _created = ensure_owner(session, owner_token_hash)
    project = create_project(
        session,
        owner_token_hash,
        name=project_name,
        description="",
        priority="P1",
        tags=[],
    )
    session.flush()
    return owner, project


def configure_system_provider(
    session: Session,
    *,
    base_url: str,
    adapter: str = "openai_like",
    model: str = "mock-model",
    api_key_ref: str = "SYSTEM_LLM_API_KEY",
    capabilities: dict[str, bool] | None = None,
    enabled: bool = True,
) -> ProviderConfig:
    """Insert/update the system default llm provider row pointing at mock."""
    from sqlalchemy import select

    provider = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.scope == "system",
            ProviderConfig.kind == "llm",
            ProviderConfig.is_default.is_(True),
        )
    )
    values = {
        "adapter": adapter,
        "base_url": base_url,
        "api_key_ref": api_key_ref,
        "default_model": model,
        "capabilities": capabilities
        or {
            "tool_calling": True,
            "structured_output": True,
            "streaming": True,
            "vision": False,
        },
        "enabled": enabled,
        "read_only": True,
    }
    if provider is None:
        import uuid

        provider = ProviderConfig(
            id=uuid.uuid5(uuid.NAMESPACE_URL, "super-atoms:system:llm:default"),
            kind="llm",
            scope="system",
            owner_token_hash=None,
            label="Mock LLM",
            is_default=True,
            **values,
        )
        session.add(provider)
    else:
        for key, value in values.items():
            setattr(provider, key, value)
    session.flush()
    return provider


def agent_by_key(session: Session, project_id: Any, key: str) -> AgentDefinition:
    from sqlalchemy import select

    agent = session.scalar(
        select(AgentDefinition).where(
            AgentDefinition.project_id == project_id,
            AgentDefinition.key == key,
            AgentDefinition.is_template.is_(False),
        )
    )
    assert agent is not None
    return agent


def write_skill_files(root: Path, slug: str, files: dict[str, str]) -> Path:
    skill_dir = root / slug
    for rel, content in files.items():
        target = skill_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return skill_dir


TEST_SECRET = "sk-test-agent-runtime-secret-1234567890"
