"""Home aggregate and home message submission (docs/api/01 §3)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_owner_token_hash,
    parse_uuid,
)
from app.api.schemas import (
    ErrorEnvelope,
    HomeMessageRequest,
    HomeMessageResponse,
    HomeResponse,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.models import (
    AgentDefinition,
    Asset,
    Conversation,
    ConversationAgent,
    InboxEvent,
    Message,
    MessageAttachment,
    Project,
    ProjectEvent,
    Request,
)
from app.domain.serialize import (
    iso,
    issue_progress_counts,
    message_dict,
)
from app.domain.templates import HOME_SUGGESTIONS, LIMITS
from app.domain.workspace import ensure_owner_workspace

router = APIRouter(tags=["home"])

MAX_MESSAGE_CHARS = int(LIMITS["message_chars"])
MAX_QUEUE = int(LIMITS["conversation_queue"])
MAX_ATTACHMENTS = int(LIMITS["message_attachments"])


def _now() -> datetime:
    return datetime.now(UTC)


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
    default_project = session.scalar(
        select(Project).where(
            Project.owner_token_hash == owner_token_hash,
            Project.is_default.is_(True),
        )
    )
    if default_project is None:
        default_project = ensure_owner_workspace(session, owner_token_hash)
        session.commit()

    filter_project: uuid.UUID | None = None
    if project_id:
        parsed = parse_uuid(project_id)
        if parsed is None:
            raise AppError("project_not_found", "Project not found", status_code=404)
        exists = session.scalar(
            select(Project.id).where(
                Project.id == parsed,
                Project.owner_token_hash == owner_token_hash,
            )
        )
        if exists is None:
            raise AppError("project_not_found", "Project not found", status_code=404)
        filter_project = parsed

    projects = list(
        session.scalars(
            select(Project)
            .where(Project.owner_token_hash == owner_token_hash)
            .order_by(Project.is_default.desc(), Project.created_at.asc())
        ).all()
    )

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

    home_projects = []
    for project in projects:
        progress = issue_progress_counts(session, project.id)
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


def _resolve_attachments(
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


def _get_or_create_main_conversation(
    session: Session, project: Project
) -> tuple[Conversation, bool]:
    conversation = session.scalar(
        select(Conversation)
        .where(Conversation.project_id == project.id, Conversation.title == "主聊天")
        .order_by(Conversation.created_at.asc())
        .limit(1)
    )
    if conversation is not None:
        return conversation, False
    conversation_id = uuid.uuid4()
    conversation = Conversation(
        id=conversation_id,
        project_id=project.id,
        title="主聊天",
        thread_key=str(conversation_id),
        status="active",
        current_branch=project.default_branch,
        current_version_id=None,
    )
    session.add(conversation)
    session.flush()
    agents = list(
        session.scalars(
            select(AgentDefinition)
            .where(
                AgentDefinition.project_id == project.id,
                AgentDefinition.is_template.is_(False),
            )
            .order_by(AgentDefinition.created_at.asc())
        ).all()
    )
    for agent in agents:
        session.add(
            ConversationAgent(
                conversation_id=conversation.id,
                agent_definition_id=agent.id,
            )
        )
    return conversation, True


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
) -> dict:
    content = payload.content.strip()
    if not content:
        raise AppError("empty_message", "Message content must not be empty", status_code=422)
    if len(payload.content) > MAX_MESSAGE_CHARS or len(content) > MAX_MESSAGE_CHARS:
        raise AppError(
            "message_too_long",
            f"Message exceeds {MAX_MESSAGE_CHARS} characters",
            status_code=422,
        )

    default_project = session.scalar(
        select(Project).where(
            Project.owner_token_hash == owner_token_hash,
            Project.is_default.is_(True),
        )
    )
    if default_project is None:
        default_project = ensure_owner_workspace(session, owner_token_hash)

    assets = _resolve_attachments(session, default_project.id, payload.attachment_ids)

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
        created_conversation = False
        conversation = session.scalar(
            select(Conversation)
            .where(Conversation.id == conversation.id)
            .with_for_update()
        )
        assert conversation is not None
    else:
        conversation, created_conversation = _get_or_create_main_conversation(
            session, default_project
        )
        conversation = session.scalar(
            select(Conversation)
            .where(Conversation.id == conversation.id)
            .with_for_update()
        )
        assert conversation is not None

    now = _now()
    if created_conversation:
        session.add(
            ProjectEvent(
                project_id=default_project.id,
                type="conversation.created",
                conversation_id=conversation.id,
                payload={
                    "conversation": {
                        "id": str(conversation.id),
                        "title": conversation.title,
                    }
                },
            )
        )

    active_count = int(
        session.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == "user",
                Message.status.in_(("queued", "processing")),
            )
        )
        or 0
    )
    if active_count >= MAX_QUEUE:
        raise AppError(
            "message_queue_full",
            "Conversation queue is full",
            status_code=409,
        )

    max_order = session.scalar(
        select(func.max(Message.queue_order)).where(
            Message.conversation_id == conversation.id,
            Message.role == "user",
        )
    )
    queue_order = int(max_order or 0) + 1
    message_id = uuid.uuid4()
    message = Message(
        id=message_id,
        project_id=default_project.id,
        conversation_id=conversation.id,
        role="user",
        agent_key=None,
        status="queued",
        queue_order=queue_order,
        content=content,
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

    session.add(
        InboxEvent(
            project_id=default_project.id,
            source="home",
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
    )

    session.add(
        ProjectEvent(
            project_id=default_project.id,
            type="message.created",
            conversation_id=conversation.id,
            payload={
                "message": {
                    "id": str(message.id),
                    "role": "user",
                    "status": "queued",
                    "queue_order": queue_order,
                }
            },
        )
    )
    conversation.last_message_at = now
    conversation.updated_at = now
    default_project.last_activity_at = now
    session.commit()

    return {
        "project_id": str(default_project.id),
        "conversation_id": str(conversation.id),
        "message": message_dict(session, message),
    }
