"""Shared FastAPI dependencies: owner auth and project lookup."""

from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.models import Owner, Project
from app.domain.templates import FEATURES_BASE, LIMITS
from app.domain.workspace import OWNER_COOKIE_NAME, hash_owner_token


def parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def get_owner_token_hash(
    request: Request,
    session: Session = Depends(get_db),
) -> str:
    token = request.cookies.get(OWNER_COOKIE_NAME)
    if not token:
        raise AppError("unauthenticated", "Authentication required", status_code=401)
    token_hash = hash_owner_token(token)
    owner = session.get(Owner, token_hash)
    if owner is None:
        raise AppError("unauthenticated", "Authentication required", status_code=401)
    return token_hash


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


def features_payload(settings: Settings) -> dict[str, object]:
    return {
        **FEATURES_BASE,
        "demo_tools": bool(settings.demo_tools_enabled),
        "aigc": "mock",
        "custom_agents": False,
    }


def limits_payload() -> dict[str, object]:
    return dict(LIMITS)
