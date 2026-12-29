"""Human feedback persistence for Eval 2.0 (docs/api/08 §4)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.models import (
    Card,
    Decision,
    Feedback,
    Message,
    Project,
    Version,
)
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import iso

TARGET_TYPES = frozenset({"version", "decision", "message", "card"})
VERDICTS = frozenset({"up", "down", "override", "resolved"})
DECISION_FEEDBACK_VERDICTS = frozenset({"up", "down", "override"})
DECISION_OUTCOMES = frozenset({"accept", "ignore", "stop", "would_accept", "clarify"})
TARGET_NOT_FOUND_CODES = {
    "version": "version_not_found",
    "decision": "decision_not_found",
    "message": "message_not_found",
    "card": "card_not_found",
}
MAX_NOTE_LENGTH = 4000
MAX_CORRECTION_BYTES = 4096


def feedback_dict(feedback: Feedback) -> dict[str, Any]:
    return {
        "id": str(feedback.id),
        "project_id": str(feedback.project_id),
        "target_type": feedback.target_type,
        "target_id": str(feedback.target_id),
        "verdict": feedback.verdict,
        "correction": feedback.correction,
        "note": feedback.note,
        "created_at": iso(feedback.created_at),
    }


def _validate_note(note: str | None) -> str | None:
    if note is None:
        return None
    if not isinstance(note, str):
        raise AppError(
            "validation_error",
            "note must be a string",
            status_code=422,
            details={"field": "note"},
        )
    if len(note) > MAX_NOTE_LENGTH:
        raise AppError(
            "validation_error",
            f"note must be at most {MAX_NOTE_LENGTH} characters",
            status_code=422,
            details={"field": "note"},
        )
    return note


def _validate_correction(correction: Any) -> dict[str, Any] | None:
    if correction is None:
        return None
    if not isinstance(correction, dict):
        raise AppError(
            "validation_error",
            "correction must be an object",
            status_code=422,
            details={"field": "correction"},
        )
    try:
        encoded = json.dumps(
            correction, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise AppError(
            "validation_error",
            "correction must be JSON-serializable",
            status_code=422,
            details={"field": "correction"},
        ) from exc
    if len(encoded) > MAX_CORRECTION_BYTES:
        raise AppError(
            "validation_error",
            f"correction must be at most {MAX_CORRECTION_BYTES} bytes",
            status_code=422,
            details={"field": "correction"},
        )
    return correction


def _target_exists(
    session: Session,
    project: Project,
    target_type: str,
    target_id: Any,
) -> bool:
    if target_type == "version":
        return (
            session.scalar(
                select(Version.id).where(
                    Version.id == target_id, Version.project_id == project.id
                )
            )
            is not None
        )
    if target_type == "decision":
        return (
            session.scalar(
                select(Decision.id).where(
                    Decision.id == target_id, Decision.project_id == project.id
                )
            )
            is not None
        )
    if target_type == "message":
        return (
            session.scalar(
                select(Message.id).where(
                    Message.id == target_id, Message.project_id == project.id
                )
            )
            is not None
        )
    if target_type == "card":
        return (
            session.scalar(
                select(Card.id).where(
                    Card.id == target_id, Card.project_id == project.id
                )
            )
            is not None
        )
    return False


def _insert_feedback(
    session: Session,
    project: Project,
    *,
    target_type: str,
    target_id: Any,
    verdict: str,
    correction: dict[str, Any] | None,
    note: str | None,
) -> Feedback:
    feedback = Feedback(
        project_id=project.id,
        target_type=target_type,
        target_id=target_id,
        verdict=verdict,
        correction=correction,
        note=note,
    )
    session.add(feedback)
    session.flush()
    session.refresh(feedback)
    append_event(
        session,
        project.id,
        "feedback.created",
        data={"feedback": feedback_dict(feedback)},
    )
    return feedback


def create_project_feedback(
    session: Session,
    project: Project,
    *,
    target_type: str,
    target_id: str,
    verdict: str,
    correction: Any = None,
    note: str | None = None,
) -> Feedback:
    if target_type not in TARGET_TYPES:
        raise AppError(
            "validation_error",
            "Invalid target_type",
            status_code=422,
            details={"field": "target_type"},
        )
    if verdict not in VERDICTS:
        raise AppError(
            "validation_error",
            "Invalid verdict",
            status_code=422,
            details={"field": "verdict"},
        )
    checked_note = _validate_note(note)
    checked_correction = _validate_correction(correction)
    parsed_target = parse_uuid(target_id)
    if parsed_target is None or not _target_exists(
        session, project, target_type, parsed_target
    ):
        code = TARGET_NOT_FOUND_CODES[target_type]
        raise AppError(
            code,
            f"Feedback target {target_type} not found in project",
            status_code=404,
        )
    return _insert_feedback(
        session,
        project,
        target_type=target_type,
        target_id=parsed_target,
        verdict=verdict,
        correction=checked_correction,
        note=checked_note,
    )


def create_decision_feedback(
    session: Session,
    project: Project,
    decision_id: str,
    *,
    verdict: str,
    correction: Any = None,
    note: str | None = None,
) -> Feedback:
    if verdict not in DECISION_FEEDBACK_VERDICTS:
        raise AppError(
            "validation_error",
            "Invalid verdict",
            status_code=422,
            details={"field": "verdict"},
        )
    checked_note = _validate_note(note)
    checked_correction = _validate_correction(correction)
    if verdict == "override" and (
        not isinstance(checked_correction, dict)
        or checked_correction.get("outcome") not in DECISION_OUTCOMES
    ):
        raise AppError(
            "validation_error",
            "override requires correction.outcome in accept|ignore|stop|would_accept|clarify",
            status_code=422,
            details={"field": "correction.outcome"},
        )
    parsed_decision = parse_uuid(decision_id)
    decision = (
        session.scalar(
            select(Decision).where(
                Decision.id == parsed_decision, Decision.project_id == project.id
            )
        )
        if parsed_decision is not None
        else None
    )
    if decision is None:
        raise AppError(
            "decision_not_found",
            "Decision not found in project",
            status_code=404,
        )
    return _insert_feedback(
        session,
        project,
        target_type="decision",
        target_id=decision.id,
        verdict=verdict,
        correction=checked_correction,
        note=checked_note,
    )


def list_project_feedback(
    session: Session,
    project: Project,
    *,
    target_type: str | None = None,
    target_id: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[Feedback], str | None]:
    if target_type is not None and target_type not in TARGET_TYPES:
        raise AppError(
            "validation_error",
            "Invalid target_type filter",
            status_code=422,
            details={"field": "target_type"},
        )
    parsed_target = None
    if target_id is not None:
        parsed_target = parse_uuid(target_id)
        if parsed_target is None:
            raise AppError(
                "validation_error",
                "Invalid target_id filter",
                status_code=422,
                details={"field": "target_id"},
            )
    bounded_limit = min(max(int(limit), 1), 200)
    cursor_payload = decode_cursor(cursor)
    raw_offset = cursor_payload.get("offset", 0)
    try:
        offset = int(raw_offset)
        if offset < 0:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc

    query = select(Feedback).where(Feedback.project_id == project.id)
    if target_type is not None:
        query = query.where(Feedback.target_type == target_type)
    if parsed_target is not None:
        query = query.where(Feedback.target_id == parsed_target)
    rows = list(
        session.scalars(
            query.order_by(Feedback.created_at.desc(), Feedback.id.desc())
            .offset(offset)
            .limit(bounded_limit + 1)
        ).all()
    )
    has_more = len(rows) > bounded_limit
    items = rows[:bounded_limit]
    next_cursor = (
        encode_cursor({"offset": offset + bounded_limit}) if has_more else None
    )
    return items, next_cursor
