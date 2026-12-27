#!/usr/bin/env python3
"""Structured output test: real DeepSeek MiloDecision + explicit failure path."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agno.agent import Agent  # noqa: E402
from agno.models.openai import OpenAILike  # noqa: E402
from agno.run.base import RunStatus  # noqa: E402

from app.config import settings  # noqa: E402
from app.runtime import (  # noqa: E402
    MiloDecision,
    StructuredOutputError,
    build_model,
    get_agno_db,
    parse_structured_output,
)

PROMPT = (
    'Event: owner says in chat "Build me a booking form landing page for my bakery". '
    "Project accept_mode=auto. source=chat, explicit=true. "
    "Return a Milo decision. Use outcome=accept, matched_rule=owner_explicit_request, confidence 0.9."
)


def real_deepseek_case() -> str:
    if not settings.deepseek_api_key:
        raise RuntimeError("DEEPSEEK_API_KEY / DEEPSEEK_OFFICE_KEY not set")
    agent = Agent(
        id="milo-schema-test",
        name="Milo",
        instructions="You are Milo, the intake and routing agent. Return a structured decision.",
        model=build_model({"adapter": "deepseek", "model": settings.deepseek_model, "params": {"temperature": 0}}),
        output_schema=MiloDecision,
        use_json_mode=True,
        db=get_agno_db(),
    )
    t0 = time.perf_counter()
    result = agent.run(PROMPT, session_id=f"schema_{uuid.uuid4().hex[:8]}", user_id="spike_owner")
    elapsed = time.perf_counter() - t0
    assert result.status == RunStatus.completed, result.status
    parsed = parse_structured_output(result, MiloDecision)
    assert isinstance(parsed, MiloDecision)
    json_text = parsed.model_dump_json()
    reparsed = MiloDecision.model_validate_json(json_text)
    assert reparsed.outcome in {"accept", "ignore", "stop", "would_accept"}
    return (
        f"model={settings.deepseek_model} elapsed={elapsed:.2f}s status={result.status} "
        f"content_type={type(result.content).__name__} parsed={json.loads(json_text)}"
    )


class _StubHandler(BaseHTTPRequestHandler):
    mode = "invalid_json"

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", "0"))
        self.rfile.read(length)
        if type(self).mode == "invalid_json":
            content = "this is not json at all"
        elif type(self).mode == "wrong_schema":
            content = json.dumps({"outcome": "maybe", "reason": ""})
        else:
            content = json.dumps(
                {
                    "outcome": "accept",
                    "reason": "ok",
                    "matched_rule": "owner_explicit_request",
                    "confidence": 0.9,
                    "needs_approval": False,
                }
            )
        body = {
            "id": "stub",
            "object": "chat.completion",
            "created": 1,
            "model": "stub",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # noqa: D401
        pass


def stub_failure_cases() -> list[str]:
    server = HTTPServer(("127.0.0.1", 0), _StubHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    notes: list[str] = []
    try:
        for mode in ("invalid_json", "wrong_schema"):
            _StubHandler.mode = mode
            agent = Agent(
                id=f"milo-stub-{mode}",
                name="Milo",
                instructions="decide",
                model=OpenAILike(
                    id="stub-model", base_url=f"http://127.0.0.1:{port}/v1", api_key="not-needed"
                ),
                output_schema=MiloDecision,
                use_json_mode=True,
            )
            result = agent.run("decide this event")
            # Agno 3.3.6 silently degrades: status COMPLETED + raw str content.
            assert result.status == RunStatus.completed, (mode, result.status)
            assert isinstance(result.content, str), (mode, type(result.content))
            try:
                parse_structured_output(result, MiloDecision)
                raise AssertionError(f"expected StructuredOutputError for {mode}")
            except StructuredOutputError as exc:
                notes.append(
                    f"stub mode={mode}: agno returned status={result.status} content_type=str "
                    f"(silent degradation); wrapper raised {type(exc).__name__}: {str(exc)[:180]}"
                )
    finally:
        server.shutdown()
    return notes


def main() -> int:
    os.environ["AGNO_TELEMETRY"] = "false"
    print("PASS: " + real_deepseek_case())
    for note in stub_failure_cases():
        print("PASS: " + note)
    print("SCHEMA_ACCEPTANCE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
