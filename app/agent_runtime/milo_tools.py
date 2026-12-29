"""Milo system tools: projects, Issues, versions, schedules, memory and skills.

These tools run inside the ``app.agent_runtime`` boundary as Agno function
tools. Every tool reads the owner/project scope from a run-scoped
``MiloToolContext`` ContextVar (set by the worker around Milo's conversational
run), so the model can never cross owner boundaries. Each call opens its own
short transaction, emits the standard domain events (``project.updated`` /
``issue.created`` / ``issue.updated`` / ``issue.dependencies.updated`` /
``schedule.*``) and returns a JSON string so the model can summarize the
result truthfully.

Capability boundary (owner confirmed):
- Read-only tools (A): projects, Issues, DAG, versions, overview, schedules,
  conversations, agents, installed skills and connected connectors.
- Low-risk writes (B): project/Issue fields, dependency removal, schedules,
  default project and Milo's own notes memory.
- High-risk actions (C: publish/unpublish, connector OAuth, providers/secrets,
  webhook rotation, eval runs) and destructive/external actions (D: deletes,
  outbound messages, billing/members, file/exec) are intentionally absent.

Runtime tool hooks record every call in ``tool_calls`` (run_id, project_id,
tool_kind read/write, arguments/result summaries); mapped tool events are
persisted as ``run.step``.
"""

from __future__ import annotations

import json
import logging
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("super_atoms.agent_runtime.milo_tools")

MILO_TOOL_NAMES: tuple[str, ...] = (
    # W5-C baseline
    "create_project",
    "create_issue",
    "add_issue_dependency",
    "list_projects",
    "list_issues",
    # A: read-only
    "get_project",
    "get_issue",
    "get_issue_dag",
    "list_versions",
    "get_version",
    "get_project_overview",
    "list_schedules",
    "list_conversations",
    "list_agents",
    "list_skills",
    "list_connectors",
    # B: low-risk writes
    "update_project",
    "update_issue",
    "remove_issue_dependency",
    "create_schedule",
    "update_schedule",
    "toggle_schedule",
    "set_default_project",
    "remember",
)

MILO_READ_TOOLS = frozenset(
    {
        "list_projects",
        "list_issues",
        "get_project",
        "get_issue",
        "get_issue_dag",
        "list_versions",
        "get_version",
        "get_project_overview",
        "list_schedules",
        "list_conversations",
        "list_agents",
        "list_skills",
        "list_connectors",
    }
)
MILO_WRITE_TOOLS = frozenset(
    {
        "create_project",
        "create_issue",
        "add_issue_dependency",
        "update_project",
        "update_issue",
        "remove_issue_dependency",
        "create_schedule",
        "update_schedule",
        "toggle_schedule",
        "set_default_project",
        "remember",
    }
)

MAX_PROJECT_NAME = 200
MAX_PROJECT_DESCRIPTION = 4000
MAX_PROJECT_TAGS = 20
MAX_TAG_LEN = 32
PROJECT_STATUSES = ("in_progress", "awaiting_confirm", "completed", "draft")
PROJECT_PRIORITIES = ("P0", "P1", "P2", "P3")
MAX_FACT_CHARS = 2000


@dataclass
class MiloToolContext:
    owner_token_hash: str | None
    project_id: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None
    run_id: str | None = None
    agent_definition_id: str | None = None


_MILO_CONTEXT: ContextVar[MiloToolContext | None] = ContextVar(
    "super_atoms_milo_tool_context", default=None
)


def set_milo_context(context: MiloToolContext | None) -> Any:
    return _MILO_CONTEXT.set(context)


def reset_milo_context(token: Any) -> None:
    _MILO_CONTEXT.reset(token)


def get_milo_context() -> MiloToolContext | None:
    return _MILO_CONTEXT.get()


def _ok(**payload: Any) -> dict[str, Any]:
    return {"ok": True, **payload}


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


def _fail(tool_name: str, exc: Exception, fallback: str) -> dict[str, Any]:
    logger.warning("milo %s failed: %s", tool_name, type(exc).__name__)
    code = getattr(exc, "code", "tool_failed")
    message = getattr(exc, "message", fallback)
    return _error(str(code), str(message)[:500])


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, TypeError, AttributeError):
        return None


def _context_session() -> tuple[MiloToolContext | None, dict[str, Any] | None]:
    ctx = get_milo_context()
    if ctx is None or not ctx.owner_token_hash:
        return None, _error(
            "tool_context_unavailable",
            "Milo tools require an active owner-scoped conversation run.",
        )
    return ctx, None


def _find_project(session: Any, ctx: MiloToolContext, raw_id: Any) -> Any:
    from sqlalchemy import select

    from app.domain.models import Project

    if raw_id is None:
        return None
    text = str(raw_id).strip()
    if not text:
        return None
    parsed = _parse_uuid(text)
    if parsed is not None:
        project = session.scalar(
            select(Project).where(
                Project.id == parsed,
                Project.owner_token_hash == ctx.owner_token_hash,
            )
        )
        if project is not None:
            return project
    return session.scalar(
        select(Project).where(
            Project.key == text.upper(),
            Project.owner_token_hash == ctx.owner_token_hash,
        )
    )


def _find_issue(session: Any, ctx: MiloToolContext, raw_id: Any) -> Any:
    from sqlalchemy import select

    from app.domain.models import Issue, Project

    parsed = _parse_uuid(raw_id)
    if parsed is None:
        return None
    return session.scalar(
        select(Issue)
        .join(Project, Project.id == Issue.project_id)
        .where(
            Issue.id == parsed,
            Project.owner_token_hash == ctx.owner_token_hash,
        )
    )


def _project_payload(project: Any) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "key": project.key,
        "name": project.name,
        "description": project.description or "",
        "status": project.status,
        "priority": project.priority,
        "is_default": bool(project.is_default),
        "default_branch": project.default_branch,
    }


def _extended_project_payload(session: Any, project: Any, ctx: MiloToolContext) -> dict[str, Any]:
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.domain.models import Conversation
    from app.domain.overview import count_project_versions
    from app.domain.serialize import project_dict

    payload = project_dict(session, project, get_settings())
    payload["description"] = (project.description or "")[:MAX_PROJECT_DESCRIPTION]
    payload["tags"] = list(project.tags or [])
    payload["version_count"] = count_project_versions(session, project.id)
    conversation = None
    if ctx.conversation_id:
        parsed = _parse_uuid(ctx.conversation_id)
        if parsed is not None:
            conversation = session.scalar(
                select(Conversation).where(
                    Conversation.id == parsed,
                    Conversation.project_id == project.id,
                )
            )
    if conversation is not None:
        payload["current_branch"] = conversation.current_branch
        payload["current_version_id"] = (
            str(conversation.current_version_id)
            if conversation.current_version_id
            else None
        )
    else:
        payload["current_branch"] = project.default_branch
        payload["current_version_id"] = (
            str(project.head_version_id) if project.head_version_id else None
        )
    return payload


def _version_check_counts(version: Any) -> dict[str, int]:
    detail = version.eval_detail if isinstance(version.eval_detail, dict) else {}
    checks = detail.get("checks")
    if isinstance(checks, list) and checks:
        passed = sum(
            1
            for item in checks
            if isinstance(item, dict) and item.get("result") == "pass"
        )
        return {"pass": passed, "total": len(checks)}
    score = version.eval_score
    if isinstance(score, str) and "/" in score:
        left, _, right = score.partition("/")
        if left.isdigit() and right.isdigit():
            return {"pass": int(left), "total": int(right)}
    return {"pass": 0, "total": 0}


def _version_payload(project: Any, version: Any, *, include_files: bool = False) -> dict[str, Any]:
    from app.domain.serialize import iso
    from app.domain.versions import version_files_payload

    checks = _version_check_counts(version)
    payload: dict[str, Any] = {
        "id": str(version.id),
        "project_id": str(version.project_id),
        "number": int(version.number),
        "status": version.status,
        "branch": version.branch,
        "summary": version.summary,
        "eval_score": version.eval_score,
        "checks": checks,
        "check_passed": checks["pass"],
        "check_total": checks["total"],
        "is_published": bool(
            project is not None and project.published_version_id == version.id
        ),
        "is_head": bool(project is not None and project.head_version_id == version.id),
        "created_at": iso(version.created_at),
        "verified_at": iso(version.verified_at),
    }
    if include_files:
        files_payload = version_files_payload(version)
        payload["files"] = files_payload["items"]
        payload["file_count"] = files_payload["file_count"]
        payload["total_bytes"] = files_payload["total_bytes"]
    return payload


def _coerce_acceptance(value: Any) -> Any:
    if isinstance(value, str):
        return [{"text": value}]
    if isinstance(value, list):
        items: list[Any] = []
        for entry in value:
            if isinstance(entry, str):
                items.append({"text": entry})
            elif isinstance(entry, dict):
                item = dict(entry)
                if "text" not in item and "item" in item:
                    item["text"] = item.get("item")
                items.append(item)
            else:
                items.append(entry)
        return items
    return value


def _resolve_assignee(session: Any, project: Any, raw: Any) -> tuple[str, str | None]:
    from sqlalchemy import select

    from app.core.errors import AppError
    from app.domain.models import AgentDefinition

    text = raw.strip() if isinstance(raw, str) else str(raw or "").strip()
    lowered = text.lower()
    if not lowered or lowered == "none":
        return "none", None
    if lowered == "owner":
        return "owner", None
    parsed = _parse_uuid(text)
    agent = None
    if parsed is not None:
        agent = session.scalar(
            select(AgentDefinition).where(
                AgentDefinition.id == parsed,
                AgentDefinition.project_id == project.id,
                AgentDefinition.is_template.is_(False),
            )
        )
    if agent is None:
        agent = session.scalar(
            select(AgentDefinition).where(
                AgentDefinition.key == lowered,
                AgentDefinition.project_id == project.id,
                AgentDefinition.is_template.is_(False),
            )
        )
    if agent is None:
        raise AppError(
            "invalid_assignee",
            "assignee must be 'none', 'owner', or a project agent key/id",
            status_code=422,
        )
    return "agent", str(agent.id)


def _dag_layers(items: list[dict[str, Any]]) -> list[list[str]]:
    id_set = {item["id"] for item in items}
    deps: dict[str, list[str]] = {
        item["id"]: [dep for dep in item["depends_on"] if dep in id_set]
        for item in items
    }
    remaining = [item["id"] for item in items]
    layers: list[list[str]] = []
    placed: set[str] = set()
    while remaining:
        ready = [
            issue_id
            for issue_id in remaining
            if all(dep in placed for dep in deps.get(issue_id, []))
        ]
        if not ready:
            layers.append(remaining)
            break
        layers.append(ready)
        placed.update(ready)
        remaining = [issue_id for issue_id in remaining if issue_id not in placed]
    return layers


def create_project(name: str, description: str = "") -> dict[str, Any]:
    """Create a new project under the current owner and return its id/key."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    clean_name = (name or "").strip() if isinstance(name, str) else ""
    if not clean_name:
        return _error("validation_error", "Project name must not be empty.")
    if len(clean_name) > MAX_PROJECT_NAME:
        return _error("validation_error", "Project name must be at most 200 characters.")
    clean_description = (description or "") if isinstance(description, str) else ""
    if len(clean_description) > MAX_PROJECT_DESCRIPTION:
        return _error(
            "validation_error", "Project description must be at most 4000 characters."
        )
    try:
        from app.core.db import session_scope
        from app.domain.events import append_event
        from app.domain.workspace import create_project as domain_create_project

        with session_scope() as session:
            project = domain_create_project(
                session,
                str(ctx.owner_token_hash),
                name=clean_name,
                description=clean_description,
                priority="P1",
                tags=[],
            )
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
            session.flush()
            payload = _project_payload(project)
        return _ok(project=payload, **payload)
    except Exception as exc:  # AppError or unexpected DB error: never leak internals
        logger.warning("milo create_project failed: %s", type(exc).__name__)
        code = getattr(exc, "code", "tool_failed")
        message = getattr(exc, "message", "Project could not be created.")
        return _error(str(code), str(message)[:500])


def create_issue(
    project_id: str,
    title: str,
    description: str = "",
    priority: str = "medium",
    stage: str = "todo",
    assignee: str = "none",
) -> dict[str, Any]:
    """Create an Issue in a project owned by the current owner.

    Args:
        project_id: Project id (or project key) under the same owner.
        title: Issue title.
        description: Issue details / acceptance context.
        priority: low, medium or high.
        stage: Initial Issue status (todo, in_progress, in_review, done); defaults to todo.
        assignee: "none" (default), "owner", or a project agent key/id (e.g. nova).
    """
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    project_value = project_id if isinstance(project_id, str) else str(project_id or "")
    if not project_value.strip():
        return _error("project_not_found", "project_id is required.")
    stage_value = (stage or "todo").strip() if isinstance(stage, str) else str(stage)
    priority_value = (
        priority.strip() if isinstance(priority, str) else str(priority or "medium")
    )
    dispatch_event_id: str | None = None
    try:
        from app.core.db import session_scope
        from app.domain.issues import (
            ISSUE_STATUSES,
            issue_event_summary,
            maybe_dispatch_issue,
            patch_issue,
        )
        from app.domain.issues import create_issue as domain_create_issue

        if stage_value not in ISSUE_STATUSES:
            return _error(
                "validation_error",
                f"stage must be one of: {', '.join(ISSUE_STATUSES)}",
            )
        with session_scope() as session:
            project = _find_project(session, ctx, project_value)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            assignee_type, assignee_agent_id = _resolve_assignee(
                session, project, assignee
            )
            issue, _dispatch_event_id = domain_create_issue(
                session,
                project,
                title=title,
                description=description or "",
                priority=priority_value,
                assignee_type=assignee_type,
                assignee_agent_id=assignee_agent_id,
                source="chat",
                auto_dispatch=False,
            )
            if stage_value != "todo":
                issue, _events = patch_issue(
                    session,
                    project,
                    issue,
                    data={"status": stage_value},
                    fields_set={"status"},
                )
            dispatch_event_id = maybe_dispatch_issue(
                session,
                project,
                issue,
                source="issue",
                allow_statuses=("todo", "in_progress"),
                dedupe_key=f"issue:{issue.id}:created",
            )
            summary = issue_event_summary(session, issue)
            project_id_text = str(project.id)
            session.flush()
        if dispatch_event_id is not None:
            try:
                from app.worker.tasks import enqueue_process_inbox

                enqueue_process_inbox(inbox_event_id=dispatch_event_id)
            except Exception as exc:
                logger.warning(
                    "milo create_issue enqueue failed: %s", type(exc).__name__
                )
        return _ok(
            issue=summary,
            issue_id=summary["id"],
            key=summary["key"],
            project_id=project_id_text,
            dispatched=dispatch_event_id is not None,
        )
    except Exception as exc:
        logger.warning("milo create_issue failed: %s", type(exc).__name__)
        code = getattr(exc, "code", "tool_failed")
        message = getattr(exc, "message", "Issue could not be created.")
        return _error(str(code), str(message)[:500])


def add_issue_dependency(
    issue_id: str, depends_on_issue_id: str
) -> dict[str, Any]:
    """Make ``issue_id`` depend on ``depends_on_issue_id`` (same project, no cycles)."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.issues import add_dependency, issue_event_summary

        with session_scope() as session:
            issue = _find_issue(session, ctx, issue_id)
            if issue is None:
                return _error("issue_not_found", "Issue was not found.")
            depends_issue = _find_issue(session, ctx, depends_on_issue_id)
            if depends_issue is None:
                return _error(
                    "issue_not_in_project",
                    "Dependency issue must belong to the same owner/project.",
                )
            add_dependency(session, issue, str(depends_issue.id))
            summary = issue_event_summary(session, issue)
            depends_id = str(depends_issue.id)
            session.flush()
        return _ok(
            issue=summary,
            issue_id=summary["id"],
            key=summary["key"],
            depends_on_issue_id=depends_id,
            depends_on=summary["depends_on"],
            blocked=summary["blocked"],
        )
    except Exception as exc:
        logger.warning("milo add_issue_dependency failed: %s", type(exc).__name__)
        code = getattr(exc, "code", "tool_failed")
        message = getattr(exc, "message", "Dependency could not be added.")
        return _error(str(code), str(message)[:500])


def remove_issue_dependency(child_id: str, parent_id: str) -> dict[str, Any]:
    """Remove the dependency edge where ``child_id`` depends on ``parent_id``."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.issues import issue_event_summary, remove_dependency

        with session_scope() as session:
            issue = _find_issue(session, ctx, child_id)
            if issue is None:
                return _error("issue_not_found", "Issue was not found.")
            depends_issue = _find_issue(session, ctx, parent_id)
            if depends_issue is None:
                return _error(
                    "issue_not_in_project",
                    "Dependency issue must belong to the same owner/project.",
                )
            remove_dependency(session, issue, str(depends_issue.id))
            summary = issue_event_summary(session, issue)
            depends_id = str(depends_issue.id)
            session.flush()
        return _ok(
            issue=summary,
            issue_id=summary["id"],
            key=summary["key"],
            depends_on_issue_id=depends_id,
            depends_on=summary["depends_on"],
            blocked=summary["blocked"],
            removed=True,
        )
    except Exception as exc:
        return _fail("remove_issue_dependency", exc, "Dependency could not be removed.")


def list_projects() -> dict[str, Any]:
    """List projects owned by the current owner with id/key/name/status."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.models import Project

        with session_scope() as session:
            projects = list(
                session.scalars(
                    select(Project)
                    .where(Project.owner_token_hash == ctx.owner_token_hash)
                    .order_by(Project.updated_at.desc(), Project.id.desc())
                    .limit(100)
                ).all()
            )
            items = [_project_payload(project) for project in projects]
        return _ok(projects=items, count=len(items))
    except Exception as exc:
        logger.warning("milo list_projects failed: %s", type(exc).__name__)
        return _error("tool_failed", "Projects could not be listed.")


def get_project(project_id: str) -> dict[str, Any]:
    """Get one owner-scoped project with progress, version count and branch."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            payload = _extended_project_payload(session, project, ctx)
        return _ok(project=payload, **payload)
    except Exception as exc:
        return _fail("get_project", exc, "Project could not be loaded.")


def get_issue(issue_id: str) -> dict[str, Any]:
    """Get one Issue owned by the current owner, including acceptance and dependencies."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.issues import issue_detail_dict

        with session_scope() as session:
            issue = _find_issue(session, ctx, issue_id)
            if issue is None:
                return _error("issue_not_found", "Issue was not found.")
            payload = issue_detail_dict(session, issue)
            payload["acceptance"] = list(payload.get("acceptance_checklist") or [])
        return _ok(
            issue=payload,
            issue_id=payload["id"],
            key=payload["key"],
            project_id=payload["project_id"],
        )
    except Exception as exc:
        return _fail("get_issue", exc, "Issue could not be loaded.")


def list_issues(project_id: str, status: str | None = None) -> dict[str, Any]:
    """List Issues in a project owned by the current owner, optionally filtered by status."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.issues import ISSUE_STATUSES, issue_event_summary
        from app.domain.models import Issue

        status_value = status.strip() if isinstance(status, str) else status
        if status_value is not None and status_value not in ISSUE_STATUSES:
            return _error(
                "validation_error",
                f"status must be one of: {', '.join(ISSUE_STATUSES)}",
            )
        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            query = select(Issue).where(Issue.project_id == project.id)
            if status_value is not None:
                query = query.where(Issue.status == status_value)
            issues = list(
                session.scalars(query.order_by(Issue.number.asc(), Issue.id.asc())).all()
            )
            items = []
            for issue in issues:
                summary = issue_event_summary(session, issue)
                summary["description"] = (issue.description or "")[:500]
                items.append(summary)
            project_payload = _project_payload(project)
        return _ok(
            project=project_payload,
            project_id=project_payload["id"],
            issues=items,
            count=len(items),
        )
    except Exception as exc:
        logger.warning("milo list_issues failed: %s", type(exc).__name__)
        return _error("tool_failed", "Issues could not be listed.")


def get_issue_dag(project_id: str) -> dict[str, Any]:
    """Return Issue nodes, dependency edges and readable topological layers."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.issues import issue_dicts
        from app.domain.models import Issue

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            issues = list(
                session.scalars(
                    select(Issue)
                    .where(Issue.project_id == project.id)
                    .order_by(Issue.number.asc(), Issue.id.asc())
                    .limit(200)
                ).all()
            )
            items = issue_dicts(session, issues)
        keys = {item["id"]: item["key"] for item in items}
        nodes = [
            {
                "id": item["id"],
                "key": item["key"],
                "title": item["title"],
                "status": item["status"],
                "priority": item["priority"],
                "blocked": item["blocked"],
                "depends_on": [keys.get(dep, dep) for dep in item["depends_on"]],
            }
            for item in items
        ]
        edges = [
            {
                "from": dep,
                "to": item["id"],
                "from_key": keys.get(dep),
                "to_key": item["key"],
            }
            for item in items
            for dep in item["depends_on"]
        ]
        layers = [
            [keys.get(issue_id, issue_id) for issue_id in layer]
            for layer in _dag_layers(items)
        ]
        blocked = [
            {
                "key": item["key"],
                "blocked_by": [keys.get(dep, dep) for dep in item["blocked_by"]],
            }
            for item in items
            if item["blocked"]
        ]
        return _ok(
            project_id=str(project.id),
            nodes=nodes,
            edges=edges,
            layers=layers,
            blocked=blocked,
            count=len(nodes),
        )
    except Exception as exc:
        return _fail("get_issue_dag", exc, "Issue DAG could not be loaded.")


def list_versions(project_id: str) -> dict[str, Any]:
    """List project versions (newest first) with status, self-check pass/total and publish flag."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.versions import list_versions as domain_list_versions

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            versions, _cursor = domain_list_versions(
                session, project, status=None, branch=None, limit=50, cursor=None
            )
            items = [_version_payload(project, version) for version in versions]
            project_id_text = str(project.id)
        return _ok(project_id=project_id_text, versions=items, count=len(items))
    except Exception as exc:
        return _fail("list_versions", exc, "Versions could not be listed.")


def get_version(version_id: str) -> dict[str, Any]:
    """Get one owner-scoped version with self-check counts and file metadata (no file bodies)."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.models import Project, Version

        parsed = _parse_uuid(version_id)
        if parsed is None:
            return _error("version_not_found", "Version was not found.")
        with session_scope() as session:
            version = session.scalar(
                select(Version)
                .join(Project, Project.id == Version.project_id)
                .where(
                    Version.id == parsed,
                    Project.owner_token_hash == ctx.owner_token_hash,
                )
            )
            if version is None:
                return _error("version_not_found", "Version was not found.")
            project = session.get(Project, version.project_id)
            payload = _version_payload(project, version, include_files=True)
        return _ok(
            version=payload,
            version_id=payload["id"],
            project_id=payload["project_id"],
        )
    except Exception as exc:
        return _fail("get_version", exc, "Version could not be loaded.")


def get_project_overview(project_id: str) -> dict[str, Any]:
    """Return a compact project overview: branch, current version, active work and run steps."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.config import get_settings
        from app.core.db import session_scope
        from app.domain.models import Conversation
        from app.domain.overview import (
            active_work_summary,
            build_project_overview,
            count_project_versions,
            run_steps_snapshot,
            summarize_run_steps,
        )

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            conversation = None
            if ctx.conversation_id:
                parsed = _parse_uuid(ctx.conversation_id)
                if parsed is not None:
                    conversation = session.scalar(
                        select(Conversation).where(
                            Conversation.id == parsed,
                            Conversation.project_id == project.id,
                        )
                    )
            overview = build_project_overview(
                session, project, settings=get_settings(), conversation=conversation
            )
            rows = run_steps_snapshot(
                session,
                project_id=project.id,
                conversation_id=conversation.id if conversation is not None else None,
            )
            payload = {
                "project": {
                    **overview["project"],
                    "key": project.key,
                    "branch": overview["current"]["branch"],
                    "default_branch": project.default_branch,
                },
                "head_version": overview["head_version"],
                "published": overview["published"],
                "current": overview["current"],
                "issue_progress": overview["issue_progress"],
                "version_count": count_project_versions(session, project.id),
                "active_work": active_work_summary(session, project.id),
                "run_steps": {
                    **summarize_run_steps(rows),
                    "items": rows[:20],
                },
                "team": [member["key"] for member in overview["team"]],
                "needs_you_count": len(overview["needs_you"]),
            }
            project_id_text = str(project.id)
        return _ok(overview=payload, project_id=project_id_text, **payload)
    except Exception as exc:
        return _fail("get_project_overview", exc, "Project overview could not be loaded.")


def list_schedules(project_id: str) -> dict[str, Any]:
    """List schedules of an owner-scoped project."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.schedules import list_schedules as domain_list_schedules
        from app.domain.schedules import schedule_dict

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            rows, _cursor = domain_list_schedules(
                session, project.id, enabled=None, limit=50, cursor=None
            )
            items = [schedule_dict(row) for row in rows]
            project_id_text = str(project.id)
        return _ok(project_id=project_id_text, schedules=items, count=len(items))
    except Exception as exc:
        return _fail("list_schedules", exc, "Schedules could not be listed.")


def list_conversations(project_id: str) -> dict[str, Any]:
    """List recent conversations of an owner-scoped project."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.models import Conversation
        from app.domain.serialize import iso

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            rows = list(
                session.scalars(
                    select(Conversation)
                    .where(Conversation.project_id == project.id)
                    .order_by(
                        Conversation.last_message_at.desc().nulls_last(),
                        Conversation.created_at.desc(),
                        Conversation.id.desc(),
                    )
                    .limit(50)
                ).all()
            )
            items = [
                {
                    "id": str(row.id),
                    "project_id": str(row.project_id),
                    "title": row.title,
                    "status": row.status,
                    "current_branch": row.current_branch,
                    "current_version_id": (
                        str(row.current_version_id) if row.current_version_id else None
                    ),
                    "last_message_at": iso(row.last_message_at),
                    "created_at": iso(row.created_at),
                    "updated_at": iso(row.updated_at),
                }
                for row in rows
            ]
            project_id_text = str(project.id)
        return _ok(project_id=project_id_text, conversations=items, count=len(items))
    except Exception as exc:
        return _fail("list_conversations", exc, "Conversations could not be listed.")


def list_agents() -> dict[str, Any]:
    """List current project agents with whitelist, bound skills and enabled tool grants."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.agents import agent_skills, agent_tool_grants
        from app.domain.models import AgentDefinition
        from app.domain.overview import ordered_agents

        with session_scope() as session:
            query = select(AgentDefinition).where(
                AgentDefinition.owner_token_hash == ctx.owner_token_hash,
                AgentDefinition.is_template.is_(False),
            )
            if ctx.project_id:
                project = _find_project(session, ctx, ctx.project_id)
                if project is None:
                    return _error("project_not_found", "Project was not found.")
                query = query.where(AgentDefinition.project_id == project.id)
            agents = ordered_agents(list(session.scalars(query).all()))
            items = []
            for agent in agents:
                skills = agent_skills(session, agent.id, str(ctx.owner_token_hash))
                grants = [
                    grant
                    for grant in agent_tool_grants(session, agent.id)
                    if grant.get("enabled")
                ]
                items.append(
                    {
                        "id": str(agent.id),
                        "project_id": str(agent.project_id) if agent.project_id else None,
                        "key": agent.key,
                        "name": agent.name,
                        "role": agent.role,
                        "description": agent.description,
                        "avatar": agent.avatar,
                        "tools_whitelist": list(agent.tools_whitelist or []),
                        "skills": [item["slug"] for item in skills],
                        "tool_grants": [
                            {
                                "kind": grant["kind"],
                                "toolkit": grant["toolkit"],
                                "tools": list(grant.get("tools") or []),
                                "write_policy": grant.get("write_policy"),
                            }
                            for grant in grants
                        ],
                    }
                )
        return _ok(agents=items, count=len(items))
    except Exception as exc:
        return _fail("list_agents", exc, "Agents could not be listed.")


def list_skills() -> dict[str, Any]:
    """List installed owner skills (metadata only, never file bodies)."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.skills import list_owner_skills

        with session_scope() as session:
            rows = list_owner_skills(session, str(ctx.owner_token_hash))
        items = [
            {
                "id": row["id"],
                "catalog_id": row.get("catalog_id"),
                "slug": row["slug"],
                "name": row.get("name"),
                "description": row.get("description"),
                "source_type": row.get("source_type"),
                "license": row.get("license"),
                "file_count": row.get("file_count"),
                "installed_at": row.get("installed_at"),
                "updated_at": row.get("updated_at"),
            }
            for row in rows
        ]
        return _ok(skills=items, count=len(items))
    except Exception as exc:
        return _fail("list_skills", exc, "Skills could not be listed.")


def list_connectors() -> dict[str, Any]:
    """List connected connector accounts and enabled grants without any secret material."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.connectors import list_accounts

        with session_scope() as session:
            rows = list_accounts(session, str(ctx.owner_token_hash))["items"]
        items = [
            {
                "id": row["id"],
                "toolkit": row["toolkit"],
                "display_name": row["display_name"],
                "status": row["status"],
                "is_mock": bool(row.get("is_mock")),
                "scopes": list(row.get("scopes") or []),
                "updated_at": row.get("updated_at"),
            }
            for row in rows
            if row.get("status") == "connected"
        ]
        return _ok(connectors=items, count=len(items))
    except Exception as exc:
        return _fail("list_connectors", exc, "Connectors could not be listed.")


def update_project(
    project_id: str,
    name: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    priority: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Update only the supplied project fields; emits a project.updated event."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    if (
        name is None
        and description is None
        and tags is None
        and priority is None
        and status is None
    ):
        return _error("validation_error", "At least one project field must be provided.")
    clean_name: str | None = None
    if name is not None:
        if not isinstance(name, str) or not name.strip():
            return _error("validation_error", "Project name must not be empty.")
        clean_name = name.strip()
        if len(clean_name) > MAX_PROJECT_NAME:
            return _error(
                "validation_error", "Project name must be at most 200 characters."
            )
    clean_description: str | None = None
    if description is not None:
        if not isinstance(description, str):
            return _error("validation_error", "Project description must be a string.")
        if len(description) > MAX_PROJECT_DESCRIPTION:
            return _error(
                "validation_error",
                "Project description must be at most 4000 characters.",
            )
        clean_description = description
    clean_tags: list[str] | None = None
    if tags is not None:
        if not isinstance(tags, list):
            return _error("validation_error", "Project tags must be an array of strings.")
        clean_tags = []
        for raw_tag in tags:
            if not isinstance(raw_tag, str):
                return _error("validation_error", "Each project tag must be a string.")
            tag = raw_tag.strip()
            if not tag or len(tag) > MAX_TAG_LEN:
                return _error(
                    "validation_error",
                    f"Each project tag must be 1-{MAX_TAG_LEN} characters.",
                )
            if tag not in clean_tags:
                clean_tags.append(tag)
        if len(clean_tags) > MAX_PROJECT_TAGS:
            return _error(
                "validation_error",
                f"A project can have at most {MAX_PROJECT_TAGS} tags.",
            )
    if priority is not None and priority not in PROJECT_PRIORITIES:
        return _error(
            "validation_error",
            f"priority must be one of: {', '.join(PROJECT_PRIORITIES)}",
        )
    if status is not None and status not in PROJECT_STATUSES:
        return _error(
            "validation_error",
            f"status must be one of: {', '.join(PROJECT_STATUSES)}",
        )
    try:
        from app.core.db import session_scope
        from app.domain.events import append_event

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            changed: list[str] = []
            if clean_name is not None:
                project.name = clean_name
                changed.append("name")
            if clean_description is not None:
                project.description = clean_description
                changed.append("description")
            if clean_tags is not None:
                project.tags = list(clean_tags)
                changed.append("tags")
            if priority is not None:
                project.priority = priority
                changed.append("priority")
            if status is not None:
                project.status = status
                changed.append("status")
            now = datetime.now(UTC)
            project.updated_at = now
            project.last_activity_at = now
            session.flush()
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
                    "changed_fields": changed,
                    "head_version_id": (
                        str(project.head_version_id) if project.head_version_id else None
                    ),
                    "published_version_id": (
                        str(project.published_version_id)
                        if project.published_version_id
                        else None
                    ),
                    "summary": f"更新项目 {project.key} {project.name}",
                },
            )
            payload = _extended_project_payload(session, project, ctx)
        return _ok(project=payload, **payload)
    except Exception as exc:
        return _fail("update_project", exc, "Project could not be updated.")


def update_issue(
    issue_id: str,
    title: str | None = None,
    description: str | None = None,
    acceptance: Any = None,
    priority: str | None = None,
    labels: list[str] | None = None,
    status: str | None = None,
    assignee: str | None = None,
) -> dict[str, Any]:
    """Update supplied Issue fields using existing domain validation rules."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    if (
        title is None
        and description is None
        and acceptance is None
        and priority is None
        and labels is None
        and status is None
        and assignee is None
    ):
        return _error("validation_error", "At least one Issue field must be provided.")
    if status == "done":
        return _error(
            "validation_error",
            "Milo cannot mark an Issue as done; the owner must accept it explicitly "
            "in the Issue drawer or via PATCH /api/issues/{id}.",
        )
    event_ids: list[str] = []
    try:
        from app.core.db import session_scope
        from app.domain.issues import issue_detail_dict, patch_issue
        from app.domain.models import Project

        with session_scope() as session:
            issue = _find_issue(session, ctx, issue_id)
            if issue is None:
                return _error("issue_not_found", "Issue was not found.")
            project = session.get(Project, issue.project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            data: dict[str, Any] = {}
            fields_set: set[str] = set()
            if title is not None:
                data["title"] = title
                fields_set.add("title")
            if description is not None:
                data["description"] = description
                fields_set.add("description")
            if acceptance is not None:
                data["acceptance_checklist"] = _coerce_acceptance(acceptance)
                fields_set.add("acceptance_checklist")
            if priority is not None:
                data["priority"] = priority
                fields_set.add("priority")
            if labels is not None:
                data["labels"] = labels
                fields_set.add("labels")
            if status is not None:
                data["status"] = status
                fields_set.add("status")
            if assignee is not None:
                assignee_type, assignee_agent_id = _resolve_assignee(
                    session, project, assignee
                )
                data["assignee_type"] = assignee_type
                data["assignee_agent_id"] = assignee_agent_id
                fields_set.update({"assignee_type", "assignee_agent_id"})
            issue, event_ids = patch_issue(
                session, project, issue, data=data, fields_set=fields_set
            )
            detail = issue_detail_dict(session, issue)
            detail["acceptance"] = list(detail.get("acceptance_checklist") or [])
            session.flush()
        if event_ids:
            try:
                from app.worker.tasks import enqueue_process_inbox

                for event_id in event_ids:
                    enqueue_process_inbox(inbox_event_id=event_id)
            except Exception as exc:
                logger.warning(
                    "milo update_issue enqueue failed: %s", type(exc).__name__
                )
        return _ok(
            issue=detail,
            issue_id=detail["id"],
            key=detail["key"],
            project_id=detail["project_id"],
        )
    except Exception as exc:
        return _fail("update_issue", exc, "Issue could not be updated.")


def create_schedule(
    project_id: str,
    name: str,
    cron: str,
    timezone: str = "UTC",
    instruction: str | None = None,
    enabled: bool = True,
    prompt: str | None = None,
) -> dict[str, Any]:
    """Create a schedule using existing always-on cron/timezone validation."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    if not isinstance(enabled, bool):
        return _error("validation_error", "enabled must be a boolean.")
    text = instruction if instruction is not None else prompt
    try:
        from app.core.db import session_scope
        from app.domain.schedules import create_schedule as domain_create_schedule
        from app.domain.schedules import schedule_dict

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            schedule = domain_create_schedule(
                session,
                project,
                name=name,
                cron=cron,
                timezone=timezone,
                instruction=text if text is not None else "",
                enabled=enabled,
            )
            payload = schedule_dict(schedule)
        return _ok(
            schedule=payload,
            schedule_id=payload["id"],
            project_id=payload["project_id"],
        )
    except Exception as exc:
        return _fail("create_schedule", exc, "Schedule could not be created.")


def update_schedule(
    schedule_id: str,
    name: str | None = None,
    cron: str | None = None,
    timezone: str | None = None,
    instruction: str | None = None,
    enabled: bool | None = None,
    prompt: str | None = None,
) -> dict[str, Any]:
    """Update supplied schedule fields using existing always-on validation."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    if (
        name is None
        and cron is None
        and timezone is None
        and instruction is None
        and enabled is None
        and prompt is None
    ):
        return _error("validation_error", "At least one schedule field must be provided.")
    if enabled is not None and not isinstance(enabled, bool):
        return _error("validation_error", "enabled must be a boolean.")
    try:
        from app.core.db import session_scope
        from app.domain.schedules import get_schedule_or_404, schedule_dict
        from app.domain.schedules import update_schedule as domain_update_schedule

        text = instruction if instruction is not None else prompt
        with session_scope() as session:
            schedule = get_schedule_or_404(
                session, str(ctx.owner_token_hash), schedule_id
            )
            schedule = domain_update_schedule(
                session,
                schedule,
                name_set=name is not None,
                name=name,
                cron_set=cron is not None,
                cron=cron,
                timezone_set=timezone is not None,
                timezone=timezone,
                instruction_set=text is not None,
                instruction=text,
                enabled_set=enabled is not None,
                enabled=enabled,
            )
            payload = schedule_dict(schedule)
        return _ok(
            schedule=payload,
            schedule_id=payload["id"],
            project_id=payload["project_id"],
        )
    except Exception as exc:
        return _fail("update_schedule", exc, "Schedule could not be updated.")


def toggle_schedule(schedule_id: str, enabled: bool) -> dict[str, Any]:
    """Enable or disable a schedule (recomputes next_run_at via domain rules)."""
    if not isinstance(enabled, bool):
        return _error("validation_error", "enabled must be a boolean.")
    return update_schedule(schedule_id, enabled=enabled)


def set_default_project(project_id: str) -> dict[str, Any]:
    """Switch the owner's single default project atomically."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from app.core.db import session_scope
        from app.domain.events import append_event
        from app.domain.workspace import set_default_project as domain_set_default

        with session_scope() as session:
            project = _find_project(session, ctx, project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            was_default = bool(project.is_default)
            project = domain_set_default(session, str(ctx.owner_token_hash), project)
            if not was_default:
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
                        "is_default": True,
                        "summary": f"切换默认项目 {project.key} {project.name}",
                    },
                )
            session.flush()
            payload = _extended_project_payload(session, project, ctx)
        return _ok(project=payload, **payload)
    except Exception as exc:
        return _fail("set_default_project", exc, "Default project could not be changed.")


def remember(fact: str) -> dict[str, Any]:
    """Append one durable fact to the current project's memory notes file."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    clean_fact = fact.strip() if isinstance(fact, str) else ""
    if not clean_fact:
        return _error("validation_error", "fact must not be empty.")
    if len(clean_fact) > MAX_FACT_CHARS:
        return _error(
            "validation_error", f"fact must be at most {MAX_FACT_CHARS} characters."
        )
    if not ctx.project_id:
        return _error("project_not_found", "No active project for Milo memory.")
    try:
        from app.core.db import session_scope
        from app.domain.memory import (
            MAX_MEMORY_BYTES,
            get_memory_file,
            put_memory_file,
        )

        with session_scope() as session:
            project = _find_project(session, ctx, ctx.project_id)
            if project is None:
                return _error("project_not_found", "Project was not found.")
            existing = get_memory_file(session, project.id, "notes")["content"]
            line = f"- {clean_fact}"
            new_content = f"{existing.rstrip()}\n{line}" if existing.strip() else line
            if len(new_content.encode("utf-8")) > MAX_MEMORY_BYTES:
                return _error(
                    "memory_full",
                    f"Memory file exceeds {MAX_MEMORY_BYTES} bytes",
                )
            result = put_memory_file(session, project, "notes", content=new_content)
        return _ok(
            remembered=True,
            saved=True,
            file="notes",
            bytes=result["bytes"],
            fact=clean_fact,
        )
    except Exception as exc:
        return _fail("remember", exc, "Memory could not be saved.")


def make_milo_tools() -> list[Any]:
    """Build the Agno-facing Milo system tools (imports Agno lazily)."""
    from agno.tools import tool

    def _dump(value: dict[str, Any]) -> str:
        return json.dumps(value, ensure_ascii=False, default=str)

    @tool(name="create_project")
    def create_project_tool(name: str, description: str = "") -> str:
        """Create a new project under the current owner.

        Args:
            name: Project name.
            description: Project description.
        """
        return _dump(create_project(name, description))

    @tool(name="create_issue")
    def create_issue_tool(
        project_id: str,
        title: str,
        description: str = "",
        priority: str = "medium",
        stage: str = "todo",
        assignee: str = "none",
    ) -> str:
        """Create an Issue in a project owned by the current owner.

        Args:
            project_id: Project id (or key) under the same owner.
            title: Issue title.
            description: Issue details.
            priority: low, medium or high.
            stage: Initial Issue status (todo, in_progress, in_review, done).
            assignee: "none", "owner", or a project agent key/id (e.g. nova).
        """
        return _dump(
            create_issue(project_id, title, description, priority, stage, assignee)
        )

    @tool(name="add_issue_dependency")
    def add_issue_dependency_tool(
        issue_id: str, depends_on_issue_id: str
    ) -> str:
        """Add a dependency edge: issue_id depends on depends_on_issue_id.

        Args:
            issue_id: The dependent Issue id.
            depends_on_issue_id: The prerequisite Issue id in the same project.
        """
        return _dump(add_issue_dependency(issue_id, depends_on_issue_id))

    @tool(name="list_projects")
    def list_projects_tool() -> str:
        """List all projects owned by the current owner."""
        return _dump(list_projects())

    @tool(name="list_issues")
    def list_issues_tool(project_id: str, status: str | None = None) -> str:
        """List Issues in a project owned by the current owner.

        Args:
            project_id: Project id (or key) under the same owner.
            status: Optional status filter (todo, in_progress, in_review, done).
        """
        return _dump(list_issues(project_id, status))

    @tool(name="get_project")
    def get_project_tool(project_id: str) -> str:
        """Get project details, progress counts, version count and current branch.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(get_project(project_id))

    @tool(name="get_issue")
    def get_issue_tool(issue_id: str) -> str:
        """Get one Issue with description, acceptance checklist and dependencies.

        Args:
            issue_id: Issue id under the same owner.
        """
        return _dump(get_issue(issue_id))

    @tool(name="get_issue_dag")
    def get_issue_dag_tool(project_id: str) -> str:
        """Get Issue nodes, dependency edges and topological layers for a project.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(get_issue_dag(project_id))

    @tool(name="list_versions")
    def list_versions_tool(project_id: str) -> str:
        """List project versions with status, self-check pass/total and publish flags.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(list_versions(project_id))

    @tool(name="get_version")
    def get_version_tool(version_id: str) -> str:
        """Get one version with self-check counts and file metadata (no file bodies).

        Args:
            version_id: Version id under the same owner.
        """
        return _dump(get_version(version_id))

    @tool(name="get_project_overview")
    def get_project_overview_tool(project_id: str) -> str:
        """Get project overview: branch, current version, active work and run steps.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(get_project_overview(project_id))

    @tool(name="list_schedules")
    def list_schedules_tool(project_id: str) -> str:
        """List schedules of a project.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(list_schedules(project_id))

    @tool(name="list_conversations")
    def list_conversations_tool(project_id: str) -> str:
        """List recent conversations of a project.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(list_conversations(project_id))

    @tool(name="list_agents")
    def list_agents_tool() -> str:
        """List current project agents with whitelist, skills and enabled tool grants."""
        return _dump(list_agents())

    @tool(name="list_skills")
    def list_skills_tool() -> str:
        """List installed owner skills (metadata only)."""
        return _dump(list_skills())

    @tool(name="list_connectors")
    def list_connectors_tool() -> str:
        """List connected connector accounts (never secrets or tokens)."""
        return _dump(list_connectors())

    @tool(name="update_project")
    def update_project_tool(
        project_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        priority: str | None = None,
        status: str | None = None,
    ) -> str:
        """Update only supplied project fields.

        Args:
            project_id: Project id (or key) under the same owner.
            name: New project name.
            description: New description (max 4000 characters).
            tags: New tag list.
            priority: P0, P1, P2 or P3.
            status: in_progress, awaiting_confirm, completed or draft.
        """
        return _dump(
            update_project(
                project_id,
                name=name,
                description=description,
                tags=tags,
                priority=priority,
                status=status,
            )
        )

    @tool(name="update_issue")
    def update_issue_tool(
        issue_id: str,
        title: str | None = None,
        description: str | None = None,
        acceptance: Any = None,
        priority: str | None = None,
        labels: list[str] | None = None,
        status: str | None = None,
        assignee: str | None = None,
    ) -> str:
        """Update supplied Issue fields.

        Args:
            issue_id: Issue id under the same owner.
            title: New title.
            description: New description.
            acceptance: Acceptance text or checklist items.
            priority: low, medium or high.
            labels: Label list.
            status: todo, in_progress, in_review or done.
            assignee: none, owner, or a project agent key/id.
        """
        return _dump(
            update_issue(
                issue_id,
                title=title,
                description=description,
                acceptance=acceptance,
                priority=priority,
                labels=labels,
                status=status,
                assignee=assignee,
            )
        )

    @tool(name="remove_issue_dependency")
    def remove_issue_dependency_tool(child_id: str, parent_id: str) -> str:
        """Remove the dependency where child_id depends on parent_id.

        Args:
            child_id: Dependent Issue id.
            parent_id: Prerequisite Issue id.
        """
        return _dump(remove_issue_dependency(child_id, parent_id))

    @tool(name="create_schedule")
    def create_schedule_tool(
        project_id: str,
        name: str,
        cron: str,
        timezone: str = "UTC",
        instruction: str | None = None,
        enabled: bool = True,
        prompt: str | None = None,
    ) -> str:
        """Create a schedule with a 5-field cron and IANA timezone.

        Args:
            project_id: Project id (or key) under the same owner.
            name: Schedule name.
            cron: 5-field cron expression.
            timezone: IANA timezone name.
            instruction: Prompt/instruction executed when due.
            enabled: Whether the schedule is enabled.
            prompt: Optional alias for instruction.
        """
        return _dump(
            create_schedule(
                project_id,
                name,
                cron,
                timezone,
                instruction,
                enabled,
                prompt,
            )
        )

    @tool(name="update_schedule")
    def update_schedule_tool(
        schedule_id: str,
        name: str | None = None,
        cron: str | None = None,
        timezone: str | None = None,
        instruction: str | None = None,
        enabled: bool | None = None,
        prompt: str | None = None,
    ) -> str:
        """Update supplied schedule fields.

        Args:
            schedule_id: Schedule id under the current owner.
            name: New schedule name.
            cron: New 5-field cron expression.
            timezone: New IANA timezone.
            instruction: New instruction/prompt text.
            enabled: Enable or disable.
            prompt: Optional alias for instruction.
        """
        return _dump(
            update_schedule(
                schedule_id,
                name=name,
                cron=cron,
                timezone=timezone,
                instruction=instruction,
                enabled=enabled,
                prompt=prompt,
            )
        )

    @tool(name="toggle_schedule")
    def toggle_schedule_tool(schedule_id: str, enabled: bool) -> str:
        """Enable or disable a schedule.

        Args:
            schedule_id: Schedule id under the current owner.
            enabled: Whether the schedule should run.
        """
        return _dump(toggle_schedule(schedule_id, enabled))

    @tool(name="set_default_project")
    def set_default_project_tool(project_id: str) -> str:
        """Switch the owner's default project.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(set_default_project(project_id))

    @tool(name="remember")
    def remember_tool(fact: str) -> str:
        """Append a durable fact to the current project's memory notes.

        Args:
            fact: Short fact to remember (max 2000 characters).
        """
        return _dump(remember(fact))

    return [
        create_project_tool,
        create_issue_tool,
        add_issue_dependency_tool,
        list_projects_tool,
        list_issues_tool,
        get_project_tool,
        get_issue_tool,
        get_issue_dag_tool,
        list_versions_tool,
        get_version_tool,
        get_project_overview_tool,
        list_schedules_tool,
        list_conversations_tool,
        list_agents_tool,
        list_skills_tool,
        list_connectors_tool,
        update_project_tool,
        update_issue_tool,
        remove_issue_dependency_tool,
        create_schedule_tool,
        update_schedule_tool,
        toggle_schedule_tool,
        set_default_project_tool,
        remember_tool,
    ]
