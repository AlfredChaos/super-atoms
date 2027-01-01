# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""Inbox Fast Path helpers and Milo decision persistence (S1-04).

Domain state only: no LLM calls here. The worker calls Milo and then commits the
result through ``finalize_decision`` / ``fail_inbox_event`` inside a short
conversation/project locked transaction.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.domain.capability import explicit_route_profile
from app.domain.events import append_event
from app.domain.locks import lock_conversation
from app.domain.models import (
    AgentDefinition,
    Assignment,
    Card,
    Conversation,
    Decision,
    InboxEvent,
    Message,
    Project,
    Ticket,
)
from app.domain.serialize import (
    card_dict,
    iso,
    message_dict,
    ticket_summary,
)
from app.domain.tickets import (
    ACTIVE_TICKET_STAGES,
    assignment_summary,
    create_system_problem_card,
    mandate_of,
)

EXPLICIT_SOURCES = ("chat", "home")
TERMINAL_EVENT_STATUSES = ("processed", "ignored", "failed")
PENDING_EVENT_STATUSES = ("received", "processing")
MAX_DECISION_TEXT = 4000
DEFAULT_ACCEPT_REPLY = "收到，我来安排处理。"
DEFAULT_SMALL_TALK_REPLY = (
    "你好，我是 Milo。告诉我你想做什么产品或要改什么，我来安排团队处理。"
)
DEFAULT_CLARIFY_REPLY = (
    "为了做对，我想先确认一下：你希望它主要解决什么问题？"
)
# Only used when the configured LLM genuinely fails; never a normal reply template.
MILO_UNAVAILABLE_REPLY = "抱歉，我这次没能生成回复，模型服务暂时不可用。请稍后重试。"
DEFAULT_MILO_REPLY_STALE_SECONDS = 1800


def _milo_reply_stale_seconds() -> int:
    """Stale ``processing`` threshold for Milo streaming replies (env override)."""
    raw = os.environ.get("MILO_REPLY_STALE_SECONDS", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_MILO_REPLY_STALE_SECONDS


@dataclass
class DecisionOutcome:
    decision: Decision
    card: Card
    ticket: Ticket | None = None
    assignment: Assignment | None = None


def decision_dict(decision: Decision) -> dict[str, Any]:
    return {
        "id": str(decision.id),
        "project_id": str(decision.project_id),
        "event_id": str(decision.event_id) if decision.event_id else None,
        "mode": decision.mode,
        "model": decision.model,
        "outcome": decision.outcome,
        "reason": decision.reason,
        "matched_rule": decision.matched_rule,
        "confidence": decision.confidence,
        "needs_approval": bool(decision.needs_approval),
        "capability_route": (
            decision.capability_route
            if isinstance(decision.capability_route, dict)
            else None
        ),
        "latency_ms": decision.latency_ms,
        "tokens": decision.tokens if isinstance(decision.tokens, dict) else {},
        "created_at": iso(decision.created_at),
    }


def inbox_event_summary(event: InboxEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "project_id": str(event.project_id),
        "source": event.source,
        "source_id": event.source_id,
        "status": event.status,
        "thread_key": event.thread_key,
    }


def truncate_text(text: str | None, limit: int = MAX_DECISION_TEXT) -> tuple[str, bool, int]:
    raw = text or ""
    if len(raw) <= limit:
        return raw, False, len(raw)
    return raw[:limit], True, len(raw)


def ensure_inbox_created_event(session: Session, event: InboxEvent) -> bool:
    from app.domain.models import ProjectEvent

    existing = session.scalar(
        select(ProjectEvent.seq)
        .where(
            ProjectEvent.project_id == event.project_id,
            ProjectEvent.type == "inbox.created",
            ProjectEvent.payload["inbox_event"]["id"].astext == str(event.id),
        )
        .limit(1)
    )
    if existing is not None:
        return False
    append_event(
        session,
        event.project_id,
        "inbox.created",
        conversation_id=_conversation_id_of(event),
        data={"inbox_event": inbox_event_summary(event), "summary": "事件进入 Inbox"},
    )
    return True


def _conversation_id_of(event: InboxEvent) -> uuid.UUID | None:
    payload = event.payload if isinstance(event.payload, dict) else {}
    raw = payload.get("conversation_id")
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None


def message_for_event(session: Session, event: InboxEvent) -> Message | None:
    payload = event.payload if isinstance(event.payload, dict) else {}
    raw = payload.get("message_id")
    if raw is None and event.source in EXPLICIT_SOURCES:
        raw = event.source_id
    if raw is None:
        return None
    try:
        message_id = uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None
    message = session.get(Message, message_id)
    if message is None or message.project_id != event.project_id:
        return None
    return message


def conversation_for_event(
    session: Session,
    event: InboxEvent,
    message: Message | None = None,
) -> Conversation | None:
    conversation_id = message.conversation_id if message is not None else None
    if conversation_id is None:
        conversation_id = _conversation_id_of(event)
    if conversation_id is not None:
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None and conversation.project_id == event.project_id:
            return conversation
    if event.thread_key:
        return session.scalar(
            select(Conversation)
            .where(
                Conversation.project_id == event.project_id,
                Conversation.thread_key == event.thread_key,
            )
            .order_by(Conversation.created_at.asc())
            .limit(1)
        )
    return None


def existing_decision_for_event(session: Session, event: InboxEvent) -> Decision | None:
    return session.scalar(
        select(Decision)
        .where(Decision.event_id == event.id)
        .order_by(Decision.created_at.desc())
        .limit(1)
    )


def existing_ticket_for_event(session: Session, event: InboxEvent) -> Ticket | None:
    return session.scalar(
        select(Ticket)
        .where(
            Ticket.project_id == event.project_id,
            or_(
                Ticket.mandate["inbox_event_id"].astext == str(event.id),
                and_(
                    Ticket.source_type == event.source,
                    Ticket.source_id == str(event.id),
                ),
            ),
        )
        .order_by(Ticket.created_at.asc())
        .limit(1)
    )


def find_active_ticket(
    session: Session,
    *,
    project_id: uuid.UUID,
    thread_key: str | None,
) -> Ticket | None:
    if not thread_key:
        return None
    return session.scalar(
        select(Ticket)
        .where(
            Ticket.project_id == project_id,
            Ticket.thread_key == thread_key,
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .order_by(Ticket.created_at.desc())
        .limit(1)
    )


def mark_ignored(
    session: Session,
    event: InboxEvent,
    *,
    reason: str,
    message: Message | None = None,
    cancel_message: bool = True,
) -> None:
    now = datetime.now(UTC)
    ensure_inbox_created_event(session, event)
    payload = dict(event.payload) if isinstance(event.payload, dict) else {}
    payload["ignore_reason"] = reason
    payload["ignored_at"] = iso(now)
    event.payload = payload
    event.status = "ignored"
    event.processed_at = now
    if message is not None and cancel_message and message.status in ("queued", "processing"):
        message.status = "cancelled"
        message.error = {"code": reason, "message": f"事件已忽略：{reason}"}
        message.updated_at = now
        session.flush()
        append_event(
            session,
            event.project_id,
            "message.updated",
            conversation_id=message.conversation_id,
            data={"message": message_dict(session, message), "summary": "消息已跳过"},
        )


def _ticket_title(message: Message | None, event: InboxEvent) -> str:
    text = (message.content if message is not None else event.text) or ""
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    if first_line:
        return first_line[:80]
    return f"{event.source} 请求"


def _decision_card_payload(decision: Decision) -> dict[str, Any]:
    return {
        "decision_id": str(decision.id),
        "outcome": decision.outcome,
        "mode": decision.mode,
        "reason": decision.reason,
        "matched_rule": decision.matched_rule,
        "confidence": decision.confidence,
        "needs_approval": bool(decision.needs_approval),
    }


def _create_decision_card(
    session: Session,
    *,
    decision: Decision,
    conversation_id: uuid.UUID | None,
    ticket_id: uuid.UUID | None,
) -> Card:
    now = datetime.now(UTC)
    card = Card(
        project_id=decision.project_id,
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        kind="decision",
        state="completed",
        payload=_decision_card_payload(decision),
        completed_at=now,
    )
    session.add(card)
    session.flush()
    append_event(
        session,
        decision.project_id,
        "card.created",
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        data={"card": card_dict(card), "summary": "Milo 决策卡片"},
    )
    from app.domain.canvas import ensure_card_node

    project = session.get(Project, decision.project_id)
    if project is not None:
        ensure_card_node(session, project, card)
    return card


def _resolve_chat_reply(*, explicit: bool, outcome: str, reply: str | None) -> str | None:
    if not explicit:
        return None
    cleaned = (reply or "").strip()
    if cleaned:
        return cleaned[:MAX_DECISION_TEXT]
    if outcome == "accept":
        return DEFAULT_ACCEPT_REPLY
    if outcome in ("ignore", "would_accept"):
        return DEFAULT_SMALL_TALK_REPLY
    if outcome == "clarify":
        return DEFAULT_CLARIFY_REPLY
    return None


def milo_reply_for_message(
    session: Session,
    *,
    conversation_id: uuid.UUID,
    user_message_id: uuid.UUID,
) -> Message | None:
    return session.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "bot",
            Message.agent_key == "milo",
            Message.reply_to_message_id == user_message_id,
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
        .limit(1)
    )


def start_milo_reply(
    session: Session,
    *,
    event: InboxEvent,
    message: Message,
    conversation: Conversation,
) -> tuple[Message, str]:
    """Idempotently create/reset the streaming Milo reply row.

    Returns ``(reply, action)`` where action is ``created``, ``reset`` (retry of
    a failed/cancelled reply) or ``skip`` (already completed or in progress, so
    the caller must not stream deltas into it).
    """
    if conversation.project_id != event.project_id:
        raise ValueError("conversation does not belong to event project")
    lock_conversation(session, conversation.id)
    existing = milo_reply_for_message(
        session,
        conversation_id=conversation.id,
        user_message_id=message.id,
    )
    now = datetime.now(UTC)
    if existing is not None:
        locked = session.scalar(
            select(Message)
            .where(Message.id == existing.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        current = locked if locked is not None else existing
        if current.status == "completed":
            return current, "skip"
        if current.status == "processing":
            updated_at = current.updated_at
            if updated_at is not None and updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            stale_after = timedelta(seconds=_milo_reply_stale_seconds())
            if updated_at is not None and now - updated_at < stale_after:
                return current, "skip"
        current.status = "processing"
        current.content = ""
        current.error = None
        current.updated_at = now
        session.flush()
        append_event(
            session,
            event.project_id,
            "message.updated",
            conversation_id=conversation.id,
            data={
                "message": message_dict(session, current),
                "summary": "Milo 回复重新生成",
            },
        )
        conversation.last_message_at = now
        conversation.updated_at = now
        project = session.get(Project, event.project_id)
        if project is not None:
            project.last_activity_at = now
        session.flush()
        return current, "reset"

    reply = Message(
        project_id=event.project_id,
        conversation_id=conversation.id,
        role="bot",
        agent_key="milo",
        status="processing",
        queue_order=0,
        reply_to_message_id=message.id,
        content="",
        created_at=now,
        updated_at=now,
    )
    session.add(reply)
    session.flush()
    append_event(
        session,
        event.project_id,
        "message.created",
        conversation_id=conversation.id,
        data={"message": message_dict(session, reply), "summary": "Milo 回复"},
    )
    conversation.last_message_at = now
    conversation.updated_at = now
    project = session.get(Project, event.project_id)
    if project is not None:
        project.last_activity_at = now
    session.flush()
    return reply, "created"


def append_milo_reply_delta(
    session: Session,
    *,
    reply_id: uuid.UUID,
    delta: str,
) -> Message | None:
    """Append one streamed delta to an in-progress Milo reply and emit SSE."""
    if not delta:
        return None
    reply = session.scalar(
        select(Message)
        .where(Message.id == reply_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if reply is None or reply.status != "processing":
        return None
    now = datetime.now(UTC)
    reply.content = (reply.content or "") + delta
    reply.updated_at = now
    session.flush()
    append_event(
        session,
        reply.project_id,
        "message.delta",
        conversation_id=reply.conversation_id,
        data={
            "message_id": str(reply.id),
            "conversation_id": str(reply.conversation_id),
            "delta": delta,
        },
    )
    return reply


def finalize_milo_reply(
    session: Session,
    *,
    reply_id: uuid.UUID,
    content: str,
    status: str,
    error: dict[str, Any] | None = None,
) -> Message | None:
    """Finalize a streaming Milo reply (completed/failed) and emit message.updated."""
    reply = session.scalar(
        select(Message)
        .where(Message.id == reply_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if reply is None:
        return None
    if reply.status == "completed" and status == "completed":
        # Retries/replays must never rewrite or double-emit a completed reply.
        return reply
    now = datetime.now(UTC)
    reply.content = content[:MAX_DECISION_TEXT]
    reply.status = status
    reply.error = error
    reply.updated_at = now
    session.flush()
    append_event(
        session,
        reply.project_id,
        "message.updated",
        conversation_id=reply.conversation_id,
        data={
            "message": message_dict(session, reply),
            "summary": "Milo 回复完成" if status == "completed" else "Milo 回复生成失败",
        },
    )
    project = session.get(Project, reply.project_id)
    if project is not None:
        project.last_activity_at = now
    session.flush()
    return reply


def _create_milo_reply(
    session: Session,
    *,
    event: InboxEvent,
    message: Message,
    conversation: Conversation,
    content: str,
    ticket_id: uuid.UUID | None = None,
) -> Message:
    if conversation.project_id != event.project_id:
        raise ValueError("conversation does not belong to event project")
    existing = session.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.role == "bot",
            Message.agent_key == "milo",
            Message.reply_to_message_id == message.id,
        )
        .order_by(Message.created_at.asc())
        .limit(1)
    )
    if existing is not None:
        return existing
    now = datetime.now(UTC)
    reply = Message(
        project_id=event.project_id,
        conversation_id=conversation.id,
        role="bot",
        agent_key="milo",
        status="completed",
        queue_order=0,
        reply_to_message_id=message.id,
        content=content[:MAX_DECISION_TEXT],
        created_at=now,
        updated_at=now,
    )
    session.add(reply)
    session.flush()
    append_event(
        session,
        event.project_id,
        "message.created",
        conversation_id=conversation.id,
        ticket_id=ticket_id,
        data={"message": message_dict(session, reply), "summary": "Milo 回复"},
    )
    conversation.last_message_at = now
    conversation.updated_at = now
    project = session.get(Project, event.project_id)
    if project is not None:
        project.last_activity_at = now
    session.flush()
    return reply


def _new_decision(
    session: Session,
    *,
    event: InboxEvent,
    mode: str,
    outcome: str,
    reason: str,
    matched_rule: str | None,
    confidence: float | None,
    needs_approval: bool,
    model: str | None,
    latency_ms: int | None,
    tokens: dict[str, Any] | None,
    capability_route: dict[str, Any] | None = None,
) -> Decision:
    now = datetime.now(UTC)
    decision = Decision(
        project_id=event.project_id,
        event_id=event.id,
        mode=mode,
        model=model,
        outcome=outcome,
        reason=reason[:2000],
        matched_rule=matched_rule[:200] if matched_rule else None,
        confidence=confidence,
        needs_approval=bool(needs_approval),
        capability_route=capability_route,
        latency_ms=latency_ms,
        tokens=tokens or {"in": 0, "out": 0},
        created_at=now,
    )
    session.add(decision)
    session.flush()
    append_event(
        session,
        event.project_id,
        "decision.created",
        conversation_id=_conversation_id_of(event),
        data={"decision": decision_dict(decision), "summary": f"Milo 决策：{outcome}"},
    )
    return decision


def finalize_decision(
    session: Session,
    *,
    event: InboxEvent,
    message: Message | None,
    conversation: Conversation | None,
    mode: str,
    outcome: str,
    reason: str,
    matched_rule: str | None,
    confidence: float | None,
    needs_approval: bool,
    model: str | None,
    latency_ms: int | None,
    tokens: dict[str, Any] | None,
    reply: str | None = None,
    capability_route: dict[str, Any] | None = None,
) -> DecisionOutcome:
    """Persist one Milo decision and its domain effects (caller holds lock)."""
    existing_decision = existing_decision_for_event(session, event)
    if existing_decision is not None:
        existing_ticket = existing_ticket_for_event(session, event)
        existing_assignment = None
        if existing_ticket is not None:
            existing_assignment = session.scalar(
                select(Assignment)
                .where(Assignment.ticket_id == existing_ticket.id)
                .order_by(Assignment.attempt.asc())
                .limit(1)
            )
        card = session.scalar(
            select(Card)
            .where(
                Card.project_id == event.project_id,
                Card.kind == "decision",
                Card.payload["decision_id"].astext == str(existing_decision.id),
            )
            .limit(1)
        )
        if card is not None:
            return DecisionOutcome(
                decision=existing_decision,
                card=card,
                ticket=existing_ticket,
                assignment=existing_assignment,
            )

    now = datetime.now(UTC)
    ensure_inbox_created_event(session, event)
    conversation_id = conversation.id if conversation is not None else _conversation_id_of(event)
    reply_conversation = conversation
    if reply_conversation is None and conversation_id is not None:
        candidate = session.get(Conversation, conversation_id)
        if candidate is not None and candidate.project_id == event.project_id:
            reply_conversation = candidate
    payload_now = event.payload if isinstance(event.payload, dict) else {}
    explicit_chat = (
        event.source in EXPLICIT_SOURCES or payload_now.get("explicit") is True
    ) and message is not None
    reply_text = _resolve_chat_reply(
        explicit=explicit_chat and reply_conversation is not None,
        outcome=outcome,
        reply=reply,
    )
    decision = _new_decision(
        session,
        event=event,
        mode=mode,
        outcome=outcome,
        reason=reason,
        matched_rule=matched_rule,
        confidence=confidence,
        needs_approval=needs_approval,
        model=model,
        latency_ms=latency_ms,
        tokens=tokens,
        capability_route=capability_route,
    )

    if outcome == "accept":
        ticket = existing_ticket_for_event(session, event)
        assignment: Assignment | None = None
        if ticket is not None:
            ticket.decision_id = decision.id
            ticket.stage = "queued"
            ticket.outcome = None
            ticket.closed_at = None
            ticket.cancel_requested_at = None
            ticket.updated_at = now
            mandate_existing = mandate_of(ticket)
            if capability_route is not None:
                mandate_existing["capability_route"] = capability_route
                route_profile = explicit_route_profile(capability_route)
                if route_profile and not mandate_existing.get("profile_id"):
                    mandate_existing["profile_id"] = route_profile
            mandate_existing["decision"] = {
                "id": str(decision.id),
                "outcome": outcome,
                "reason": decision.reason,
                "matched_rule": decision.matched_rule,
                "confidence": decision.confidence,
                "needs_approval": bool(decision.needs_approval),
            }
            mandate_existing.pop("error", None)
            ticket.mandate = mandate_existing
            session.flush()
            append_event(
                session,
                event.project_id,
                "ticket.updated",
                conversation_id=conversation_id,
                ticket_id=ticket.id,
                data={"ticket": ticket_summary(ticket), "summary": "工单重试已决策"},
            )
            from app.domain.issues import sync_issue_status_for_ticket

            sync_issue_status_for_ticket(session, ticket)
        nova = session.scalar(
            select(AgentDefinition).where(
                AgentDefinition.project_id == event.project_id,
                AgentDefinition.key == "nova",
                AgentDefinition.is_template.is_(False),
            )
        )
        if ticket is None:
            thread_key = (
                event.thread_key
                or (conversation.thread_key if conversation is not None else None)
            )
            mandate = {
                "inbox_event_id": str(event.id),
                "message_id": str(message.id) if message is not None else None,
                "conversation_id": str(conversation_id) if conversation_id else None,
                "goal": (message.content if message is not None else event.text) or "",
                "source": event.source,
                "source_id": event.source_id,
                "thread_key": thread_key,
                "decision": {
                    "id": str(decision.id),
                    "outcome": outcome,
                    "reason": decision.reason,
                    "matched_rule": decision.matched_rule,
                    "confidence": decision.confidence,
                    "needs_approval": bool(decision.needs_approval),
                },
                "follow_ups": [],
                "runtime": {},
            }
            if capability_route is not None:
                mandate["capability_route"] = capability_route
                route_profile = explicit_route_profile(capability_route)
                if route_profile:
                    mandate["profile_id"] = route_profile
            ticket = Ticket(
                project_id=event.project_id,
                source_type=event.source,
                source_id=str(event.id),
                conversation_id=conversation_id,
                decision_id=decision.id,
                title=_ticket_title(message, event),
                mandate=mandate,
                stage="queued",
                outcome=None,
                thread_key=thread_key,
            )
            session.add(ticket)
            session.flush()
            append_event(
                session,
                event.project_id,
                "ticket.created",
                conversation_id=conversation_id,
                ticket_id=ticket.id,
                data={"ticket": ticket_summary(ticket), "summary": "创建工单"},
            )
            if event.source in ("chat", "home"):
                from app.domain.issues import ensure_issue_for_accepted_ticket

                project = session.get(Project, event.project_id)
                if project is not None:
                    ensure_issue_for_accepted_ticket(
                        session,
                        project=project,
                        ticket=ticket,
                        event=event,
                        message=message,
                        agent=nova,
                    )
        assignment = session.scalar(
            select(Assignment)
            .where(Assignment.ticket_id == ticket.id)
            .order_by(Assignment.attempt.asc())
            .limit(1)
        )
        if assignment is None:
            assignment = Assignment(
                project_id=event.project_id,
                ticket_id=ticket.id,
                agent_definition_id=nova.id if nova is not None else None,
                worker="nova",
                status="queued",
                attempt=1,
            )
            session.add(assignment)
            session.flush()
            append_event(
                session,
                event.project_id,
                "assignment.created",
                conversation_id=conversation_id,
                ticket_id=ticket.id,
                data={"assignment": assignment_summary(assignment), "summary": "派发给 Nova"},
            )
        card = _create_decision_card(
            session,
            decision=decision,
            conversation_id=conversation_id,
            ticket_id=ticket.id,
        )
        if message is not None and message.status == "queued":
            message.status = "processing"
            message.error = None
            message.updated_at = now
            session.flush()
            append_event(
                session,
                event.project_id,
                "message.updated",
                conversation_id=message.conversation_id,
                ticket_id=ticket.id,
                data={"message": message_dict(session, message), "summary": "消息开始处理"},
            )
        if reply_text and message is not None and reply_conversation is not None:
            _create_milo_reply(
                session,
                event=event,
                message=message,
                conversation=reply_conversation,
                content=reply_text,
                ticket_id=ticket.id,
            )
        event.decision_id = decision.id
        event.status = "processed"
        event.processed_at = now
        session.flush()
        return DecisionOutcome(
            decision=decision,
            card=card,
            ticket=ticket,
            assignment=assignment,
        )

    orphan_ticket = existing_ticket_for_event(session, event)
    if orphan_ticket is not None and orphan_ticket.stage not in ("done", "failed"):
        orphan_ticket.stage = "failed"
        orphan_ticket.outcome = "failed"
        orphan_ticket.closed_at = now
        orphan_ticket.updated_at = now
        orphan_mandate = mandate_of(orphan_ticket)
        orphan_mandate["error"] = {
            "code": f"decision_{outcome}",
            "message": reason[:500],
        }
        orphan_ticket.mandate = orphan_mandate
        session.flush()
        append_event(
            session,
            event.project_id,
            "ticket.updated",
            conversation_id=conversation_id,
            ticket_id=orphan_ticket.id,
            data={"ticket": ticket_summary(orphan_ticket), "summary": "重试决策未接受"},
        )
    card = _create_decision_card(
        session,
        decision=decision,
        conversation_id=conversation_id,
        ticket_id=None,
    )
    if message is not None and message.status in ("queued", "processing"):
        if outcome == "stop":
            message.status = "cancelled"
            message.error = {"code": "decision_stop", "message": "Milo 判定停止处理"}
            event_summary = "消息按决策停止"
        else:
            message.status = "completed"
            message.error = None
            event_summary = "消息处理完成"
        message.updated_at = now
        session.flush()
        append_event(
            session,
            event.project_id,
            "message.updated",
            conversation_id=message.conversation_id,
            data={"message": message_dict(session, message), "summary": event_summary},
        )
    if reply_text and message is not None and reply_conversation is not None:
        _create_milo_reply(
            session,
            event=event,
            message=message,
            conversation=reply_conversation,
            content=reply_text,
        )
    event.decision_id = decision.id
    event.status = "processed"
    event.processed_at = now
    session.flush()
    return DecisionOutcome(decision=decision, card=card)


def record_follow_up(
    session: Session,
    *,
    event: InboxEvent,
    ticket: Ticket,
    message: Message,
    capability_route: dict[str, Any] | None = None,
) -> bool:
    now = datetime.now(UTC)
    ensure_inbox_created_event(session, event)
    mandate = mandate_of(ticket)
    follow_ups = list(mandate.get("follow_ups") or [])
    message_key = str(message.id)
    event_key = str(event.id)
    exists = any(
        isinstance(item, dict)
        and (item.get("message_id") == message_key or item.get("inbox_event_id") == event_key)
        for item in follow_ups
    )
    if not exists:
        follow_ups.append(
            {
                "message_id": message_key,
                "inbox_event_id": event_key,
                "content": message.content,
                "queue_order": int(message.queue_order),
                "created_at": iso(now),
                "status": "queued",
            }
        )
        follow_ups.sort(
            key=lambda item: (
                int(item.get("queue_order") or 0),
                str(item.get("created_at") or ""),
            )
        )
    mandate["follow_ups"] = follow_ups
    route_profile = explicit_route_profile(capability_route)
    if route_profile is not None:
        mandate["profile_id"] = route_profile
        mandate["capability_route"] = dict(capability_route or {})
    ticket.mandate = mandate
    ticket.updated_at = now
    payload = dict(event.payload) if isinstance(event.payload, dict) else {}
    payload["handled_as_follow_up_of"] = str(ticket.id)
    event.payload = payload
    event.status = "processed"
    event.processed_at = now
    session.flush()
    if not exists:
        append_event(
            session,
            event.project_id,
            "ticket.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"ticket": ticket_summary(ticket), "summary": "追加同线程追问"},
        )
    return not exists


def pending_follow_ups(ticket: Ticket) -> list[dict[str, Any]]:
    mandate = mandate_of(ticket)
    entries = [
        dict(item)
        for item in (mandate.get("follow_ups") or [])
        if isinstance(item, dict) and item.get("status") == "queued"
    ]
    entries.sort(
        key=lambda item: (
            int(item.get("queue_order") or 0),
            str(item.get("created_at") or ""),
        )
    )
    return entries


def mark_follow_up_status(ticket: Ticket, message_id: Any, status: str) -> None:
    mandate = mandate_of(ticket)
    follow_ups = list(mandate.get("follow_ups") or [])
    key = str(message_id)
    for item in follow_ups:
        if isinstance(item, dict) and item.get("message_id") == key:
            item["status"] = status
    mandate["follow_ups"] = follow_ups
    ticket.mandate = mandate


def fail_inbox_event(
    session: Session,
    *,
    event: InboxEvent,
    message: Message | None,
    conversation: Conversation | None,
    error_code: str,
    error_message: str,
) -> Ticket:
    """Record a Milo/structured-output failure without accepting the event."""
    now = datetime.now(UTC)
    ensure_inbox_created_event(session, event)
    conversation_id = conversation.id if conversation is not None else _conversation_id_of(event)
    ticket = existing_ticket_for_event(session, event)
    if ticket is None:
        thread_key = event.thread_key or (
            conversation.thread_key if conversation is not None else None
        )
        ticket = Ticket(
            project_id=event.project_id,
            source_type=event.source,
            source_id=str(event.id),
            conversation_id=conversation_id,
            decision_id=None,
            title=_ticket_title(message, event),
            mandate={
                "inbox_event_id": str(event.id),
                "message_id": str(message.id) if message is not None else None,
                "conversation_id": str(conversation_id) if conversation_id else None,
                "goal": (message.content if message is not None else event.text) or "",
                "source": event.source,
                "thread_key": thread_key,
                "follow_ups": [],
                "error": {"code": error_code, "message": error_message},
                "runtime": {"state": "failed"},
            },
            stage="failed",
            outcome="failed",
            thread_key=thread_key,
            closed_at=now,
        )
        session.add(ticket)
        session.flush()
        append_event(
            session,
            event.project_id,
            "ticket.created",
            conversation_id=conversation_id,
            ticket_id=ticket.id,
            data={"ticket": ticket_summary(ticket), "summary": "事件处理失败"},
        )
    payload = dict(event.payload) if isinstance(event.payload, dict) else {}
    payload["error"] = {"code": error_code, "message": error_message}
    event.payload = payload
    event.status = "failed"
    event.processed_at = now
    if message is not None and message.status != "failed":
        message.status = "failed"
        message.error = {"code": error_code, "message": error_message}
        message.updated_at = now
        session.flush()
        append_event(
            session,
            event.project_id,
            "message.updated",
            conversation_id=message.conversation_id,
            ticket_id=ticket.id,
            data={"message": message_dict(session, message), "summary": "消息处理失败"},
        )
    create_system_problem_card(
        session,
        project_id=event.project_id,
        conversation_id=conversation_id,
        ticket_id=ticket.id,
        title="消息处理失败",
        detail=error_message,
        retryable=True,
        retry_target=f"inbox:{event.id}",
    )
    session.flush()
    return ticket
