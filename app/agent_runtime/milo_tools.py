"""Milo system tools: projects, Issues and dependency DAG operations.

These tools run inside the ``app.agent_runtime`` boundary as Agno function
tools. Every tool reads the owner/project scope from a run-scoped
``MiloToolContext`` ContextVar (set by the worker around Milo's conversational
run), so the model can never cross owner boundaries. Each call opens its own
short transaction, emits the standard domain events (``project.updated`` /
``issue.created`` / ``issue.updated`` / ``issue.dependencies.updated``) and
returns a JSON string so the model can summarize the result truthfully.

Runtime tool hooks record every call in ``tool_calls`` (run_id, project_id,
arguments/result summaries); mapped tool events are persisted as ``run.step``.
"""

from __future__ import annotations

import json
import logging
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("super_atoms.agent_runtime.milo_tools")

MILO_TOOL_NAMES: tuple[str, ...] = (
    "create_project",
    "create_issue",
    "add_issue_dependency",
    "list_projects",
    "list_issues",
)
MILO_WRITE_TOOLS = frozenset(
    {"create_project", "create_issue", "add_issue_dependency"}
)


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


def create_project(name: str, description: str = "") -> dict[str, Any]:
    """Create a new project under the current owner and return its id/key."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    clean_name = (name or "").strip() if isinstance(name, str) else ""
    if not clean_name:
        return _error("validation_error", "Project name must not be empty.")
    if len(clean_name) > 200:
        return _error("validation_error", "Project name must be at most 200 characters.")
    clean_description = (description or "") if isinstance(description, str) else ""
    if len(clean_description) > 4000:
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
) -> dict[str, Any]:
    """Create an Issue in a project owned by the current owner.

    Args:
        project_id: Project id (or project key) under the same owner.
        title: Issue title.
        description: Issue details / acceptance context.
        priority: low, medium or high.
        stage: Initial Issue status (todo, in_progress, in_review, done); defaults to todo.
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
    try:
        from app.core.db import session_scope
        from app.domain.issues import (
            ISSUE_STATUSES,
            issue_event_summary,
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
            issue, _dispatch_event_id = domain_create_issue(
                session,
                project,
                title=title,
                description=description or "",
                priority=priority_value,
                source="chat",
            )
            if stage_value != "todo":
                issue, _events = patch_issue(
                    session,
                    project,
                    issue,
                    data={"status": stage_value},
                    fields_set={"status"},
                )
            summary = issue_event_summary(session, issue)
            project_id_text = str(project.id)
            session.flush()
        return _ok(
            issue=summary,
            issue_id=summary["id"],
            key=summary["key"],
            project_id=project_id_text,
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
        from app.domain.issues import (
            add_dependency,
            issue_event_summary,
        )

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


def list_issues(project_id: str) -> dict[str, Any]:
    """List Issues in a project owned by the current owner."""
    ctx, error = _context_session()
    if ctx is None:
        return error  # type: ignore[return-value]
    try:
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.domain.issues import issue_event_summary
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
                ).all()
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
    ) -> str:
        """Create an Issue in a project owned by the current owner.

        Args:
            project_id: Project id (or key) under the same owner.
            title: Issue title.
            description: Issue details.
            priority: low, medium or high.
            stage: Initial Issue status (todo, in_progress, in_review, done).
        """
        return _dump(create_issue(project_id, title, description, priority, stage))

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
    def list_issues_tool(project_id: str) -> str:
        """List Issues in a project owned by the current owner.

        Args:
            project_id: Project id (or key) under the same owner.
        """
        return _dump(list_issues(project_id))

    return [
        create_project_tool,
        create_issue_tool,
        add_issue_dependency_tool,
        list_projects_tool,
        list_issues_tool,
    ]
