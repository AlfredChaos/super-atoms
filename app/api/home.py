# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""Home aggregate and home message submission (docs/api/01 §3, 03 §3)."""

from __future__ import annotations

import re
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
from app.domain.conversations import MainConversationRace, ensure_main_conversation
from app.domain.events import append_event
from app.domain.home_router import (
    HOME_ROUTE_PROJECT_DESCRIPTION_CHARS,
    HOME_ROUTE_PROJECT_NAME_CHARS,
    HomeRouteDecision,
)
from app.domain.idempotency import (
    IdempotencyRequest,
    find_replayed_response,
    request_fingerprint,
    validate_idempotency_key,
)
from app.domain.messages import enqueue_message, validate_content
from app.domain.models import (
    Conversation,
    Issue,
    Project,
    Request,
)
from app.domain.serialize import (
    iso,
    progress_from_columns,
    project_with_progress_select,
)
from app.domain.templates import (
    DEFAULT_PROJECT_KEY,
    DEFAULT_PROJECT_NAME,
    HOME_SUGGESTIONS,
)
from app.domain.token_usage import TokenBudgetExceeded, check_token_budget
from app.domain.workspace import create_project, ensure_owner_workspace

router = APIRouter(tags=["home"])

_HOME_ROUTE = "POST /api/home/messages"
_PLACEHOLDER_PROJECT_NAME_RE = re.compile(
    rf"^{re.escape(DEFAULT_PROJECT_NAME)}(?:\s+\d+)?$"
)


def _enqueue_process_inbox(*, inbox_event_id: str) -> None:
    from app.worker.tasks import enqueue_process_inbox

    enqueue_process_inbox(inbox_event_id=inbox_event_id)


def _owner_projects(session: Session, owner_token_hash: str) -> list[Project]:
    return list(
        session.scalars(
            select(Project)
            .where(Project.owner_token_hash == owner_token_hash)
            .order_by(Project.is_default.desc(), Project.created_at.asc())
        ).all()
    )


def _owner_projects_with_progress(session: Session, owner_token_hash: str) -> list:
    return list(
        session.execute(
            project_with_progress_select()
            .where(Project.owner_token_hash == owner_token_hash)
            .order_by(Project.is_default.desc(), Project.created_at.asc())
        ).all()
    )


def _is_reusable_bootstrap_default(
    session: Session, projects: list[Project]
) -> bool:
    """Reuse the untouched bootstrap default project instead of creating another."""
    if len(projects) != 1:
        return False
    project = projects[0]
    if not project.is_default or project.key != DEFAULT_PROJECT_KEY:
        return False
    if not _PLACEHOLDER_PROJECT_NAME_RE.fullmatch((project.name or "").strip()):
        return False
    conversations = session.scalar(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.project_id == project.id)
    )
    issues = session.scalar(
        select(func.count()).select_from(Issue).where(Issue.project_id == project.id)
    )
    return int(conversations or 0) == 0 and int(issues or 0) == 0


def _route_home_message(
    session: Session,
    *,
    owner_token_hash: str,
    default_project: Project,
    projects: list[Project],
    content: str,
) -> HomeRouteDecision:
    """Standalone wrapper around the worker router so tests can monkeypatch it."""
    from app.worker.home_router import route_home_message

    project_docs = [
        {
            "id": str(project.id),
            "key": project.key,
            "name": project.name,
            "description": (project.description or "")[
                :HOME_ROUTE_PROJECT_DESCRIPTION_CHARS
            ],
            "status": project.status,
        }
        for project in projects
    ]
    return route_home_message(
        session,
        owner_token_hash=owner_token_hash,
        default_project_id=str(default_project.id),
        projects=project_docs,
        content=content,
    )


def _fallback_new_project() -> HomeRouteDecision:
    return HomeRouteDecision(
        target="new_project",
        project_id=None,
        project_name=None,
        reason="路由判定失败，回退新建项目",
    )


def _resolve_conversation_target(
    session: Session,
    *,
    owner_token_hash: str,
    conversation_id: str,
) -> tuple[Conversation, Project]:
    parsed = parse_uuid(conversation_id)
    if parsed is None:
        raise AppError(
            "conversation_not_found", "Conversation not found", status_code=404
        )
    row = session.execute(
        select(Conversation, Project)
        .join(Project, Project.id == Conversation.project_id)
        .where(
            Conversation.id == parsed,
            Project.owner_token_hash == owner_token_hash,
        )
    ).first()
    if row is None:
        raise AppError(
            "conversation_not_found", "Conversation not found", status_code=404
        )
    return row[0], row[1]


def _resolve_home_target(
    session: Session, *, owner_token_hash: str, content: str
) -> tuple[Project, Conversation]:
    projects = _owner_projects(session, owner_token_hash)
    if not projects:
        ensure_owner_workspace(session, owner_token_hash)
        projects = _owner_projects(session, owner_token_hash)
    default_project = next(
        (item for item in projects if item.is_default), projects[0]
    )

    if _is_reusable_bootstrap_default(session, projects):
        conversation, _created = ensure_main_conversation(session, default_project)
        return default_project, conversation

    decision: HomeRouteDecision | None = None
    try:
        candidate = _route_home_message(
            session,
            owner_token_hash=owner_token_hash,
            default_project=default_project,
            projects=projects,
            content=content,
        )
        if isinstance(candidate, HomeRouteDecision):
            decision = candidate
    except TokenBudgetExceeded as exc:
        raise exc.to_app_error() from exc
    except Exception:
        decision = None
    if decision is None:
        decision = _fallback_new_project()

    target_project: Project | None = None
    if decision.target == "existing_project" and decision.project_id:
        parsed_project = parse_uuid(decision.project_id)
        if parsed_project is not None:
            target_project = next(
                (item for item in projects if item.id == parsed_project), None
            )
    if target_project is None:
        raw_name = (decision.project_name or "").strip()
        name = raw_name[:HOME_ROUTE_PROJECT_NAME_CHARS] or None
        target_project = create_project(
            session,
            owner_token_hash,
            name=name,
            description=content[:4000],
            priority="P1",
            tags=[],
        )
        _append_project_created_event(session, target_project)
    conversation, _created = ensure_main_conversation(session, target_project)
    return target_project, conversation


def _append_project_created_event(session: Session, project: Project) -> None:
    append_event(
        session,
        project.id,
        "project.updated",
        data={
            "project_id": str(project.id),
            "key": project.key,
            "name": project.name,
            "description": project.description or "",
            "status": project.status,
            "priority": project.priority,
            "slug": project.slug,
            "default_branch": project.default_branch,
            "is_default": bool(project.is_default),
            "head_version_id": None,
            "published_version_id": None,
            "summary": f"创建项目 {project.key} {project.name}",
        },
    )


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
    project_rows = _owner_projects_with_progress(session, owner_token_hash)
    projects = [row[0] for row in project_rows]
    default_project = next((item for item in projects if item.is_default), None)
    if default_project is None:
        default_project = ensure_owner_workspace(session, owner_token_hash)
        session.commit()
        project_rows = _owner_projects_with_progress(session, owner_token_hash)
        projects = [row[0] for row in project_rows]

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

    progress_by_project = {
        row[0].id: progress_from_columns(row[1:]) for row in project_rows
    }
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
        429: {"model": ErrorEnvelope},
    },
    summary="Submit a home message into the routed project queue",
)
def post_home_message(
    payload: HomeMessageRequest,
    response: Response,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    key = validate_idempotency_key(idempotency_key)
    idempotency: IdempotencyRequest | None = None
    if key is not None:
        idempotency = IdempotencyRequest(
            owner_token_hash=owner_token_hash,
            route=_HOME_ROUTE,
            key=key,
            request_hash=request_fingerprint(
                {"content": payload.content, "attachment_ids": payload.attachment_ids}
            ),
        )
        replayed = find_replayed_response(session, idempotency)
        if replayed is not None:
            status_code, body = replayed
            response.status_code = status_code
            return body

    content = validate_content(payload.content)

    resolution_attempts = 3
    for attempt in range(resolution_attempts):
        try:
            if payload.conversation_id:
                conversation, project = _resolve_conversation_target(
                    session,
                    owner_token_hash=owner_token_hash,
                    conversation_id=payload.conversation_id,
                )
            else:
                project, conversation = _resolve_home_target(
                    session,
                    owner_token_hash=owner_token_hash,
                    content=content,
                )
            break
        except MainConversationRace:
            session.rollback()
            if attempt == resolution_attempts - 1:
                raise

    try:
        check_token_budget(
            session,
            owner_token_hash=owner_token_hash,
            project_id=project.id,
        )
    except TokenBudgetExceeded as exc:
        raise exc.to_app_error() from exc

    project_id_str = str(project.id)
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
