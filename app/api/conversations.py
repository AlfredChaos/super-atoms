"""Conversations and team endpoints (docs/api/03 §2)."""

from __future__ import annotations

import base64
import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_conversation_or_404,
    get_owner_token_hash,
    get_project_or_404,
)
from app.api.schemas import (
    ConversationCreateRequest,
    ConversationListResponse,
    ConversationOut,
    ConversationPatchRequest,
    ErrorEnvelope,
    TeamPutRequest,
    TeamResponse,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.conversations import (
    create_conversation,
    patch_conversation,
    resolve_team,
    set_team,
)
from app.domain.models import Conversation
from app.domain.serialize import (
    agent_summary_dict,
    batch_conversation_teams,
    conversation_dict,
    queued_counts,
)

router = APIRouter(tags=["conversations"])

CONVERSATION_STATUSES = ("active", "archived")


def _encode_offset(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        payload = json.loads(raw)
        offset = int(payload["offset"])
        if offset < 0:
            raise ValueError
        return offset
    except Exception as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc


@router.get(
    "/api/projects/{project_id}/conversations",
    response_model=ConversationListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List project conversations by last activity",
)
def list_conversations(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    if status is not None and status not in CONVERSATION_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid conversation status filter",
            status_code=422,
            details={"field": "status"},
        )
    bounded = min(max(limit, 1), 200)
    offset = _decode_offset(cursor)

    query = select(Conversation).where(Conversation.project_id == project.id)
    if status is not None:
        query = query.where(Conversation.status == status)
    rows = list(
        session.scalars(
            query.order_by(
                Conversation.last_message_at.desc().nulls_last(),
                Conversation.created_at.desc(),
                Conversation.id.desc(),
            )
            .offset(offset)
            .limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    page = rows[:bounded]
    conversation_ids = [conversation.id for conversation in page]
    teams = batch_conversation_teams(session, conversation_ids)
    counts = queued_counts(session, conversation_ids)
    return {
        "items": [
            conversation_dict(
                session,
                conversation,
                team_agents=teams.get(conversation.id, []),
                queued_count=counts.get(conversation.id, 0),
            )
            for conversation in page
        ],
        "next_cursor": _encode_offset(offset + bounded) if has_more else None,
    }


@router.post(
    "/api/projects/{project_id}/conversations",
    response_model=ConversationOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create a project conversation",
)
def create_conversation_endpoint(
    project_id: str,
    payload: ConversationCreateRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    data = payload or ConversationCreateRequest()
    conversation = create_conversation(
        session,
        project,
        title=data.title,
        agent_ids=data.agent_ids,
    )
    session.commit()
    return conversation_dict(session, conversation)


@router.get(
    "/api/conversations/{conversation_id}",
    response_model=ConversationOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get a conversation",
)
def get_conversation(
    conversation_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    return conversation_dict(session, conversation)


@router.patch(
    "/api/conversations/{conversation_id}",
    response_model=ConversationOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update conversation title/branch/version baseline",
)
def patch_conversation_endpoint(
    conversation_id: str,
    payload: ConversationPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    fields = payload.model_fields_set
    updated = patch_conversation(
        session,
        conversation,
        title_set="title" in fields,
        title=payload.title,
        branch_set="current_branch" in fields,
        current_branch=payload.current_branch,
        version_set="current_version_id" in fields,
        current_version_id=payload.current_version_id,
    )
    session.commit()
    return conversation_dict(session, updated)


@router.get(
    "/api/conversations/{conversation_id}/team",
    response_model=TeamResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get schedulable team for a conversation",
)
def get_conversation_team(
    conversation_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    agents = resolve_team(session, conversation)
    return {"items": [agent_summary_dict(agent) for agent in agents]}


@router.put(
    "/api/conversations/{conversation_id}/team",
    response_model=TeamResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Replace schedulable team for a conversation",
)
def put_conversation_team(
    conversation_id: str,
    payload: TeamPutRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    conversation = get_conversation_or_404(session, owner_token_hash, conversation_id)
    agents = set_team(session, conversation, payload.agent_ids)
    session.commit()
    return {"items": [agent_summary_dict(agent) for agent in agents]}
