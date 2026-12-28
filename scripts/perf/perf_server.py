"""Instrumented ASGI entry point used only by the perf harness.

Wraps the real app with a request-level SQL collector (SQLAlchemy events) and
returns ``x-perf-sql-count`` / ``x-perf-sql-ms`` response headers. Slow SQL
statements are appended to ``PERF_SLOW_SQL_LOG`` as JSON lines.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextvars import ContextVar
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.main import create_app

_collector: ContextVar[dict[str, Any] | None] = ContextVar(
    "perf_sql_collector", default=None
)
_slow_log_lock = threading.Lock()


def _slow_threshold_ms() -> float:
    raw = os.environ.get("PERF_SLOW_SQL_MS", "5")
    try:
        return max(float(raw), 0.1)
    except ValueError:
        return 5.0


@event.listens_for(Engine, "before_cursor_execute")
def _before_cursor_execute(
    conn: Any,
    cursor: Any,
    statement: str,
    parameters: Any,
    context: Any,
    executemany: bool,
) -> None:
    if _collector.get() is None:
        return
    context._perf_started = time.perf_counter()


@event.listens_for(Engine, "after_cursor_execute")
def _after_cursor_execute(
    conn: Any,
    cursor: Any,
    statement: str,
    parameters: Any,
    context: Any,
    executemany: bool,
) -> None:
    collector = _collector.get()
    if collector is None:
        return
    started = getattr(context, "_perf_started", None)
    duration_ms = (
        (time.perf_counter() - started) * 1000.0 if started is not None else 0.0
    )
    collector["count"] += 1
    collector["ms"] += duration_ms
    if duration_ms >= _slow_threshold_ms():
        normalized = " ".join(statement.split())
        record = {"ms": round(duration_ms, 3), "sql": normalized[:500]}
        log_path = os.environ.get("PERF_SLOW_SQL_LOG")
        if log_path:
            with _slow_log_lock, open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")


class PerfSqlMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        collector: dict[str, Any] = {"count": 0, "ms": 0.0}
        token = _collector.set(collector)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["x-perf-sql-count"] = str(collector["count"])
                headers["x-perf-sql-ms"] = f"{collector['ms']:.3f}"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            _collector.reset(token)


app = create_app()
app.add_middleware(PerfSqlMiddleware)


def main() -> None:
    import uvicorn

    port = int(os.environ.get("PORT", "8899"))
    log_level = os.environ.get("PERF_UVICORN_LOG_LEVEL", "warning")
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=port,
        log_level=log_level,
        access_log=False,
    )


if __name__ == "__main__":
    main()
