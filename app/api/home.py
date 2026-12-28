"""Home aggregate and home message submission (docs/api/01 §3, 03 §3)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, parse_uuid
from app.api.schemas import (
    ErrorEnvelope,
    HomeMessageRequest,
    HomeMessageResponse,
    HomeResponse,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.conversations import ensure_main_conversation
from app.domain.idempotency import (
    IdempotencyRequest,
    request_fingerprint,
    validate_idempotency_key,
)
from app.domain.messages import enqueue_message
from app.domain.models import (
    Conversation,
    Project,
    Request,
)
from app.domain.serialize import (
    iso,
    issue_progress_counts_by_project,
)
from app.domain.templates import HOME_SUGGESTIONS
from app.domain.workspace import ensure_owner_workspace

router = APIRouter(tags=["home"])


def _enqueue_process_inbox(*, inbox_event_id: str) -> None:
    from app.worker.tasks import enqueue_process_inbox

    enqueue_process_inbox(inbox_event_id=inbox_event_id)


@router.get(
    "/api/home",
    response_model=HomeResponse,
    responses={401: {"model": ErrorEnvelope}},
    summary="Home aggregate for the anonymous owner",
)
def get_home(
    project_id: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    projects = list(
        session.scalars(
            select(Project)
            .where(Project.owner_token_hash == owner_token_hash)
            .order_by(Project.is_default.desc(), Project.created_at.asc())
        ).all()
    )
    default_project = next((item for item in projects if item.is_default), None)
    if default_project is None:
        default_project = ensure_owner_workspace(session, owner_token_hash)
        session.commit()
        projects = list(
            session.scalars(
                select(Project)
                .where(Project.owner_token_hash == owner_token_hash)
                .order_by(Project.is_default.desc(), Project.created_at.asc())
            ).all()
        )

    filter_project: uuid.UUID | None = None
    if project_id:
        parsed = parse_uuid(project_id)
        if parsed is None:
            raise AppError("project_not_found", "Project not found", status_code=404)
        if not any(item.id == parsed for item in projects):
            raise AppError("project_not_found", "Project not found", status_code=404)
        filter_project = parsed

    needs_query = (
        select(func.count())
        .select_from(Request)
        .join(Project, Project.id == Request.project_id)
        .where(
            Project.owner_token_hash == owner_token_hash,
            Request.status == "pending",
        )
    )
    if filter_project is not None:
        needs_query = needs_query.where(Request.project_id == filter_project)
    needs_you_count = int(session.scalar(needs_query) or 0)

    conversations = list(
        session.scalars(
            select(Conversation)
            .join(Project, Project.id == Conversation.project_id)
            .where(Project.owner_token_hash == owner_token_hash)
            .order_by(
                Conversation.last_message_at.desc().nulls_last(),
                Conversation.created_at.desc(),
            )
            .limit(5)
        ).all()
    )

    progress_by_project = issue_progress_counts_by_project(
        session, [project.id for project in projects]
    )
    home_projects = []
    for project in projects:
        progress = progress_by_project.get(project.id, {"done": 0, "total": 0})
        home_projects.append(
            {
                "id": str(project.id),
                "key": project.key,
                "name": project.name,
                "is_default": project.is_default,
                "status": project.status,
                "priority": project.priority,
                "issue_progress": {"done": progress["done"], "total": progress["total"]},
            }
        )

    return {
        "default_project": {
            "id": str(default_project.id),
            "key": default_project.key,
            "name": default_project.name,
            "is_default": default_project.is_default,
        },
        "projects": home_projects,
        "needs_you_count": needs_you_count,
        "recent_conversations": [
            {
                "id": str(conversation.id),
                "project_id": str(conversation.project_id),
                "title": conversation.title,
                "status": conversation.status,
                "last_message_at": iso(conversation.last_message_at),
                "created_at": iso(conversation.created_at),
            }
            for conversation in conversations
        ],
        "suggestions": [dict(item) for item in HOME_SUGGESTIONS],
    }


@router.post(
    "/api/home/messages",
    response_model=HomeMessageResponse,
    status_code=202,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Submit a home message into the default project queue",
)
def post_home_message(
    payload: HomeMessageRequest,
    response: Response,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    default_project = session.scalar(
        select(Project).where(
            Project.owner_token_hash == owner_token_hash,
            Project.is_default.is_(True),
        )
    )
    if default_project is None:
        default_project = ensure_owner_workspace(session, owner_token_hash)

    if payload.conversation_id:
        parsed_conversation = parse_uuid(payload.conversation_id)
        if parsed_conversation is None:
            raise AppError("conversation_not_found", "Conversation not found", status_code=404)
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == parsed_conversation,
                Conversation.project_id == default_project.id,
            )
        )
        if conversation is None:
            raise AppError("conversation_not_found", "Conversation not found", status_code=404)
    else:
        conversation, _created = ensure_main_conversation(session, default_project)

    from app.domain.token_usage import TokenBudgetExceeded, check_token_budget

    try:
        check_token_budget(
            session,
            owner_token_hash=owner_token_hash,
            project_id=default_project.id,
        )
    except TokenBudgetExceeded as exc:
        raise exc.to_app_error() from exc
    key = validate_idempotency_key(idempotency_key)
    idempotency = None
    if key is not None:
        idempotency = IdempotencyRequest(
            owner_token_hash=owner_token_hash,
            route="POST /api/home/messages",
            key=key,
            request_hash=request_fingerprint(
                {"content": payload.content, "attachment_ids": payload.attachment_ids}
            ),
        )

    project_id_str = str(default_project.id)
    conversation_id_str = str(conversation.id)
    outcome = enqueue_message(
        session,
        conversation,
        content_raw=payload.content,
        attachment_ids=payload.attachment_ids,
        source="home",
        response_builder=lambda _message, message_payload: {
            "project_id": project_id_str,
            "conversation_id": conversation_id_str,
            "message": message_payload,
        },
        idempotency=idempotency,
    )
    if outcome.replayed:
        return outcome.response_body

    session.commit()
    if outcome.inbox_event_id is not None:
        _enqueue_process_inbox(inbox_event_id=outcome.inbox_event_id)
    return outcome.response_body
