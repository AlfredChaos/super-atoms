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

from app.agent_runtime.prompts import (
    MiloDecision,
    build_milo_decision_prompt,
)
from app.core.db import session_scope
from app.domain.inbox import (
    EXPLICIT_SOURCES,
    PENDING_EVENT_STATUSES,
    TERMINAL_EVENT_STATUSES,
    conversation_for_event,
    ensure_inbox_created_event,
    ensure_policy,
    existing_decision_for_event,
    existing_ticket_for_event,
    fail_inbox_event,
    finalize_decision,
    find_active_ticket,
    mark_ignored,
    message_for_event,
    record_follow_up,
    truncate_text,
)
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    Assignment,
    Conversation,
    InboxEvent,
    Message,
    Project,
)
from app.worker.common import error_from_result, error_pair, get_runtime, redact_text

logger = logging.getLogger("super_atoms.worker.inbox")

W2_01_SOURCES = ("issue", "dependency", "manual")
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


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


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
    event_uuid = _parse_uuid(inbox_event_id)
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
    event_uuid = _parse_uuid(event_id)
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
    event_uuid = _parse_uuid(event_id)
    if event_uuid is None:
        return "invalid_event_id"
    with _event_lock(str(event_uuid)):
        return _process_single_event_locked(event_uuid)


def _process_single_event_locked(event_uuid: uuid.UUID) -> str:
    post_follow_up: tuple[str, str | None, str] | None = None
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
                record_follow_up(
                    session,
                    event=event,
                    ticket=active_ticket,
                    message=message,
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

    assert decision is not None
    mode = snapshot["mode"]
    explicit = snapshot["explicit"]
    outcome = _effective_outcome(decision.outcome, mode=mode, explicit=explicit)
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
        )
        if finalized.ticket is not None:
            ticket_id = str(finalized.ticket.id)
        if finalized.assignment is not None:
            assignment_id = str(finalized.assignment.id)
    if ticket_id is not None:
        _enqueue_run_attempt(ticket_id, assignment_id)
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
    return {
        "project_id": str(event.project_id),
        "owner_token_hash": project.owner_token_hash,
        "event_id": str(event.id),
        "mode": policy.accept_mode,
        "explicit": explicit,
        "conversation_id": str(conversation.id) if conversation is not None else None,
        "message_id": str(message.id) if message is not None else None,
        "event_doc": event_doc,
        "policy_doc": policy_doc,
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
    prompt = build_milo_decision_prompt(
        event=snapshot["event_doc"],
        policy=snapshot["policy_doc"],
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


def _effective_outcome(raw_outcome: str, *, mode: str, explicit: bool) -> str:
    if explicit and raw_outcome == "would_accept":
        return "accept"
    if not explicit and mode == "observe" and raw_outcome == "accept":
        return "would_accept"
    return raw_outcome
