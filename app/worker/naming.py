# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
"""Async auto-naming for projects and conversations (issue #59).

Trigger point: the first draft version created by a ticket attempt
(``app.worker.attempt`` → ``ensure_draft_version``). That is the first moment a
project or conversation has real generated content for both chat/home and
issue flows.

The task only replaces placeholder names (project ``未命名项目`` /
``未命名项目 N``, conversation ``新会话`` / ``新会话 N`` / ``主聊天`` / empty)
and re-checks
them inside the final write transaction so a manual rename is never
overwritten. The project ``key``/``slug`` are untouched. LLM/parse failures keep
the placeholder names, log a redacted warning and never raise; the Procrastinate
task has ``retry=0`` and a per-project/conversation queueing lock to avoid
retry storms.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.prompts import (
    ProjectNaming,
    build_project_naming_prompt,
    parse_structured_output,
)
from app.core.db import session_scope
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import Conversation, Issue, Message, Project, Ticket, Version
from app.domain.serialize import conversation_dict
from app.domain.templates import DEFAULT_PROJECT_NAME
from app.worker.common import get_runtime, redact_text

logger = logging.getLogger("super_atoms.worker.naming")

MAX_PROJECT_NAME_CHARS = 30
MAX_PROJECT_SUMMARY_CHARS = 120
MAX_CONVERSATION_TITLE_CHARS = 20

_PROJECT_PLACEHOLDER_RE = re.compile(rf"^{re.escape(DEFAULT_PROJECT_NAME)}(?:\s+\d+)?$")
_CONVERSATION_PLACEHOLDER_RE = re.compile(r"^(?:新会话(?:\s*\d+)?|主聊天)$")


def is_default_project_name(name: str | None) -> bool:
    text = (name or "").strip()
    return not text or bool(_PROJECT_PLACEHOLDER_RE.fullmatch(text))


def is_default_conversation_title(title: str | None) -> bool:
    text = (title or "").strip()
    return not text or bool(_CONVERSATION_PLACEHOLDER_RE.fullmatch(text))


def _squash(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _clean_generated(value: Any, limit: int) -> str | None:
    text = _squash(value, 500).strip("\"'“”‘’「」『』` ")
    if not text:
        return None
    return text[:limit].rstrip()


def _build_context(
    session: Session,
    project: Project,
    conversation: Conversation | None,
) -> dict[str, Any]:
    """Collect bounded, cheap project/conversation context for the prompt."""
    context: dict[str, Any] = {
        "project": {
            "key": project.key,
            "name": None if is_default_project_name(project.name) else project.name,
            "description": _squash(project.description, 300) or None,
            "tags": [str(tag)[:32] for tag in (project.tags or [])[:10]],
        }
    }
    if conversation is not None:
        context["conversation"] = {
            "title": (
                None
                if is_default_conversation_title(conversation.title)
                else conversation.title
            )
        }
        messages = session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == "user",
                Message.status != "cancelled",
            )
            .order_by(Message.created_at.asc(), Message.queue_order.asc())
            .limit(5)
        ).all()
        requests = [
            _squash(message.content, 400)
            for message in messages
            if (message.content or "").strip()
        ]
        if requests:
            context["user_requests"] = requests

    tickets_query = select(Ticket).where(Ticket.project_id == project.id)
    if conversation is not None:
        tickets_query = tickets_query.where(Ticket.conversation_id == conversation.id)
    tickets = session.scalars(tickets_query.order_by(Ticket.created_at.desc()).limit(3)).all()
    goals: list[str] = []
    for ticket in tickets:
        mandate = ticket.mandate if isinstance(ticket.mandate, dict) else {}
        goal = _squash(mandate.get("goal") or ticket.title, 300)
        if goal and goal not in goals:
            goals.append(goal)
    if goals:
        context["requests"] = goals

    versions_query = select(Version).where(
        Version.project_id == project.id, Version.deleted_at.is_(None)
    )
    if conversation is not None:
        versions_query = versions_query.where(Version.conversation_id == conversation.id)
    versions = session.scalars(
        versions_query.order_by(Version.created_at.desc()).limit(3)
    ).all()
    version_docs = [
        {
            "number": version.number,
            "status": version.status,
            "summary": _squash(version.summary, 200),
        }
        for version in versions
        if (version.summary or "").strip()
    ]
    if version_docs:
        context["versions"] = version_docs

    issues = session.scalars(
        select(Issue)
        .where(Issue.project_id == project.id)
        .order_by(Issue.updated_at.desc())
        .limit(8)
    ).all()
    issue_docs = [
        {
            "key": f"{project.key}-{issue.number}",
            "title": _squash(issue.title, 80),
            "description": _squash(issue.description, 160) or None,
        }
        for issue in issues
    ]
    if issue_docs:
        context["issues"] = issue_docs
    return context


def _parse_naming_result(result: Any) -> ProjectNaming:
    structured = getattr(result, "structured_output", None)
    parsed = parse_structured_output(
        structured if structured is not None else result, ProjectNaming
    )
    if not isinstance(parsed, ProjectNaming):
        raise ValueError(f"unexpected naming payload: {type(parsed).__name__}")
    return parsed


def _log_failure(project_uuid: uuid.UUID, message: str, detail: Any) -> None:
    logger.warning(
        "auto naming skipped: %s: %s",
        message,
        redact_text(detail, 300),
        extra={"action": "auto_name_failed", "project_id": str(project_uuid)},
    )


def auto_name_project(
    project_id: str | uuid.UUID,
    conversation_id: str | uuid.UUID | None = None,
) -> str:
    """Generate and apply placeholder-only project/conversation names.

    Returns a short outcome string: ``renamed``, ``unchanged``, ``skipped``,
    ``failed``, ``not_found`` or ``invalid_project_id``.
    """
    project_uuid = parse_uuid(project_id)
    if project_uuid is None:
        return "invalid_project_id"
    conversation_uuid = (
        parse_uuid(conversation_id) if conversation_id is not None else None
    )

    # Phase 1: short read transaction — decide what is still a placeholder and
    # snapshot the context for the LLM call (no DB connection held over the call).
    with session_scope() as session:
        project = session.get(Project, project_uuid)
        if project is None:
            return "not_found"
        conversation: Conversation | None = None
        if conversation_uuid is not None:
            candidate = session.get(Conversation, conversation_uuid)
            if candidate is not None and candidate.project_id == project.id:
                conversation = candidate
        needs_project_name = is_default_project_name(project.name)
        needs_project_summary = not (project.description or "").strip()
        needs_conversation_title = conversation is not None and (
            is_default_conversation_title(conversation.title)
        )
        if not (needs_project_name or needs_project_summary or needs_conversation_title):
            return "skipped"
        owner_token_hash = project.owner_token_hash
        prompt = build_project_naming_prompt(
            needs_project_name=needs_project_name,
            needs_project_summary=needs_project_summary,
            needs_conversation_title=needs_conversation_title,
            context=_build_context(session, project, conversation),
        )

    # Phase 2: LLM call outside any DB transaction. Milo's model_config defaults
    # to the configured system provider (same path as the Milo/Pip judge runs).
    from app.domain.token_usage import token_budget_error_for_project

    budget_error = token_budget_error_for_project(project_uuid, owner_token_hash)
    if budget_error is not None:
        _log_failure(project_uuid, f"token budget blocked ({budget_error[0]})", budget_error[1])
        return "failed"
    try:
        runtime = get_runtime()
        result = runtime.start_run(
            {"project_id": str(project_uuid), "key": "milo"},
            prompt,
            session_id=f"naming_{uuid.uuid4().hex[:16]}",
            project_id=str(project_uuid),
            user_id=owner_token_hash,
            output_schema=ProjectNaming,
            use_json_mode=True,
        )
    except Exception as exc:
        _log_failure(project_uuid, "LLM call failed", exc)
        return "failed"

    status = getattr(result, "status", None)
    if status != "completed":
        error = getattr(result, "error", None)
        if isinstance(error, dict):
            detail = error.get("message") or error.get("code") or status
        else:
            detail = error or status
        _log_failure(project_uuid, f"LLM run status={status}", detail)
        return "failed"

    try:
        parsed = _parse_naming_result(result)
    except Exception as exc:
        _log_failure(project_uuid, "invalid LLM output", exc)
        return "failed"

    project_name = _clean_generated(parsed.project_name, MAX_PROJECT_NAME_CHARS)
    project_summary = _clean_generated(
        parsed.project_summary, MAX_PROJECT_SUMMARY_CHARS
    )
    conversation_title = _clean_generated(
        parsed.conversation_title, MAX_CONVERSATION_TITLE_CHARS
    )

    # Phase 3: short write transaction — re-check placeholders under row locks so
    # a manual rename that landed while the LLM was running is never overwritten.
    # Global lock order: conversation advisory -> project advisory -> row locks
    # (conversation row before project row), matching evaluate_manual_edit_version.
    with session_scope() as session:
        if conversation_uuid is not None:
            lock_conversation(session, conversation_uuid)
        lock_project(session, project_uuid)
        conversation = None
        if conversation_uuid is not None:
            conversation = session.scalar(
                select(Conversation)
                .where(
                    Conversation.id == conversation_uuid,
                    Conversation.project_id == project_uuid,
                )
                .with_for_update()
            )
        project = session.scalar(
            select(Project).where(Project.id == project_uuid).with_for_update()
        )
        if project is None:
            return "not_found"
        now = datetime.now(UTC)
        project_changed = False
        summary_parts: list[str] = []
        if (
            needs_project_name
            and project_name
            and not is_default_project_name(project_name)
            and is_default_project_name(project.name)
        ):
            project.name = project_name
            project_changed = True
            summary_parts.append(f"命名为「{project_name}」")
        if (
            needs_project_summary
            and project_summary
            and not (project.description or "").strip()
        ):
            project.description = project_summary
            project_changed = True
            summary_parts.append("生成项目简介")
        if project_changed:
            project.updated_at = now
            session.flush()
            append_event(
                session,
                project.id,
                "project.updated",
                data={
                    "project_id": str(project.id),
                    "name": project.name,
                    "description": project.description,
                    "status": project.status,
                    "priority": project.priority,
                    "slug": project.slug,
                    "head_version_id": (
                        str(project.head_version_id)
                        if project.head_version_id
                        else None
                    ),
                    "published_version_id": (
                        str(project.published_version_id)
                        if project.published_version_id
                        else None
                    ),
                    "summary": "自动命名：" + "，".join(summary_parts),
                },
            )

        conversation_changed = False
        if (
            conversation is not None
            and conversation_title
            and not is_default_conversation_title(conversation_title)
            and is_default_conversation_title(conversation.title)
        ):
            conversation.title = conversation_title
            conversation.updated_at = now
            session.flush()
            conversation_changed = True
            append_event(
                session,
                project.id,
                "conversation.updated",
                conversation_id=conversation.id,
                data={
                    "conversation": conversation_dict(session, conversation),
                    "summary": f"自动命名会话：{conversation_title}",
                },
            )
        if not (project_changed or conversation_changed):
            return "unchanged"
    return "renamed"
