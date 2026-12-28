
"""Outbox messages: UI notifications plus email/Composio placeholders (docs/api/07 §7).

``ui`` messages are marked sent immediately and pushed as a ``system.notice``
project event; ``email`` and ``composio`` are recorded as ``pending`` with an
explicit placeholder flag (no external service is called in P0).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.models import OutboxMessage
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import iso

OUTBOX_CHANNELS = ("ui", "email", "composio")
OUTBOX_STATUSES = ("pending", "sent", "failed")
MAX_OUTBOX_PAYLOAD_BYTES = 64 * 1024


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def outbox_dict(message: OutboxMessage) -> dict[str, Any]:
    payload = message.payload if isinstance(message.payload, dict) else {}
    placeholder = message.channel != "ui"
    return {
        "id": str(message.id),
        "project_id": str(message.project_id) if message.project_id else None,
        "channel": message.channel,
        "payload": payload,
        "status": message.status,
        "created_at": iso(message.created_at),
        "sent_at": iso(message.sent_at),
        "placeholder": placeholder,
    }


def _emit_ui_notice(session: Session, message: OutboxMessage) -> None:
    payload = message.payload if isinstance(message.payload, dict) else {}
    title = payload.get("title") or payload.get("message") or "通知"
    append_event(
        session,
        message.project_id,
        "system.notice",
        data={
            "level": str(payload.get("level") or "info"),
            "message": str(title)[:500],
            "target": str(message.id),
            "outbox_message": outbox_dict(message),
            "summary": "UI 通知",
        },
    )


def write_outbox_message(
    session: Session,
    project_id: uuid.UUID,
    *,
    channel: str,
    payload: dict[str, Any],
) -> OutboxMessage:
    if channel not in OUTBOX_CHANNELS:
        raise AppError(
            "validation_error",
            "Invalid outbox channel",
            status_code=422,
            details={"field": "channel", "allowed": list(OUTBOX_CHANNELS)},
        )
    if not isinstance(payload, dict):
        raise AppError(
            "validation_error",
            "payload must be an object",
            status_code=422,
            details={"field": "payload"},
        )
    try:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AppError(
            "validation_error",
            "payload must be JSON serializable",
            status_code=422,
            details={"field": "payload"},
        ) from exc
    if len(encoded) > MAX_OUTBOX_PAYLOAD_BYTES:
        raise AppError(
            "payload_too_large",
            f"Outbox payload exceeds {MAX_OUTBOX_PAYLOAD_BYTES} bytes",
            status_code=413,
            details={"field": "payload", "max_bytes": MAX_OUTBOX_PAYLOAD_BYTES},
        )
    now = datetime.now(UTC)
    message = OutboxMessage(
        project_id=project_id,
        channel=channel,
        payload=payload,
        status="sent" if channel == "ui" else "pending",
        created_at=now,
        sent_at=now if channel == "ui" else None,
    )
    session.add(message)
    session.flush()
    if message.channel == "ui":
        _emit_ui_notice(session, message)
    return message


def list_outbox_messages(
    session: Session,
    project_id: uuid.UUID,
    *,
    channel: str | None = None,
    status: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[OutboxMessage], str | None]:
    if channel is not None and channel not in OUTBOX_CHANNELS:
        raise AppError(
            "validation_error",
            "Invalid outbox channel filter",
            status_code=422,
            details={"field": "channel"},
        )
    if status is not None and status not in OUTBOX_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid outbox status filter",
            status_code=422,
            details={"field": "status"},
        )
    query = select(OutboxMessage).where(OutboxMessage.project_id == project_id)
    if channel is not None:
        query = query.where(OutboxMessage.channel == channel)
    if status is not None:
        query = query.where(OutboxMessage.status == status)
    cursor_data = decode_cursor(cursor)
    if cursor_data:
        try:
            cursor_time = datetime.fromisoformat(str(cursor_data["t"]))
            if cursor_time.tzinfo is None:
                cursor_time = cursor_time.replace(tzinfo=UTC)
            cursor_id = uuid.UUID(str(cursor_data["i"]))
        except Exception as exc:
            raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
        query = query.where(
            tuple_(OutboxMessage.created_at, OutboxMessage.id)
            < (cursor_time.astimezone(UTC), cursor_id)
        )
    bounded = min(max(int(limit), 1), 200)
    rows = list(
        session.scalars(
            query.order_by(OutboxMessage.created_at.desc(), OutboxMessage.id.desc()).limit(
                bounded + 1
            )
        ).all()
    )
    has_more = len(rows) > bounded
    items = rows[:bounded]
    next_cursor: str | None = None
    if has_more and items:
        oldest = items[-1]
        next_cursor = encode_cursor(
            {"t": _normalize_utc(oldest.created_at).isoformat(), "i": str(oldest.id)}
        )
    return items, next_cursor


def dispatch_outbox(session: Session, *, limit: int = 100) -> list[OutboxMessage]:
    """Deliver pending UI messages; email/composio placeholders stay pending."""
    bounded = min(max(int(limit), 1), 500)
    rows = list(
        session.scalars(
            select(OutboxMessage)
            .where(
                OutboxMessage.channel == "ui",
                OutboxMessage.status == "pending",
                OutboxMessage.project_id.is_not(None),
            )
            .order_by(OutboxMessage.created_at.asc(), OutboxMessage.id.asc())
            .limit(bounded)
            .with_for_update(skip_locked=True)
        ).all()
    )
    now = datetime.now(UTC)
    for message in rows:
        message.status = "sent"
        message.sent_at = now
        session.flush()
        _emit_ui_notice(session, message)
    return rows
