# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""Project Issues domain (W2-01, docs/api/02, ADR-0011).

Owns concurrency-safe issue numbering, dependency DAG validation, deterministic
dispatch events (issue/dependency/manual), status aggregation from Tickets, and
the Fast Path processor that turns issue-sourced inbox events into Tickets
without calling Milo.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.locks import lock_project
from app.domain.models import (
    AgentDefinition,
    Assignment,
    Conversation,
    InboxEvent,
    Issue,
    IssueDependency,
    Policy,
    Project,
    Ticket,
)
from app.domain.serialize import iso, ticket_summary
from app.domain.tickets import ACTIVE_TICKET_STAGES, assignment_summary

ISSUE_STATUSES = ("todo", "in_progress", "in_review", "done")
ISSUE_PRIORITIES = ("low", "medium", "high")
ASSIGNEE_TYPES = ("agent", "owner", "none")
BRANCH_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,63}$")

MAX_TITLE = 200
MAX_DESCRIPTION = 20000
MAX_CHECKLIST_ITEMS = 50
MAX_CHECKLIST_TEXT = 500
MAX_LABELS = 20
MAX_LABEL_LEN = 32
MAX_ESTIMATE = 1000
MAX_DISPATCH_INSTRUCTION = 2000

READONLY_ISSUE_FIELDS = ("project_id", "number", "key", "source_ticket_id")

ISSUE_EVENT_SUMMARY_FIELDS = (
    "id",
    "project_id",
    "number",
    "key",
    "title",
    "status",
    "priority",
    "assignee_type",
    "assignee_agent_id",
    "assignee_agent_key",
    "labels",
    "estimate",
    "branch",
    "source_ticket_id",
    "depends_on",
    "dependents",
    "blocked",
    "blocked_by",
    "active_ticket_id",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _validation_error(message: str, field: str | None = None) -> AppError:
    details = {"field": field} if field else None
    return AppError("validation_error", message, status_code=422, details=details)


# ---------------------------------------------------------------------------
# Serialization


def issue_dicts(session: Session, issues: list[Issue]) -> list[dict[str, Any]]:
    if not issues:
        return []
    ids = [issue.id for issue in issues]
    edges = list(
        session.scalars(
            select(IssueDependency)
            .where(
                or_(
                    IssueDependency.issue_id.in_(ids),
                    IssueDependency.depends_on_issue_id.in_(ids),
                )
            )
            .order_by(
                IssueDependency.created_at.asc(),
                IssueDependency.issue_id.asc(),
                IssueDependency.depends_on_issue_id.asc(),
            )
        ).all()
    )
    depends_on: dict[uuid.UUID, list[uuid.UUID]] = {issue_id: [] for issue_id in ids}
    dependents: dict[uuid.UUID, list[uuid.UUID]] = {issue_id: [] for issue_id in ids}
    all_ids: set[uuid.UUID] = set(ids)
    for edge in edges:
        all_ids.add(edge.issue_id)
        all_ids.add(edge.depends_on_issue_id)
        if edge.issue_id in depends_on:
            depends_on[edge.issue_id].append(edge.depends_on_issue_id)
        if edge.depends_on_issue_id in dependents:
            dependents[edge.depends_on_issue_id].append(edge.issue_id)

    status_by_id: dict[uuid.UUID, str] = {}
    number_by_id: dict[uuid.UUID, int] = {}
    if all_ids:
        rows = session.execute(
            select(Issue.id, Issue.status, Issue.number).where(Issue.id.in_(all_ids))
        ).all()
        for issue_id, status, number in rows:
            status_by_id[issue_id] = str(status)
            number_by_id[issue_id] = int(number)

    active_rows = session.execute(
        select(Ticket.issue_id, Ticket.id)
        .where(
            Ticket.issue_id.in_(ids),
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
    ).all()
    active_by_issue: dict[uuid.UUID, uuid.UUID] = {}
    for issue_id, ticket_id in active_rows:
        if issue_id is not None and issue_id not in active_by_issue:
            active_by_issue[issue_id] = ticket_id

    agent_ids = {issue.assignee_agent_id for issue in issues if issue.assignee_agent_id}
    agent_keys: dict[uuid.UUID, str] = {}
    if agent_ids:
        agent_rows = session.execute(
            select(AgentDefinition.id, AgentDefinition.key).where(
                AgentDefinition.id.in_(agent_ids)
            )
        ).all()
        agent_keys = {agent_id: str(key) for agent_id, key in agent_rows}

    def _order(issue_ids: list[uuid.UUID]) -> list[uuid.UUID]:
        return sorted(
            issue_ids,
            key=lambda value: (number_by_id.get(value, 0), str(value)),
        )

    items: list[dict[str, Any]] = []
    for issue in issues:
        dep_ids = _order(depends_on.get(issue.id, []))
        dependent_ids = _order(dependents.get(issue.id, []))
        blocked_by = [
            dep_id for dep_id in dep_ids if status_by_id.get(dep_id) != "done"
        ]
        checklist = (
            list(issue.acceptance_checklist)
            if isinstance(issue.acceptance_checklist, list)
            else []
        )
        items.append(
            {
                "id": str(issue.id),
                "project_id": str(issue.project_id),
                "number": int(issue.number),
                "key": issue.key,
                "title": issue.title,
                "description": issue.description or "",
                "status": issue.status,
                "priority": issue.priority,
                "assignee_type": issue.assignee_type,
                "assignee_agent_id": (
                    str(issue.assignee_agent_id) if issue.assignee_agent_id else None
                ),
                "assignee_agent_key": (
                    agent_keys.get(issue.assignee_agent_id)
                    if issue.assignee_agent_id
                    else None
                ),
                "labels": list(issue.labels) if isinstance(issue.labels, list) else [],
                "estimate": issue.estimate,
                "branch": issue.branch,
                "acceptance_checklist": checklist,
                "source_ticket_id": (
                    str(issue.source_ticket_id) if issue.source_ticket_id else None
                ),
                "depends_on": [str(dep_id) for dep_id in dep_ids],
                "dependents": [str(dep_id) for dep_id in dependent_ids],
                "blocked": bool(blocked_by),
                "blocked_by": [str(dep_id) for dep_id in blocked_by],
                "active_ticket_id": (
                    str(active_by_issue[issue.id])
                    if issue.id in active_by_issue
                    else None
                ),
                "created_at": iso(issue.created_at),
                "updated_at": iso(issue.updated_at),
                "completed_at": iso(issue.completed_at),
            }
        )
    return items


def issue_dict(session: Session, issue: Issue) -> dict[str, Any]:
    return issue_dicts(session, [issue])[0]


def issue_event_summary(session: Session, issue: Issue) -> dict[str, Any]:
    data = issue_dict(session, issue)
    return {key: data[key] for key in ISSUE_EVENT_SUMMARY_FIELDS}


def issue_detail_dict(session: Session, issue: Issue) -> dict[str, Any]:
    data = issue_dict(session, issue)
    tickets = list(
        session.scalars(
            select(Ticket)
            .where(Ticket.issue_id == issue.id)
            .order_by(Ticket.created_at.asc(), Ticket.id.asc())
        ).all()
    )
    data["tickets"] = [
        {
            "id": str(ticket.id),
            "stage": ticket.stage,
            "outcome": ticket.outcome,
            "source_type": ticket.source_type,
            "created_at": iso(ticket.created_at),
        }
        for ticket in tickets
    ]
    dep_ids = [uuid.UUID(value) for value in data["depends_on"]]
    dependency_rows: list[Issue] = []
    if dep_ids:
        dependency_rows = list(
            session.scalars(
                select(Issue)
                .where(Issue.id.in_(dep_ids))
                .order_by(Issue.number.asc(), Issue.id.asc())
            ).all()
        )
    data["dependencies"] = [
        {
            "id": str(dep.id),
            "key": dep.key,
            "title": dep.title,
            "status": dep.status,
        }
        for dep in dependency_rows
    ]
    return data


# ---------------------------------------------------------------------------
# Field validation helpers


def _validate_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise _validation_error("title must be a string", "title")
    title = raw.strip()
    if not title:
        raise _validation_error("title must not be empty", "title")
    if len(title) > MAX_TITLE:
        raise _validation_error(
            f"title must be at most {MAX_TITLE} characters", "title"
        )
    return title


def _validate_description(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise _validation_error("description must be a string", "description")
    if len(raw) > MAX_DESCRIPTION:
        raise _validation_error(
            f"description must be at most {MAX_DESCRIPTION} characters", "description"
        )
    return raw


def _validate_priority(raw: Any) -> str:
    if raw not in ISSUE_PRIORITIES:
        raise _validation_error(
            f"priority must be one of: {', '.join(ISSUE_PRIORITIES)}", "priority"
        )
    return str(raw)


def _validate_status(raw: Any) -> str:
    if raw not in ISSUE_STATUSES:
        raise _validation_error(
            f"status must be one of: {', '.join(ISSUE_STATUSES)}", "status"
        )
    return str(raw)


def _validate_assignee_type(raw: Any) -> str:
    if raw not in ASSIGNEE_TYPES:
        raise _validation_error(
            f"assignee_type must be one of: {', '.join(ASSIGNEE_TYPES)}",
            "assignee_type",
        )
    return str(raw)


def _validate_labels(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _validation_error("labels must be an array", "labels")
    labels: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise _validation_error("label must be a string", "labels")
        label = item.strip()
        if not label or len(label) > MAX_LABEL_LEN:
            raise _validation_error(
                f"label must be 1-{MAX_LABEL_LEN} characters", "labels"
            )
        if label not in labels:
            labels.append(label)
    if len(labels) > MAX_LABELS:
        raise _validation_error(
            f"at most {MAX_LABELS} labels are allowed", "labels"
        )
    return labels


def _validate_estimate(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise _validation_error("estimate must be an integer", "estimate")
    if raw < 0 or raw > MAX_ESTIMATE:
        raise _validation_error(
            f"estimate must be between 0 and {MAX_ESTIMATE}", "estimate"
        )
    return int(raw)


def _validate_branch(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise _validation_error("branch must be a string", "branch")
    branch = raw.strip()
    if not branch:
        return None
    if not BRANCH_RE.fullmatch(branch):
        raise _validation_error("branch does not match the allowed pattern", "branch")
    return branch


def _validate_checklist(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _validation_error(
            "acceptance_checklist must be an array", "acceptance_checklist"
        )
    if len(raw) > MAX_CHECKLIST_ITEMS:
        raise _validation_error(
            f"at most {MAX_CHECKLIST_ITEMS} checklist items are allowed",
            "acceptance_checklist",
        )
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            raise _validation_error(
                "acceptance_checklist items must be objects", "acceptance_checklist"
            )
        text_raw = entry.get("text")
        if not isinstance(text_raw, str):
            raise _validation_error(
                "checklist item text must be a string", "acceptance_checklist"
            )
        text = text_raw.strip()
        if not text or len(text) > MAX_CHECKLIST_TEXT:
            raise _validation_error(
                f"checklist item text must be 1-{MAX_CHECKLIST_TEXT} characters",
                "acceptance_checklist",
            )
        done_raw = entry.get("done", False)
        if not isinstance(done_raw, bool):
            raise _validation_error(
                "checklist item done must be a boolean", "acceptance_checklist"
            )
        raw_id = entry.get("id")
        item_id = str(raw_id).strip() if raw_id is not None else ""
        if not item_id:
            item_id = f"c{index}"
        if len(item_id) > 64 or item_id in seen_ids:
            raise _validation_error(
                "checklist item ids must be unique and at most 64 characters",
                "acceptance_checklist",
            )
        seen_ids.add(item_id)
        items.append({"id": item_id, "text": text, "done": done_raw})
    return items


def _resolve_assignee_agent(
    session: Session, project_id: uuid.UUID, raw_agent_id: Any
) -> AgentDefinition:
    parsed = _parse_uuid(raw_agent_id)
    if parsed is None:
        raise AppError(
            "invalid_assignee",
            "Assignee must be an agent in the same project",
            status_code=422,
        )
    agent = session.scalar(
        select(AgentDefinition).where(
            AgentDefinition.id == parsed,
            AgentDefinition.project_id == project_id,
            AgentDefinition.is_template.is_(False),
        )
    )
    if agent is None:
        raise AppError(
            "invalid_assignee",
            "Assignee must be an agent in the same project",
            status_code=422,
        )
    return agent


def _ensure_policy(session: Session, project: Project) -> Policy:
    policy = session.scalar(select(Policy).where(Policy.project_id == project.id))
    if policy is not None:
        return policy
    from app.domain.workspace import create_default_policy

    return create_default_policy(session, project)


# ---------------------------------------------------------------------------
# Dependency & ticket helpers


def unfinished_dependencies(session: Session, issue_id: uuid.UUID) -> list[uuid.UUID]:
    rows = session.execute(
        select(Issue.id, Issue.status)
        .join(IssueDependency, IssueDependency.depends_on_issue_id == Issue.id)
        .where(IssueDependency.issue_id == issue_id)
        .order_by(Issue.number.asc(), Issue.id.asc())
    ).all()
    return [row[0] for row in rows if row[1] != "done"]


def active_ticket_for_issue(session: Session, issue_id: uuid.UUID) -> Ticket | None:
    return session.scalar(
        select(Ticket)
        .where(
            Ticket.issue_id == issue_id,
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(1)
    )


def allocate_issue_number(session: Session, project: Project) -> tuple[int, str]:
    """Serialize number allocation per project with a row lock, then UNIQUE guards."""
    session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update()
    )
    current = session.scalar(
        select(func.max(Issue.number)).where(Issue.project_id == project.id)
    )
    number = int(current or 0) + 1
    return number, f"{project.key}-{number}"


def _validate_depends_on_ids(
    session: Session, project: Project, raw_ids: list[str] | None
) -> list[uuid.UUID]:
    if raw_ids is None:
        return []
    if not isinstance(raw_ids, list):
        raise _validation_error("depends_on must be an array", "depends_on")
    result: list[uuid.UUID] = []
    for raw in raw_ids:
        parsed = _parse_uuid(raw)
        if parsed is None:
            raise AppError(
                "issue_not_in_project",
                "Dependency issue must belong to the same project",
                status_code=422,
                details={"depends_on": str(raw)},
            )
        if parsed in result:
            continue
        exists = session.scalar(
            select(Issue.id).where(
                Issue.id == parsed, Issue.project_id == project.id
            )
        )
        if exists is None:
            raise AppError(
                "issue_not_in_project",
                "Dependency issue must belong to the same project",
                status_code=422,
                details={"depends_on": str(raw)},
            )
        result.append(parsed)
    return result


def _would_create_cycle(
    session: Session, project_id: uuid.UUID, issue_id: uuid.UUID, depends_on_id: uuid.UUID
) -> bool:
    rows = session.execute(
        select(IssueDependency.issue_id, IssueDependency.depends_on_issue_id)
        .join(Issue, Issue.id == IssueDependency.issue_id)
        .where(Issue.project_id == project_id)
    ).all()
    adjacency: dict[uuid.UUID, list[uuid.UUID]] = {}
    for source, target in rows:
        adjacency.setdefault(source, []).append(target)
    stack = [depends_on_id]
    seen: set[uuid.UUID] = set()
    while stack:
        current = stack.pop()
        if current == issue_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency.get(current, []))
    return False


# ---------------------------------------------------------------------------
# Dispatch / Ticket status aggregation


def maybe_dispatch_issue(
    session: Session,
    project: Project,
    issue: Issue,
    *,
    source: str,
    allow_statuses: tuple[str, ...] = ("todo",),
    conversation_id: uuid.UUID | None = None,
    instruction: str | None = None,
    dedupe_key: str | None = None,
    extra_payload: dict[str, Any] | None = None,
) -> str | None:
    """Write deterministic dispatch event when the issue is ready to run."""
    if issue.assignee_type != "agent" or issue.assignee_agent_id is None:
        return None
    if issue.status not in allow_statuses:
        return None
    if unfinished_dependencies(session, issue.id):
        return None
    if active_ticket_for_issue(session, issue.id) is not None:
        return None
    policy = _ensure_policy(session, project)
    if policy.paused:
        return None
    payload: dict[str, Any] = {
        "issue_id": str(issue.id),
        "conversation_id": str(conversation_id) if conversation_id else None,
        "instruction": instruction,
    }
    if extra_payload:
        payload.update(extra_payload)
    inbox = InboxEvent(
        project_id=project.id,
        source=source,
        source_id=str(issue.id),
        dedupe_key=dedupe_key or f"{source}:{issue.id}:{uuid.uuid4().hex}",
        text=f"{issue.key} {issue.title}",
        payload=payload,
        thread_key=f"issue:{issue.id}",
        status="received",
    )
    session.add(inbox)
    session.flush()
    append_event(
        session,
        project.id,
        "issue.dispatched",
        issue_id=issue.id,
        conversation_id=conversation_id,
        data={
            "issue_id": str(issue.id),
            "event_id": str(inbox.id),
            "source": source,
            "summary": f"派发 Issue {issue.key}",
        },
    )
    return str(inbox.id)


def _append_issue_updated(
    session: Session,
    issue: Issue,
    changed_fields: list[str] | None = None,
    *,
    summary: str | None = None,
) -> None:
    data: dict[str, Any] = {
        "issue": issue_event_summary(session, issue),
        "summary": summary or f"更新 Issue {issue.key}",
    }
    if changed_fields:
        data["changed_fields"] = changed_fields
    append_event(session, issue.project_id, "issue.updated", issue_id=issue.id, data=data)


def _append_dependency_updated(
    session: Session, issue: Issue, *, summary: str | None = None
) -> None:
    data = issue_dict(session, issue)
    append_event(
        session,
        issue.project_id,
        "issue.dependencies.updated",
        issue_id=issue.id,
        data={
            "issue_id": str(issue.id),
            "depends_on": data["depends_on"],
            "dependents": data["dependents"],
            "blocked": data["blocked"],
            "blocked_by": data["blocked_by"],
            "summary": summary or f"更新 Issue {issue.key} 依赖",
        },
    )


def sync_issue_status_for_ticket(session: Session, ticket: Ticket) -> Issue | None:
    """Aggregate Issue status from linked Tickets (active → in_progress, delivered → in_review)."""
    if ticket.issue_id is None:
        return None
    issue = session.scalar(
        select(Issue)
        .where(Issue.id == ticket.issue_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if issue is None:
        return None
    if issue.status == "done":
        return issue
    active = session.scalar(
        select(Ticket.id)
        .where(
            Ticket.issue_id == issue.id,
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .limit(1)
    )
    target: str | None = None
    if active is not None:
        target = "in_progress"
    else:
        delivered = session.scalar(
            select(Ticket.id)
            .where(
                Ticket.issue_id == issue.id,
                Ticket.stage == "done",
                Ticket.outcome == "delivered",
            )
            .limit(1)
        )
        if delivered is not None:
            target = "in_review"
        elif issue.status == "in_progress":
            # Failed/cancelled tickets release the Issue back to todo; done and
            # in_review are never downgraded.
            target = "todo"
    if target is None or target == issue.status:
        return issue
    now = _now()
    issue.status = target
    issue.updated_at = now
    session.flush()
    _append_issue_updated(
        session,
        issue,
        ["status"],
        summary=f"Issue {issue.key} 状态更新为 {target}",
    )
    return issue


def notify_dependents_ready(
    session: Session, project: Project, completed_issue: Issue
) -> list[str]:
    """Write source=dependency events for dependents whose dependencies are all done."""
    dependent_ids = list(
        session.scalars(
            select(IssueDependency.issue_id)
            .where(IssueDependency.depends_on_issue_id == completed_issue.id)
            .order_by(IssueDependency.issue_id.asc())
        ).all()
    )
    event_ids: list[str] = []
    for dependent_id in dependent_ids:
        dependent = session.scalar(
            select(Issue)
            .where(Issue.id == dependent_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if dependent is None or dependent.project_id != project.id:
            continue
        if dependent.status != "todo":
            continue
        if dependent.assignee_type != "agent" or dependent.assignee_agent_id is None:
            continue
        _append_dependency_updated(
            session,
            dependent,
            summary=f"Issue {dependent.key} 依赖就绪",
        )
        event_id = maybe_dispatch_issue(
            session,
            project,
            dependent,
            source="dependency",
            allow_statuses=("todo",),
            extra_payload={"dependency_issue_id": str(completed_issue.id)},
        )
        if event_id is not None:
            event_ids.append(event_id)
    return event_ids


# ---------------------------------------------------------------------------
# Mutations


def create_issue(
    session: Session,
    project: Project,
    *,
    title: Any,
    description: Any = None,
    priority: Any = None,
    assignee_type: Any = None,
    assignee_agent_id: Any = None,
    labels: Any = None,
    estimate: Any = None,
    branch: Any = None,
    acceptance_checklist: Any = None,
    depends_on: list[str] | None = None,
    source: str | None = None,
    source_ticket_id: uuid.UUID | None = None,
    auto_dispatch: bool = True,
) -> tuple[Issue, str | None]:
    cleaned_title = _validate_title(title)
    cleaned_description = _validate_description(description)
    priority_value = _validate_priority(priority if priority is not None else "medium")
    assignee_type_value = _validate_assignee_type(
        assignee_type if assignee_type is not None else "none"
    )
    agent_id: uuid.UUID | None = None
    if assignee_type_value == "agent":
        if not assignee_agent_id:
            raise AppError(
                "invalid_assignee",
                "assignee_agent_id is required when assignee_type=agent",
                status_code=422,
            )
        agent = _resolve_assignee_agent(session, project.id, assignee_agent_id)
        agent_id = agent.id
    label_list = _validate_labels(labels)
    estimate_value = _validate_estimate(estimate)
    branch_value = _validate_branch(branch)
    checklist = _validate_checklist(acceptance_checklist)

    number, key = allocate_issue_number(session, project)
    now = _now()
    issue = Issue(
        project_id=project.id,
        number=number,
        key=key,
        title=cleaned_title,
        description=cleaned_description,
        status="todo",
        priority=priority_value,
        assignee_type=assignee_type_value,
        assignee_agent_id=agent_id,
        labels=label_list,
        estimate=estimate_value,
        branch=branch_value,
        acceptance_checklist=checklist,
        source=source,
        source_ticket_id=source_ticket_id,
        created_at=now,
        updated_at=now,
    )
    session.add(issue)
    session.flush()

    dependency_ids = _validate_depends_on_ids(session, project, depends_on)
    for dep_id in dependency_ids:
        session.add(IssueDependency(issue_id=issue.id, depends_on_issue_id=dep_id))
    session.flush()

    append_event(
        session,
        project.id,
        "issue.created",
        issue_id=issue.id,
        data={
            "issue": issue_event_summary(session, issue),
            "summary": f"创建 Issue {issue.key}",
        },
    )
    dispatch_event_id: str | None = None
    if auto_dispatch:
        dispatch_event_id = maybe_dispatch_issue(
            session,
            project,
            issue,
            source="issue",
            allow_statuses=("todo",),
            dedupe_key=f"issue:{issue.id}:created",
        )
    return issue, dispatch_event_id


def patch_issue(
    session: Session,
    project: Project,
    issue: Issue,
    *,
    data: dict[str, Any],
    fields_set: set[str],
) -> tuple[Issue, list[str]]:
    forbidden = [name for name in READONLY_ISSUE_FIELDS if name in fields_set]
    if forbidden:
        raise AppError(
            "readonly_field",
            f"Fields are read-only: {', '.join(forbidden)}",
            status_code=422,
            details={"fields": forbidden},
        )
    locked = session.scalar(
        select(Issue)
        .where(Issue.id == issue.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise AppError("issue_not_found", "Issue not found", status_code=404)
    issue = locked

    now = _now()
    changed_fields: list[str] = []
    previous_status = issue.status
    new_status = issue.status

    if "title" in fields_set:
        title = _validate_title(data.get("title"))
        if title != issue.title:
            issue.title = title
            changed_fields.append("title")
    if "description" in fields_set:
        description = _validate_description(data.get("description"))
        if description != (issue.description or ""):
            issue.description = description
            changed_fields.append("description")
    if "priority" in fields_set:
        priority = _validate_priority(data.get("priority"))
        if priority != issue.priority:
            issue.priority = priority
            changed_fields.append("priority")
    if "status" in fields_set:
        new_status = _validate_status(data.get("status"))
        if new_status != issue.status:
            if new_status == "done":
                issue.completed_at = now
            elif issue.status == "done":
                issue.completed_at = None
            issue.status = new_status
            changed_fields.append("status")
    if "labels" in fields_set:
        labels = _validate_labels(data.get("labels"))
        if labels != (list(issue.labels) if isinstance(issue.labels, list) else []):
            issue.labels = labels
            changed_fields.append("labels")
    if "estimate" in fields_set:
        estimate = _validate_estimate(data.get("estimate"))
        if estimate != issue.estimate:
            issue.estimate = estimate
            changed_fields.append("estimate")
    if "branch" in fields_set:
        branch = _validate_branch(data.get("branch"))
        if branch != issue.branch:
            issue.branch = branch
            changed_fields.append("branch")
    if "acceptance_checklist" in fields_set:
        checklist = _validate_checklist(data.get("acceptance_checklist"))
        if checklist != issue.acceptance_checklist:
            issue.acceptance_checklist = checklist
            changed_fields.append("acceptance_checklist")

    assignee_changed = False
    if "assignee_type" in fields_set or "assignee_agent_id" in fields_set:
        current_type = issue.assignee_type
        if "assignee_type" in fields_set:
            new_type = _validate_assignee_type(data.get("assignee_type"))
        else:
            new_type = current_type
        if "assignee_agent_id" in fields_set:
            raw_agent_id = data.get("assignee_agent_id")
        else:
            raw_agent_id = issue.assignee_agent_id
        if (
            "assignee_agent_id" in fields_set
            and raw_agent_id is not None
            and "assignee_type" not in fields_set
            and new_type != "agent"
        ):
            new_type = "agent"
        if new_type == "agent":
            if not raw_agent_id:
                raise AppError(
                    "invalid_assignee",
                    "assignee_agent_id is required when assignee_type=agent",
                    status_code=422,
                )
            agent = _resolve_assignee_agent(session, issue.project_id, raw_agent_id)
            new_agent_id: uuid.UUID | None = agent.id
        else:
            new_agent_id = None
        if new_type != issue.assignee_type:
            changed_fields.append("assignee_type")
            assignee_changed = True
        if new_agent_id != issue.assignee_agent_id:
            changed_fields.append("assignee_agent_id")
            assignee_changed = True
        issue.assignee_type = new_type
        issue.assignee_agent_id = new_agent_id

    event_ids: list[str] = []
    if changed_fields:
        issue.updated_at = now
        session.flush()
        _append_issue_updated(session, issue, changed_fields)
    if (
        "status" in fields_set
        and new_status != previous_status
        and new_status == "done"
    ):
        event_ids.extend(notify_dependents_ready(session, project, issue))
    if assignee_changed and issue.assignee_type == "agent":
        event_id = maybe_dispatch_issue(
            session,
            project,
            issue,
            source="issue",
            allow_statuses=("todo", "in_progress"),
        )
        if event_id is not None:
            event_ids.append(event_id)
    return issue, event_ids


def add_dependency(
    session: Session, issue: Issue, depends_on_issue_id: Any
) -> Issue:
    lock_project(session, issue.project_id)
    parsed = _parse_uuid(depends_on_issue_id)
    if parsed is None:
        raise AppError(
            "issue_not_in_project",
            "Dependency issue must belong to the same project",
            status_code=422,
        )
    dependency = session.scalar(
        select(Issue).where(Issue.id == parsed, Issue.project_id == issue.project_id)
    )
    if dependency is None:
        raise AppError(
            "issue_not_in_project",
            "Dependency issue must belong to the same project",
            status_code=422,
        )
    if dependency.id == issue.id:
        raise AppError(
            "issue_self_dependency",
            "An issue cannot depend on itself",
            status_code=422,
        )
    existing = session.scalar(
        select(IssueDependency).where(
            IssueDependency.issue_id == issue.id,
            IssueDependency.depends_on_issue_id == dependency.id,
        )
    )
    if existing is not None:
        raise AppError(
            "issue_dependency_exists",
            "Dependency already exists",
            status_code=409,
        )
    if _would_create_cycle(session, issue.project_id, issue.id, dependency.id):
        raise AppError(
            "issue_dependency_cycle",
            "Dependency would create a cycle",
            status_code=422,
        )
    session.add(
        IssueDependency(issue_id=issue.id, depends_on_issue_id=dependency.id)
    )
    issue.updated_at = _now()
    session.flush()
    _append_issue_updated(session, issue, ["depends_on", "blocked"])
    _append_dependency_updated(session, issue)
    return issue


def remove_dependency(
    session: Session, issue: Issue, depends_on_issue_id: Any
) -> tuple[Issue, str | None]:
    parsed = _parse_uuid(depends_on_issue_id)
    edge: IssueDependency | None = None
    if parsed is not None:
        edge = session.scalar(
            select(IssueDependency).where(
                IssueDependency.issue_id == issue.id,
                IssueDependency.depends_on_issue_id == parsed,
            )
        )
    if edge is None:
        raise AppError(
            "dependency_not_found", "Dependency not found", status_code=404
        )
    session.delete(edge)
    issue.updated_at = _now()
    session.flush()
    _append_issue_updated(session, issue, ["depends_on", "blocked"])
    _append_dependency_updated(session, issue)
    dispatch_event_id: str | None = None
    if (
        issue.status == "todo"
        and issue.assignee_type == "agent"
        and issue.assignee_agent_id is not None
        and not unfinished_dependencies(session, issue.id)
    ):
        dispatch_event_id = maybe_dispatch_issue(
            session,
            _project_for_issue(session, issue),
            issue,
            source="dependency",
            allow_statuses=("todo",),
            extra_payload={"dependency_issue_id": str(parsed)},
        )
    return issue, dispatch_event_id


def _project_for_issue(session: Session, issue: Issue) -> Project:
    project = session.get(Project, issue.project_id)
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project


def dispatch_issue(
    session: Session,
    project: Project,
    issue: Issue,
    *,
    conversation: Conversation | None = None,
    instruction: Any = None,
    idempotency_key: str | None = None,
) -> str:
    locked = session.scalar(
        select(Issue)
        .where(Issue.id == issue.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise AppError("issue_not_found", "Issue not found", status_code=404)
    issue = locked
    cleaned_instruction: str | None = None
    if instruction is not None:
        if not isinstance(instruction, str):
            raise _validation_error("instruction must be a string", "instruction")
        stripped = instruction.strip()
        if len(stripped) > MAX_DISPATCH_INSTRUCTION:
            raise _validation_error(
                f"instruction must be at most {MAX_DISPATCH_INSTRUCTION} characters",
                "instruction",
            )
        cleaned_instruction = stripped or None
    dedupe_key = (
        f"manual:{issue.id}:{idempotency_key}"
        if idempotency_key
        else f"manual:{issue.id}:{uuid.uuid4().hex}"
    )
    if idempotency_key:
        existing = session.scalar(
            select(InboxEvent).where(
                InboxEvent.project_id == project.id,
                InboxEvent.dedupe_key == dedupe_key,
            )
        )
        if existing is not None:
            return str(existing.id)
    if issue.assignee_type != "agent" or issue.assignee_agent_id is None:
        raise AppError(
            "issue_not_assigned",
            "Issue must be assigned to an agent before dispatch",
            status_code=422,
        )
    _resolve_assignee_agent(session, issue.project_id, issue.assignee_agent_id)
    unfinished = unfinished_dependencies(session, issue.id)
    if unfinished:
        raise AppError(
            "issue_blocked",
            "Issue has unfinished dependencies",
            status_code=409,
            details={"blocked_by": [str(dep_id) for dep_id in unfinished]},
        )
    if active_ticket_for_issue(session, issue.id) is not None:
        raise AppError(
            "issue_has_active_ticket",
            "Issue already has an active ticket",
            status_code=409,
        )
    policy = _ensure_policy(session, project)
    if policy.paused:
        raise AppError("project_paused", "Project is paused", status_code=409)
    inbox = InboxEvent(
        project_id=project.id,
        source="manual",
        source_id=str(issue.id),
        dedupe_key=dedupe_key,
        text=f"{issue.key} {issue.title}",
        payload={
            "issue_id": str(issue.id),
            "conversation_id": str(conversation.id) if conversation else None,
            "instruction": cleaned_instruction,
        },
        thread_key=f"issue:{issue.id}",
        status="received",
    )
    session.add(inbox)
    session.flush()
    append_event(
        session,
        project.id,
        "issue.dispatched",
        issue_id=issue.id,
        conversation_id=conversation.id if conversation else None,
        data={
            "issue_id": str(issue.id),
            "event_id": str(inbox.id),
            "source": "manual",
            "summary": f"手动派发 Issue {issue.key}",
        },
    )
    return str(inbox.id)


# ---------------------------------------------------------------------------
# Fast Path processor (no Milo LLM)


@dataclass
class IssueEventOutcome:
    kind: str
    ticket_id: str | None = None
    assignment_id: str | None = None
    reason: str | None = None


def _ignore_issue_event(session: Session, event: InboxEvent, reason: str) -> None:
    now = _now()
    payload = dict(event.payload) if isinstance(event.payload, dict) else {}
    payload["ignore_reason"] = reason
    payload["ignored_at"] = iso(now)
    event.payload = payload
    event.status = "ignored"
    event.processed_at = now


def process_issue_inbox_event(
    session: Session,
    *,
    event: InboxEvent,
    project: Project,
    policy: Policy,
) -> IssueEventOutcome:
    """Deterministically turn source=issue|dependency|manual into a Ticket."""
    payload = dict(event.payload) if isinstance(event.payload, dict) else {}
    issue_uuid = _parse_uuid(payload.get("issue_id") or event.source_id)
    issue: Issue | None = None
    if issue_uuid is not None:
        issue = session.scalar(
            select(Issue)
            .where(Issue.id == issue_uuid, Issue.project_id == event.project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    if issue is None:
        _ignore_issue_event(session, event, "issue_not_found")
        return IssueEventOutcome(kind="ignored", reason="issue_not_found")

    existing_ticket = session.scalar(
        select(Ticket)
        .where(
            Ticket.project_id == event.project_id,
            or_(
                Ticket.source_type == event.source,
                Ticket.mandate["inbox_event_id"].astext == str(event.id),
            ),
            Ticket.source_id == str(event.id),
        )
        .limit(1)
    )
    if existing_ticket is None:
        existing_ticket = session.scalar(
            select(Ticket)
            .where(
                Ticket.project_id == event.project_id,
                Ticket.mandate["inbox_event_id"].astext == str(event.id),
            )
            .limit(1)
        )
    if existing_ticket is not None:
        event.status = "processed"
        event.processed_at = event.processed_at or _now()
        return IssueEventOutcome(kind="idempotent")

    if policy.paused:
        _ignore_issue_event(session, event, "policy_paused")
        return IssueEventOutcome(kind="ignored", reason="policy_paused")
    if issue.assignee_type != "agent" or issue.assignee_agent_id is None:
        _ignore_issue_event(session, event, "issue_not_assigned")
        return IssueEventOutcome(kind="ignored", reason="issue_not_assigned")
    agent = session.scalar(
        select(AgentDefinition).where(
            AgentDefinition.id == issue.assignee_agent_id,
            AgentDefinition.project_id == event.project_id,
            AgentDefinition.is_template.is_(False),
        )
    )
    if agent is None:
        _ignore_issue_event(session, event, "invalid_assignee")
        return IssueEventOutcome(kind="ignored", reason="invalid_assignee")
    unfinished = unfinished_dependencies(session, issue.id)
    if unfinished:
        _ignore_issue_event(session, event, "issue_blocked")
        return IssueEventOutcome(kind="ignored", reason="issue_blocked")
    if active_ticket_for_issue(session, issue.id) is not None:
        _ignore_issue_event(session, event, "issue_has_active_ticket")
        return IssueEventOutcome(kind="ignored", reason="issue_has_active_ticket")

    conversation: Conversation | None = None
    conversation_uuid = _parse_uuid(payload.get("conversation_id"))
    if conversation_uuid is not None:
        candidate = session.get(Conversation, conversation_uuid)
        if candidate is not None and candidate.project_id == event.project_id:
            conversation = candidate
    instruction_raw = payload.get("instruction")
    instruction = instruction_raw if isinstance(instruction_raw, str) else None

    now = _now()
    checklist = (
        list(issue.acceptance_checklist)
        if isinstance(issue.acceptance_checklist, list)
        else []
    )
    acceptance = [
        str(item.get("text"))
        for item in checklist
        if isinstance(item, dict) and not item.get("done")
    ]
    objective = (issue.description or issue.title).strip() or issue.title
    if instruction:
        objective = f"{objective}\n\n补充指令：{instruction}"
    thread_key = f"issue:{issue.id}"
    mandate = {
        "inbox_event_id": str(event.id),
        "issue_id": str(issue.id),
        "goal": objective,
        "source": event.source,
        "source_id": event.source_id,
        "conversation_id": str(conversation.id) if conversation else None,
        "thread_key": thread_key,
        "instruction": instruction,
        "acceptance": acceptance,
        "branch": issue.branch,
        "follow_ups": [],
        "runtime": {},
    }
    ticket = Ticket(
        project_id=event.project_id,
        issue_id=issue.id,
        source_type=event.source,
        source_id=str(event.id),
        conversation_id=conversation.id if conversation else None,
        title=issue.title[:MAX_TITLE],
        mandate=mandate,
        stage="queued",
        outcome=None,
        priority=issue.priority,
        thread_key=thread_key,
        created_at=now,
        updated_at=now,
    )
    session.add(ticket)
    session.flush()
    assignment = Assignment(
        project_id=event.project_id,
        ticket_id=ticket.id,
        agent_definition_id=agent.id,
        worker=agent.key,
        status="queued",
        attempt=1,
    )
    session.add(assignment)
    session.flush()
    append_event(
        session,
        event.project_id,
        "ticket.created",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        issue_id=issue.id,
        data={
            "ticket": ticket_summary(ticket),
            "summary": f"创建工单（{event.source}）",
        },
    )
    append_event(
        session,
        event.project_id,
        "assignment.created",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        issue_id=issue.id,
        data={
            "assignment": assignment_summary(assignment),
            "summary": f"派发给 {agent.key}",
        },
    )
    sync_issue_status_for_ticket(session, ticket)
    event.status = "processed"
    event.decision_id = None
    event.processed_at = now
    session.flush()
    return IssueEventOutcome(
        kind="processed",
        ticket_id=str(ticket.id),
        assignment_id=str(assignment.id),
    )


# ---------------------------------------------------------------------------
# Milo / domain-created Issues from accepted Tickets


def ensure_issue_for_accepted_ticket(
    session: Session,
    *,
    project: Project,
    ticket: Ticket,
    event: InboxEvent,
    message: Any,
    agent: AgentDefinition | None,
) -> Issue | None:
    """Create the project Issue for a chat/home delivery accepted by Milo."""
    existing = session.scalar(
        select(Issue).where(
            Issue.project_id == project.id,
            Issue.source_ticket_id == ticket.id,
        )
    )
    if existing is None and ticket.issue_id is not None:
        existing = session.get(Issue, ticket.issue_id)
    if existing is not None:
        if ticket.issue_id is None:
            ticket.issue_id = existing.id
            session.flush()
        sync_issue_status_for_ticket(session, ticket)
        return existing

    content = (message.content if message is not None else event.text) or ""
    title_source = (ticket.title or "").strip()
    if not title_source:
        first_line = content.strip().splitlines()[0] if content.strip() else ""
        title_source = first_line or f"{event.source} 请求"
    title = title_source[:MAX_TITLE]
    description = content[:MAX_DESCRIPTION]

    number, key = allocate_issue_number(session, project)
    now = _now()
    issue = Issue(
        project_id=project.id,
        number=number,
        key=key,
        title=title,
        description=description,
        status="todo",
        priority="medium",
        assignee_type="agent" if agent is not None else "none",
        assignee_agent_id=agent.id if agent is not None else None,
        labels=[],
        estimate=None,
        branch=None,
        acceptance_checklist=[],
        source=event.source,
        source_ticket_id=ticket.id,
        created_at=now,
        updated_at=now,
    )
    session.add(issue)
    session.flush()
    append_event(
        session,
        project.id,
        "issue.created",
        issue_id=issue.id,
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={
            "issue": issue_event_summary(session, issue),
            "summary": f"创建 Issue {issue.key}",
        },
    )
    ticket.issue_id = issue.id
    ticket.updated_at = now
    session.flush()
    sync_issue_status_for_ticket(session, ticket)
    return issue
