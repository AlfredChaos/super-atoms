"""Messages, queueing, cancellation and STOP services (docs/api/03 §3, ADR-0014)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.idempotency import (
    IdempotencyRequest,
    ensure_idempotency_match,
    is_fresh,
)
from app.domain.ids import parse_uuid
from app.domain.locks import lock_conversation, lock_idempotency, lock_project
from app.domain.models import (
    Asset,
    Card,
    Conversation,
    IdempotencyKey,
    InboxEvent,
    Message,
    MessageAttachment,
    Project,
    Request,
    Ticket,
    Version,
)
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import (
    card_dict,
    message_dict,
    request_dict,
    ticket_summary,
)
from app.domain.templates import LIMITS

MAX_MESSAGE_CHARS = int(LIMITS["message_chars"])
MAX_QUEUE = int(LIMITS["conversation_queue"])
MAX_ATTACHMENTS = int(LIMITS["message_attachments"])

MESSAGE_STATUSES = ("queued", "processing", "completed", "failed", "cancelled")
ACTIVE_TICKET_STAGES = ("queued", "working", "awaiting_answer", "awaiting_review")

ResponseBuilder = Callable[[Message, dict[str, Any]], dict[str, Any]]


@dataclass
class EnqueueOutcome:
    message: Message | None
    inbox_event_id: str | None
    response_body: dict[str, Any]
    replayed: bool
    project_id: uuid.UUID
    conversation_id: uuid.UUID


@dataclass
class StopOutcome:
    response: dict[str, Any]
    stopped: bool
    enqueue_cancel: tuple[str, str, str] | None


def validate_content(raw_content: str) -> str:
    if not isinstance(raw_content, str):
        raise AppError("empty_message", "Message content must be a string", status_code=422)
    content = raw_content.strip()
    if not content:
        raise AppError("empty_message", "Message content must not be empty", status_code=422)
    if len(raw_content) > MAX_MESSAGE_CHARS or len(content) > MAX_MESSAGE_CHARS:
        raise AppError(
            "message_too_long",
            f"Message exceeds {MAX_MESSAGE_CHARS} characters",
            status_code=422,
        )
    return content


def resolve_attachments(
    session: Session, project_id: uuid.UUID, raw_ids: list[str]
) -> list[Asset]:
    if len(raw_ids) > MAX_ATTACHMENTS:
        raise AppError(
            "invalid_attachment",
            f"At most {MAX_ATTACHMENTS} attachments are allowed",
            status_code=422,
        )
    if not raw_ids:
        return []
    parsed_ids: list[uuid.UUID] = []
    for raw in raw_ids:
        parsed = parse_uuid(raw)
        if parsed is None:
            raise AppError("invalid_attachment", "Invalid attachment id", status_code=422)
        if parsed in parsed_ids:
            raise AppError("invalid_attachment", "Duplicate attachment id", status_code=422)
        parsed_ids.append(parsed)
    assets = {
        asset.id: asset
        for asset in session.scalars(
            select(Asset).where(Asset.id.in_(parsed_ids), Asset.project_id == project_id)
        ).all()
    }
    ordered: list[Asset] = []
    for parsed in parsed_ids:
        asset = assets.get(parsed)
        if asset is None:
            raise AppError("asset_not_found", "Asset not found", status_code=404)
        if asset.status != "ready" or asset.archived_at is not None:
            raise AppError(
                "invalid_attachment",
                "Attachment is not a ready asset",
                status_code=422,
            )
        ordered.append(asset)
    return ordered


def _queue_state(session: Session, conversation_id: uuid.UUID) -> tuple[int, int]:
    """Return (active_user_message_count, next_queue_order) in one query."""
    active_count = func.count().filter(
        Message.role == "user",
        Message.status.in_(("queued", "processing")),
    )
    max_user_order = func.max(Message.queue_order).filter(Message.role == "user")
    row = session.execute(
        select(active_count, max_user_order).where(
            Message.conversation_id == conversation_id
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0) + 1


def enqueue_message(
    session: Session,
    conversation: Conversation,
    *,
    content_raw: str,
    attachment_ids: list[str],
    source: str,
    response_builder: ResponseBuilder,
    idempotency: IdempotencyRequest | None = None,
) -> EnqueueOutcome:
    """Create a queued user message, inbox event and project event atomically.

    The caller owns the transaction: it must commit after this returns (unless
    ``replayed`` is true) and defer ``process_inbox`` after the commit.
    """
    now = datetime.now(UTC)
    existing: IdempotencyKey | None = None
    if idempotency is not None:
        lock_idempotency(
            session,
            idempotency.owner_token_hash,
            idempotency.route,
            idempotency.key,
        )
        existing = session.scalar(
            select(IdempotencyKey)
            .where(
                IdempotencyKey.owner_token_hash == idempotency.owner_token_hash,
                IdempotencyKey.route == idempotency.route,
                IdempotencyKey.key == idempotency.key,
            )
            .with_for_update()
        )
        if existing is not None and is_fresh(existing.created_at, now):
            ensure_idempotency_match(existing, idempotency)
            return EnqueueOutcome(
                message=None,
                inbox_event_id=None,
                response_body=dict(existing.response_body),
                replayed=True,
                project_id=conversation.project_id,
                conversation_id=conversation.id,
            )

    lock_conversation(session, conversation.id)
    # Global order: conversation -> project; MessageAttachment FK checks and
    # message.created events must serialize with GC/cleanup project row locks.
    lock_project(session, conversation.project_id)

    content = validate_content(content_raw)
    assets = resolve_attachments(session, conversation.project_id, attachment_ids)

    active_count, queue_order = _queue_state(session, conversation.id)
    if active_count >= MAX_QUEUE:
        raise AppError("message_queue_full", "Conversation queue is full", status_code=409)
    message = Message(
        project_id=conversation.project_id,
        conversation_id=conversation.id,
        role="user",
        agent_key=None,
        status="queued",
        queue_order=queue_order,
        content=content,
        created_at=now,
        updated_at=now,
    )
    session.add(message)
    session.flush()

    for position, asset in enumerate(assets):
        session.add(
            MessageAttachment(
                message_id=message.id,
                asset_id=asset.id,
                position=position,
            )
        )
    session.flush()

    inbox = InboxEvent(
        project_id=conversation.project_id,
        source=source,
        source_id=str(message.id),
        dedupe_key=f"chat:{message.id}",
        text=content,
        payload={
            "message_id": str(message.id),
            "conversation_id": str(conversation.id),
            "attachment_ids": [str(asset.id) for asset in assets],
        },
        thread_key=conversation.thread_key,
        status="received",
    )
    session.add(inbox)
    session.flush()

    message_payload = message_dict(
        session,
        message,
        attachments=[] if not assets else None,
    )
    append_event(
        session,
        conversation.project_id,
        "message.created",
        conversation_id=conversation.id,
        data={
            "message": message_payload,
            "summary": f"消息入队 (queue_order={queue_order})",
        },
    )

    conversation.last_message_at = now
    conversation.updated_at = now
    session.execute(
        update(Project)
        .where(Project.id == conversation.project_id)
        .values(last_activity_at=now)
    )

    response_body = response_builder(message, message_payload)

    if idempotency is not None:
        if existing is not None:
            existing.request_hash = idempotency.request_hash
            existing.status_code = 202
            existing.response_body = response_body
            existing.created_at = now
        else:
            session.add(
                IdempotencyKey(
                    owner_token_hash=idempotency.owner_token_hash,
                    route=idempotency.route,
                    key=idempotency.key,
                    request_hash=idempotency.request_hash,
                    status_code=202,
                    response_body=response_body,
                    created_at=now,
                )
            )
        session.flush()

    return EnqueueOutcome(
        message=message,
        inbox_event_id=str(inbox.id),
        response_body=response_body,
        replayed=False,
        project_id=conversation.project_id,
        conversation_id=conversation.id,
    )


def list_messages(
    session: Session,
    conversation: Conversation,
    *,
    status: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Message], str | None]:
    if status is not None and status not in MESSAGE_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid message status filter",
            status_code=422,
            details={"field": "status"},
        )
    bounded = min(max(limit, 1), 200)
    query = select(Message).where(Message.conversation_id == conversation.id)
    if status is not None:
        query = query.where(Message.status == status)

    cursor_data = decode_cursor(cursor)
    if cursor_data:
        try:
            cursor_time = datetime.fromisoformat(str(cursor_data["t"]))
            if cursor_time.tzinfo is None:
                cursor_time = cursor_time.replace(tzinfo=UTC)
            cursor_order = int(cursor_data["q"])
            cursor_id = uuid.UUID(str(cursor_data["i"]))
        except Exception as exc:
            raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
        query = query.where(
            tuple_(Message.created_at, Message.queue_order, Message.id)
            < (cursor_time.astimezone(UTC), cursor_order, cursor_id)
        )

    rows = list(
        session.scalars(
            query.order_by(
                Message.created_at.desc(),
                Message.queue_order.desc(),
                Message.id.desc(),
            ).limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    page_desc = rows[:bounded]
    next_cursor: str | None = None
    if has_more and page_desc:
        oldest = page_desc[-1]
        oldest_created = oldest.created_at
        if oldest_created.tzinfo is None:
            oldest_created = oldest_created.replace(tzinfo=UTC)
        next_cursor = encode_cursor(
            {
                "t": oldest_created.astimezone(UTC).isoformat(),
                "q": int(oldest.queue_order),
                "i": str(oldest.id),
            }
        )
    return list(reversed(page_desc)), next_cursor


def update_message(
    session: Session,
    message_id: uuid.UUID,
    *,
    content_set: bool,
    content_raw: str | None,
    attachments_set: bool,
    attachment_ids: list[str] | None,
) -> Message:
    existing = session.get(Message, message_id)
    if existing is None:
        raise AppError("message_not_found", "Message not found", status_code=404)
    lock_conversation(session, existing.conversation_id)
    # Global order: conversation -> project, before locking the message row or
    # replacing MessageAttachment rows (asset FK checks + message.updated).
    lock_project(session, existing.project_id)
    message = session.scalar(
        select(Message)
        .where(Message.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if message is None:
        raise AppError("message_not_found", "Message not found", status_code=404)
    if message.role != "user":
        raise AppError("forbidden", "Only user messages can be edited", status_code=403)
    if message.status != "queued":
        raise AppError(
            "message_not_editable",
            "Only queued messages can be edited",
            status_code=409,
            details={"status": message.status},
        )
    if not content_set and not attachments_set:
        return message

    new_content = message.content
    if content_set:
        if content_raw is None:
            raise AppError(
                "validation_error",
                "content must not be null",
                status_code=422,
                details={"field": "content"},
            )
        new_content = validate_content(content_raw)

    assets: list[Asset] | None = None
    if attachments_set:
        if attachment_ids is None:
            raise AppError(
                "validation_error",
                "attachment_ids must be an array",
                status_code=422,
                details={"field": "attachment_ids"},
            )
        assets = resolve_attachments(session, message.project_id, attachment_ids)

    message.content = new_content
    if assets is not None:
        session.execute(
            MessageAttachment.__table__.delete().where(
                MessageAttachment.message_id == message.id
            )
        )
        for position, asset in enumerate(assets):
            session.add(
                MessageAttachment(
                    message_id=message.id,
                    asset_id=asset.id,
                    position=position,
                )
            )
    inbox_event = session.scalar(
        select(InboxEvent)
        .where(
            InboxEvent.project_id == message.project_id,
            InboxEvent.source_id == str(message.id),
            InboxEvent.status == "received",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if inbox_event is not None:
        if content_set:
            inbox_event.text = new_content
        if assets is not None:
            payload = dict(inbox_event.payload) if isinstance(inbox_event.payload, dict) else {}
            payload["attachment_ids"] = [str(asset.id) for asset in assets]
            inbox_event.payload = payload
    message.updated_at = datetime.now(UTC)
    session.flush()
    append_event(
        session,
        message.project_id,
        "message.updated",
        conversation_id=message.conversation_id,
        data={"message": message_dict(session, message), "summary": "消息已编辑"},
    )
    return message


def cancel_message(session: Session, message_id: uuid.UUID) -> tuple[Message, bool]:
    existing = session.get(Message, message_id)
    if existing is None:
        raise AppError("message_not_found", "Message not found", status_code=404)
    lock_conversation(session, existing.conversation_id)
    message = session.scalar(
        select(Message)
        .where(Message.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if message is None:
        raise AppError("message_not_found", "Message not found", status_code=404)
    if message.role != "user":
        raise AppError("forbidden", "Only user messages can be cancelled", status_code=403)
    if message.status == "cancelled":
        return message, False
    if message.status != "queued":
        raise AppError(
            "message_not_cancellable",
            "Only queued messages can be cancelled",
            status_code=409,
            details={"status": message.status},
        )
    message.status = "cancelled"
    message.updated_at = datetime.now(UTC)
    session.flush()
    append_event(
        session,
        message.project_id,
        "message.updated",
        conversation_id=message.conversation_id,
        data={"message": message_dict(session, message), "summary": "消息已取消"},
    )
    return message, True


def stop_conversation(
    session: Session,
    conversation: Conversation,
    *,
    cancel_queued: bool = True,
) -> StopOutcome:
    lock_conversation(session, conversation.id)
    now = datetime.now(UTC)
    ticket = session.scalar(
        select(Ticket)
        .where(
            Ticket.conversation_id == conversation.id,
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .order_by(Ticket.created_at.desc())
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if ticket is None:
        return StopOutcome(
            response={
                "stopped": False,
                "ticket_id": None,
                "cancelled_message_ids": [],
                "preserved_draft_version_id": None,
            },
            stopped=False,
            enqueue_cancel=None,
        )

    newly_requested = ticket.cancel_requested_at is None
    if newly_requested:
        ticket.cancel_requested_at = now
        ticket.updated_at = now

    pending_requests = list(
        session.scalars(
            select(Request)
            .where(Request.ticket_id == ticket.id, Request.status == "pending")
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
            ticket.project_id,
            "request.updated",
            conversation_id=conversation.id,
            ticket_id=ticket.id,
            data={"request": request_dict(request), "summary": "请求已取消"},
        )
        if request.card_id is not None:
            request_card_ids.add(request.card_id)

    card_conditions = [Card.ticket_id == ticket.id]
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
            ticket.project_id,
            "card.updated",
            conversation_id=conversation.id,
            ticket_id=ticket.id,
            data={"card": card_dict(card), "summary": "卡片已取消"},
        )

    cancelled_message_ids: list[str] = []
    if cancel_queued:
        queued_messages = list(
            session.scalars(
                select(Message)
                .where(
                    Message.conversation_id == conversation.id,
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
            cancelled_message_ids.append(str(message.id))
            append_event(
                session,
                message.project_id,
                "message.updated",
                conversation_id=conversation.id,
                ticket_id=ticket.id,
                data={"message": message_dict(session, message), "summary": "消息已取消"},
            )

    draft_version = session.scalar(
        select(Version)
        .where(
            Version.ticket_id == ticket.id,
            Version.status == "draft",
            Version.deleted_at.is_(None),
        )
        .order_by(Version.created_at.desc(), Version.number.desc())
        .limit(1)
    )
    preserved_draft_version_id = (
        str(draft_version.id) if draft_version is not None else None
    )

    if newly_requested:
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "ticket.updated",
            conversation_id=conversation.id,
            ticket_id=ticket.id,
            data={
                "ticket": ticket_summary(ticket),
                "summary": "已请求停止运行",
            },
        )

    response = {
        "stopped": True,
        "ticket_id": str(ticket.id),
        "cancelled_message_ids": cancelled_message_ids,
        "preserved_draft_version_id": preserved_draft_version_id,
    }
    enqueue_cancel = (
        (str(ticket.id), str(ticket.project_id), str(conversation.id))
        if newly_requested
        else None
    )
    return StopOutcome(response=response, stopped=True, enqueue_cancel=enqueue_cancel)
