"""Inbox Fast Path, same-thread direct pass and Milo structured decision."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import Text, and_, cast, select
from sqlalchemy.orm import Session

from app.agent_runtime.events import DomainEvent
from app.agent_runtime.milo_tools import (
    MILO_TOOL_NAMES,
    MiloToolContext,
    reset_milo_context,
    set_milo_context,
)
from app.agent_runtime.prompts import (
    MILO_CHAT_PROJECT_DESCRIPTION_CHARS,
    MiloDecision,
    build_milo_chat_instructions,
    build_milo_chat_prompt,
    build_milo_decision_prompt,
)
from app.core.db import session_scope
from app.domain.capability import route_request_capability
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.inbox import (
    DEFAULT_CLARIFY_REPLY,
    EXPLICIT_SOURCES,
    MAX_DECISION_TEXT,
    MILO_UNAVAILABLE_REPLY,
    PENDING_EVENT_STATUSES,
    TERMINAL_EVENT_STATUSES,
    append_milo_reply_delta,
    conversation_for_event,
    ensure_inbox_created_event,
    existing_decision_for_event,
    existing_ticket_for_event,
    fail_inbox_event,
    finalize_decision,
    finalize_milo_reply,
    find_active_ticket,
    mark_ignored,
    message_for_event,
    record_follow_up,
    start_milo_reply,
    truncate_text,
)
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    AgentDefinition,
    Assignment,
    Conversation,
    InboxEvent,
    MemoryFile,
    Message,
    Project,
    Version,
)
from app.domain.token_usage import token_budget_error_for_project
from app.domain.workspace import ensure_policy
from app.worker.common import (
    EventPersister,
    error_from_result,
    error_pair,
    get_runtime,
    redact_text,
)

logger = logging.getLogger("super_atoms.worker.inbox")

W2_01_SOURCES = ("issue", "dependency", "manual")
MILO_MEMORY_NOTES_CHARS = 8000
_EVENT_LOCKS: dict[str, threading.Lock] = {}
_EVENT_LOCKS_GUARD = threading.Lock()


@contextmanager
def _event_lock(event_id: str):
    with _EVENT_LOCKS_GUARD:
        lock = _EVENT_LOCKS.get(event_id)
        if lock is None:
            # Bounded cleanup: drop idle locks when the table grows.
            if len(_EVENT_LOCKS) > 1024:
                _EVENT_LOCKS.clear()
            lock = threading.Lock()
            _EVENT_LOCKS[event_id] = lock
    with lock:
        yield


def _enqueue_run_attempt(ticket_id: str, assignment_id: str | None) -> None:
    def _call() -> None:
        from app.worker import tasks

        if assignment_id is not None:
            tasks.enqueue_run_ticket_attempt(
                ticket_id=ticket_id, assignment_id=assignment_id
            )
        else:
            tasks.enqueue_run_ticket_attempt(ticket_id=ticket_id)

    try:
        _call()
    except Exception as exc:  # queue optional in tests/CLI
        logger.warning("failed to enqueue run_ticket_attempt: %s", exc)


def process_inbox_event(inbox_event_id: str) -> str:
    event_uuid = parse_uuid(inbox_event_id)
    if event_uuid is None:
        return "invalid_event_id"
    with session_scope() as session:
        event = session.get(InboxEvent, event_uuid)
        if event is None:
            return "not_found"
        if event.status in TERMINAL_EVENT_STATUSES:
            return "idempotent"
        message = message_for_event(session, event)
        conversation = conversation_for_event(session, event, message)
        queue_conversation_id = (
            conversation.id
            if conversation is not None
            and message is not None
            and event.source in EXPLICIT_SOURCES
            else None
        )
        project_id = event.project_id
        issue_source = event.source in W2_01_SOURCES
    if issue_source:
        return _process_issue_event(str(event_uuid))
    if queue_conversation_id is not None:
        return _process_conversation_queue(
            project_id=project_id,
            conversation_id=queue_conversation_id,
            given_event_id=event_uuid,
        )
    return _process_single_event(str(event_uuid))


def _process_issue_event(event_id: str) -> str:
    """Deterministic Fast Path for source=issue|dependency|manual (no Milo LLM)."""
    event_uuid = parse_uuid(event_id)
    if event_uuid is None:
        return "invalid_event_id"
    from app.domain.issues import process_issue_inbox_event

    ticket_id: str | None = None
    assignment_id: str | None = None
    outcome_kind = "idempotent"
    with _event_lock(str(event_uuid)):
        with session_scope() as session:
            event = session.get(InboxEvent, event_uuid)
            if event is None:
                return "not_found"
            if event.status in TERMINAL_EVENT_STATUSES:
                return "idempotent"
            lock_project(session, event.project_id)
            event = session.scalar(
                select(InboxEvent)
                .where(InboxEvent.id == event_uuid)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if event is None:
                return "not_found"
            if event.status in TERMINAL_EVENT_STATUSES:
                return "idempotent"
            project = session.get(Project, event.project_id)
            if project is None:
                return "project_not_found"
            ensure_inbox_created_event(session, event)
            if not project.owner_token_hash:
                mark_ignored(session, event, reason="owner_invalid")
                return "ignored"
            policy = ensure_policy(session, project)
            allowed = (
                list(policy.allowed_sources)
                if isinstance(policy.allowed_sources, list)
                else []
            )
            if event.source not in allowed:
                mark_ignored(session, event, reason="source_not_allowed")
                return "ignored"
            outcome = process_issue_inbox_event(
                session, event=event, project=project, policy=policy
            )
            outcome_kind = outcome.kind
            ticket_id = outcome.ticket_id
            assignment_id = outcome.assignment_id
        if ticket_id is not None:
            _enqueue_run_attempt(ticket_id, assignment_id)
    if outcome_kind == "ignored":
        return "ignored"
    if outcome_kind == "processed":
        return "processed:issue"
    return "idempotent"


def _process_conversation_queue(
    *,
    project_id: uuid.UUID,
    conversation_id: uuid.UUID,
    given_event_id: uuid.UUID,
) -> str:
    with _event_lock(f"conversation:{conversation_id}"):
        return _process_conversation_queue_locked(
            project_id=project_id,
            conversation_id=conversation_id,
            given_event_id=given_event_id,
        )


def _process_conversation_queue_locked(
    *,
    project_id: uuid.UUID,
    conversation_id: uuid.UUID,
    given_event_id: uuid.UUID,
) -> str:
    last_result = "idempotent"
    for _ in range(50):
        with session_scope() as session:
            event = session.get(InboxEvent, given_event_id)
            if event is None:
                return "not_found"
            if event.status in TERMINAL_EVENT_STATUSES:
                return last_result
            lock_conversation(session, conversation_id)
            row = session.execute(
                select(Message, InboxEvent)
                .join(
                    InboxEvent,
                    and_(
                        InboxEvent.project_id == Message.project_id,
                        InboxEvent.source_id == cast(Message.id, Text),
                        InboxEvent.source.in_(EXPLICIT_SOURCES),
                        InboxEvent.status.in_(PENDING_EVENT_STATUSES),
                    ),
                )
                .where(
                    Message.project_id == project_id,
                    Message.conversation_id == conversation_id,
                    Message.role == "user",
                    Message.status == "queued",
                )
                .order_by(Message.queue_order.asc(), Message.created_at.asc())
                .limit(1)
            ).first()
            selected_id = row[1].id if row is not None else given_event_id
        result = _process_single_event(str(selected_id))
        last_result = result
        if result == "deferred":
            return result
        if selected_id == given_event_id and result in ("ignored", "failed", "not_found"):
            with session_scope() as session:
                event = session.get(InboxEvent, given_event_id)
                if event is not None and event.status in TERMINAL_EVENT_STATUSES:
                    return result
        if result == "not_found":
            return result
    return last_result


def _process_single_event(event_id: str) -> str:
    event_uuid = parse_uuid(event_id)
    if event_uuid is None:
        return "invalid_event_id"
    with _event_lock(str(event_uuid)):
        return _process_single_event_locked(event_uuid)


def _process_single_event_locked(event_uuid: uuid.UUID) -> str:
    post_follow_up: tuple[str, str | None, str] | None = None
    follow_up_route_outcome: str | None = None
    snapshot: dict[str, Any] | None = None

    with session_scope() as session:
        event = session.get(InboxEvent, event_uuid)
        if event is None:
            return "not_found"
        if event.status in TERMINAL_EVENT_STATUSES:
            return "idempotent"
        message_hint = message_for_event(session, event)
        conversation_hint = conversation_for_event(session, event, message_hint)
        if conversation_hint is not None:
            lock_conversation(session, conversation_hint.id)
        else:
            lock_project(session, event.project_id)

        event = session.scalar(
            select(InboxEvent)
            .where(InboxEvent.id == event_uuid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if event is None:
            return "not_found"
        if event.status in TERMINAL_EVENT_STATUSES:
            return "idempotent"

        project = session.get(Project, event.project_id)
        if project is None:
            return "project_not_found"
        message = message_for_event(session, event)
        if message is not None:
            message = session.scalar(
                select(Message)
                .where(Message.id == message.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        conversation = conversation_for_event(session, event, message)
        ensure_inbox_created_event(session, event)

        if message is not None:
            if message.role != "user":
                mark_ignored(session, event, reason="message_not_user", message=message)
                return "ignored"
            if message.status == "cancelled":
                mark_ignored(
                    session,
                    event,
                    reason="message_cancelled",
                    message=message,
                    cancel_message=False,
                )
                return "ignored"
            if message.status in ("processing", "completed", "failed"):
                if (
                    existing_ticket_for_event(session, event) is not None
                    or existing_decision_for_event(session, event) is not None
                ):
                    event.status = "processed"
                    event.processed_at = event.processed_at or datetime.now(UTC)
                    return "idempotent"
                mark_ignored(
                    session,
                    event,
                    reason=f"message_{message.status}",
                    message=message,
                    cancel_message=False,
                )
                return "ignored"

        if not project.owner_token_hash:
            mark_ignored(session, event, reason="owner_invalid", message=message)
            return "ignored"

        policy = ensure_policy(session, project)
        allowed = (
            list(policy.allowed_sources)
            if isinstance(policy.allowed_sources, list)
            else []
        )
        if event.source not in allowed:
            mark_ignored(session, event, reason="source_not_allowed", message=message)
            return "ignored"
        if policy.paused:
            mark_ignored(session, event, reason="policy_paused", message=message)
            return "ignored"

        existing_decision = existing_decision_for_event(session, event)
        if existing_decision is not None:
            event.status = "processed"
            event.decision_id = existing_decision.id
            event.processed_at = event.processed_at or datetime.now(UTC)
            return "idempotent"
        existing_ticket = existing_ticket_for_event(session, event)
        if existing_ticket is not None:
            payload_now = event.payload if isinstance(event.payload, dict) else {}
            retry_reset = bool(payload_now.get("retry_requested")) and (
                existing_ticket.stage == "queued"
            )
            if not retry_reset:
                event.status = "processed"
                event.processed_at = event.processed_at or datetime.now(UTC)
                return "idempotent"

        text, truncated, original_chars = truncate_text(event.text)
        if truncated:
            payload = dict(event.payload) if isinstance(event.payload, dict) else {}
            payload["truncated"] = True
            payload["original_chars"] = original_chars
            event.payload = payload

        thread_key = event.thread_key or (
            conversation.thread_key if conversation is not None else None
        )
        if event.source in EXPLICIT_SOURCES and message is not None:
            active_ticket = find_active_ticket(
                session,
                project_id=event.project_id,
                thread_key=thread_key,
            )
            if (
                active_ticket is not None
                and existing_ticket is not None
                and active_ticket.id == existing_ticket.id
            ):
                active_ticket = None
            if active_ticket is not None:
                if active_ticket.cancel_requested_at is not None:
                    return "deferred"
                route = route_request_capability(text)
                if route.action in ("reject", "clarify"):
                    follow_up_route_outcome = (
                        "ignore" if route.action == "reject" else "clarify"
                    )
                    finalize_decision(
                        session,
                        event=event,
                        message=message,
                        conversation=conversation,
                        mode=policy.accept_mode,
                        outcome=follow_up_route_outcome,
                        reason=route.reason,
                        matched_rule=route.reason_code,
                        confidence=1.0,
                        needs_approval=False,
                        model=None,
                        latency_ms=None,
                        tokens=None,
                        reply=route.reply,
                        capability_route=route.observable(),
                    )
                else:
                    record_follow_up(
                        session,
                        event=event,
                        ticket=active_ticket,
                        message=message,
                        capability_route=route.observable(),
                    )
                    assignment = session.scalar(
                        select(Assignment)
                        .where(
                            Assignment.ticket_id == active_ticket.id,
                            Assignment.status == "queued",
                        )
                        .order_by(Assignment.attempt.asc())
                        .limit(1)
                    )
                    post_follow_up = (
                        str(active_ticket.id),
                        str(assignment.id) if assignment is not None else None,
                        active_ticket.stage,
                    )
            else:
                snapshot = _build_milo_snapshot(
                    session=session,
                    event=event,
                    project=project,
                    policy=policy,
                    message=message,
                    conversation=conversation,
                    thread_key=thread_key,
                    text=text,
                    truncated=truncated,
                )
                event.status = "processing"
        else:
            snapshot = _build_milo_snapshot(
                session=session,
                event=event,
                project=project,
                policy=policy,
                message=message,
                conversation=conversation,
                thread_key=thread_key,
                text=text,
                truncated=truncated,
            )
            event.status = "processing"

    if follow_up_route_outcome is not None:
        return f"processed:{follow_up_route_outcome}"
    if post_follow_up is not None:
        ticket_id, assignment_id, stage = post_follow_up
        if stage == "queued" and assignment_id is not None:
            _enqueue_run_attempt(ticket_id, assignment_id)
        return "follow_up"

    if snapshot is None:
        return "noop"

    decision, failure = _call_milo(snapshot)
    if failure is not None:
        code, message_text = failure
        if snapshot.get("stream_reply"):
            _fail_milo_reply_before_stream(snapshot, code, message_text)
        return _fail_event_locked(event_uuid, snapshot, code, message_text)

    assert decision is not None
    mode = snapshot["mode"]
    explicit = snapshot["explicit"]
    outcome = _effective_outcome(decision.outcome, mode=mode, explicit=explicit)
    capability_route: dict[str, Any] | None = None
    skip_reply_stream = False
    if outcome != "stop":
        route = route_request_capability(snapshot["event_doc"].get("text"))
        capability_route = route.observable()
        if route.action == "reject" and outcome in ("accept", "would_accept", "clarify"):
            outcome = "ignore"
            decision = decision.model_copy(
                update={
                    "reason": route.reason,
                    "matched_rule": route.reason_code,
                    "reply": route.reply,
                    "confidence": 1.0,
                }
            )
            skip_reply_stream = True
        elif route.action == "clarify" and outcome == "accept":
            outcome = "clarify"
            decision = decision.model_copy(
                update={
                    "reason": route.reason,
                    "matched_rule": route.reason_code,
                    "reply": route.reply,
                    "confidence": 1.0,
                }
            )
            skip_reply_stream = True
    if snapshot.get("stream_reply") and not skip_reply_stream:
        stream_ok, stream_failure = _stream_milo_reply(
            snapshot, decision=decision, outcome=outcome
        )
        if not stream_ok:
            code, message_text = stream_failure or (
                "milo_failed",
                "Milo 回复生成失败",
            )
            return _fail_event_locked(event_uuid, snapshot, code, message_text)
    ticket_id: str | None = None
    assignment_id: str | None = None
    with session_scope() as session:
        lock = _lock_for_event(session, event_uuid, snapshot)
        event = _reload_event_for_finalize(session, event_uuid, lock)
        if event is None:
            return "not_found"
        if event.status in TERMINAL_EVENT_STATUSES:
            return "idempotent"
        msg = _reload_message(session, event)
        conv = conversation_for_event(session, event, msg)
        if msg is not None and msg.status == "cancelled":
            mark_ignored(
                session,
                event,
                reason="message_cancelled",
                message=msg,
                cancel_message=False,
            )
            return "ignored"
        finalized = finalize_decision(
            session,
            event=event,
            message=msg,
            conversation=conv,
            mode=mode,
            outcome=outcome,
            reason=decision.reason,
            matched_rule=decision.matched_rule,
            confidence=decision.confidence,
            needs_approval=decision.needs_approval,
            model=snapshot.get("model_name"),
            latency_ms=snapshot.get("latency_ms"),
            tokens=snapshot.get("tokens"),
            reply=decision.reply,
            capability_route=capability_route,
        )
        if finalized.ticket is not None:
            ticket_id = str(finalized.ticket.id)
        if finalized.assignment is not None:
            assignment_id = str(finalized.assignment.id)
        auto_name_conversation_id = str(conv.id) if conv is not None else None
    if ticket_id is not None:
        _enqueue_run_attempt(ticket_id, assignment_id)
    elif auto_name_conversation_id is not None:
        _maybe_enqueue_auto_name_after_milo_reply(
            str(snapshot["project_id"]), auto_name_conversation_id
        )
    return f"processed:{outcome}"


def _lock_for_event(
    session: Session,
    event_uuid: uuid.UUID,
    snapshot: dict[str, Any],
) -> None:
    conversation_id = snapshot.get("conversation_id")
    if conversation_id:
        lock_conversation(session, conversation_id)
    else:
        event = session.get(InboxEvent, event_uuid)
        if event is not None:
            lock_project(session, event.project_id)


def _reload_event_for_finalize(
    session: Session,
    event_uuid: uuid.UUID,
    _lock: Any,
) -> InboxEvent | None:
    event = session.scalar(
        select(InboxEvent)
        .where(InboxEvent.id == event_uuid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if event is None:
        return None
    ensure_inbox_created_event(session, event)
    return event


def _reload_message(session: Session, event: InboxEvent) -> Message | None:
    message = message_for_event(session, event)
    if message is None:
        return None
    return session.scalar(
        select(Message)
        .where(Message.id == message.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _build_milo_snapshot(
    *,
    session: Session,
    event: InboxEvent,
    project: Project,
    policy: Any,
    message: Message | None,
    conversation: Conversation | None,
    thread_key: str | None,
    text: str,
    truncated: bool,
) -> dict[str, Any]:
    event_payload = dict(event.payload) if isinstance(event.payload, dict) else {}
    explicit = event.source in EXPLICIT_SOURCES or event_payload.get("explicit") is True
    policy_doc = {
        "accept_mode": policy.accept_mode,
        "allowed_sources": list(policy.allowed_sources)
        if isinstance(policy.allowed_sources, list)
        else [],
        "paused": bool(policy.paused),
        "rules": policy.rules if isinstance(policy.rules, list) else [],
    }
    event_doc = {
        "id": str(event.id),
        "source": event.source,
        "source_id": event.source_id,
        "thread_key": thread_key,
        "explicit": explicit,
        "text": text,
        "truncated": bool(truncated or event_payload.get("truncated")),
        "message_id": str(message.id) if message is not None else None,
        "conversation_id": str(conversation.id) if conversation is not None else None,
        "payload": {
            key: value
            for key, value in event_payload.items()
            if key not in ("_runtime",)
        },
    }
    milo = session.scalar(
        select(AgentDefinition).where(
            AgentDefinition.project_id == event.project_id,
            AgentDefinition.key == "milo",
            AgentDefinition.is_template.is_(False),
        )
    )
    milo_doc: dict[str, Any] | None = None
    if milo is not None:
        milo_doc = {
            "id": str(milo.id),
            "name": milo.name,
            "role": milo.role,
            "description": milo.description,
            "instructions": milo.instructions,
            "soul": str(getattr(milo, "soul", "") or ""),
            "model_config": (
                dict(milo.model_config) if isinstance(milo.model_config, dict) else {}
            ),
            "revision": int(milo.revision),
        }
    history: list[dict[str, Any]] = []
    if conversation is not None:
        history_query = select(Message).where(
            Message.conversation_id == conversation.id,
            Message.role.in_(("user", "bot")),
        )
        if message is not None:
            history_query = history_query.where(
                Message.id != message.id,
                Message.created_at <= message.created_at,
            )
        history_rows = session.scalars(
            history_query.order_by(Message.created_at.desc(), Message.id.desc()).limit(12)
        ).all()
        history = [
            {
                "role": item.role,
                "agent_key": item.agent_key,
                "content": (item.content or "")[:2000],
            }
            for item in reversed(history_rows)
            if (item.content or "").strip()
        ]
    project_doc = {
        "id": str(project.id),
        "key": project.key,
        "name": project.name,
        "description": (project.description or "")[:MILO_CHAT_PROJECT_DESCRIPTION_CHARS],
        "status": project.status,
        "priority": project.priority,
        "tags": [str(tag)[:32] for tag in (project.tags or [])[:20]],
        "default_branch": project.default_branch,
        "is_default": bool(project.is_default),
    }
    memory_notes_row = session.scalar(
        select(MemoryFile).where(
            MemoryFile.project_id == event.project_id,
            MemoryFile.bot == "",
            MemoryFile.name == "notes",
        )
    )
    memory_notes_raw = (
        memory_notes_row.content.strip()
        if memory_notes_row is not None and isinstance(memory_notes_row.content, str)
        else ""
    )
    memory_notes = (
        memory_notes_raw[:MILO_MEMORY_NOTES_CHARS] if memory_notes_raw else None
    )
    return {
        "project_id": str(event.project_id),
        "owner_token_hash": project.owner_token_hash,
        "event_id": str(event.id),
        "mode": policy.accept_mode,
        "explicit": explicit,
        "stream_reply": bool(explicit and message is not None and conversation is not None),
        "conversation_id": str(conversation.id) if conversation is not None else None,
        "message_id": str(message.id) if message is not None else None,
        "event_doc": event_doc,
        "policy_doc": policy_doc,
        "project_doc": project_doc,
        "milo_definition": milo_doc,
        "history": history,
        "memory_notes": memory_notes,
    }


def _parse_milo_decision(result: Any) -> MiloDecision:
    structured = getattr(result, "structured_output", None)
    if isinstance(structured, MiloDecision):
        return structured
    if isinstance(structured, BaseModel):
        return MiloDecision.model_validate(structured.model_dump())
    if isinstance(structured, dict):
        return MiloDecision.model_validate(structured)
    if isinstance(structured, str):
        return MiloDecision.model_validate_json(structured)
    content = getattr(result, "content", None)
    if isinstance(content, str):
        return MiloDecision.model_validate_json(content)
    if isinstance(content, dict):
        return MiloDecision.model_validate(content)
    raise ValueError("missing structured output")


def _call_milo(
    snapshot: dict[str, Any],
) -> tuple[MiloDecision | None, tuple[str, str] | None]:
    budget_error = token_budget_error_for_project(
        snapshot.get("project_id"), snapshot.get("owner_token_hash")
    )
    if budget_error is not None:
        logger.warning(
            "Milo decision blocked by token budget",
            extra={
                "action": "milo_token_budget_blocked",
                "project_id": snapshot.get("project_id"),
                "code": budget_error[0],
            },
        )
        return None, budget_error
    prompt = build_milo_decision_prompt(
        event=snapshot["event_doc"],
        policy=snapshot["policy_doc"],
        project=snapshot.get("project_doc"),
        memory_notes=snapshot.get("memory_notes"),
    )
    started = time.perf_counter()
    try:
        runtime = get_runtime()
        result = runtime.start_run(
            {"project_id": snapshot["project_id"], "key": "milo"},
            prompt,
            project_id=snapshot["project_id"],
            output_schema=MiloDecision,
            use_json_mode=True,
        )
    except Exception as exc:
        return None, error_pair("milo_failed", redact_text(str(exc)))
    latency_ms = int((time.perf_counter() - started) * 1000)
    if getattr(result, "status", None) != "completed":
        code, message_text = error_from_result(result)
        return None, (code, message_text)
    try:
        parsed = _parse_milo_decision(result)
    except ValidationError:
        return None, ("invalid_decision", "Milo 结构化输出不符合 MiloDecision")
    except ValueError:
        return None, ("invalid_decision", "Milo 未返回合法结构化输出")
    model = getattr(result, "model", None)
    model_name = model.get("model") if isinstance(model, dict) else None
    usage = getattr(result, "usage", None) or {}
    snapshot["model_name"] = model_name
    snapshot["tokens"] = {
        "in": int(usage.get("tokens_in") or 0),
        "out": int(usage.get("tokens_out") or 0),
    }
    snapshot["latency_ms"] = latency_ms
    return parsed, None



def _fail_event_locked(
    event_uuid: uuid.UUID,
    snapshot: dict[str, Any],
    code: str,
    message_text: str,
) -> str:
    with session_scope() as session:
        lock = _lock_for_event(session, event_uuid, snapshot)
        event = _reload_event_for_finalize(session, event_uuid, lock)
        if event is None:
            return "not_found"
        if event.status in TERMINAL_EVENT_STATUSES:
            return "idempotent"
        msg = _reload_message(session, event)
        conv = conversation_for_event(session, event, msg)
        if msg is not None and msg.status == "cancelled":
            mark_ignored(
                session,
                event,
                reason="message_cancelled",
                message=msg,
                cancel_message=False,
            )
            return "ignored"
        fail_inbox_event(
            session,
            event=event,
            message=msg,
            conversation=conv,
            error_code=code,
            error_message=message_text,
        )
    return "failed"


def _fail_milo_reply_before_stream(
    snapshot: dict[str, Any],
    code: str,
    message_text: str,
) -> None:
    """Create (processing) then fail the bot reply so the failure is visible."""
    event_uuid = parse_uuid(snapshot.get("event_id"))
    message_id = parse_uuid(snapshot.get("message_id"))
    conversation_id = parse_uuid(snapshot.get("conversation_id"))
    if event_uuid is None or message_id is None or conversation_id is None:
        return
    safe_code = (code or "milo_failed").strip()[:64] or "milo_failed"
    safe_message = redact_text(message_text, 500) or "Milo 回复生成失败"
    with session_scope() as session:
        event = session.get(InboxEvent, event_uuid)
        if event is None or event.status in TERMINAL_EVENT_STATUSES:
            return
        message = session.scalar(
            select(Message)
            .where(Message.id == message_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        conversation = session.get(Conversation, conversation_id)
        if (
            message is None
            or conversation is None
            or message.status == "cancelled"
        ):
            return
        reply, action = start_milo_reply(
            session,
            event=event,
            message=message,
            conversation=conversation,
        )
        if action == "skip":
            return
        finalize_milo_reply(
            session,
            reply_id=reply.id,
            content=MILO_UNAVAILABLE_REPLY,
            status="failed",
            error={"code": safe_code, "message": safe_message},
        )
        append_event(
            session,
            event.project_id,
            "bot.status",
            conversation_id=conversation.id,
            data={"agent_key": "milo", "status": "blocked", "ticket_id": None},
        )


def _event_delta_text(event: DomainEvent) -> str | None:
    if event.type not in {"run.content", "run.content.delta", "content.delta", "message.delta"}:
        return None
    data = event.data if isinstance(event.data, dict) else {}
    for key in ("delta", "text", "content"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _maybe_enqueue_auto_name_after_milo_reply(
    project_id: str, conversation_id: str
) -> None:
    """Name pure-tool conversations (no draft version) after Milo's first turn."""
    from app.worker.naming import is_default_conversation_title

    project_uuid = parse_uuid(project_id)
    conversation_uuid = parse_uuid(conversation_id)
    if project_uuid is None or conversation_uuid is None:
        return
    with session_scope() as session:
        project = session.get(Project, project_uuid)
        conversation = session.get(Conversation, conversation_uuid)
        if project is None or conversation is None:
            return
        if not is_default_conversation_title(conversation.title):
            return
        # Draft-producing flows enqueue naming from attempt.py; only fill the
        # gap for conversations that never get a draft version.
        has_version = session.scalar(
            select(Version.id)
            .where(Version.conversation_id == conversation.id)
            .limit(1)
        )
        if has_version is not None:
            return
        has_user_message = session.scalar(
            select(Message.id)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == "user",
                Message.status != "cancelled",
            )
            .limit(1)
        )
        if has_user_message is None:
            return
        has_milo_reply = session.scalar(
            select(Message.id)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == "bot",
                Message.agent_key == "milo",
                Message.status == "completed",
            )
            .limit(1)
        )
        if has_milo_reply is None:
            return
    try:
        from app.worker import tasks

        tasks.enqueue_auto_name(
            project_id=str(project_uuid), conversation_id=str(conversation_uuid)
        )
    except Exception as exc:  # queue optional in tests/CLI
        logger.warning("failed to enqueue auto_name: %s", redact_text(str(exc)))


def _stream_milo_reply(
    snapshot: dict[str, Any],
    *,
    decision: MiloDecision,
    outcome: str,
) -> tuple[bool, tuple[str, str] | None]:
    """Run Milo's conversational turn with tools and stream the reply."""
    budget_error = token_budget_error_for_project(
        snapshot.get("project_id"), snapshot.get("owner_token_hash")
    )
    if budget_error is not None:
        logger.warning(
            "Milo reply blocked by token budget",
            extra={
                "action": "milo_token_budget_blocked",
                "project_id": snapshot.get("project_id"),
                "code": budget_error[0],
            },
        )
        return False, budget_error
    event_uuid = parse_uuid(snapshot.get("event_id"))
    message_id = parse_uuid(snapshot.get("message_id"))
    conversation_id = parse_uuid(snapshot.get("conversation_id"))
    if event_uuid is None or message_id is None or conversation_id is None:
        return True, None
    with session_scope() as session:
        event = session.get(InboxEvent, event_uuid)
        if event is None or event.status in TERMINAL_EVENT_STATUSES:
            return True, None
        message = session.scalar(
            select(Message)
            .where(Message.id == message_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        conversation = session.get(Conversation, conversation_id)
        if (
            message is None
            or conversation is None
            or message.status == "cancelled"
        ):
            return True, None
        reply, action = start_milo_reply(
            session,
            event=event,
            message=message,
            conversation=conversation,
        )
        if action == "skip":
            return True, None
        reply_id = reply.id
        project_id = str(event.project_id)
        conversation_id_text = str(conversation.id)

    run_id = str(uuid.uuid4())
    persister = EventPersister(
        project_id=project_id,
        conversation_id=conversation_id_text,
        ticket_id=None,
        assignment_id=None,
        agent_key="milo",
        message_id=str(reply_id),
        run_id=run_id,
    )
    persister(
        DomainEvent(
            type="bot.status",
            data={"agent_key": "milo", "status": "thinking", "ticket_id": None},
        )
    )
    persister(
        DomainEvent(
            type="bot.status",
            data={"agent_key": "milo", "status": "working", "ticket_id": None},
        )
    )

    accumulated = ""
    seen_events: set[int] = set()

    def push_delta(raw: str) -> None:
        nonlocal accumulated
        if not isinstance(raw, str) or not raw:
            return
        remaining = MAX_DECISION_TEXT - len(accumulated)
        if remaining <= 0:
            return
        delta = raw[:remaining]
        with session_scope() as session:
            updated = append_milo_reply_delta(
                session,
                reply_id=reply_id,
                delta=delta,
            )
        if updated is not None:
            accumulated += delta

    def handle_event(domain_event: DomainEvent) -> None:
        if not isinstance(domain_event, DomainEvent):
            return
        identity = id(domain_event)
        if identity in seen_events:
            return
        seen_events.add(identity)
        delta = _event_delta_text(domain_event)
        if delta is not None:
            push_delta(delta)
            return
        if domain_event.internal:
            return
        if domain_event.type == "bot.status":
            status = str((domain_event.data or {}).get("status") or "")
            if status in {"done", "blocked"}:
                # Emit terminal bot.status after message.updated so clients see
                # the final message before the avatar settles.
                return
        persister(domain_event)

    milo_doc = snapshot.get("milo_definition") or {}
    if milo_doc.get("id"):
        agent_ref: dict[str, Any] = {
            "id": milo_doc.get("id"),
            "key": "milo",
            "name": milo_doc.get("name") or "Milo",
            "role": milo_doc.get("role") or "",
            "description": milo_doc.get("description") or "",
            "instructions": build_milo_chat_instructions(
                milo_doc.get("instructions"),
                soul=milo_doc.get("soul"),
            ),
            "model_config": dict(milo_doc.get("model_config") or {}),
            "tools_whitelist": list(MILO_TOOL_NAMES),
            "revision": int(milo_doc.get("revision") or 0),
            "project_id": snapshot["project_id"],
            "owner_token_hash": snapshot.get("owner_token_hash"),
        }
    else:
        agent_ref = {"project_id": snapshot["project_id"], "key": "milo"}

    prompt = build_milo_chat_prompt(
        event=snapshot["event_doc"],
        project=snapshot.get("project_doc"),
        history=snapshot.get("history"),
        outcome=outcome,
        memory_notes=snapshot.get("memory_notes"),
    )
    tool_token = set_milo_context(
        MiloToolContext(
            owner_token_hash=snapshot.get("owner_token_hash"),
            project_id=snapshot["project_id"],
            conversation_id=conversation_id_text,
            message_id=snapshot.get("message_id"),
            run_id=run_id,
            agent_definition_id=milo_doc.get("id"),
        )
    )
    failure: tuple[str, str] | None = None
    try:
        try:
            runtime = get_runtime()
            result = runtime.start_run(
                agent_ref,
                prompt,
                project_id=snapshot["project_id"],
                run_id=run_id,
                event_callback=handle_event,
            )
        except Exception as exc:
            failure = error_pair("milo_failed", redact_text(str(exc)))
        else:
            for event in getattr(result, "events", None) or []:
                if isinstance(event, DomainEvent):
                    handle_event(event)
            if failure is None:
                if getattr(result, "status", None) != "completed":
                    failure = error_from_result(result)
                elif not accumulated:
                    content = getattr(result, "content", None)
                    if isinstance(content, str) and content.strip():
                        push_delta(content)
                    elif outcome == "clarify":
                        fallback = (decision.reply or "").strip() or DEFAULT_CLARIFY_REPLY
                        push_delta(fallback)
                    else:
                        failure = ("milo_empty_reply", "Milo 未返回有效回复")
    finally:
        reset_milo_context(tool_token)

    if failure is not None:
        code, message_text = failure
        safe_code = (code or "milo_failed").strip()[:64] or "milo_failed"
        safe_message = redact_text(message_text, 500) or "Milo 回复生成失败"
        with session_scope() as session:
            finalize_milo_reply(
                session,
                reply_id=reply_id,
                content=MILO_UNAVAILABLE_REPLY,
                status="failed",
                error={"code": safe_code, "message": safe_message},
            )
        persister(
            DomainEvent(
                type="bot.status",
                data={"agent_key": "milo", "status": "blocked", "ticket_id": None},
            )
        )
        return False, (safe_code, safe_message)

    with session_scope() as session:
        finalize_milo_reply(
            session,
            reply_id=reply_id,
            content=accumulated,
            status="completed",
        )
    persister(
        DomainEvent(
            type="bot.status",
            data={"agent_key": "milo", "status": "done", "ticket_id": None},
        )
    )
    return True, None

def _effective_outcome(raw_outcome: str, *, mode: str, explicit: bool) -> str:
    if explicit and raw_outcome == "would_accept":
        return "accept"
    if not explicit and mode == "observe" and raw_outcome == "accept":
        return "would_accept"
    return raw_outcome
