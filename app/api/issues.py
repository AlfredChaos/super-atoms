"""Project Issues API (W2-01, docs/api/02 §4)."""

from __future__ import annotations

import base64
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404, parse_uuid
from app.api.schemas import ErrorEnvelope
from app.api.schemas_issues import (
    DependencyCreateRequest,
    DispatchRequest,
    DispatchResponse,
    IssueCreateRequest,
    IssueDagResponse,
    IssueDetailOut,
    IssueListResponse,
    IssueOut,
    IssuePatchRequest,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.idempotency import validate_idempotency_key
from app.domain.issues import (
    ASSIGNEE_TYPES,
    ISSUE_PRIORITIES,
    ISSUE_STATUSES,
    add_dependency,
    create_issue,
    dispatch_issue,
    issue_detail_dict,
    issue_dict,
    issue_dicts,
    patch_issue,
    remove_dependency,
)
from app.domain.models import Conversation, Issue, Project

router = APIRouter(tags=["issues"])


def _enqueue_process_inbox(*, inbox_event_id: str) -> None:
    from app.worker.tasks import enqueue_process_inbox

    enqueue_process_inbox(inbox_event_id=inbox_event_id)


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


def _get_issue_or_404(
    session: Session, owner_token_hash: str, issue_id: str
) -> Issue:
    parsed = parse_uuid(issue_id)
    if parsed is None:
        raise AppError("issue_not_found", "Issue not found", status_code=404)
    issue = session.scalar(
        select(Issue)
        .join(Project, Project.id == Issue.project_id)
        .where(Issue.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if issue is None:
        raise AppError("issue_not_found", "Issue not found", status_code=404)
    return issue


def _checklist_payload(payload: IssueCreateRequest | IssuePatchRequest) -> Any:
    checklist = payload.acceptance_checklist
    if checklist is None:
        return None
    return [item.model_dump() for item in checklist]


def _dag_layers(items: list[dict[str, Any]]) -> list[list[str]]:
    id_set = {item["id"] for item in items}
    deps_in_set: dict[str, list[str]] = {
        item["id"]: [dep for dep in item["depends_on"] if dep in id_set]
        for item in items
    }
    remaining: list[str] = [item["id"] for item in items]
    layers: list[list[str]] = []
    placed: set[str] = set()
    while remaining:
        ready = [
            issue_id
            for issue_id in remaining
            if all(dep in placed for dep in deps_in_set.get(issue_id, []))
        ]
        if not ready:
            # Defensive: cycles are rejected at write time; surface leftovers once.
            layers.append(remaining)
            break
        layers.append(ready)
        placed.update(ready)
        remaining = [issue_id for issue_id in remaining if issue_id not in placed]
    return layers


@router.get(
    "/api/projects/{project_id}/issues",
    response_model=IssueListResponse | IssueDagResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="List project issues (board or dependency DAG projection)",
)
def list_issues(
    project_id: str,
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    assignee_type: str | None = Query(default=None),
    assignee_agent_id: str | None = Query(default=None),
    label: str | None = Query(default=None),
    view: str = Query(default="board"),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    if view not in ("board", "dag"):
        raise AppError(
            "validation_error", "view must be board or dag", status_code=422
        )
    if status is not None and status not in ISSUE_STATUSES:
        raise AppError("validation_error", "Invalid status filter", status_code=422)
    if priority is not None and priority not in ISSUE_PRIORITIES:
        raise AppError("validation_error", "Invalid priority filter", status_code=422)
    if assignee_type is not None and assignee_type not in ASSIGNEE_TYPES:
        raise AppError(
            "validation_error", "Invalid assignee_type filter", status_code=422
        )
    agent_uuid = None
    if assignee_agent_id is not None:
        agent_uuid = parse_uuid(assignee_agent_id)
        if agent_uuid is None:
            raise AppError(
                "validation_error", "Invalid assignee_agent_id filter", status_code=422
            )
    bounded_limit = min(max(limit, 1), 200)
    offset = _decode_cursor(cursor)

    query = select(Issue).where(Issue.project_id == project.id)
    if status:
        query = query.where(Issue.status == status)
    if priority:
        query = query.where(Issue.priority == priority)
    if assignee_type:
        query = query.where(Issue.assignee_type == assignee_type)
    if agent_uuid is not None:
        query = query.where(Issue.assignee_agent_id == agent_uuid)
    if label:
        query = query.where(Issue.labels.contains([label]))

    if view == "dag":
        rows = list(
            session.scalars(
                query.order_by(Issue.number.asc(), Issue.id.asc()).limit(bounded_limit)
            ).all()
        )
        items = issue_dicts(session, rows)
        id_set = {item["id"] for item in items}
        edges = [
            {"issue_id": item["id"], "depends_on_issue_id": dep}
            for item in items
            for dep in item["depends_on"]
            if dep in id_set
        ]
        return {
            "items": items,
            "layers": _dag_layers(items),
            "edges": edges,
            "next_cursor": None,
        }

    rows = list(
        session.scalars(
            query.order_by(Issue.number.asc(), Issue.id.asc())
            .offset(offset)
            .limit(bounded_limit + 1)
        ).all()
    )
    has_more = len(rows) > bounded_limit
    page = rows[:bounded_limit]
    return {
        "items": issue_dicts(session, page),
        "next_cursor": _encode_cursor(offset + bounded_limit) if has_more else None,
    }


@router.post(
    "/api/projects/{project_id}/issues",
    response_model=IssueOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create a project issue (auto-dispatches when assigned and unblocked)",
)
def create_issue_endpoint(
    project_id: str,
    payload: IssueCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    issue, event_id = create_issue(
        session,
        project,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        assignee_type=payload.assignee_type,
        assignee_agent_id=payload.assignee_agent_id,
        labels=payload.labels,
        estimate=payload.estimate,
        branch=payload.branch,
        acceptance_checklist=_checklist_payload(payload),
        depends_on=payload.depends_on,
    )
    session.commit()
    if event_id is not None:
        _enqueue_process_inbox(inbox_event_id=event_id)
    return issue_dict(session, issue)


@router.get(
    "/api/issues/{issue_id}",
    response_model=IssueDetailOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get issue detail with tickets and dependency summaries",
)
def get_issue(
    issue_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    issue = _get_issue_or_404(session, owner_token_hash, issue_id)
    return issue_detail_dict(session, issue)


@router.patch(
    "/api/issues/{issue_id}",
    response_model=IssueOut,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update mutable issue fields and status",
)
def patch_issue_endpoint(
    issue_id: str,
    payload: IssuePatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    issue = _get_issue_or_404(session, owner_token_hash, issue_id)
    project = session.get(Project, issue.project_id)
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    data = payload.model_dump(exclude_unset=True)
    if "acceptance_checklist" in payload.model_fields_set:
        data["acceptance_checklist"] = _checklist_payload(payload)
    issue, event_ids = patch_issue(
        session,
        project,
        issue,
        data=data,
        fields_set=set(payload.model_fields_set),
    )
    session.commit()
    for event_id in event_ids:
        _enqueue_process_inbox(inbox_event_id=event_id)
    return issue_dict(session, issue)


@router.post(
    "/api/issues/{issue_id}/dependencies",
    response_model=IssueOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Add an issue dependency (rejects cycles)",
)
def add_dependency_endpoint(
    issue_id: str,
    payload: DependencyCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    issue = _get_issue_or_404(session, owner_token_hash, issue_id)
    issue = add_dependency(session, issue, payload.depends_on_issue_id)
    session.commit()
    return issue_dict(session, issue)


@router.delete(
    "/api/issues/{issue_id}/dependencies/{depends_on_issue_id}",
    response_model=IssueOut,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
    },
    summary="Remove an issue dependency edge",
)
def remove_dependency_endpoint(
    issue_id: str,
    depends_on_issue_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    issue = _get_issue_or_404(session, owner_token_hash, issue_id)
    issue, event_id = remove_dependency(session, issue, depends_on_issue_id)
    session.commit()
    if event_id is not None:
        _enqueue_process_inbox(inbox_event_id=event_id)
    return issue_dict(session, issue)


@router.post(
    "/api/issues/{issue_id}/dispatch",
    response_model=DispatchResponse,
    status_code=202,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Manually dispatch an issue into the deterministic Fast Path",
)
def dispatch_issue_endpoint(
    issue_id: str,
    payload: DispatchRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    issue = _get_issue_or_404(session, owner_token_hash, issue_id)
    project = session.get(Project, issue.project_id)
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    conversation: Conversation | None = None
    raw_conversation_id = payload.conversation_id if payload is not None else None
    if raw_conversation_id:
        parsed = parse_uuid(raw_conversation_id)
        if parsed is None:
            raise AppError(
                "conversation_not_found", "Conversation not found", status_code=404
            )
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == parsed, Conversation.project_id == issue.project_id
            )
        )
        if conversation is None:
            raise AppError(
                "conversation_not_found", "Conversation not found", status_code=404
            )
    key = validate_idempotency_key(idempotency_key)
    event_id = dispatch_issue(
        session,
        project,
        issue,
        conversation=conversation,
        instruction=payload.instruction if payload is not None else None,
        idempotency_key=key,
    )
    session.commit()
    _enqueue_process_inbox(inbox_event_id=event_id)
    return {"event_id": event_id, "issue_id": str(issue.id), "queued": True}
