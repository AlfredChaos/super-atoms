"""Version lifecycle domain services (S1-05).

Draft version creation/reuse, file snapshot sync, final verification/failure
transactions, cards and pointer updates (conversations.current_version_id /
projects.head_version_id). ``projects.published_version_id`` is never touched
here: only the publish endpoint (S1-06) changes it.
"""

# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.events import append_event
from app.domain.inbox import mark_follow_up_status
from app.domain.models import (
    Assignment,
    Card,
    Conversation,
    Message,
    Project,
    Ticket,
    Version,
)
from app.domain.serialize import (
    card_dict,
    conversation_dict,
    iso,
    message_dict,
    wildcard_base,
)
from app.domain.tickets import (
    fail_attempt,
    mandate_of,
    stop_ticket,
)

BOT_REPLY_LIMIT = 16000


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
        "preview_enabled": bool(version.preview_enabled),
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
    """Preview URL once a preview slug exists; S1-06 owns preview-link creation."""
    if not version.preview_slug or not version.preview_enabled:
        return None
    scheme, base = wildcard_base(get_settings())
    return f"{scheme}://pv-{version.preview_slug}.{base}"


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


def update_version_files(
    session: Session,
    version: Version,
    files: dict[str, str],
    *,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    version.files = dict(files)
    version.updated_at = datetime.now(UTC)
    session.flush()
    emit_version_updated(
        session, version, conversation_id=conversation_id, ticket_id=ticket_id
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


def _ensure_bot_reply(
    session: Session,
    *,
    ticket: Ticket,
    message: Message | None,
    content: str,
) -> Message | None:
    if ticket.conversation_id is None:
        return None
    if message is not None:
        existing = session.scalar(
            select(Message)
            .where(
                Message.conversation_id == ticket.conversation_id,
                Message.role == "bot",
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
        content=(content or "任务已完成。")[:BOT_REPLY_LIMIT],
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
    bot_reply_text: str,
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

    if message is not None:
        mark_follow_up_status(ticket, message.id, "completed")
        _complete_user_message(session, ticket=ticket, message=message)
    _ensure_bot_reply(
        session, ticket=ticket, message=message, content=bot_reply_text
    )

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
