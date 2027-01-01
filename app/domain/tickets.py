# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""Ticket / assignment state transitions and failure cards (S1-04).

The p0 schema constrains assignment status to queued/running/done/failed/
cancelled and ticket stage to queued/working/awaiting_answer/awaiting_review/
blocked/failed/done. Paused attempts keep the assignment ``running`` and record
the run/session/root reference on the ticket mandate; the request row is the
resume anchor.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.capability import failure_is_retryable
from app.domain.events import append_event
from app.domain.models import (
    AgentDefinition,
    Assignment,
    Card,
    Message,
    Project,
    Request,
    Ticket,
)
from app.domain.serialize import (
    card_dict,
    iso,
    message_dict,
    request_dict,
    ticket_summary,
)

ACTIVE_TICKET_STAGES = ("queued", "working", "awaiting_answer", "awaiting_review")
TERMINAL_TICKET_STAGES = ("done", "failed")


def assignment_summary(assignment: Assignment) -> dict[str, Any]:
    return {
        "id": str(assignment.id),
        "ticket_id": str(assignment.ticket_id),
        "worker": assignment.worker,
        "attempt": int(assignment.attempt),
        "status": assignment.status,
        "run_id": assignment.run_id,
        "session_id": assignment.session_id,
        "started_at": iso(assignment.started_at),
        "finished_at": iso(assignment.finished_at),
    }


def mandate_of(ticket: Ticket) -> dict[str, Any]:
    if isinstance(ticket.mandate, dict):
        return copy.deepcopy(ticket.mandate)
    return {}


def clear_active_run(ticket: Ticket) -> None:
    """Drop the run claim/lease recorded on the ticket mandate (idempotent)."""
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    if "active_run" in runtime:
        runtime.pop("active_run", None)
        mandate["runtime"] = runtime
        ticket.mandate = mandate


def create_system_problem_card(
    session: Session,
    *,
    project_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    ticket_id: uuid.UUID | None,
    title: str,
    detail: str,
    retryable: bool = True,
    retry_target: str | None = None,
) -> tuple[Card, bool]:
    """Keep one pending system_problem card per ticket; rebuild after retries.

    An already pending card is updated in place (no duplicate pending cards);
    completed/previous cards are kept untouched for audit and a fresh pending
    card is created when the retry fails again.
    """
    payload: dict[str, Any] = {
        "title": title[:200],
        "detail": detail[:2000],
        "retryable": bool(retryable),
    }
    if retry_target:
        payload["retry_target"] = retry_target
    if ticket_id is not None:
        existing_pending = session.scalar(
            select(Card)
            .where(
                Card.ticket_id == ticket_id,
                Card.kind == "system_problem",
                Card.state == "pending",
            )
            .order_by(Card.created_at.desc())
            .limit(1)
        )
        if existing_pending is not None:
            if existing_pending.payload != payload:
                existing_pending.payload = payload
                existing_pending.updated_at = datetime.now(UTC)
                session.flush()
                append_event(
                    session,
                    project_id,
                    "card.updated",
                    conversation_id=existing_pending.conversation_id,
                    ticket_id=existing_pending.ticket_id,
                    data={"card": card_dict(existing_pending), "summary": "系统问题卡片更新"},
                )
            return existing_pending, False
    card = Card(
        project_id=project_id,
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        kind="system_problem",
        state="pending",
        payload=payload,
    )
    session.add(card)
    session.flush()
    append_event(
        session,
        project_id,
        "card.created",
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        data={"card": card_dict(card), "summary": "系统问题卡片"},
    )
    from app.domain.canvas import ensure_card_node

    project = session.get(Project, project_id)
    if project is not None:
        ensure_card_node(session, project, card)
    return card, True


def start_attempt(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment,
    message: Message | None,
) -> bool:
    now = datetime.now(UTC)
    changed = False
    if assignment.status == "queued":
        assignment.status = "running"
        assignment.started_at = assignment.started_at or now
        assignment.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "assignment.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={
                "assignment": assignment_summary(assignment),
                "summary": f"Assignment 开始尝试 #{assignment.attempt}",
            },
        )
        changed = True
    if ticket.stage == "queued":
        ticket.stage = "working"
        ticket.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "ticket.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"ticket": ticket_summary(ticket), "summary": "工单开始处理"},
        )
        changed = True
    if message is not None and message.status == "queued":
        message.status = "processing"
        message.error = None
        message.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "message.updated",
            conversation_id=message.conversation_id,
            ticket_id=ticket.id,
            data={"message": message_dict(session, message), "summary": "消息开始处理"},
        )
        changed = True
    return changed


def save_run_refs(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment,
    run_id: str,
    session_id: str,
    root: str | None,
    agent_key: str = "nova",
    agent_definition_id: Any = None,
    user_id: str | None = None,
    current_message_id: Any = None,
    state: str | None = None,
) -> None:
    now = datetime.now(UTC)
    assignment.run_id = run_id
    assignment.session_id = session_id
    assignment.updated_at = now
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    if root:
        runtime["root"] = root
    runtime["run_id"] = run_id
    runtime["session_id"] = session_id
    runtime["agent_key"] = agent_key
    if agent_definition_id:
        runtime["agent_definition_id"] = str(agent_definition_id)
    if user_id:
        runtime["user_id"] = user_id
    if current_message_id is not None:
        runtime["current_message_id"] = str(current_message_id)
    if state:
        runtime["state"] = state
    mandate["runtime"] = runtime
    ticket.mandate = mandate
    ticket.updated_at = now
    session.flush()


def record_pause(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment,
    created: list[tuple[Request, Card]],
    pending_request_ids: list[str],
) -> None:
    now = datetime.now(UTC)
    assignment.updated_at = now
    ticket.stage = "awaiting_answer"
    ticket.updated_at = now
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    runtime["state"] = "paused"
    runtime["paused_at"] = now.isoformat()
    runtime["pending_request_ids"] = list(pending_request_ids)
    runtime.pop("active_run", None)
    mandate["runtime"] = runtime
    ticket.mandate = mandate
    for request, card in created:
        append_event(
            session,
            ticket.project_id,
            "request.created",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={
                "request": request_dict(request),
                "summary": f"创建待处理请求（{request.kind}）",
            },
        )
        append_event(
            session,
            ticket.project_id,
            "card.created",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"card": card_dict(card), "summary": "创建请求卡片"},
        )
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "assignment.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={
            "assignment": assignment_summary(assignment),
            "summary": "等待用户确认或输入",
        },
    )
    append_event(
        session,
        ticket.project_id,
        "ticket.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"ticket": ticket_summary(ticket), "summary": "工单等待用户输入"},
    )


def _sync_issue_status(session: Session, ticket: Ticket) -> None:
    from app.domain.issues import sync_issue_status_for_ticket

    sync_issue_status_for_ticket(session, ticket)


def fail_attempt(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment | None,
    message: Message | None,
    error_code: str,
    error_message: str,
    title: str = "运行失败",
) -> Card | None:
    if ticket.stage in TERMINAL_TICKET_STAGES:
        return None
    now = datetime.now(UTC)
    if assignment is not None and assignment.status != "failed":
        assignment.status = "failed"
        assignment.finished_at = now
        assignment.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "assignment.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"assignment": assignment_summary(assignment), "summary": "Assignment 失败"},
        )
    ticket.stage = "failed"
    ticket.outcome = "failed"
    ticket.closed_at = now
    ticket.updated_at = now
    retryable = failure_is_retryable(error_code)
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    runtime["state"] = "failed"
    runtime.pop("active_run", None)
    mandate["runtime"] = runtime
    mandate["error"] = {
        "code": error_code,
        "message": error_message,
        "retryable": retryable,
    }
    ticket.mandate = mandate
    session.flush()
    if message is not None and message.status != "failed":
        message.status = "failed"
        message.error = {
            "code": error_code,
            "message": error_message,
            "retryable": retryable,
        }
        message.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "message.updated",
            conversation_id=message.conversation_id,
            ticket_id=ticket.id,
            data={"message": message_dict(session, message), "summary": "消息处理失败"},
        )
    card, _created = create_system_problem_card(
        session,
        project_id=ticket.project_id,
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        title=title,
        detail=error_message,
        retryable=retryable,
        retry_target=f"ticket:{ticket.id}",
    )
    append_event(
        session,
        ticket.project_id,
        "ticket.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"ticket": ticket_summary(ticket), "summary": "工单失败"},
    )
    _sync_issue_status(session, ticket)
    return card


def mark_attempt_done(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment,
) -> bool:
    if ticket.stage in TERMINAL_TICKET_STAGES:
        return False
    now = datetime.now(UTC)
    assignment.status = "done"
    assignment.finished_at = now
    assignment.updated_at = now
    ticket.stage = "done"
    ticket.outcome = "delivered"
    ticket.closed_at = now
    ticket.updated_at = now
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    runtime["state"] = "done"
    runtime.pop("active_run", None)
    mandate["runtime"] = runtime
    ticket.mandate = mandate
    session.flush()
    pending_problem_cards = list(
        session.scalars(
            select(Card)
            .where(
                Card.ticket_id == ticket.id,
                Card.kind == "system_problem",
                Card.state == "pending",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    for problem_card in pending_problem_cards:
        problem_card.state = "completed"
        problem_card.completed_at = now
        problem_card.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "card.updated",
            conversation_id=problem_card.conversation_id,
            ticket_id=ticket.id,
            data={"card": card_dict(problem_card), "summary": "重试成功，问题卡片关闭"},
        )
    append_event(
        session,
        ticket.project_id,
        "assignment.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"assignment": assignment_summary(assignment), "summary": "Assignment 完成"},
    )
    append_event(
        session,
        ticket.project_id,
        "ticket.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"ticket": ticket_summary(ticket), "summary": "工单交付完成"},
    )
    _sync_issue_status(session, ticket)
    return True


@dataclass
class StopSummary:
    changed: bool = False
    run_refs: list[tuple[str, str | None]] = field(default_factory=list)
    cancelled_message_ids: list[str] = field(default_factory=list)


def stop_ticket(
    session: Session,
    ticket: Ticket,
    *,
    conversation_id: Any | None = None,
) -> StopSummary:
    """Finalize STOP: cancel run references, pending requests/cards and messages."""
    if ticket.stage in TERMINAL_TICKET_STAGES:
        return StopSummary(changed=False)
    now = datetime.now(UTC)
    summary = StopSummary(changed=True)
    ticket.cancel_requested_at = ticket.cancel_requested_at or now

    assignments = list(
        session.scalars(
            select(Assignment)
            .where(
                Assignment.ticket_id == ticket.id,
                Assignment.status.in_(("queued", "running")),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    seen_runs: set[str] = set()
    for assignment in assignments:
        if assignment.run_id and assignment.run_id not in seen_runs:
            summary.run_refs.append((assignment.run_id, assignment.session_id))
            seen_runs.add(assignment.run_id)
        assignment.status = "cancelled"
        assignment.finished_at = now
        assignment.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "assignment.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"assignment": assignment_summary(assignment), "summary": "Assignment 已取消"},
        )
    mandate = mandate_of(ticket)
    runtime = dict(mandate.get("runtime") or {})
    if runtime.get("run_id") and runtime["run_id"] not in seen_runs:
        summary.run_refs.append((str(runtime["run_id"]), runtime.get("session_id")))
        seen_runs.add(str(runtime["run_id"]))

    pending_requests = list(
        session.scalars(
            select(Request)
            .where(Request.ticket_id == ticket.id, Request.status == "pending")
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    request_card_ids: set[uuid.UUID] = set()
    for request in pending_requests:
        request.status = "cancelled"
        request.updated_at = now
        session.flush()
        if request.card_id is not None:
            request_card_ids.add(request.card_id)
        append_event(
            session,
            ticket.project_id,
            "request.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"request": request_dict(request), "summary": "请求已取消"},
        )

    card_conditions = [Card.ticket_id == ticket.id]
    if request_card_ids:
        from sqlalchemy import or_

        card_conditions.append(Card.id.in_(request_card_ids))
        condition = or_(*card_conditions)
    else:
        condition = card_conditions[0]
    pending_cards = list(
        session.scalars(
            select(Card)
            .where(Card.state == "pending", condition)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    for card in pending_cards:
        card.state = "cancelled"
        card.completed_at = now
        card.updated_at = now
        session.flush()
        append_event(
            session,
            ticket.project_id,
            "card.updated",
            conversation_id=card.conversation_id,
            ticket_id=ticket.id,
            data={"card": card_dict(card), "summary": "卡片已取消"},
        )

    linked_ids: set[uuid.UUID] = set()
    if mandate.get("message_id"):
        linked_ids.add(uuid.UUID(str(mandate["message_id"])))
    follow_ups = list(mandate.get("follow_ups") or [])
    for entry in follow_ups:
        if isinstance(entry, dict) and entry.get("message_id"):
            linked_ids.add(uuid.UUID(str(entry["message_id"])))
        if isinstance(entry, dict) and entry.get("status") in (None, "queued", "processing"):
            entry["status"] = "cancelled"
    if conversation_id is not None:
        processing_ids = session.scalars(
            select(Message.id).where(
                Message.conversation_id == conversation_id,
                Message.role == "user",
                Message.status == "processing",
            )
        ).all()
        linked_ids.update(processing_ids)
    messages_to_cancel: list[Message] = []
    if linked_ids:
        messages_to_cancel = list(
            session.scalars(
                select(Message)
                .where(
                    Message.id.in_(linked_ids),
                    Message.role == "user",
                    Message.status.in_(("queued", "processing")),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
    for message in messages_to_cancel:
        message.status = "cancelled"
        message.error = {"code": "stopped", "message": "运行已停止"}
        message.updated_at = now
        session.flush()
        summary.cancelled_message_ids.append(str(message.id))
        append_event(
            session,
            ticket.project_id,
            "message.updated",
            conversation_id=message.conversation_id,
            ticket_id=ticket.id,
            data={"message": message_dict(session, message), "summary": "消息因停止而取消"},
        )

    runtime["state"] = "stopped"
    runtime.pop("active_run", None)
    mandate["runtime"] = runtime
    mandate["follow_ups"] = follow_ups
    ticket.mandate = mandate
    ticket.stage = "done"
    ticket.outcome = "stopped"
    ticket.closed_at = now
    ticket.updated_at = now
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "ticket.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"ticket": ticket_summary(ticket), "summary": "工单已停止"},
    )
    append_event(
        session,
        ticket.project_id,
        "bot.status",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"agent_key": "nova", "status": "idle", "ticket_id": str(ticket.id)},
    )
    _sync_issue_status(session, ticket)
    return summary


def reset_ticket_for_retry(session: Session, ticket: Ticket) -> Assignment | None:
    if ticket.stage not in ("failed", "blocked"):
        return None
    failed_mandate = mandate_of(ticket)
    failed_error = failed_mandate.get("error")
    if isinstance(failed_error, dict):
        recorded = failed_error.get("retryable")
        retryable = (
            recorded
            if isinstance(recorded, bool)
            else failure_is_retryable(str(failed_error.get("code") or ""))
        )
        if not retryable:
            return None
    now = datetime.now(UTC)
    max_attempt = session.scalar(
        select(func.max(Assignment.attempt)).where(Assignment.ticket_id == ticket.id)
    )
    nova = session.scalar(
        select(AgentDefinition).where(
            AgentDefinition.project_id == ticket.project_id,
            AgentDefinition.key == "nova",
            AgentDefinition.is_template.is_(False),
        )
    )
    assignment = Assignment(
        project_id=ticket.project_id,
        ticket_id=ticket.id,
        agent_definition_id=nova.id if nova is not None else None,
        worker="nova",
        status="queued",
        attempt=int(max_attempt or 0) + 1,
    )
    session.add(assignment)
    session.flush()
    ticket.stage = "queued"
    ticket.outcome = None
    ticket.closed_at = None
    ticket.cancel_requested_at = None
    ticket.updated_at = now
    mandate = mandate_of(ticket)
    mandate.pop("error", None)
    runtime = dict(mandate.get("runtime") or {})
    runtime["state"] = "queued"
    runtime.pop("active_run", None)
    mandate["runtime"] = runtime
    ticket.mandate = mandate
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "ticket.updated",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={"ticket": ticket_summary(ticket), "summary": "工单重试排队"},
    )
    _sync_issue_status(session, ticket)
    append_event(
        session,
        ticket.project_id,
        "assignment.created",
        conversation_id=ticket.conversation_id,
        ticket_id=ticket.id,
        data={
            "assignment": assignment_summary(assignment),
            "summary": f"创建重试 Assignment #{assignment.attempt}",
        },
    )
    message_id = mandate.get("message_id")
    if message_id:
        try:
            message = session.get(Message, uuid.UUID(str(message_id)))
        except (ValueError, TypeError):
            message = None
        if message is not None and message.status == "failed":
            message.status = "queued"
            message.error = None
            message.updated_at = now
            session.flush()
            append_event(
                session,
                ticket.project_id,
                "message.updated",
                conversation_id=message.conversation_id,
                ticket_id=ticket.id,
                data={"message": message_dict(session, message), "summary": "消息重试排队"},
            )
    return assignment
