"""Shared FastAPI dependencies: owner auth and resource lookup."""

from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.models import (
    Card,
    Conversation,
    Message,
    Owner,
    Project,
)
from app.domain.models import Request as HitlRequest
from app.domain.templates import FEATURES_BASE, LIMITS
from app.domain.workspace import (
    OWNER_COOKIE_NAME,
    demo_shared_owner_token_hash,
    hash_owner_token,
)


def parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def authenticate_owner(request: Request, session: Session) -> str:
    settings = get_settings()
    if settings.demo_shared_owner:
        # ADR-0017: every visitor resolves to the shared demo owner; any
        # per-device cookie is ignored (no new owner rows are created here).
        token_hash = demo_shared_owner_token_hash(settings)
        if session.get(Owner, token_hash) is None:
            raise AppError("unauthenticated", "Authentication required", status_code=401)
        return token_hash
    token = request.cookies.get(OWNER_COOKIE_NAME)
    if not token:
        raise AppError("unauthenticated", "Authentication required", status_code=401)
    token_hash = hash_owner_token(token)
    owner = session.get(Owner, token_hash)
    if owner is None:
        raise AppError("unauthenticated", "Authentication required", status_code=401)
    return token_hash


def get_owner_token_hash(
    request: Request,
    session: Session = Depends(get_db),
) -> str:
    return authenticate_owner(request, session)


def get_project_or_404(
    session: Session, owner_token_hash: str, project_id: str
) -> Project:
    parsed = parse_uuid(project_id)
    if parsed is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    project = session.scalar(
        select(Project).where(
            Project.id == parsed,
            Project.owner_token_hash == owner_token_hash,
        )
    )
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project


def get_conversation_or_404(
    session: Session, owner_token_hash: str, conversation_id: str
) -> Conversation:
    parsed = parse_uuid(conversation_id)
    if parsed is None:
        raise AppError("conversation_not_found", "Conversation not found", status_code=404)
    conversation = session.scalar(
        select(Conversation)
        .join(Project, Project.id == Conversation.project_id)
        .where(
            Conversation.id == parsed,
            Project.owner_token_hash == owner_token_hash,
        )
    )
    if conversation is None:
        raise AppError("conversation_not_found", "Conversation not found", status_code=404)
    return conversation


def get_message_or_404(session: Session, owner_token_hash: str, message_id: str) -> Message:
    parsed = parse_uuid(message_id)
    if parsed is None:
        raise AppError("message_not_found", "Message not found", status_code=404)
    message = session.scalar(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(Project, Project.id == Conversation.project_id)
        .where(Message.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if message is None:
        raise AppError("message_not_found", "Message not found", status_code=404)
    return message


def get_card_or_404(session: Session, owner_token_hash: str, card_id: str) -> Card:
    parsed = parse_uuid(card_id)
    if parsed is None:
        raise AppError("card_not_found", "Card not found", status_code=404)
    card = session.scalar(
        select(Card)
        .join(Project, Project.id == Card.project_id)
        .where(Card.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if card is None:
        raise AppError("card_not_found", "Card not found", status_code=404)
    return card


def get_request_or_404(
    session: Session, owner_token_hash: str, request_id: str
) -> HitlRequest:
    parsed = parse_uuid(request_id)
    if parsed is None:
        raise AppError("request_not_found", "Request not found", status_code=404)
    request = session.scalar(
        select(HitlRequest)
        .join(Project, Project.id == HitlRequest.project_id)
        .where(HitlRequest.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if request is None:
        raise AppError("request_not_found", "Request not found", status_code=404)
    return request


def features_payload(settings: Settings) -> dict[str, object]:
    return {
        **FEATURES_BASE,
        "demo_tools": bool(settings.demo_tools_enabled),
        "demo_shared_owner": bool(settings.demo_shared_owner),
        "aigc": "mock",
        "custom_agents": False,
    }


def limits_payload() -> dict[str, object]:
    return dict(LIMITS)
