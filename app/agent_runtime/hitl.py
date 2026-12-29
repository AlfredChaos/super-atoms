# ruff: noqa: RUF001 - Chinese card copy keeps its native punctuation.
"""HITL mapping: Agno requirements <-> requests/cards, idempotent resume.

Agno paused runs persist requirements in ``agno_runs``; domain truth lives in
``requests`` + ``cards``. ``resume_from_request`` atomically claims the request
row (``SELECT ... FOR UPDATE``) and only the claim winner calls ``continue_run``.
Same answer -> idempotent no-op; different answer -> conflict; expired/cancelled ->
explicit error. Internal resume metadata lives under ``payload["_runtime"]`` and
is stripped by ``public_request_payload`` (API responses must use it).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.errors import AgentRuntimeError, RequestResolutionError
from app.agent_runtime.recording import summarize_payload
from app.agent_runtime.types import ClaimResult, RequirementInfo, ResumeResult, RunResult
from app.domain.serialize import INTERNAL_PAYLOAD_KEY

DEFAULT_TTL = timedelta(hours=24)

_APPROVAL_ACTIONS = {"approve", "deny", "always_allow"}
_QUESTION_ACTIONS = {"answer"}
_OAUTH_ACTIONS = {"complete", "cancel"}


@dataclass
class CreatedRequest:
    request_id: str
    card_id: str
    kind: str
    requirement_id: str
    run_id: str | None


def _normalize_requirement(item: Any) -> RequirementInfo:
    if isinstance(item, RequirementInfo):
        return item
    if isinstance(item, dict):
        return RequirementInfo.from_dict(item)
    # Agno RunRequirement
    tool = getattr(item, "tool_execution", None)
    pause_type = getattr(item, "pause_type", None)
    pause_value = getattr(pause_type, "value", pause_type)
    needs_confirmation = bool(getattr(item, "needs_confirmation", False))
    needs_user_input = bool(getattr(item, "needs_user_input", False))
    if needs_confirmation or pause_value == "confirmation":
        kind = "approval"
    elif pause_value == "url_action":
        kind = "oauth"
    elif needs_user_input or pause_value in {"user_input", "user_feedback"}:
        kind = "question"
    else:
        kind = "approval"
    questions: list[dict[str, Any]] = []
    schema = getattr(item, "user_input_schema", None) or getattr(tool, "user_input_schema", None)
    for field in schema or []:
        questions.append(
            {
                "name": getattr(field, "name", None),
                "type": getattr(field, "type", None) or "string",
                "description": getattr(field, "description", None) or "",
                "required": bool(getattr(field, "required", False)),
            }
        )
    return RequirementInfo(
        requirement_id=str(getattr(item, "id", "")),
        kind=kind,
        pause_type=str(pause_value) if pause_value is not None else None,
        tool_name=getattr(tool, "tool_name", None),
        tool_args=dict(getattr(tool, "tool_args", None) or {}),
        tool_call_id=getattr(tool, "tool_call_id", None),
        needs_confirmation=needs_confirmation,
        needs_user_input=needs_user_input,
        questions=questions,
    )


def _approval_card_payload(req: RequirementInfo) -> dict[str, Any]:
    args_summary = summarize_payload(req.tool_args)
    return {
        "title": f"批准调用 {req.tool_name or '工具'}",
        "blast_radius": "仅影响当前运行的这次工具调用；不会自动授权后续调用。",
        "actions": [
            {"id": "approve", "label": "批准", "style": "primary"},
            {"id": "always_allow", "label": "总是允许"},
            {"id": "deny", "label": "拒绝", "style": "danger"},
        ],
        "evidence": [f"工具：{req.tool_name or 'unknown'}", f"参数：{args_summary}"],
    }


def _question_card_payload(req: RequirementInfo) -> dict[str, Any]:
    questions = req.questions or [
        {"name": "answer", "type": "string", "description": "请输入回答", "required": True}
    ]
    normalized = [
        {
            "id": item.get("name") or item.get("id") or "answer",
            "label": item.get("description") or item.get("name") or "回答",
            "type": item.get("type") or "string",
            "required": bool(item.get("required", True)),
        }
        for item in questions
    ]
    return {
        "title": f"{req.tool_name or '工具'} 需要补充信息",
        "questions": normalized,
    }


def _oauth_card_payload(req: RequirementInfo) -> dict[str, Any]:
    return {
        "title": f"完成 {req.tool_name or '连接器'} 授权",
        "actions": [
            {"id": "complete", "label": "已完成", "style": "primary"},
            {"id": "cancel", "label": "取消", "style": "danger"},
        ],
        "evidence": [f"工具：{req.tool_name or 'unknown'}"],
    }


def create_requests_from_requirements(
    session: Session,
    *,
    project_id: Any,
    requirements: Sequence[Any],
    run_id: str,
    session_id: str,
    agent_key: str | None,
    agent_definition_id: Any = None,
    user_id: str | None = None,
    ticket_id: Any = None,
    conversation_id: Any = None,
    root: str | None = None,
    expires_at: datetime | None = None,
) -> list[CreatedRequest]:
    """Create ``requests`` + ``cards`` rows in the caller's transaction."""
    from app.domain.models import Card, Request

    created: list[CreatedRequest] = []
    now = datetime.now(UTC)
    expiry = expires_at or (now + DEFAULT_TTL)
    for raw in requirements:
        req = _normalize_requirement(raw)
        if req.requirement_id:
            scope = [
                Request.project_id == project_id,
                Request.run_id == run_id,
                Request.requirement_id == req.requirement_id,
            ]
            if ticket_id is None:
                scope.append(Request.ticket_id.is_(None))
            else:
                scope.append(Request.ticket_id == ticket_id)
            existing = session.scalar(
                select(Request).where(*scope).order_by(Request.created_at.asc()).limit(1)
            )
            if existing is not None:
                card_id = existing.card_id
                if card_id is None:
                    card = session.scalar(
                        select(Card)
                        .where(Card.request_id == existing.id)
                        .limit(1)
                    )
                    card_id = card.id if card is not None else None
                created.append(
                    CreatedRequest(
                        request_id=str(existing.id),
                        card_id=str(card_id) if card_id is not None else "",
                        kind=existing.kind,
                        requirement_id=req.requirement_id,
                        run_id=existing.run_id,
                    )
                )
                continue
        if req.pause_type == "external_execution":
            raise RequestResolutionError(
                "unsupported_requirement",
                "external_execution requirements are not supported by the P0 runtime.",
                requirement_id=req.requirement_id,
            )
        if req.kind == "approval":
            request_kind = "approval"
            card_kind = "approval"
            card_payload = _approval_card_payload(req)
        elif req.kind == "question":
            request_kind = "question"
            card_kind = "question"
            card_payload = _question_card_payload(req)
        elif req.kind == "oauth":
            request_kind = "oauth"
            card_kind = "connector_auth"
            card_payload = _oauth_card_payload(req)
        else:
            request_kind = "approval"
            card_kind = "approval"
            card_payload = _approval_card_payload(req)

        runtime_meta = {
            "session_id": session_id,
            "agent_key": agent_key,
            "agent_definition_id": str(agent_definition_id) if agent_definition_id else None,
            "user_id": user_id,
            "pause_type": req.pause_type,
            "tool_name": req.tool_name,
            "tool_call_id": req.tool_call_id,
            "tool_args": req.tool_args,
            "root": root,
        }
        request_payload = {**card_payload, INTERNAL_PAYLOAD_KEY: runtime_meta}
        request = Request(
            project_id=project_id,
            ticket_id=ticket_id,
            conversation_id=conversation_id,
            kind=request_kind,
            status="pending",
            payload=request_payload,
            run_id=run_id,
            requirement_id=req.requirement_id,
            expires_at=expiry,
        )
        session.add(request)
        session.flush()
        card = Card(
            project_id=project_id,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
            request_id=request.id,
            kind=card_kind,
            state="pending",
            payload=card_payload,
        )
        session.add(card)
        session.flush()
        request.card_id = card.id
        session.flush()
        created.append(
            CreatedRequest(
                request_id=str(request.id),
                card_id=str(card.id),
                kind=request_kind,
                requirement_id=req.requirement_id,
                run_id=run_id,
            )
        )
    return created


def _parse_uuid(value: Any) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise RequestResolutionError("request_not_found", "Request was not found.") from exc


def _normalize_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _normalize_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_value(item) for item in value]
    return value


def _validate_action(kind: str, action: str, value: Any) -> None:
    if kind == "approval":
        allowed = _APPROVAL_ACTIONS
    elif kind == "question":
        allowed = _QUESTION_ACTIONS
    elif kind == "oauth":
        allowed = _OAUTH_ACTIONS
    else:
        allowed = set()
    if action not in allowed:
        raise RequestResolutionError(
            "invalid_action",
            f"Action {action!r} is not valid for request kind {kind!r}.",
            requested_action=action,
        )
    if kind == "question" and value is None:
        raise RequestResolutionError(
            "invalid_action",
            "Question requests require a non-null answer value.",
            requested_action=action,
        )


def claim_answered_request(
    session: Session,
    request_id: Any,
    action: str,
    value: Any = None,
    *,
    now: datetime | None = None,
) -> ClaimResult:
    """Atomically claim a pending request for answer.

    Raises ``RequestResolutionError`` for invalid_action, request_not_found,
    request_expired, request_cancelled, request_already_answered (different answer).
    """
    from app.domain.models import Card, Request

    rid = _parse_uuid(request_id)
    request = session.scalar(select(Request).where(Request.id == rid).with_for_update())
    if request is None:
        raise RequestResolutionError("request_not_found", "Request was not found.")
    checked_at = now or datetime.now(UTC)
    runtime_meta = (
        request.payload.get(INTERNAL_PAYLOAD_KEY, {})
        if isinstance(request.payload, dict)
        else {}
    )
    base = ClaimResult(
        request_id=str(request.id),
        claimed=False,
        idempotent=False,
        status=request.status,
        run_id=request.run_id,
        requirement_id=request.requirement_id,
        session_id=runtime_meta.get("session_id"),
        agent_key=runtime_meta.get("agent_key"),
        agent_definition_id=runtime_meta.get("agent_definition_id"),
        project_id=str(request.project_id),
        ticket_id=str(request.ticket_id) if request.ticket_id else None,
        kind=request.kind,
        action=action,
        value=value,
        existing_action=request.action,
    )

    if request.status == "expired":
        raise RequestResolutionError("request_expired", "Request has expired.")
    if request.status == "cancelled":
        raise RequestResolutionError(
            "request_cancelled",
            "Request was cancelled.",
            existing_action=request.action,
        )
    if request.status == "pending" and request.expires_at is not None:
        expires_at = request.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= checked_at:
            request.status = "expired"
            card = session.get(Card, request.card_id) if request.card_id else None
            if card is not None and card.state == "pending":
                card.state = "expired"
                card.completed_at = checked_at
            session.flush()
            raise RequestResolutionError("request_expired", "Request has expired.")

    if request.status == "answered":
        if request.action == action and _normalize_value(request.value) == _normalize_value(value):
            base.idempotent = True
            base.status = "answered"
            base.existing_action = request.action
            return base
        raise RequestResolutionError(
            "request_already_answered",
            "Request was already answered with a different action or value.",
            existing_action=request.action,
            requested_action=action,
        )
    if request.status != "pending":
        raise RequestResolutionError(
            "request_cancelled",
            f"Request status {request.status!r} cannot be answered.",
            existing_action=request.action,
        )

    _validate_action(request.kind, action, value)
    request.status = "answered"
    request.action = action
    request.value = value
    request.answered_at = checked_at
    card = session.get(Card, request.card_id) if request.card_id else None
    if card is not None:
        card.state = "answered"
        card.completed_at = checked_at
    session.flush()
    base.claimed = True
    base.status = "answered"
    return base


def _requirement_spec_from_claim(claim: ClaimResult) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "requirement_id": claim.requirement_id,
        "action": claim.action,
        "value": claim.value,
    }
    if claim.kind == "approval":
        if claim.action in {"approve", "always_allow"}:
            spec["action"] = "approve"
        elif claim.action == "deny":
            spec["action"] = "deny"
        if isinstance(claim.value, str):
            spec["note"] = claim.value
    elif claim.kind == "question":
        spec["action"] = "answer"
    elif claim.kind == "oauth":
        spec["action"] = "approve" if claim.action == "complete" else "deny"
    return spec


def resume_from_request(
    session: Session,
    runtime: Any,
    request_id: Any,
    action: str,
    value: Any = None,
    *,
    root: Any | None = None,
    event_callback: Callable[..., Any] | None = None,
    on_always_allow: Callable[[ClaimResult], None] | None = None,
) -> ResumeResult:
    """Claim + continue exactly once for a request.

    Commits the claim before calling Agno so a crash cannot cause a second
    ``continue_run`` for the same request (at-most-once resume semantics).
    """
    from app.domain.models import Request

    claim = claim_answered_request(session, request_id, action, value)
    if not claim.claimed:
        session.rollback()
        return ResumeResult(
            accepted=True,
            idempotent=True,
            request_id=claim.request_id,
            status="answered",
            run_result=None,
        )
    if action == "always_allow" and on_always_allow is not None:
        on_always_allow(claim)
    session.commit()

    request = session.get(Request, _parse_uuid(request_id))
    if request is None:
        return ResumeResult(
            accepted=False,
            idempotent=False,
            request_id=str(request_id),
            status="error",
            error={"code": "request_not_found", "message": "Request was not found."},
        )
    runtime_meta = (
        request.payload.get(INTERNAL_PAYLOAD_KEY, {})
        if isinstance(request.payload, dict)
        else {}
    )
    spec = _requirement_spec_from_claim(claim)
    if claim.agent_definition_id:
        agent_ref: Any = claim.agent_definition_id
    else:
        agent_ref = {
            "project_id": claim.project_id,
            "key": claim.agent_key,
        }
    try:
        run_result: RunResult = runtime.continue_run(
            agent_ref,
            run_id=claim.run_id,
            session_id=claim.session_id,
            requirements=[spec],
            user_id=runtime_meta.get("user_id"),
            project_id=claim.project_id,
            ticket_id=claim.ticket_id,
            root=root if root is not None else runtime_meta.get("root"),
            event_callback=event_callback,
        )
    except AgentRuntimeError as exc:
        _record_resume_outcome(session, request, error=exc.to_dict())
        return ResumeResult(
            accepted=False,
            idempotent=False,
            request_id=claim.request_id,
            status="error",
            error=exc.to_dict(),
        )
    except Exception:
        error = {"code": "resume_failed", "message": "Resume failed unexpectedly."}
        _record_resume_outcome(session, request, error=error)
        return ResumeResult(
            accepted=False,
            idempotent=False,
            request_id=claim.request_id,
            status="error",
            error=error,
        )
    _record_resume_outcome(session, request, status=run_result.status, run_id=run_result.run_id)
    return ResumeResult(
        accepted=True,
        idempotent=False,
        request_id=claim.request_id,
        status=run_result.status,
        run_result=run_result,
    )


def _record_resume_outcome(
    session: Session,
    request: Any,
    *,
    status: str | None = None,
    run_id: str | None = None,
    error: dict[str, Any] | None = None,
) -> None:
    payload = dict(request.payload) if isinstance(request.payload, dict) else {}
    runtime_meta = dict(payload.get(INTERNAL_PAYLOAD_KEY) or {})
    runtime_meta["resume"] = {
        "status": status,
        "run_id": run_id,
        "error": error,
        "at": datetime.now(UTC).isoformat(),
    }
    payload[INTERNAL_PAYLOAD_KEY] = runtime_meta
    request.payload = payload
    try:
        session.commit()
    except Exception:
        session.rollback()
