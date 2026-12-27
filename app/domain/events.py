"""Project event helpers and SSE runtime settings (docs/api/10)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import session_scope
from app.domain.models import ProjectEvent
from app.domain.serialize import iso

EVENT_PAGE_LIMIT = 500

DEFAULT_SSE_POLL_INTERVAL = 0.5
DEFAULT_SSE_HEARTBEAT_INTERVAL = 15.0
DEFAULT_SSE_RETENTION_EVENTS = 1000
DEFAULT_SSE_RETENTION_DAYS = 7


@dataclass(frozen=True)
class SSEConfig:
    poll_interval: float = DEFAULT_SSE_POLL_INTERVAL
    heartbeat_interval: float = DEFAULT_SSE_HEARTBEAT_INTERVAL
    retention_events: int = DEFAULT_SSE_RETENTION_EVENTS
    retention_days: int = DEFAULT_SSE_RETENTION_DAYS


def _env_float(name: str, default: float, minimum: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value < minimum:
        return default
    return value


def _env_int(name: str, default: int, minimum: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if value < minimum:
        return default
    return value


def get_sse_config() -> SSEConfig:
    """Read SSE tunables from env on each connection (tests can override)."""
    return SSEConfig(
        poll_interval=_env_float("SSE_POLL_INTERVAL", DEFAULT_SSE_POLL_INTERVAL, 0.005),
        heartbeat_interval=_env_float(
            "SSE_HEARTBEAT_INTERVAL", DEFAULT_SSE_HEARTBEAT_INTERVAL, 0.01
        ),
        retention_events=_env_int(
            "SSE_RETENTION_EVENTS", DEFAULT_SSE_RETENTION_EVENTS, 1
        ),
        retention_days=_env_int("SSE_RETENTION_DAYS", DEFAULT_SSE_RETENTION_DAYS, 1),
    )


def now_utc() -> datetime:
    return datetime.now(UTC)


def append_event(
    session: Session,
    project_id: Any,
    event_type: str,
    *,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
    issue_id: Any | None = None,
    data: dict[str, Any] | None = None,
) -> ProjectEvent:
    """Append a project event inside the caller's DB transaction."""
    event = ProjectEvent(
        project_id=project_id,
        type=event_type,
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        issue_id=issue_id,
        payload=data or {},
    )
    session.add(event)
    session.flush()
    return event


def event_envelope(event: ProjectEvent) -> dict[str, Any]:
    return {
        "seq": int(event.seq),
        "type": event.type,
        "project_id": str(event.project_id),
        "conversation_id": str(event.conversation_id) if event.conversation_id else None,
        "ticket_id": str(event.ticket_id) if event.ticket_id else None,
        "issue_id": str(event.issue_id) if event.issue_id else None,
        "created_at": iso(event.created_at),
        "data": event.payload if isinstance(event.payload, dict) else {},
    }


def retention_bounds(
    session: Session,
    project_id: Any,
    config: SSEConfig | None = None,
) -> tuple[int, int]:
    """Return ``(latest_seq, retained_from_seq)`` for a project.

    Retained events are the newest ``retention_events`` events whose
    ``created_at`` is within the last ``retention_days``. When no event is
    retained, ``retained_from_seq`` is ``latest_seq + 1`` so only a cursor at or
    beyond ``latest_seq`` is accepted; an empty project reports ``(0, 0)``.
    """
    active = config or get_sse_config()
    latest = session.scalar(
        select(func.max(ProjectEvent.seq)).where(ProjectEvent.project_id == project_id)
    )
    latest_seq = int(latest or 0)
    if latest_seq == 0:
        return 0, 0
    cutoff = now_utc() - timedelta(days=active.retention_days)
    recent = (
        select(ProjectEvent.seq)
        .where(ProjectEvent.project_id == project_id, ProjectEvent.created_at >= cutoff)
        .order_by(ProjectEvent.seq.desc())
        .limit(active.retention_events)
        .subquery()
    )
    retained_min = session.scalar(select(func.min(recent.c.seq)))
    if retained_min is None:
        return latest_seq, latest_seq + 1
    return latest_seq, int(retained_min)


def fetch_events_after(
    session: Session,
    project_id: Any,
    after_seq: int,
    *,
    limit: int = EVENT_PAGE_LIMIT,
) -> list[ProjectEvent]:
    rows = session.scalars(
        select(ProjectEvent)
        .where(ProjectEvent.project_id == project_id, ProjectEvent.seq > after_seq)
        .order_by(ProjectEvent.seq.asc())
        .limit(limit)
    ).all()
    return list(rows)


def fetch_event_envelopes_after(
    project_id: Any,
    after_seq: int,
    *,
    limit: int = EVENT_PAGE_LIMIT,
) -> list[dict[str, Any]]:
    """Short-transaction poll used by SSE; returns detached JSON envelopes."""
    with session_scope() as session:
        rows = fetch_events_after(session, project_id, after_seq, limit=limit)
        return [event_envelope(row) for row in rows]


def retention_bounds_short(
    project_id: Any, *, config: SSEConfig | None = None
) -> tuple[int, int]:
    """Short-transaction retention lookup used by SSE."""
    with session_scope() as session:
        return retention_bounds(session, project_id, config)
