"""Projects CRUD, default switching and overview (docs/api/02)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404, parse_uuid
from app.api.schemas import (
    ErrorEnvelope,
    ProjectCreateRequest,
    ProjectListResponse,
    ProjectOut,
    ProjectOverviewResponse,
    ProjectPatchRequest,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.models import Conversation, Project, ProjectEvent
from app.domain.overview import build_project_overview
from app.domain.publishing import validate_slug
from app.domain.serialize import (
    progress_from_columns,
    project_dict,
    project_with_progress_select,
)
from app.domain.workspace import create_project, set_default_project

router = APIRouter(tags=["projects"])

READONLY_PROJECT_FIELDS = ("key", "is_default", "head_version_id", "published_version_id")


def _now() -> datetime:
    return datetime.now(UTC)


def _encode_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str | None) -> int:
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
    "/api/projects",
    response_model=ProjectListResponse,
    responses={401: {"model": ErrorEnvelope}},
    summary="List projects owned by the current anonymous owner",
)
def list_projects(
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    bounded_limit = min(max(limit, 1), 200)
    offset = _decode_cursor(cursor)

    query = project_with_progress_select().where(
        Project.owner_token_hash == owner_token_hash
    )
    if status:
        query = query.where(Project.status == status)
    if priority:
        query = query.where(Project.priority == priority)
    if q and q.strip():
        query = query.where(Project.name.ilike(f"%{q.strip()}%"))

    rows = list(
        session.execute(
            query.order_by(Project.updated_at.desc(), Project.id.desc())
            .offset(offset)
            .limit(bounded_limit + 1)
        ).all()
    )
    has_more = len(rows) > bounded_limit
    items = rows[:bounded_limit]
    return {
        "items": [
            project_dict(
                session,
                row[0],
                settings,
                issue_progress=progress_from_columns(row[1:]),
            )
            for row in items
        ],
        "next_cursor": _encode_cursor(offset + bounded_limit) if has_more else None,
    }


@router.post(
    "/api/projects",
    response_model=ProjectOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create an empty project (clones four project agents + policies)",
)
def create_project_endpoint(
    payload: ProjectCreateRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    data = payload or ProjectCreateRequest()
    project = create_project(
        session,
        owner_token_hash,
        name=data.name,
        description=data.description or "",
        priority=data.priority or "P1",
        tags=list(data.tags or []),
    )
    session.commit()
    return project_dict(session, project, settings)


@router.get(
    "/api/projects/{project_id}",
    response_model=ProjectOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get a project",
)
def get_project(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    parsed = parse_uuid(project_id)
    row = None
    if parsed is not None:
        row = session.execute(
            project_with_progress_select().where(
                Project.id == parsed,
                Project.owner_token_hash == owner_token_hash,
            )
        ).first()
    if row is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project_dict(
        session,
        row[0],
        get_settings(),
        issue_progress=progress_from_columns(row[1:]),
    )


@router.patch(
    "/api/projects/{project_id}",
    response_model=ProjectOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update mutable project fields",
)
def patch_project(
    project_id: str,
    payload: ProjectPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    project = get_project_or_404(session, owner_token_hash, project_id)
    fields_set = payload.model_fields_set

    forbidden = [name for name in READONLY_PROJECT_FIELDS if name in fields_set]
    if forbidden:
        raise AppError(
            "readonly_field",
            f"Fields are read-only: {', '.join(forbidden)}",
            status_code=422,
            details={"fields": forbidden},
        )

    changed = False
    if "name" in fields_set:
        if payload.name is None or not payload.name.strip():
            raise AppError("validation_error", "name must not be empty", status_code=422)
        project.name = payload.name.strip()
        changed = True
    if "description" in fields_set:
        project.description = payload.description or ""
        changed = True
    if "status" in fields_set:
        if payload.status is None:
            raise AppError("validation_error", "status must not be null", status_code=422)
        project.status = payload.status
        changed = True
    if "priority" in fields_set:
        if payload.priority is None:
            raise AppError("validation_error", "priority must not be null", status_code=422)
        project.priority = payload.priority
        changed = True
    if "tags" in fields_set:
        project.tags = list(payload.tags or [])
        changed = True
    if "slug" in fields_set:
        slug = payload.slug
        if not isinstance(slug, str) or not slug:
            raise AppError("invalid_slug", "Invalid project slug", status_code=422)
        validate_slug(slug)
        if project.published_at is not None and slug != project.slug:
            raise AppError(
                "slug_locked",
                "Project slug cannot change after first publish",
                status_code=409,
            )
        if slug != project.slug:
            taken = session.scalar(
                select(Project.id).where(Project.slug == slug, Project.id != project.id)
            )
            if taken is not None:
                raise AppError("slug_taken", "Project slug is already taken", status_code=409)
            project.slug = slug
            changed = True

    if changed:
        now = _now()
        project.updated_at = now
        project.last_activity_at = now
        session.add(
            ProjectEvent(
                project_id=project.id,
                type="project.updated",
                payload={
                    "project_id": str(project.id),
                    "name": project.name,
                    "status": project.status,
                    "priority": project.priority,
                    "slug": project.slug,
                    "head_version_id": (
                        str(project.head_version_id) if project.head_version_id else None
                    ),
                    "published_version_id": (
                        str(project.published_version_id)
                        if project.published_version_id
                        else None
                    ),
                    "summary": f"Project updated: {project.name}",
                },
            )
        )
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise AppError(
                "slug_taken", "Project slug is already taken", status_code=409
            ) from exc
    return project_dict(session, project, settings)


@router.post(
    "/api/projects/{project_id}/set-default",
    response_model=ProjectOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
    },
    summary="Switch the owner's single default project atomically",
)
def set_default_project_endpoint(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    project = get_project_or_404(session, owner_token_hash, project_id)
    project = set_default_project(session, owner_token_hash, project)
    session.commit()
    return project_dict(session, project, settings)


@router.get(
    "/api/projects/{project_id}/overview",
    response_model=ProjectOverviewResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
    },
    summary="Project workspace overview aggregate",
)
def get_project_overview(
    project_id: str,
    conversation_id: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    parsed_project = parse_uuid(project_id)
    row = None
    if parsed_project is not None:
        row = session.execute(
            project_with_progress_select().where(
                Project.id == parsed_project,
                Project.owner_token_hash == owner_token_hash,
            )
        ).first()
    if row is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    project = row[0]
    issue_progress = progress_from_columns(row[1:])

    conversation: Conversation | None = None
    if conversation_id:
        parsed_conversation = parse_uuid(conversation_id)
        if parsed_conversation is None:
            raise AppError("conversation_not_found", "Conversation not found", status_code=404)
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == parsed_conversation,
                Conversation.project_id == project.id,
            )
        )
        if conversation is None:
            raise AppError("conversation_not_found", "Conversation not found", status_code=404)
    return build_project_overview(
        session,
        project,
        settings=settings,
        conversation=conversation,
        issue_progress=issue_progress,
    )
