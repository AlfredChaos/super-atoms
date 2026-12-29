"""HITL request responses (docs/api/03 §5, docs/api/12)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.domain.connectors import finalize_connector_oauth_request
from app.domain.events import append_event
from app.domain.models import Card, Policy, Project, Request
from app.domain.serialize import card_dict, iso, public_request_payload, request_dict
from app.domain.workspace import create_default_policy

REQUEST_KINDS = ("approval", "question", "oauth")


@dataclass
class RequestRespondOutcome:
    request: Request
    card: Card | None
    accepted: bool
    idempotent: bool
    enqueue_resume: bool


def _json_equal(left: Any, right: Any) -> bool:
    try:
        return json.dumps(left, sort_keys=True, ensure_ascii=False) == json.dumps(
            right, sort_keys=True, ensure_ascii=False
        )
    except (TypeError, ValueError):
        return left == right


def _invalid_action(action: str, kind: str) -> AppError:
    return AppError(
        "invalid_action",
        f"Action '{action}' is not valid for kind '{kind}'",
        status_code=422,
        details={"action": action, "kind": kind},
    )


def _validate_action(kind: str, action: str, value: Any) -> None:
    if kind == "approval":
        if action not in ("approve", "deny", "always_allow"):
            raise _invalid_action(action, kind)
        if value is not None and not isinstance(value, str):
            raise AppError(
                "validation_error",
                "value for approval must be a string remark",
                status_code=422,
                details={"field": "value"},
            )
        return
    if kind == "question":
        if action != "answer":
            raise _invalid_action(action, kind)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise AppError(
                "validation_error",
                "value is required for question answers",
                status_code=422,
                details={"field": "value"},
            )
        return
    if kind == "oauth":
        if action not in ("complete", "cancel"):
            raise _invalid_action(action, kind)
        if value is not None and not isinstance(value, (dict, str)):
            raise AppError(
                "validation_error",
                "value for oauth must be an object or string",
                status_code=422,
                details={"field": "value"},
            )
        return
    raise _invalid_action(action, kind)


def _find_card(session: Session, request: Request) -> Card | None:
    if request.card_id is not None:
        card = session.scalar(
            select(Card)
            .where(Card.id == request.card_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if card is not None:
            return card
    return session.scalar(
        select(Card)
        .where(Card.request_id == request.id)
        .order_by(Card.created_at.asc())
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _append_always_allow_rule(
    session: Session, request: Request, *, now: datetime, note: str | None
) -> None:
    policy = session.scalar(
        select(Policy)
        .where(Policy.project_id == request.project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if policy is None:
        project = session.get(Project, request.project_id)
        if project is None:
            raise AppError("project_not_found", "Project not found", status_code=404)
        policy = create_default_policy(session, project)
    rules = list(policy.rules) if isinstance(policy.rules, list) else []
    rules.append(
        {
            "id": f"rule_{request.id}",
            "type": "always_allow",
            "request_id": str(request.id),
            "kind": request.kind,
            "ticket_id": str(request.ticket_id) if request.ticket_id else None,
            "conversation_id": (
                str(request.conversation_id) if request.conversation_id else None
            ),
            "payload": public_request_payload(request.payload),
            "note": note,
            "created_at": iso(now),
        }
    )
    policy.rules = rules
    policy.updated_at = now


def respond_to_request(
    session: Session,
    request_id: uuid.UUID,
    *,
    action: str,
    value: Any,
) -> RequestRespondOutcome:
    request = session.scalar(
        select(Request)
        .where(Request.id == request_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if request is None:
        raise AppError("request_not_found", "Request not found", status_code=404)

    _validate_action(request.kind, action, value)
    now = datetime.now(UTC)

    if request.status == "expired":
        raise AppError("request_expired", "Request has expired", status_code=410)
    if request.status == "cancelled":
        raise AppError("request_cancelled", "Request was cancelled", status_code=409)

    if request.status == "pending" and request.expires_at is not None:
        expires_at = request.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= now:
            request.status = "expired"
            request.updated_at = now
            card = _find_card(session, request)
            if card is not None and card.state == "pending":
                card.state = "expired"
                card.completed_at = now
                card.updated_at = now
            session.flush()
            append_event(
                session,
                request.project_id,
                "request.updated",
                conversation_id=request.conversation_id,
                ticket_id=request.ticket_id,
                data={"request": request_dict(request), "summary": "请求已过期"},
            )
            if card is not None:
                append_event(
                    session,
                    request.project_id,
                    "card.updated",
                    conversation_id=card.conversation_id,
                    ticket_id=card.ticket_id,
                    data={"card": card_dict(card), "summary": "卡片已过期"},
                )
            session.commit()
            raise AppError("request_expired", "Request has expired", status_code=410)

    if request.status == "answered":
        card = _find_card(session, request)
        if request.action == action and _json_equal(request.value, value):
            return RequestRespondOutcome(
                request=request,
                card=card,
                accepted=True,
                idempotent=True,
                enqueue_resume=False,
            )
        raise AppError(
            "request_already_answered",
            "Request was already answered with a different response",
            status_code=409,
            details={"request_id": str(request.id)},
        )

    if request.status != "pending":
        raise AppError("conflict", "Request state does not allow this action", status_code=409)

    if request.kind == "oauth" and action in ("complete", "cancel"):
        finalize_connector_oauth_request(
            session, request, action=action, settings=get_settings()
        )

    if action == "always_allow":
        _append_always_allow_rule(session, request, now=now, note=value)

    request.status = "answered"
    request.action = action
    request.value = value
    request.answered_at = now
    request.updated_at = now
    session.flush()

    card = _find_card(session, request)
    card_changed = False
    if card is not None:
        if request.card_id is None:
            request.card_id = card.id
        if card.state == "pending":
            if action == "cancel":
                card.state = "cancelled"
            elif request.kind == "oauth":
                card.state = "completed"
            else:
                card.state = "answered"
            card.completed_at = now
            card.updated_at = now
            card_changed = True

    append_event(
        session,
        request.project_id,
        "request.updated",
        conversation_id=request.conversation_id,
        ticket_id=request.ticket_id,
        data={"request": request_dict(request), "summary": f"请求已响应: {action}"},
    )
    if card is not None and card_changed:
        append_event(
            session,
            request.project_id,
            "card.updated",
            conversation_id=card.conversation_id,
            ticket_id=card.ticket_id,
            data={"card": card_dict(card), "summary": "卡片状态已同步"},
        )
    session.flush()
    return RequestRespondOutcome(
        request=request,
        card=card,
        accepted=True,
        idempotent=False,
        enqueue_resume=True,
    )
