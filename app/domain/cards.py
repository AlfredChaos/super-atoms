"""Cards list/detail/actions (docs/api/03 §4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.models import Card
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import card_dict

CARD_KINDS = (
    "approval",
    "question",
    "preview",
    "eval_report",
    "connector_auth",
    "tool_result",
    "schedule_created",
    "system_problem",
    "suggestion_chips",
    "decision",
)
CARD_STATES = ("pending", "answered", "completed", "dismissed", "expired", "cancelled")
REQUEST_CARD_KINDS = ("approval", "question", "connector_auth")


@dataclass
class CardActionOutcome:
    card: Card
    retry: tuple[str, str, str] | None = None  # (card_id, retry_target, project_id)


def list_cards(
    session: Session,
    project_id: uuid.UUID,
    *,
    state: str | None,
    kind: str | None,
    conversation_id: str | None,
    ticket_id: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Card], str | None]:
    if state is not None and state not in CARD_STATES:
        raise AppError(
            "validation_error",
            "Invalid card state filter",
            status_code=422,
            details={"field": "state"},
        )
    if kind is not None and kind not in CARD_KINDS:
        raise AppError(
            "validation_error",
            "Invalid card kind filter",
            status_code=422,
            details={"field": "kind"},
        )
    query = select(Card).where(Card.project_id == project_id)
    if state is not None:
        query = query.where(Card.state == state)
    if kind is not None:
        query = query.where(Card.kind == kind)
    if conversation_id is not None:
        parsed_conversation = parse_uuid(conversation_id)
        if parsed_conversation is None:
            raise AppError(
                "validation_error",
                "Invalid conversation_id filter",
                status_code=422,
                details={"field": "conversation_id"},
            )
        query = query.where(Card.conversation_id == parsed_conversation)
    if ticket_id is not None:
        parsed_ticket = parse_uuid(ticket_id)
        if parsed_ticket is None:
            raise AppError(
                "validation_error",
                "Invalid ticket_id filter",
                status_code=422,
                details={"field": "ticket_id"},
            )
        query = query.where(Card.ticket_id == parsed_ticket)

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
            tuple_(Card.created_at, Card.id) < (cursor_time.astimezone(UTC), cursor_id)
        )

    bounded = min(max(limit, 1), 200)
    rows = list(
        session.scalars(
            query.order_by(Card.created_at.desc(), Card.id.desc()).limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    page = rows[:bounded]
    next_cursor: str | None = None
    if has_more and page:
        oldest = page[-1]
        oldest_created = oldest.created_at
        if oldest_created.tzinfo is None:
            oldest_created = oldest_created.replace(tzinfo=UTC)
        next_cursor = encode_cursor(
            {"t": oldest_created.astimezone(UTC).isoformat(), "i": str(oldest.id)}
        )
    return page, next_cursor


def act_on_card(
    session: Session,
    card_id: uuid.UUID,
    *,
    action: str,
    payload: dict[str, Any] | None = None,
) -> CardActionOutcome:
    card = session.scalar(
        select(Card)
        .where(Card.id == card_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if card is None:
        raise AppError("card_not_found", "Card not found", status_code=404)

    if card.kind in REQUEST_CARD_KINDS:
        raise AppError(
            "card_action_not_supported",
            "This card is driven by /api/requests/{id}/respond",
            status_code=422,
            details={"kind": card.kind, "action": action},
        )

    now = datetime.now(UTC)
    extra: dict[str, Any] = {"action": action}

    if action == "dismiss":
        if card.state in ("dismissed", "cancelled", "expired"):
            raise AppError(
                "conflict",
                "Card state does not allow dismiss",
                status_code=409,
                details={"state": card.state, "action": action},
            )
        card.state = "dismissed"
        card.completed_at = card.completed_at or now
        card.updated_at = now
        session.flush()
        append_event(
            session,
            card.project_id,
            "card.updated",
            conversation_id=card.conversation_id,
            ticket_id=card.ticket_id,
            data={
                "card": card_dict(card),
                "action": "dismiss",
                "summary": "卡片已忽略",
            },
        )
        return CardActionOutcome(card=card, retry=None)

    if action == "retry":
        if card.kind != "system_problem":
            raise AppError(
                "card_action_not_supported",
                "Only system_problem cards support retry",
                status_code=422,
                details={"kind": card.kind, "action": action},
            )
        if card.state != "pending":
            raise AppError(
                "conflict",
                "Card state does not allow retry",
                status_code=409,
                details={"state": card.state, "action": action},
            )
        card_payload = card.payload if isinstance(card.payload, dict) else {}
        if card_payload.get("retryable") is not True:
            raise AppError(
                "conflict",
                "Card is not retryable",
                status_code=409,
                details={"reason": "not_retryable"},
            )
        raw_target = None
        if isinstance(payload, dict):
            raw_target = payload.get("retry_target")
        if raw_target is None:
            raw_target = card_payload.get("retry_target")
        if not isinstance(raw_target, str) or not raw_target.strip():
            raise AppError(
                "validation_error",
                "retry_target is required",
                status_code=422,
                details={"field": "retry_target"},
            )
        target = raw_target.strip()
        card.state = "completed"
        card.completed_at = now
        card.updated_at = now
        session.flush()
        extra = {"action": "retry", "retry_target": target, "summary": "卡片已重试"}
        append_event(
            session,
            card.project_id,
            "card.updated",
            conversation_id=card.conversation_id,
            ticket_id=card.ticket_id,
            data={"card": card_dict(card), **extra},
        )
        return CardActionOutcome(
            card=card,
            retry=(str(card.id), target, str(card.project_id)),
        )

    raise AppError(
        "card_action_not_supported",
        "Action is not supported for this card",
        status_code=422,
        details={"kind": card.kind, "action": action},
    )
