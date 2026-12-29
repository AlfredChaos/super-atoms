"""Project event stream (SSE) endpoint (docs/api/10)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import authenticate_owner, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.core.db import session_scope
from app.core.errors import AppError
from app.core.ratelimit import RateLimitDecision, RateLimiter
from app.domain.events import (
    EVENT_PAGE_LIMIT,
    SSEConfig,
    fetch_event_envelopes_after,
    get_sse_config,
    retention_bounds_short,
)

router = APIRouter(tags=["events"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _resolve_cursor(last_event_id: str | None, after_seq: str | None) -> int | None:
    raw: str | None = None
    if last_event_id is not None and last_event_id.strip():
        raw = last_event_id.strip()
    elif after_seq is not None and after_seq.strip():
        raw = after_seq.strip()
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise AppError(
            "validation_error", "Invalid SSE cursor", status_code=422
        ) from exc
    if value < 0:
        raise AppError("validation_error", "SSE cursor must be non-negative", status_code=422)
    return value


def _control_frame(event_name: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_name}\ndata: {data}\n\n"


def _event_frame(envelope: dict[str, Any]) -> str:
    data = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"id: {envelope['seq']}\nevent: {envelope['type']}\ndata: {data}\n\n"


async def event_stream(
    project_id: uuid.UUID,
    cursor: int | None,
    config: SSEConfig,
    *,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    poll_interval = max(0.005, float(config.poll_interval))
    heartbeat_interval = max(0.01, float(config.heartbeat_interval))

    latest_seq, retained_from_seq = await asyncio.to_thread(
        retention_bounds_short, project_id, config=config
    )
    yield _control_frame(
        "hello",
        {
            "project_id": str(project_id),
            "latest_seq": latest_seq,
            "retained_from_seq": retained_from_seq,
            "replayed": cursor is not None,
        },
    )

    if cursor is not None:
        if cursor < retained_from_seq - 1:
            yield _control_frame(
                "resync",
                {
                    "project_id": str(project_id),
                    "latest_seq": latest_seq,
                    "retained_from_seq": retained_from_seq,
                    "reason": "cursor_expired",
                },
            )
            return
        replay = await asyncio.to_thread(fetch_event_envelopes_after, project_id, cursor)
        for envelope in replay:
            seq = int(envelope["seq"])
            if seq <= cursor:
                continue
            yield _event_frame(envelope)
            cursor = seq
    else:
        cursor = latest_seq

    last_activity = time.monotonic()
    try:
        while True:
            if is_disconnected is not None and await is_disconnected():
                return
            envelopes = await asyncio.to_thread(
                fetch_event_envelopes_after, project_id, cursor
            )
            if envelopes:
                for envelope in envelopes:
                    seq = int(envelope["seq"])
                    if seq <= cursor:
                        continue
                    yield _event_frame(envelope)
                    cursor = seq
                    last_activity = time.monotonic()
                if len(envelopes) >= EVENT_PAGE_LIMIT:
                    continue
            now = time.monotonic()
            elapsed = now - last_activity
            if elapsed >= heartbeat_interval:
                yield ": ping\n\n"
                last_activity = time.monotonic()
                continue
            await asyncio.sleep(min(poll_interval, max(0.001, heartbeat_interval - elapsed)))
    except asyncio.CancelledError:
        raise


async def _stream_with_release(generator: AsyncIterator[str], release: Any) -> AsyncIterator[str]:
    try:
        async for chunk in generator:
            yield chunk
    finally:
        if release is not None:
            release()


def _sse_rate_limited(decision: RateLimitDecision) -> AppError:
    headers = {"Retry-After": str(decision.retry_after_int)}
    return AppError(
        "rate_limited",
        decision.message,
        status_code=429,
        details={
            "scope": decision.scope,
            "limit": decision.limit,
            "remaining": 0,
            "window_seconds": decision.window_seconds,
            "retry_after_seconds": decision.retry_after_int,
        },
        headers=headers,
    )


@router.get(
    "/api/projects/{project_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "Server-Sent Events stream (Content-Type: text/event-stream; charset=utf-8); "
                "frames are id/event/data lines with ': ping' heartbeats"
            ),
            "content": {
                "text/event-stream": {"schema": {"type": "string"}}
            },
        },
        429: {
            "model": ErrorEnvelope,
            "description": "SSE connection limit exceeded (rate_limited, scope=sse_connections)",
        },
    },
    summary="Stream project events via Server-Sent Events",
)
def stream_project_events(
    project_id: str,
    request: Request,
    after_seq: str | None = Query(default=None),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    config = get_sse_config()
    cursor = _resolve_cursor(last_event_id, after_seq)
    limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    release: Any = None
    with session_scope() as session:
        owner_token_hash = authenticate_owner(request, session)
        project = get_project_or_404(session, owner_token_hash, project_id)
        project_uuid = project.id
    if limiter is not None:
        decision, release = limiter.acquire_sse(owner_token_hash)
        if not decision.allowed:
            raise _sse_rate_limited(decision)
    generator = event_stream(
        project_uuid,
        cursor,
        config,
        is_disconnected=request.is_disconnected,
    )
    return StreamingResponse(
        _stream_with_release(generator, release),
        media_type="text/event-stream; charset=utf-8",
        headers=dict(SSE_HEADERS),
    )
