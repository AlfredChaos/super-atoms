"""Conversation messages, queue, cancel and STOP endpoints (docs/api/03 §3)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    get_conversation_or_404,
    get_message_or_404,
    get_owner_token_hash,
)
from app.api.schemas import (
    ErrorEnvelope,
    MessageCreateRequest,
    MessageDeleteResponse,
    MessageListResponse,
    MessageOut,
    MessagePatchRequest,
    StopRequest,
    StopResponse,
)
from app.core.db import get_db
from app.domain.idempotency import (
    IdempotencyRequest,
    request_fingerprint,
    validate_idempotency_key,
)
from app.domain.messages import (
    cancel_message,
    enqueue_message,
    list_messages,
    stop_conversation,
    update_message,
)
from app.domain.serialize import (
    attachments_by_message,
    message_dict,
)
from app.domain.token_usage import TokenBudgetExceeded, check_token_budget

router = APIRouter(tags=["messages"])


def _enqueue_process_inbox(*, inbox_event_id: str) -> None:
    from app.worker.tasks import enqueue_process_inbox

    enqueue_process_inbox(inbox_event_id=inbox_event_id)


def _enqueue_cancel_ticket(
    *, ticket_id: str, project_id: str, conversation_id: str
) -> None:
    from app.worker.tasks import enqueue_cancel_ticket

    enqueue_cancel_ticket(
        ticket_id=ticket_id,
        project_id=project_id,
        conversation_id=conversation_id,
    )


@router.get(
    "/api/conversations/{conversation_id}/messages",
    response_model=MessageListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List conversation messages (oldest-to-newest within a page)",
)
def get_conversation_messages(
    conversation_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    items, next_cursor = list_messages(
        session,
        conversation,
        status=status,
        limit=limit,
        cursor=cursor,
    )
    attachment_map = attachments_by_message(session, [item.id for item in items])
    return {
        "items": [
            message_dict(session, item, attachments=attachment_map.get(item.id, []))
            for item in items
        ],
        "next_cursor": next_cursor,
    }


@router.post(
    "/api/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=202,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Enqueue a user message",
)
def post_conversation_message(
    conversation_id: str,
    payload: MessageCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    try:
        check_token_budget(
            session,
            owner_token_hash=owner_token_hash,
            project_id=conversation.project_id,
        )
    except TokenBudgetExceeded as exc:
        raise exc.to_app_error() from exc
    key = validate_idempotency_key(idempotency_key)
    idempotency = None
    if key is not None:
        idempotency = IdempotencyRequest(
            owner_token_hash=owner_token_hash,
            route=f"POST /api/conversations/{conversation.id}/messages",
            key=key,
            request_hash=request_fingerprint(
                {"content": payload.content, "attachment_ids": payload.attachment_ids}
            ),
        )
    outcome = enqueue_message(
        session,
        conversation,
        content_raw=payload.content,
        attachment_ids=payload.attachment_ids,
        source="chat",
        response_builder=lambda _message, message_payload: message_payload,
        idempotency=idempotency,
    )
    if outcome.replayed:
        return outcome.response_body
    session.commit()
    if outcome.inbox_event_id is not None:
        _enqueue_process_inbox(inbox_event_id=outcome.inbox_event_id)
    return outcome.response_body


@router.patch(
    "/api/messages/{message_id}",
    response_model=MessageOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Edit a queued user message",
)
def patch_message_endpoint(
    message_id: str,
    payload: MessagePatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    message = get_message_or_404(session, owner_token_hash, message_id)
    fields = payload.model_fields_set
    updated = update_message(
        session,
        message.id,
        content_set="content" in fields,
        content_raw=payload.content,
        attachments_set="attachment_ids" in fields,
        attachment_ids=payload.attachment_ids,
    )
    session.commit()
    return message_dict(session, updated)


@router.delete(
    "/api/messages/{message_id}",
    response_model=MessageDeleteResponse,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
    summary="Cancel a queued user message (soft delete)",
)
def delete_message_endpoint(
    message_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    message = get_message_or_404(session, owner_token_hash, message_id)
    cancelled, _changed = cancel_message(session, message.id)
    session.commit()
    return {"id": str(cancelled.id), "status": cancelled.status}


@router.post(
    "/api/conversations/{conversation_id}/stop",
    response_model=StopResponse,
    responses={
        200: {"model": StopResponse},
        202: {"model": StopResponse},
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
    },
    summary="Stop the active run for a conversation (idempotent)",
)
def stop_conversation_endpoint(
    conversation_id: str,
    response: Response,
    payload: StopRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    cancel_queued = payload.cancel_queued if payload is not None else True
    outcome = stop_conversation(session, conversation, cancel_queued=cancel_queued)
    session.commit()
    if outcome.enqueue_cancel is not None:
        ticket_id, project_id, conv_id = outcome.enqueue_cancel
        _enqueue_cancel_ticket(
            ticket_id=ticket_id,
            project_id=project_id,
            conversation_id=conv_id,
        )
    response.status_code = 202 if outcome.stopped else 200
    return outcome.response
