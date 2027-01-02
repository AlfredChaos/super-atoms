# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
"""Console domain services: inbox/tickets/decisions/needs-you and ticket stop/retry.

Implements docs/api/07 §5 and docs/api/02/03 semantics (ADR-0014 stop, S1-04
retry). Owner isolation is enforced by joining ``projects``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.host import preview_url_for_version
from app.domain.ids import parse_uuid
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    SOURCES,
    Assignment,
    Card,
    Decision,
    InboxEvent,
    Message,
    Project,
    Request,
    Ticket,
    Version,
)
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import (
    card_dict,
    iso,
    message_dict,
    normalize_utc,
    request_dict,
)
from app.domain.tickets import (
    TERMINAL_TICKET_STAGES,
    mandate_of,
    reset_ticket_for_retry,
)

TICKET_STAGES = (
    "queued",
    "working",
    "awaiting_answer",
    "awaiting_review",
    "blocked",
    "failed",
    "done",
)
TICKET_OUTCOMES = ("delivered", "stopped", "failed")
EVIDENCE_EVENT_STATUSES = ("received", "processing", "processed", "ignored", "failed")


def inbox_event_dict(event: InboxEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "project_id": str(event.project_id),
        "source": event.source,
        "external_id": event.external_id,
        "dedupe_key": event.dedupe_key,
        "text": event.text,
        "payload": event.payload if isinstance(event.payload, dict) else {},
        "thread_key": event.thread_key,
        "status": event.status,
        "decision_id": str(event.decision_id) if event.decision_id else None,
        "received_at": iso(event.received_at),
        "processed_at": iso(event.processed_at),
    }


def decision_dict(decision: Decision) -> dict[str, Any]:
    return {
        "id": str(decision.id),
        "project_id": str(decision.project_id),
        "event_id": str(decision.event_id) if decision.event_id else None,
        "mode": decision.mode,
        "model": decision.model,
        "outcome": decision.outcome,
        "reason": decision.reason,
        "matched_rule": decision.matched_rule,
        "confidence": decision.confidence,
        "needs_approval": bool(decision.needs_approval),
        "capability_route": (
            decision.capability_route
            if isinstance(decision.capability_route, dict)
            else None
        ),
        "latency_ms": decision.latency_ms,
        "tokens": decision.tokens if isinstance(decision.tokens, dict) else {},
        "created_at": iso(decision.created_at),
    }


def assignment_out(assignment: Assignment) -> dict[str, Any]:
    return {
        "id": str(assignment.id),
        "worker": assignment.worker,
        "attempt": int(assignment.attempt),
        "status": assignment.status,
        "run_id": assignment.run_id,
        "started_at": iso(assignment.started_at),
        "finished_at": iso(assignment.finished_at),
    }


def ticket_dict(
    ticket: Ticket, latest_assignment: Assignment | None
) -> dict[str, Any]:
    return {
        "id": str(ticket.id),
        "project_id": str(ticket.project_id),
        "issue_id": str(ticket.issue_id) if ticket.issue_id else None,
        "kind": ticket.kind,
        "source_type": ticket.source_type,
        "source_id": ticket.source_id,
        "conversation_id": str(ticket.conversation_id) if ticket.conversation_id else None,
        "title": ticket.title,
        "stage": ticket.stage,
        "outcome": ticket.outcome,
        "cancel_requested_at": iso(ticket.cancel_requested_at),
        "mandate": mandate_of(ticket),
        "decision_id": str(ticket.decision_id) if ticket.decision_id else None,
        "created_at": iso(ticket.created_at),
        "closed_at": iso(ticket.closed_at),
        "latest_assignment": (
            assignment_out(latest_assignment) if latest_assignment is not None else None
        ),
    }


def latest_assignments_for_tickets(
    session: Session, ticket_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Assignment]:
    if not ticket_ids:
        return {}
    rows = list(
        session.scalars(
            select(Assignment)
            .where(Assignment.ticket_id.in_(ticket_ids))
            .order_by(
                Assignment.ticket_id.asc(),
                Assignment.attempt.desc(),
                Assignment.created_at.desc(),
            )
        ).all()
    )
    result: dict[uuid.UUID, Assignment] = {}
    for assignment in rows:
        result.setdefault(assignment.ticket_id, assignment)
    return result


def _encode_time_cursor(value: datetime, item_id: Any) -> str:
    return encode_cursor({"t": normalize_utc(value).isoformat(), "i": str(item_id)})


def _decode_time_cursor(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    data = decode_cursor(cursor)
    if not data:
        return None
    try:
        cursor_time = datetime.fromisoformat(str(data["t"]))
        if cursor_time.tzinfo is None:
            cursor_time = cursor_time.replace(tzinfo=UTC)
        cursor_id = uuid.UUID(str(data["i"]))
    except Exception as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
    return cursor_time.astimezone(UTC), cursor_id


def list_inbox_events(
    session: Session,
    project_id: uuid.UUID,
    *,
    source: str | None,
    status: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[InboxEvent], str | None]:
    if source is not None and source not in SOURCES:
        raise AppError(
            "validation_error",
            "Invalid source filter",
            status_code=422,
            details={"field": "source"},
        )
    if status is not None and status not in EVIDENCE_EVENT_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid status filter",
            status_code=422,
            details={"field": "status"},
        )
    query = select(InboxEvent).where(InboxEvent.project_id == project_id)
    if source is not None:
        query = query.where(InboxEvent.source == source)
    if status is not None:
        query = query.where(InboxEvent.status == status)
    decoded = _decode_time_cursor(cursor)
    if decoded is not None:
        query = query.where(tuple_(InboxEvent.received_at, InboxEvent.id) < decoded)
    bounded = min(max(int(limit), 1), 200)
    rows = list(
        session.scalars(
            query.order_by(InboxEvent.received_at.desc(), InboxEvent.id.desc()).limit(
                bounded + 1
            )
        ).all()
    )
    has_more = len(rows) > bounded
    items = rows[:bounded]
    next_cursor = (
        _encode_time_cursor(items[-1].received_at, items[-1].id)
        if has_more and items
        else None
    )
    return items, next_cursor


def get_ticket_or_404(session: Session, owner_token_hash: str, ticket_id: str) -> Ticket:
    parsed = parse_uuid(ticket_id)
    if parsed is None:
        raise AppError("ticket_not_found", "Ticket not found", status_code=404)
    ticket = session.scalar(
        select(Ticket)
        .join(Project, Project.id == Ticket.project_id)
        .where(Ticket.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if ticket is None:
        raise AppError("ticket_not_found", "Ticket not found", status_code=404)
    return ticket


def list_tickets(
    session: Session,
    project_id: uuid.UUID,
    *,
    stage: str | None,
    outcome: str | None,
    issue_id: str | None,
    conversation_id: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Ticket], str | None]:
    if stage is not None and stage not in TICKET_STAGES:
        raise AppError(
            "validation_error",
            "Invalid stage filter",
            status_code=422,
            details={"field": "stage"},
        )
    if outcome is not None and outcome not in TICKET_OUTCOMES:
        raise AppError(
            "validation_error",
            "Invalid outcome filter",
            status_code=422,
            details={"field": "outcome"},
        )
    query = select(Ticket).where(Ticket.project_id == project_id)
    if stage is not None:
        query = query.where(Ticket.stage == stage)
    if outcome is not None:
        query = query.where(Ticket.outcome == outcome)
    if issue_id is not None:
        parsed_issue = parse_uuid(issue_id)
        if parsed_issue is None:
            raise AppError(
                "validation_error",
                "Invalid issue_id filter",
                status_code=422,
                details={"field": "issue_id"},
            )
        query = query.where(Ticket.issue_id == parsed_issue)
    if conversation_id is not None:
        parsed_conversation = parse_uuid(conversation_id)
        if parsed_conversation is None:
            raise AppError(
                "validation_error",
                "Invalid conversation_id filter",
                status_code=422,
                details={"field": "conversation_id"},
            )
        query = query.where(Ticket.conversation_id == parsed_conversation)
    decoded = _decode_time_cursor(cursor)
    if decoded is not None:
        query = query.where(tuple_(Ticket.created_at, Ticket.id) < decoded)
    bounded = min(max(int(limit), 1), 200)
    rows = list(
        session.scalars(
            query.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    items = rows[:bounded]
    next_cursor = (
        _encode_time_cursor(items[-1].created_at, items[-1].id)
        if has_more and items
        else None
    )
    return items, next_cursor


def ticket_detail(session: Session, ticket: Ticket) -> dict[str, Any]:
    assignments = list(
        session.scalars(
            select(Assignment)
            .where(Assignment.ticket_id == ticket.id)
            .order_by(Assignment.attempt.asc(), Assignment.created_at.asc())
        ).all()
    )
    requests = list(
        session.scalars(
            select(Request)
            .where(Request.ticket_id == ticket.id)
            .order_by(Request.created_at.asc())
        ).all()
    )
    cards = list(
        session.scalars(
            select(Card)
            .where(Card.ticket_id == ticket.id)
            .order_by(Card.created_at.asc())
        ).all()
    )
    versions = list(
        session.scalars(
            select(Version)
            .where(Version.ticket_id == ticket.id, Version.deleted_at.is_(None))
            .order_by(Version.number.asc())
        ).all()
    )
    latest = assignments[-1] if assignments else None
    return {
        "ticket": ticket_dict(ticket, latest),
        "assignments": [assignment_out(item) for item in assignments],
        "requests": [
            {
                "id": str(item.id),
                "kind": item.kind,
                "status": item.status,
                "card_id": str(item.card_id) if item.card_id else None,
            }
            for item in requests
        ],
        "cards": [
            {"id": str(item.id), "kind": item.kind, "state": item.state} for item in cards
        ],
        "versions": [
            {
                "id": str(item.id),
                "number": int(item.number),
                "status": item.status,
                "preview_url": preview_url_for_version(item),
            }
            for item in versions
        ],
    }


def list_decisions(
    session: Session,
    project_id: uuid.UUID,
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[Decision], str | None]:
    query = select(Decision).where(Decision.project_id == project_id)
    decoded = _decode_time_cursor(cursor)
    if decoded is not None:
        query = query.where(tuple_(Decision.created_at, Decision.id) < decoded)
    bounded = min(max(int(limit), 1), 200)
    rows = list(
        session.scalars(
            query.order_by(Decision.created_at.desc(), Decision.id.desc()).limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    items = rows[:bounded]
    next_cursor = (
        _encode_time_cursor(items[-1].created_at, items[-1].id)
        if has_more and items
        else None
    )
    return items, next_cursor


def _payload_title(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        for key in ("title", "label", "message", "question"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:200]
    return fallback


def needs_you_payload(session: Session, project_id: uuid.UUID) -> dict[str, Any]:
    pending_requests = list(
        session.scalars(
            select(Request)
            .where(Request.project_id == project_id, Request.status == "pending")
            .order_by(Request.created_at.desc())
        ).all()
    )
    entries: list[tuple[datetime, dict[str, Any]]] = []
    linked_card_ids: set[uuid.UUID] = set()
    for request in pending_requests:
        card: Card | None = None
        if request.card_id is not None:
            card = session.get(Card, request.card_id)
            linked_card_ids.add(request.card_id)
        if card is None:
            card = session.scalar(
                select(Card)
                .where(Card.request_id == request.id)
                .order_by(Card.created_at.asc())
                .limit(1)
            )
        if card is not None:
            linked_card_ids.add(card.id)
        fallback_title = f"{request.kind} 请求"
        auth_url: str | None = None
        if request.kind == "oauth":
            request_payload = (
                request.payload if isinstance(request.payload, dict) else {}
            )
            candidate = request_payload.get("auth_url")
            if isinstance(candidate, str) and candidate.strip():
                auth_url = candidate.strip()
            elif card is not None and isinstance(card.payload, dict):
                card_candidate = card.payload.get("auth_url")
                if isinstance(card_candidate, str) and card_candidate.strip():
                    auth_url = card_candidate.strip()
        item = {
            "request_id": str(request.id),
            "card_id": str(card.id) if card is not None else None,
            "kind": request.kind,
            "title": _payload_title(
                request.payload,
                _payload_title(card.payload if card is not None else None, fallback_title),
            ),
            "conversation_id": (
                str(request.conversation_id) if request.conversation_id else None
            ),
            "ticket_id": str(request.ticket_id) if request.ticket_id else None,
            "issue_id": str(request.issue_id) if request.issue_id else None,
            "auth_url": auth_url,
            "created_at": iso(request.created_at),
        }
        entries.append((normalize_utc(request.created_at), item))

    stuck_cards = list(
        session.scalars(
            select(Card)
            .where(Card.project_id == project_id, Card.state == "pending")
            .order_by(Card.created_at.desc())
        ).all()
    )
    for card in stuck_cards:
        if card.id in linked_card_ids:
            continue
        if card.kind not in ("system_problem",):
            continue
        issue_id: str | None = None
        if card.ticket_id is not None:
            ticket = session.get(Ticket, card.ticket_id)
            if ticket is not None and ticket.issue_id is not None:
                issue_id = str(ticket.issue_id)
        item = {
            "request_id": None,
            "card_id": str(card.id),
            "kind": card.kind,
            "title": _payload_title(card.payload, "系统问题"),
            "conversation_id": str(card.conversation_id) if card.conversation_id else None,
            "ticket_id": str(card.ticket_id) if card.ticket_id else None,
            "issue_id": issue_id,
            "auth_url": None,
            "created_at": iso(card.created_at),
        }
        entries.append((normalize_utc(card.created_at), item))

    entries.sort(key=lambda pair: pair[0], reverse=True)
    items = [item for _created, item in entries]
    return {"count": len(items), "items": items}


def stop_ticket_api(
    session: Session,
    ticket: Ticket,
    *,
    cancel_queued: bool = True,
) -> tuple[dict[str, Any], int, tuple[str, str, str] | None]:
    """Set cancel_requested_at/cancel pending HITL without finalizing the run.

    Returns ``(body, status_code, enqueue_cancel_args)``. Worker ``cancel_ticket``
    finalizes the ticket to ``stage=done, outcome=stopped`` and cancels the run.
    """
    if ticket.conversation_id is not None:
        lock_conversation(session, ticket.conversation_id)
    else:
        lock_project(session, ticket.project_id)
    locked = session.scalar(
        select(Ticket)
        .where(Ticket.id == ticket.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise AppError("ticket_not_found", "Ticket not found", status_code=404)
    if locked.stage in TERMINAL_TICKET_STAGES:
        return (
            {
                "stopping": False,
                "ticket_id": str(locked.id),
                "stage": locked.stage,
                "outcome": locked.outcome,
            },
            200,
            None,
        )

    now = datetime.now(UTC)
    newly_requested = locked.cancel_requested_at is None
    if newly_requested:
        locked.cancel_requested_at = now
        locked.updated_at = now

    pending_requests = list(
        session.scalars(
            select(Request)
            .where(Request.ticket_id == locked.id, Request.status == "pending")
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    request_card_ids: set[uuid.UUID] = set()
    for request in pending_requests:
        request.status = "cancelled"
        request.updated_at = now
        session.flush()
        append_event(
            session,
            locked.project_id,
            "request.updated",
            conversation_id=locked.conversation_id,
            ticket_id=locked.id,
            data={"request": request_dict(request), "summary": "请求已取消"},
        )
        if request.card_id is not None:
            request_card_ids.add(request.card_id)

    card_conditions = [Card.ticket_id == locked.id]
    if request_card_ids:
        card_conditions.append(Card.id.in_(request_card_ids))
    pending_cards = list(
        session.scalars(
            select(Card)
            .where(Card.state == "pending", or_(*card_conditions))
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    for card in pending_cards:
        card.state = "cancelled"
        card.completed_at = now
        card.updated_at = now
        session.flush()
        append_event(
            session,
            locked.project_id,
            "card.updated",
            conversation_id=locked.conversation_id,
            ticket_id=locked.id,
            data={"card": card_dict(card), "summary": "卡片已取消"},
        )

    if cancel_queued and locked.conversation_id is not None:
        queued_messages = list(
            session.scalars(
                select(Message)
                .where(
                    Message.conversation_id == locked.conversation_id,
                    Message.role == "user",
                    Message.status == "queued",
                )
                .order_by(Message.queue_order.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
        for message in queued_messages:
            message.status = "cancelled"
            message.updated_at = now
            session.flush()
            append_event(
                session,
                locked.project_id,
                "message.updated",
                conversation_id=locked.conversation_id,
                ticket_id=locked.id,
                data={"message": message_dict(session, message), "summary": "消息已取消"},
            )

    if newly_requested:
        session.flush()
        from app.domain.serialize import ticket_summary

        append_event(
            session,
            locked.project_id,
            "ticket.updated",
            conversation_id=locked.conversation_id,
            ticket_id=locked.id,
            data={"ticket": ticket_summary(locked), "summary": "已请求停止运行"},
        )
    enqueue = None
    if newly_requested:
        enqueue = (
            str(locked.id),
            str(locked.project_id),
            str(locked.conversation_id) if locked.conversation_id else "",
        )
    return {"stopping": True, "ticket_id": str(locked.id)}, 202, enqueue


def retry_ticket_api(
    session: Session, ticket: Ticket
) -> tuple[Ticket, Assignment]:
    if ticket.conversation_id is not None:
        lock_conversation(session, ticket.conversation_id)
    else:
        lock_project(session, ticket.project_id)
    locked = session.scalar(
        select(Ticket)
        .where(Ticket.id == ticket.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise AppError("ticket_not_found", "Ticket not found", status_code=404)
    if locked.stage not in ("failed", "blocked"):
        raise AppError(
            "ticket_not_retryable",
            "Only failed or blocked tickets can be retried",
            status_code=409,
            details={"stage": locked.stage, "outcome": locked.outcome},
        )
    assignment = reset_ticket_for_retry(session, locked)
    if assignment is None:
        raise AppError(
            "ticket_not_retryable",
            "Ticket failure is not retryable",
            status_code=409,
            details={
                "stage": locked.stage,
                "outcome": locked.outcome,
                "reason": "error_not_retryable",
            },
        )
    now = datetime.now(UTC)
    pending_problem_cards = list(
        session.scalars(
            select(Card)
            .where(
                Card.ticket_id == locked.id,
                Card.kind == "system_problem",
                Card.state == "pending",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    for card in pending_problem_cards:
        card.state = "completed"
        card.completed_at = now
        card.updated_at = now
        session.flush()
        append_event(
            session,
            locked.project_id,
            "card.updated",
            conversation_id=card.conversation_id,
            ticket_id=locked.id,
            data={"card": card_dict(card), "summary": "工单重试，问题卡片关闭"},
        )
    return locked, assignment
