"""Version lifecycle domain services (S1-05).

Draft version creation/reuse, file snapshot sync, final verification/failure
transactions, cards and pointer updates (conversations.current_version_id /
projects.head_version_id). ``projects.published_version_id`` is never touched
here: only the publish endpoint (S1-06) changes it.
"""

# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
from __future__ import annotations

import copy
import difflib
import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.domain.canvas import ensure_version_nodes
from app.domain.events import append_event
from app.domain.host import preview_url_for_version
from app.domain.ids import parse_uuid
from app.domain.inbox import mark_follow_up_status
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    Artifact,
    Assignment,
    Build,
    Card,
    Conversation,
    Message,
    Project,
    Ticket,
    Version,
)
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.quotas import (
    check_storage_quota,
    ensure_build_quota,
    ensure_version_quota,
    lock_owner_quota,
)
from app.domain.serialize import (
    card_dict,
    conversation_dict,
    iso,
    message_dict,
)
from app.domain.tickets import (
    TERMINAL_TICKET_STAGES,
    fail_attempt,
    mandate_of,
    stop_ticket,
)


# --------------------------------------------------------------------------- #
# Summaries / pipeline state
# --------------------------------------------------------------------------- #
def version_summary(version: Version) -> dict[str, Any]:
    return {
        "id": str(version.id),
        "project_id": str(version.project_id),
        "number": int(version.number),
        "status": version.status,
        "branch": version.branch,
        "parent_version_id": (
            str(version.parent_version_id) if version.parent_version_id else None
        ),
        "restored_from_version_id": (
            str(version.restored_from_version_id)
            if version.restored_from_version_id
            else None
        ),
        "source_type": version.source_type,
        "source_id": version.source_id,
        "ticket_id": str(version.ticket_id) if version.ticket_id else None,
        "conversation_id": (
            str(version.conversation_id) if version.conversation_id else None
        ),
        "summary": version.summary,
        "entry_file": version.entry_file,
        "pages": list(version.pages or []),
        "eval_score": version.eval_score,
        "preview_slug": version.preview_slug,
        "preview_url": preview_url_for(version),
        "preview_enabled": bool(version.preview_enabled),
        "preview_expires_at": iso(version.preview_expires_at),
        "pinned": bool(version.pinned),
        "created_at": iso(version.created_at),
        "verified_at": iso(version.verified_at),
    }


def pipeline_of(ticket: Ticket) -> dict[str, Any]:
    mandate = mandate_of(ticket)
    pipeline = mandate.get("pipeline")
    return dict(pipeline) if isinstance(pipeline, dict) else {}


def set_pipeline(ticket: Ticket, pipeline: dict[str, Any]) -> None:
    mandate = mandate_of(ticket)
    mandate["pipeline"] = pipeline
    ticket.mandate = mandate


def preview_url_for(version: Version) -> str | None:
    """Preview URL for verified versions with an enabled preview link (S1-06)."""
    return preview_url_for_version(version, get_settings())


def _emit_version_event(
    session: Session,
    version: Version,
    *,
    event_type: str = "version.updated",
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    append_event(
        session,
        version.project_id,
        event_type,
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        data={"version": version_summary(version)},
    )


def emit_version_updated(
    session: Session,
    version: Version,
    *,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    _emit_version_event(
        session,
        version,
        event_type="version.updated",
        conversation_id=conversation_id,
        ticket_id=ticket_id,
    )


def emit_version_created(
    session: Session,
    version: Version,
    *,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    _emit_version_event(
        session,
        version,
        event_type="version.created",
        conversation_id=conversation_id,
        ticket_id=ticket_id,
    )


# --------------------------------------------------------------------------- #
# Cards
# --------------------------------------------------------------------------- #
def _trim_checks(checks: Any) -> list[dict[str, str]]:
    trimmed: list[dict[str, str]] = []
    for item in checks or []:
        if not isinstance(item, dict):
            continue
        trimmed.append(
            {
                "item": str(item.get("item") or "")[:500],
                "result": str(item.get("result") or "uncertain"),
                "evidence": str(item.get("evidence") or "")[:500],
            }
        )
    return trimmed


def eval_report_payload(version: Version, assessment: dict[str, Any]) -> dict[str, Any]:
    detail = assessment.get("eval_detail") if isinstance(assessment, dict) else {}
    detail = detail if isinstance(detail, dict) else {}
    evidence = assessment.get("evidence")
    if not isinstance(evidence, list):
        evidence = detail.get("evidence") or []
    return {
        "version_id": str(version.id),
        "version_number": int(version.number),
        "verdict": str(assessment.get("verdict") or "fail"),
        "eval_score": assessment.get("eval_score") or version.eval_score,
        "checks": _trim_checks(assessment.get("checks") or detail.get("checks")),
        "evidence": [str(item)[:500] for item in evidence][:40],
        "hard_checks": assessment.get("hard_checks")
        if isinstance(assessment.get("hard_checks"), dict)
        else detail.get("hard_checks", {}),
        "limitations": [
            str(item)[:500] for item in (detail.get("limitations") or [])
        ][:10],
    }


def preview_payload(version: Version) -> dict[str, Any]:
    return {
        "version_id": str(version.id),
        "version_number": int(version.number),
        "preview_url": preview_url_for(version),
        "preview_enabled": bool(version.preview_enabled),
        "preview_expires_at": iso(version.preview_expires_at),
        "summary": version.summary,
        "eval_score": version.eval_score,
        "status": version.status,
    }


def ensure_version_card(
    session: Session,
    *,
    ticket: Ticket,
    version: Version,
    kind: str,
    payload: dict[str, Any],
    summary: str,
) -> tuple[Card, bool]:
    """Create one version-scoped card per (ticket, kind, version_id)."""
    existing_cards = list(
        session.scalars(
            select(Card)
            .where(Card.ticket_id == ticket.id, Card.kind == kind)
            .order_by(Card.created_at.asc())
        ).all()
    )
    for card in existing_cards:
        card_payload = card.payload if isinstance(card.payload, dict) else {}
        if card_payload.get("version_id") == str(version.id):
            return card, False
    now = datetime.now(UTC)
    card = Card(
        project_id=ticket.project_id,
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        kind=kind,
        state="completed",
        payload=payload,
        completed_at=now,
    )
    session.add(card)
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "card.created",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"card": card_dict(card), "summary": summary},
    )
    from app.domain.canvas import ensure_card_node

    project = session.get(Project, ticket.project_id)
    if project is not None:
        ensure_card_node(session, project, card)
    return card, True


# --------------------------------------------------------------------------- #
# Finalization
# --------------------------------------------------------------------------- #
def _complete_user_message(
    session: Session, *, ticket: Ticket, message: Message | None
) -> bool:
    if message is None or message.status == "completed":
        return False
    now = datetime.now(UTC)
    message.status = "completed"
    message.error = None
    message.updated_at = now
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "message.updated",
        conversation_id=message.conversation_id,
        ticket_id=ticket.id,
        data={"message": message_dict(session, message), "summary": "消息处理完成"},
    )
    return True


def _verified_bot_reply_text(version: Version) -> str:
    """Short user-facing completion hint; internal engineering notes stay out of chat."""
    return f"V{version.number} 已完成并通过自检，可以预览或发布。"


def _ensure_bot_reply(
    session: Session,
    *,
    ticket: Ticket,
    message: Message | None,
    version: Version,
) -> Message | None:
    if ticket.conversation_id is None:
        return None
    if message is not None:
        existing = session.scalar(
            select(Message)
            .where(
                Message.conversation_id == ticket.conversation_id,
                Message.role == "bot",
                Message.agent_key == "nova",
                Message.reply_to_message_id == message.id,
            )
            .order_by(Message.created_at.asc())
            .limit(1)
        )
        if existing is not None:
            return existing
    now = datetime.now(UTC)
    reply = Message(
        project_id=ticket.project_id,
        conversation_id=ticket.conversation_id,
        role="bot",
        agent_key="nova",
        status="completed",
        queue_order=0,
        reply_to_message_id=message.id if message is not None else None,
        content=_verified_bot_reply_text(version),
        created_at=now,
        updated_at=now,
    )
    session.add(reply)
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "message.created",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"message": message_dict(session, reply), "summary": "Nova 回复"},
    )
    return reply


def finalize_verified_in_session(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment | None,
    project: Project,
    conversation: Conversation | None,
    message: Message | None,
    version: Version,
    assessment: dict[str, Any],
) -> str:
    """Mark a version verified and update pointers/cards/messages atomically."""
    if version.status == "verified":
        return "verified"
    if ticket.stage in ("done", "failed"):
        if ticket.outcome == "stopped" or ticket.cancel_requested_at is not None:
            return "stopped"
        return "idempotent"
    if ticket.cancel_requested_at is not None:
        stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
        return "stopped"

    # Serialize version/workflow writes with the project advisory lock (never
    # hold a parent-row FOR UPDATE while waiting on version/child rows).
    lock_project(session, ticket.project_id)
    now = datetime.now(UTC)
    detail = assessment.get("eval_detail")
    version.status = "verified"
    version.verified_at = now
    version.eval_score = str(assessment.get("eval_score") or "")
    version.eval_detail = detail if isinstance(detail, dict) else {}
    version.updated_at = now
    session.flush()
    emit_version_updated(
        session, version, conversation_id=ticket.conversation_id, ticket_id=ticket.id
    )

    # Conversation pointer: only verified versions become the current version.
    if conversation is not None and conversation.project_id == ticket.project_id:
        changed = False
        if conversation.current_version_id != version.id:
            conversation.current_version_id = version.id
            changed = True
        if conversation.current_branch != version.branch:
            conversation.current_branch = version.branch
            changed = True
        if changed:
            conversation.updated_at = now
            session.flush()
            append_event(
                session,
                ticket.project_id,
                "conversation.updated",
                conversation_id=conversation.id,
                ticket_id=ticket.id,
                data={
                    "conversation": conversation_dict(session, conversation),
                    "summary": "会话当前版本更新",
                },
            )

    # Project head: default branch only; published pointer untouched.
    if version.branch == project.default_branch and project.head_version_id != version.id:
        project.head_version_id = version.id
        project.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "project.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={
                "project_id": str(project.id),
                "name": project.name,
                "status": project.status,
                "priority": project.priority,
                "slug": project.slug,
                "head_version_id": str(project.head_version_id)
                if project.head_version_id
                else None,
                "published_version_id": (
                    str(project.published_version_id)
                    if project.published_version_id
                    else None
                ),
                "summary": "项目 head 版本更新",
            },
        )

    ensure_version_card(
        session,
        ticket=ticket,
        version=version,
        kind="eval_report",
        payload=eval_report_payload(version, assessment),
        summary="版本验收报告",
    )
    ensure_version_card(
        session,
        ticket=ticket,
        version=version,
        kind="preview",
        payload=preview_payload(version),
        summary="版本预览卡片",
    )
    ensure_version_nodes(session, project, version)

    if message is not None:
        mark_follow_up_status(ticket, message.id, "completed")
        _complete_user_message(session, ticket=ticket, message=message)
    _ensure_bot_reply(session, ticket=ticket, message=message, version=version)

    pipeline = pipeline_of(ticket)
    pipeline["phase"] = "verified"
    set_pipeline(ticket, pipeline)
    return "verified"


def finalize_failed_in_session(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment | None,
    message: Message | None,
    version: Version | None,
    assessment: dict[str, Any],
    error_code: str,
    error_message: str,
) -> str:
    """Mark a version failed, emit eval_report/system_problem and fail the ticket."""
    if ticket.stage in ("done", "failed"):
        if ticket.outcome == "stopped" or ticket.cancel_requested_at is not None:
            return "stopped"
        return "idempotent"
    if ticket.cancel_requested_at is not None:
        stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
        return "stopped"

    lock_project(session, ticket.project_id)
    now = datetime.now(UTC)
    detail = assessment.get("eval_detail")
    if version is not None and version.status == "draft":
        version.status = "failed"
        version.eval_score = str(assessment.get("eval_score") or "")
        version.eval_detail = detail if isinstance(detail, dict) else {}
        version.updated_at = now
        session.flush()
        emit_version_updated(
            session, version, conversation_id=ticket.conversation_id, ticket_id=ticket.id
        )
        ensure_version_card(
            session,
            ticket=ticket,
            version=version,
            kind="eval_report",
            payload=eval_report_payload(version, assessment),
            summary="版本验收未通过",
        )

    if message is not None:
        mark_follow_up_status(ticket, message.id, "failed")
    pipeline = pipeline_of(ticket)
    pipeline["phase"] = "failed"
    if isinstance(assessment, dict):
        pipeline["assessment"] = {
            "verdict": assessment.get("verdict"),
            "eval_score": assessment.get("eval_score"),
            "eval_detail": detail if isinstance(detail, dict) else {},
        }
    set_pipeline(ticket, pipeline)

    # fail_attempt marks assignment/ticket/message failed and creates the
    # idempotent system_problem card (retry_target=ticket:<id>, compatible with
    # retry_card_action) plus ticket/assignment/message events.
    fail_attempt(
        session,
        ticket=ticket,
        assignment=assignment,
        message=message,
        error_code=error_code,
        error_message=error_message,
        title="版本验收未通过",
    )
    return "failed"


def mark_version_failed_for_error(
    session: Session,
    *,
    ticket: Ticket,
    message: Message | None,
    error_code: str,
    error_message: str,
) -> Version | None:
    """Mark the in-flight draft version failed for an unrecoverable Nova error."""
    pipeline = pipeline_of(ticket)
    version: Version | None = None
    raw_version_id = pipeline.get("version_id")
    if raw_version_id:
        try:
            version = session.get(Version, uuid.UUID(str(raw_version_id)))
        except (ValueError, TypeError):
            version = None
    if version is None:
        version = session.scalar(
            select(Version)
            .where(Version.ticket_id == ticket.id, Version.status == "draft")
            .order_by(Version.number.desc())
            .limit(1)
        )
    if version is None or version.status != "draft":
        return version

    lock_project(session, ticket.project_id)
    now = datetime.now(UTC)
    checks = [
        {
            "item": "Nova 运行",
            "result": "fail",
            "evidence": (error_message or error_code)[:500],
        }
    ]
    detail = {
        "verdict": "fail",
        "hard_checks": {"all_passed": False},
        "checks": checks,
        "evidence": [f"Nova 运行失败：{error_code} — {(error_message or '')[:400]}"],
        "judge": {"status": "skipped", "verdict": "uncertain", "checks": [], "evidence": []},
        "limitations": ["Nova 运行失败，未进入构建与 Pip 验收。"],
    }
    assessment = {
        "verdict": "fail",
        "eval_score": "0/1",
        "eval_detail": detail,
        "checks": checks,
        "evidence": detail["evidence"],
        "hard_checks": detail["hard_checks"],
    }
    version.status = "failed"
    version.eval_score = "0/1"
    version.eval_detail = detail
    version.updated_at = now
    session.flush()
    emit_version_updated(
        session, version, conversation_id=ticket.conversation_id, ticket_id=ticket.id
    )
    ensure_version_card(
        session,
        ticket=ticket,
        version=version,
        kind="eval_report",
        payload=eval_report_payload(version, assessment),
        summary="版本生成失败",
    )
    pipeline["phase"] = "failed"
    pipeline["assessment"] = assessment
    set_pipeline(ticket, pipeline)
    return version

# --------------------------------------------------------------------------- #
# Read helpers (S1-09, docs/api/05 §1-§2)
# --------------------------------------------------------------------------- #
VERSION_STATUSES = ("draft", "verified", "failed")
MAX_VERSION_PAGE_LIMIT = 200
DIFF_PATCH_MAX_BYTES = 256 * 1024

FILE_LANGUAGE_BY_EXTENSION = {
    "tsx": "tsx",
    "ts": "ts",
    "jsx": "jsx",
    "js": "js",
    "mjs": "js",
    "cjs": "js",
    "json": "json",
    "css": "css",
    "scss": "scss",
    "html": "html",
    "htm": "html",
    "md": "md",
    "mdx": "md",
    "py": "py",
    "sh": "sh",
    "bash": "sh",
    "yaml": "yaml",
    "yml": "yml",
    "toml": "toml",
    "sql": "sql",
    "xml": "xml",
    "svg": "xml",
    "txt": "text",
}


def text_files_of_version(version: Version | None) -> dict[str, str]:
    """Return the UTF-8 text source snapshot; non-string entries are skipped."""
    if version is None:
        return {}
    raw = version.files
    if not isinstance(raw, dict):
        return {}
    return {
        key: value
        for key, value in raw.items()
        if isinstance(key, str) and isinstance(value, str)
    }


def _file_stats(files: dict[str, str]) -> tuple[int, int]:
    total_bytes = sum(len(content.encode("utf-8")) for content in files.values())
    return len(files), total_bytes


def list_versions(
    session: Session,
    project: Project,
    *,
    status: str | None,
    branch: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Version], str | None]:
    """Newest-first version list (number DESC) with keyset cursor pagination."""
    if status is not None and status not in VERSION_STATUSES:
        raise AppError(
            "validation_error",
            "Invalid version status filter",
            status_code=422,
            details={"field": "status"},
        )
    bounded = min(max(int(limit), 1), MAX_VERSION_PAGE_LIMIT)
    query = select(Version).where(
        Version.project_id == project.id, Version.deleted_at.is_(None)
    )
    if status is not None:
        query = query.where(Version.status == status)
    if branch is not None:
        query = query.where(Version.branch == branch)
    if cursor:
        data = decode_cursor(cursor)
        raw_number = data.get("n")
        if isinstance(raw_number, bool) or not isinstance(raw_number, int):
            raise AppError("validation_error", "Invalid cursor", status_code=422)
        query = query.where(Version.number < raw_number)
    rows = list(
        session.scalars(
            query.order_by(Version.number.desc()).limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    items = rows[:bounded]
    next_cursor = (
        encode_cursor({"n": int(items[-1].number)}) if has_more and items else None
    )
    return items, next_cursor


def version_tree(
    session: Session, project: Project, *, branch: str | None
) -> dict[str, Any]:
    """Logical version tree (nodes by number ASC; parent edges to live parents)."""
    query = select(Version).where(
        Version.project_id == project.id, Version.deleted_at.is_(None)
    )
    if branch is not None:
        query = query.where(Version.branch == branch)
    versions = list(
        session.scalars(query.order_by(Version.number.asc(), Version.id.asc())).all()
    )
    parent_ids = {
        version.parent_version_id
        for version in versions
        if version.parent_version_id is not None
    }
    live_parent_ids: set[uuid.UUID] = set()
    if parent_ids:
        # Branch filters keep edges to live parents outside the selected branch
        # (existing API contract), but soft-deleted parents never produce edges.
        live_parent_ids = set(
            session.scalars(
                select(Version.id).where(
                    Version.project_id == project.id,
                    Version.deleted_at.is_(None),
                    Version.id.in_(parent_ids),
                )
            ).all()
        )
    nodes = [
        {
            "id": str(version.id),
            "number": int(version.number),
            "status": version.status,
            "branch": version.branch,
            "parent_version_id": (
                str(version.parent_version_id)
                if version.parent_version_id is not None
                else None
            ),
            "summary": version.summary,
            "created_at": iso(version.created_at),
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
        and version.parent_version_id in live_parent_ids
    ]
    return {"nodes": nodes, "edges": edges}


def version_detail(session: Session, version: Version) -> dict[str, Any]:
    """VersionSummary + artifact/build/eval/restored_from detail fields."""
    artifact = session.scalar(
        select(Artifact)
        .where(Artifact.version_id == version.id)
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
        .limit(1)
    )
    if artifact is not None:
        file_count = int(artifact.file_count)
        total_bytes = int(artifact.total_bytes)
    else:
        file_count, total_bytes = _file_stats(text_files_of_version(version))

    build = session.scalar(
        select(Build)
        .where(Build.version_id == version.id)
        .order_by(Build.created_at.desc(), Build.id.desc())
        .limit(1)
    )
    build_payload: dict[str, Any] | None = None
    if build is not None:
        build_payload = {
            "id": str(build.id),
            "status": build.status,
            "duration_ms": build.duration_ms,
            "error": build.error,
        }

    restored_from: dict[str, Any] | None = None
    if version.restored_from_version_id is not None:
        source = session.scalar(
            select(Version).where(
                Version.id == version.restored_from_version_id,
                Version.project_id == version.project_id,
                Version.deleted_at.is_(None),
            )
        )
        if source is not None:
            restored_from = {
                "id": str(source.id),
                "number": int(source.number),
                "status": source.status,
                "summary": source.summary,
            }

    detail = version_summary(version)
    detail.update(
        {
            "file_count": file_count,
            "total_bytes": total_bytes,
            "build": build_payload,
            "eval_detail": version.eval_detail,
            "restored_from": restored_from,
        }
    )
    return detail


def file_language(path: str) -> str:
    filename = path.rsplit("/", 1)[-1]
    if "." not in filename:
        return "text"
    extension = filename.rsplit(".", 1)[-1].lower()
    return FILE_LANGUAGE_BY_EXTENSION.get(extension, "text")


def version_files_payload(version: Version) -> dict[str, Any]:
    files = text_files_of_version(version)
    items: list[dict[str, Any]] = []
    total_bytes = 0
    for path in sorted(files):
        raw = files[path].encode("utf-8")
        total_bytes += len(raw)
        items.append(
            {
                "path": path,
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return {
        "version_id": str(version.id),
        "items": items,
        "file_count": len(items),
        "total_bytes": total_bytes,
    }


def _is_safe_file_path(path: str) -> bool:
    if not path or path.startswith("/"):
        return False
    if "\\" in path or "\x00" in path:
        return False
    parts = path.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def version_file_content(version: Version, path: str) -> dict[str, Any]:
    """Read one text source file from ``versions.files`` (draft allowed)."""
    if not _is_safe_file_path(path):
        raise AppError("file_not_found", "File not found", status_code=404)
    raw_files = version.files if isinstance(version.files, dict) else {}
    if path not in raw_files:
        raise AppError("file_not_found", "File not found", status_code=404)
    content = raw_files[path]
    if not isinstance(content, str) or "\x00" in content:
        raise AppError("binary_file", "File is not UTF-8 text", status_code=415)
    try:
        encoded = content.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AppError("binary_file", "File is not valid UTF-8 text", status_code=415) from exc
    return {
        "version_id": str(version.id),
        "path": path,
        "content": content,
        "bytes": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "language": file_language(path),
    }


def _diff_input(text: str) -> list[str]:
    """Split text into newline-terminated lines so diff lines never concatenate."""
    if not text:
        return []
    lines = text.splitlines(keepends=True)
    if not lines[-1].endswith("\n"):
        lines[-1] = f"{lines[-1]}\n"
    return lines


def _unified_patch(path: str, old: str, new: str) -> str:
    return "".join(
        difflib.unified_diff(
            _diff_input(old),
            _diff_input(new),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def _patch_counts(patch: str) -> tuple[int, int]:
    additions = 0
    deletions = 0
    in_hunk = False
    for line in patch.splitlines():
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return additions, deletions


def _truncate_patches(
    entries: list[dict[str, Any]], max_bytes: int = DIFF_PATCH_MAX_BYTES
) -> bool:
    """Cap the summed UTF-8 patch bytes across files while keeping all entries."""
    remaining = max_bytes
    truncated = False
    for entry in entries:
        raw = entry["patch"].encode("utf-8")
        if not truncated and len(raw) <= remaining:
            remaining -= len(raw)
            continue
        truncated = True
        if remaining <= 0:
            entry["patch"] = ""
            continue
        prefix = raw[:remaining].decode("utf-8", errors="ignore")
        entry["patch"] = prefix
        remaining -= len(prefix.encode("utf-8"))
    return truncated


def version_diff(
    session: Session, version: Version, *, against: str | None
) -> dict[str, Any]:
    """Unified diff against ``against`` (default parent) or an empty baseline."""
    base_version: Version | None = None
    if against is not None and against != "":
        parsed = parse_uuid(against)
        if parsed is None:
            raise AppError("version_not_found", "Version not found", status_code=404)
        base_version = session.scalar(
            select(Version).where(
                Version.id == parsed,
                Version.project_id == version.project_id,
                Version.deleted_at.is_(None),
            )
        )
        if base_version is None:
            raise AppError("version_not_found", "Version not found", status_code=404)
    elif version.parent_version_id is not None:
        # A soft-deleted parent is treated as nonexistent: same empty baseline
        # as a root version, never leaking its files until physical purge.
        base_version = session.scalar(
            select(Version).where(
                Version.id == version.parent_version_id,
                Version.project_id == version.project_id,
                Version.deleted_at.is_(None),
            )
        )

    old_files = text_files_of_version(base_version)
    new_files = text_files_of_version(version)
    entries: list[dict[str, Any]] = []
    for path in sorted(set(old_files) | set(new_files)):
        in_old = path in old_files
        in_new = path in new_files
        if not in_old:
            status = "added"
            old_content = ""
            new_content = new_files[path]
        elif not in_new:
            status = "deleted"
            old_content = old_files[path]
            new_content = ""
        else:
            old_content = old_files[path]
            new_content = new_files[path]
            if old_content == new_content:
                continue
            status = "modified"
        patch = _unified_patch(path, old_content, new_content)
        additions, deletions = _patch_counts(patch)
        entries.append(
            {
                "path": path,
                "status": status,
                "additions": additions,
                "deletions": deletions,
                "patch": patch,
            }
        )

    truncated = _truncate_patches(entries)
    return {
        "version_id": str(version.id),
        "against_version_id": str(base_version.id) if base_version is not None else None,
        "files": entries,
        "additions": sum(entry["additions"] for entry in entries),
        "deletions": sum(entry["deletions"] for entry in entries),
        "truncated": truncated,
    }


# --------------------------------------------------------------------------- #
# Restore (S1-09, docs/api/05 §3)
# --------------------------------------------------------------------------- #
def latest_artifact_for_version(
    session: Session, version_id: uuid.UUID
) -> Artifact | None:
    return session.scalar(
        select(Artifact)
        .where(Artifact.version_id == version_id)
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
        .limit(1)
    )


def _lock_conversation_row(session: Session, conversation_id: uuid.UUID) -> Conversation:
    return session.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def _lock_version_row(session: Session, version_id: uuid.UUID) -> Version:
    return session.execute(
        select(Version)
        .where(Version.id == version_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def restore_version(
    session: Session,
    *,
    project: Project,
    version: Version,
    conversation: Conversation,
) -> Version:
    """Create a new verified version copying a historical verified version.

    Copies files, pages, eval metadata and the latest artifact; updates the
    conversation pointer and (only for the default branch) the project head.
    ``projects.published_version_id`` is never touched.
    """
    lock_conversation(session, conversation.id)
    lock_project(session, project.id)
    # Owner advisory before row locks: restore writes project children/head and
    # check_storage_quota below re-acquires these transaction-scoped locks.
    lock_owner_quota(session, project.owner_token_hash)
    conversation = _lock_conversation_row(session, conversation.id)
    version = _lock_version_row(session, version.id)

    if (
        version.project_id != project.id
        or conversation.project_id != project.id
        or version.deleted_at is not None
    ):
        raise AppError("version_not_found", "Version not found", status_code=404)
    if version.status != "verified":
        raise AppError(
            "version_not_verified",
            "Only verified versions can be restored",
            status_code=409,
        )
    source_artifact = latest_artifact_for_version(session, version.id)
    if (
        source_artifact is None
        or not isinstance(source_artifact.files, list)
        or len(source_artifact.files) == 0
    ):
        raise AppError(
            "missing_artifact",
            "Verified version has no artifact to restore",
            status_code=409,
        )

    ensure_version_quota(session, project)
    source_files = version.files if isinstance(version.files, dict) else {}
    source_bytes = sum(
        len(value.encode("utf-8"))
        for value in source_files.values()
        if isinstance(value, str)
    )
    check_storage_quota(
        session,
        project=project,
        additional_bytes=source_bytes + int(source_artifact.total_bytes or 0),
        phase="version_restore",
    )

    now = datetime.now(UTC)
    branch = (conversation.current_branch or "").strip() or project.default_branch
    parent_version_id = conversation.current_version_id
    max_number = session.scalar(
        select(func.max(Version.number)).where(Version.project_id == project.id)
    )
    next_number = int(max_number or 0) + 1
    summary = (
        f"恢复自 V{version.number}：{version.summary}"
        if version.summary
        else f"恢复自 V{version.number}"
    )

    restored = Version(
        project_id=project.id,
        number=next_number,
        status="verified",
        branch=branch,
        parent_version_id=parent_version_id,
        restored_from_version_id=version.id,
        source_type="restore",
        source_id=None,
        ticket_id=None,
        conversation_id=conversation.id,
        summary=summary,
        files=copy.deepcopy(source_files),
        entry_file=version.entry_file,
        pages=copy.deepcopy(version.pages if version.pages is not None else []),
        eval_score=version.eval_score,
        eval_detail=copy.deepcopy(version.eval_detail),
        preview_slug=None,
        preview_enabled=True,
        verified_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(restored)
    session.flush()

    restored_artifact = Artifact(
        project_id=project.id,
        version_id=restored.id,
        files=copy.deepcopy(source_artifact.files),
        total_bytes=int(source_artifact.total_bytes),
        file_count=int(source_artifact.file_count),
        created_at=now,
    )
    session.add(restored_artifact)
    session.flush()

    emit_version_created(session, restored, conversation_id=conversation.id)
    append_event(
        session,
        project.id,
        "version.restored",
        conversation_id=conversation.id,
        data={
            "version": version_summary(restored),
            "restored_from_version_id": str(version.id),
            "conversation_id": str(conversation.id),
            "summary": f"恢复自 V{version.number}",
        },
    )

    conversation.current_version_id = restored.id
    conversation.current_branch = branch
    conversation.updated_at = now
    session.flush()
    append_event(
        session,
        project.id,
        "conversation.updated",
        conversation_id=conversation.id,
        data={
            "conversation": conversation_dict(session, conversation),
            "summary": f"会话当前版本恢复为 V{restored.number}",
        },
    )

    if branch == project.default_branch:
        project.head_version_id = restored.id
        project.updated_at = now
        session.flush()
        append_event(
            session,
            project.id,
            "project.updated",
            conversation_id=conversation.id,
            data={
                "project_id": str(project.id),
                "name": project.name,
                "status": project.status,
                "priority": project.priority,
                "slug": project.slug,
                "head_version_id": str(project.head_version_id),
                "published_version_id": (
                    str(project.published_version_id)
                    if project.published_version_id
                    else None
                ),
                "summary": f"项目 head 恢复为 V{restored.number}",
            },
        )
    from app.domain.canvas import ensure_version_nodes

    ensure_version_nodes(session, project, restored)
    return restored


# --------------------------------------------------------------------------- #
# Manual file edit (W8, docs/api/05 §2.1)
# --------------------------------------------------------------------------- #
MAX_MANUAL_EDIT_FILE_BYTES = 256 * 1024


def validate_manual_edit_path(version: Version, path: Any) -> str:
    """Validate an editable source path; returns the current content."""
    if not isinstance(path, str) or not _is_safe_file_path(path):
        raise AppError(
            "invalid_file_path",
            "File path is not allowed",
            status_code=422,
            details={"field": "path"},
        )
    raw_files = version.files if isinstance(version.files, dict) else {}
    if path not in raw_files or not isinstance(raw_files[path], str):
        raise AppError("file_not_found", "File not found", status_code=404)
    return raw_files[path]


def validate_manual_edit_content(value: Any) -> tuple[str, bytes]:
    if not isinstance(value, str):
        raise AppError(
            "invalid_file_content",
            "content must be a string",
            status_code=422,
            details={"field": "content"},
        )
    if "\x00" in value:
        raise AppError(
            "invalid_file_content",
            "content must not contain NUL characters",
            status_code=422,
            details={"field": "content"},
        )
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AppError(
            "invalid_file_content",
            "content must be valid UTF-8 text",
            status_code=422,
            details={"field": "content"},
        ) from exc
    if len(encoded) > MAX_MANUAL_EDIT_FILE_BYTES:
        raise AppError(
            "file_too_large",
            f"File content must be at most {MAX_MANUAL_EDIT_FILE_BYTES} bytes",
            status_code=413,
            details={"max_bytes": MAX_MANUAL_EDIT_FILE_BYTES},
        )
    return value, encoded


def _latest_build_for_version(session: Session, version_id: uuid.UUID) -> Build | None:
    return session.scalar(
        select(Build)
        .where(Build.version_id == version_id)
        .order_by(Build.created_at.desc(), Build.id.desc())
        .limit(1)
    )


def version_is_building(session: Session, version: Version) -> bool:
    latest = _latest_build_for_version(session, version.id)
    if latest is not None and latest.status in ("pending", "running"):
        return True
    if version.source_type == "manual_edit" and version.status == "draft":
        return True
    if version.ticket_id is not None:
        ticket = session.get(Ticket, version.ticket_id)
        if ticket is not None and ticket.stage not in TERMINAL_TICKET_STAGES:
            return True
    return False


def _resolve_edit_conversation(
    session: Session, project: Project, source: Version
) -> Conversation | None:
    if source.conversation_id is not None:
        conversation = session.get(Conversation, source.conversation_id)
        if conversation is not None and conversation.project_id == project.id:
            return conversation
    return session.scalar(
        select(Conversation)
        .where(Conversation.project_id == project.id)
        .order_by(Conversation.created_at.asc(), Conversation.id.asc())
        .limit(1)
    )


def create_manual_edit_version(
    session: Session,
    *,
    project: Project,
    source_version: Version,
    path: str,
    content: str,
) -> Version:
    """Create a new draft version copying source files with one path replaced."""
    # Project advisory lock serializes with finalize/restore/quota paths without
    # taking the parent ``projects`` row FOR UPDATE (FK key-share safe).
    lock_project(session, project.id)
    # Owner advisory before locking the source version row / writing a child row.
    lock_owner_quota(session, project.owner_token_hash)
    source = session.scalar(
        select(Version)
        .where(Version.id == source_version.id, Version.deleted_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if source is None or source.project_id != project.id:
        raise AppError("version_not_found", "Version not found", status_code=404)
    if version_is_building(session, source):
        raise AppError(
            "version_building",
            "Version is currently building and cannot be edited",
            status_code=409,
        )
    in_progress = session.scalar(
        select(Version)
        .where(
            Version.project_id == project.id,
            Version.source_type == "manual_edit",
            Version.status == "draft",
            Version.deleted_at.is_(None),
            Version.id != source.id,
        )
        .order_by(Version.number.desc())
        .limit(1)
    )
    if in_progress is not None:
        raise AppError(
            "edit_in_progress",
            "Another manual edit build is still in progress for this project",
            status_code=409,
            details={"version_id": str(in_progress.id)},
        )
    validate_manual_edit_path(source, path)
    validate_manual_edit_content(content)
    files = copy.deepcopy(source.files if isinstance(source.files, dict) else {})
    files[path] = content
    copied_bytes = sum(
        len(value.encode("utf-8")) for value in files.values() if isinstance(value, str)
    )
    ensure_build_quota(
        session,
        owner_token_hash=project.owner_token_hash,
        project_id=project.id,
        pending_drafts=1,
    )
    ensure_version_quota(session, project)
    check_storage_quota(
        session,
        project=project,
        additional_bytes=copied_bytes,
        phase="version_manual_edit",
    )
    conversation = _resolve_edit_conversation(session, project, source)
    max_number = session.scalar(
        select(func.max(Version.number)).where(Version.project_id == project.id)
    )
    now = datetime.now(UTC)
    pages = (
        copy.deepcopy(source.pages)
        if isinstance(source.pages, list)
        else [{"path": "/"}]
    )
    version = Version(
        project_id=project.id,
        number=int(max_number or 0) + 1,
        status="draft",
        branch=source.branch or project.default_branch or "main",
        parent_version_id=source.id,
        source_type="manual_edit",
        source_id=None,
        ticket_id=None,
        conversation_id=conversation.id if conversation is not None else None,
        summary=f"手动编辑：{path}",
        files=files,
        entry_file=source.entry_file or "index.html",
        pages=pages,
        eval_score=None,
        eval_detail=None,
        preview_slug=None,
        preview_enabled=True,
        verified_at=None,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    emit_version_created(
        session,
        version,
        conversation_id=conversation.id if conversation is not None else None,
    )
    return version


def finalize_manual_edit_verified_in_session(
    session: Session,
    *,
    version: Version,
    project: Project,
    conversation: Conversation | None,
    assessment: dict[str, Any],
) -> str:
    """Mark a manual-edit draft verified and update pointers (published untouched)."""
    if version.status == "verified":
        return "verified"
    if version.status != "draft":
        return "idempotent"
    if conversation is not None and conversation.project_id == project.id:
        lock_conversation(session, conversation.id)
    lock_project(session, project.id)
    lock_owner_quota(session, project.owner_token_hash)
    if conversation is not None and conversation.project_id == project.id:
        conversation = _lock_conversation_row(session, conversation.id)
    now = datetime.now(UTC)
    detail = assessment.get("eval_detail")
    version.status = "verified"
    version.verified_at = now
    version.eval_score = str(assessment.get("eval_score") or "")
    version.eval_detail = detail if isinstance(detail, dict) else {}
    version.updated_at = now
    session.flush()
    emit_version_updated(
        session, version, conversation_id=version.conversation_id
    )

    if conversation is not None and conversation.project_id == project.id:
        changed = False
        if conversation.current_version_id != version.id:
            conversation.current_version_id = version.id
            changed = True
        if conversation.current_branch != version.branch:
            conversation.current_branch = version.branch
            changed = True
        if changed:
            conversation.updated_at = now
            session.flush()
            append_event(
                session,
                project.id,
                "conversation.updated",
                conversation_id=conversation.id,
                data={
                    "conversation": conversation_dict(session, conversation),
                    "summary": "会话当前版本更新",
                },
            )

    if version.branch == project.default_branch and project.head_version_id != version.id:
        project.head_version_id = version.id
        project.updated_at = now
        session.flush()
        append_event(
            session,
            project.id,
            "project.updated",
            conversation_id=version.conversation_id,
            data={
                "project_id": str(project.id),
                "name": project.name,
                "status": project.status,
                "priority": project.priority,
                "slug": project.slug,
                "head_version_id": str(project.head_version_id),
                "published_version_id": (
                    str(project.published_version_id)
                    if project.published_version_id
                    else None
                ),
                "summary": "项目 head 版本更新",
            },
        )

    ensure_version_nodes(session, project, version)
    return "verified"


def finalize_manual_edit_failed_in_session(
    session: Session,
    *,
    version: Version,
    project: Project,
    conversation: Conversation | None,
    assessment: dict[str, Any],
    error_code: str,
    error_message: str,
) -> str:
    """Mark a manual-edit draft failed with the failure recorded in eval_detail."""
    if version.status == "failed":
        return "failed"
    if version.status != "draft":
        return "idempotent"
    lock_project(session, project.id)
    lock_owner_quota(session, project.owner_token_hash)
    now = datetime.now(UTC)
    raw_detail = assessment.get("eval_detail")
    detail = dict(raw_detail) if isinstance(raw_detail, dict) else {}
    detail["error"] = {
        "code": str(error_code or "eval_failed")[:64],
        "message": str(error_message or "验收未通过")[:500],
    }
    detail["failures"] = [
        str(item) for item in (assessment.get("failures") or [])
    ][:20]
    version.status = "failed"
    version.eval_score = str(assessment.get("eval_score") or "")
    version.eval_detail = detail
    version.updated_at = now
    session.flush()
    emit_version_updated(
        session, version, conversation_id=version.conversation_id
    )
    return "failed"
