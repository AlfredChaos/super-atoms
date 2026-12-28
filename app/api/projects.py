"""Projects CRUD, default switching and overview (docs/api/02)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any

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
from app.domain.models import (
    AgentDefinition,
    Assignment,
    Conversation,
    ConversationAgent,
    Project,
    ProjectEvent,
    Request,
    Ticket,
    Version,
)
from app.domain.publishing import validate_slug
from app.domain.serialize import (
    iso,
    issue_progress_counts,
    project_dict,
    project_published_url,
)
from app.domain.templates import AGENT_KEYS
from app.domain.tickets import TERMINAL_TICKET_STAGES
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

    query = select(Project).where(Project.owner_token_hash == owner_token_hash)
    if status:
        query = query.where(Project.status == status)
    if priority:
        query = query.where(Project.priority == priority)
    if q and q.strip():
        query = query.where(Project.name.ilike(f"%{q.strip()}%"))

    rows = list(
        session.scalars(
            query.order_by(Project.updated_at.desc(), Project.id.desc())
            .offset(offset)
            .limit(bounded_limit + 1)
        ).all()
    )
    has_more = len(rows) > bounded_limit
    items = rows[:bounded_limit]
    return {
        "items": [project_dict(session, project, settings) for project in items],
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
    project = get_project_or_404(session, owner_token_hash, project_id)
    return project_dict(session, project, get_settings())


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


_TERMINAL_STEP_STATUSES = frozenset({"done", "completed", "failed", "error"})
_TERMINAL_ASSIGNMENT_STATUSES = frozenset({"done", "failed", "cancelled"})


def _terminal_step_resolution(
    ticket: Ticket | None, assignment: Assignment | None
) -> str | None:
    """Resolve an unfinished step for a terminal ticket/assignment."""
    if ticket is not None and ticket.stage in TERMINAL_TICKET_STAGES:
        return (
            "done"
            if ticket.stage == "done" and ticket.outcome == "delivered"
            else "failed"
        )
    if assignment is not None and assignment.status in _TERMINAL_ASSIGNMENT_STATUSES:
        return "done" if assignment.status == "done" else "failed"
    return None


def _run_steps_snapshot(
    session: Session,
    *,
    project_id: Any,
    conversation_id: Any,
) -> list[dict[str, Any]]:
    events = list(
        session.scalars(
            select(ProjectEvent)
            .where(
                ProjectEvent.project_id == project_id,
                ProjectEvent.conversation_id == conversation_id,
                ProjectEvent.type == "run.step",
            )
            .order_by(ProjectEvent.seq.desc())
            .limit(300)
        ).all()
    )
    latest: dict[
        tuple[str | None, str | None, str | None, str | None, int | None, int],
        tuple[int, dict[str, Any]],
    ] = {}
    first_seq: dict[
        tuple[str | None, str | None, str | None, str | None, int | None, int], int
    ] = {}
    for event in events:
        payload = event.payload if isinstance(event.payload, dict) else {}
        try:
            step_index = int(payload.get("step_index") or 0)
        except (TypeError, ValueError):
            step_index = 0
        raw_ticket = payload.get("ticket_id")
        if raw_ticket is None and event.ticket_id is not None:
            raw_ticket = str(event.ticket_id)
        raw_assignment = payload.get("assignment_id")
        ticket_id = str(raw_ticket) if raw_ticket is not None else None
        assignment_id = str(raw_assignment) if raw_assignment is not None else None
        raw_agent = payload.get("agent_key")
        agent_key = str(raw_agent) if raw_agent is not None else None
        raw_run_id = payload.get("run_id")
        run_id = str(raw_run_id) if raw_run_id not in (None, "") else None
        raw_round_index = payload.get("round_index")
        try:
            round_index = (
                int(raw_round_index) if raw_round_index is not None else None
            )
        except (TypeError, ValueError):
            round_index = None
        key = (ticket_id, assignment_id, agent_key, run_id, round_index, step_index)
        if key in latest:
            first_seq[key] = int(event.seq)
            continue
        detail = payload.get("detail")
        latest[key] = (
            int(event.seq),
            {
                "ticket_id": ticket_id,
                "assignment_id": assignment_id,
                "agent_key": agent_key,
                "run_id": run_id,
                "round_index": round_index,
                "step_index": step_index,
                "title": str(payload.get("title") or ""),
                "status": str(payload.get("status") or ""),
                "detail": str(detail)[:300] if detail is not None else None,
                "created_at": iso(event.created_at),
            },
        )
        first_seq[key] = int(event.seq)

    ordered = sorted(latest.items(), key=lambda item: first_seq.get(item[0], item[1][0]))
    rows = [row for _key, (_seq, row) in ordered]

    ticket_uuids = {
        parsed
        for row in rows
        if (parsed := parse_uuid(row["ticket_id"])) is not None
    }
    assignment_uuids = {
        parsed
        for row in rows
        if (parsed := parse_uuid(row["assignment_id"])) is not None
    }
    tickets = (
        {
            str(ticket.id): ticket
            for ticket in session.scalars(
                select(Ticket).where(Ticket.id.in_(ticket_uuids))
            ).all()
        }
        if ticket_uuids
        else {}
    )
    assignments = (
        {
            str(assignment.id): assignment
            for assignment in session.scalars(
                select(Assignment).where(Assignment.id.in_(assignment_uuids))
            ).all()
        }
        if assignment_uuids
        else {}
    )
    for row in rows:
        if row["status"] in _TERMINAL_STEP_STATUSES:
            continue
        ticket = tickets.get(row["ticket_id"]) if row["ticket_id"] else None
        assignment = (
            assignments.get(row["assignment_id"]) if row["assignment_id"] else None
        )
        resolution = _terminal_step_resolution(ticket, assignment)
        if resolution is not None:
            row["status"] = resolution
    return rows


def _ordered_agents(agents: list[AgentDefinition]) -> list[AgentDefinition]:
    def sort_key(agent: AgentDefinition) -> tuple[int, str]:
        try:
            index = AGENT_KEYS.index(agent.key)
        except ValueError:
            index = len(AGENT_KEYS)
        return index, agent.name

    return sorted(agents, key=sort_key)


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
    project = get_project_or_404(session, owner_token_hash, project_id)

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

    head_version: dict[str, Any] | None = None
    if project.head_version_id:
        version = session.get(Version, project.head_version_id)
        if version is not None:
            head_version = {
                "id": str(version.id),
                "number": version.number,
                "status": version.status,
                "branch": version.branch,
                "summary": version.summary,
                "eval_score": version.eval_score,
            }

    if conversation is not None:
        agents = list(
            session.scalars(
                select(AgentDefinition)
                .join(
                    ConversationAgent,
                    ConversationAgent.agent_definition_id == AgentDefinition.id,
                )
                .where(ConversationAgent.conversation_id == conversation.id)
            ).all()
        )
        current = {
            "branch": conversation.current_branch,
            "version_id": (
                str(conversation.current_version_id) if conversation.current_version_id else None
            ),
            "conversation_id": str(conversation.id),
        }
    else:
        agents = list(
            session.scalars(
                select(AgentDefinition).where(
                    AgentDefinition.project_id == project.id,
                    AgentDefinition.is_template.is_(False),
                )
            ).all()
        )
        current = {
            "branch": project.default_branch,
            "version_id": str(project.head_version_id) if project.head_version_id else None,
            "conversation_id": None,
        }

    versions = list(
        session.scalars(
            select(Version)
            .where(Version.project_id == project.id)
            .order_by(Version.number.asc())
            .limit(100)
        ).all()
    )
    nodes = [
        {
            "id": str(version.id),
            "number": version.number,
            "status": version.status,
            "branch": version.branch,
            "summary": version.summary,
            "parent_version_id": (
                str(version.parent_version_id) if version.parent_version_id else None
            ),
        }
        for version in versions
    ]
    edges = [
        {
            "from": str(version.parent_version_id),
            "to": str(version.id),
            "edge_type": "parent",
        }
        for version in versions
        if version.parent_version_id is not None
    ]

    pending_requests = list(
        session.scalars(
            select(Request)
            .where(Request.project_id == project.id, Request.status == "pending")
            .order_by(Request.created_at.desc())
        ).all()
    )
    needs_you = [
        {
            "request_id": str(request.id),
            "card_id": str(request.card_id) if request.card_id else None,
            "conversation_id": (
                str(request.conversation_id) if request.conversation_id else None
            ),
            "kind": request.kind,
            "title": str((request.payload or {}).get("title") or ""),
            "created_at": iso(request.created_at),
        }
        for request in pending_requests
    ]

    events = list(
        session.scalars(
            select(ProjectEvent)
            .where(ProjectEvent.project_id == project.id)
            .order_by(ProjectEvent.seq.desc())
            .limit(20)
        ).all()
    )
    recent_activity = []
    for event in events:
        payload = event.payload if isinstance(event.payload, dict) else {}
        summary = payload.get("summary")
        recent_activity.append(
            {
                "seq": int(event.seq),
                "type": event.type,
                "created_at": iso(event.created_at),
                "summary": summary if isinstance(summary, str) and summary else event.type,
            }
        )

    run_steps = (
        _run_steps_snapshot(
            session,
            project_id=project.id,
            conversation_id=conversation.id,
        )
        if conversation is not None
        else []
    )

    return {
        "project": {
            "id": str(project.id),
            "name": project.name,
            "status": project.status,
            "priority": project.priority,
            "slug": project.slug,
        },
        "head_version": head_version,
        "published": {
            "version_id": (
                str(project.published_version_id) if project.published_version_id else None
            ),
            "url": project_published_url(project, settings),
            "published_at": iso(project.published_at),
        },
        "current": current,
        "team": [
            {
                "id": str(agent.id),
                "key": agent.key,
                "name": agent.name,
                "role": agent.role,
                "avatar": agent.avatar,
                "status": "idle",
                "schedulable": True,
            }
            for agent in _ordered_agents(agents)
        ],
        "version_tree": {"nodes": nodes, "edges": edges},
        "issue_progress": issue_progress_counts(session, project.id),
        "needs_you": needs_you,
        "recent_activity": recent_activity,
        "run_steps": run_steps,
    }
