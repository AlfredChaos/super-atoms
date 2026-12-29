# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
"""Watchdog tick: expire stale requests, fail timed-out runs and block stuck tickets.

Rules (all idempotent; terminal/blocked tickets are skipped):
- pending requests past ``expires_at`` -> ``expired`` (+ card ``expired``).
- running assignments past ``run_timeout_seconds`` -> ticket ``failed`` +
  ``system_problem`` card (retryable, ``retry_target=ticket:<id>``).
- stale ``queued`` tickets past ``queue_timeout_seconds`` -> ticket ``blocked``
  + retryable ``system_problem`` card + queued assignments marked failed.
- stale ``working`` tickets without a running assignment -> ticket ``failed`` +
  retryable ``system_problem`` card.
- stale ``awaiting_answer`` tickets whose requests are all answered (no pending
  request) and whose resume window (claim timestamp, else answered_at) is older
  than ``queue_timeout_seconds`` -> ticket ``failed`` + retryable
  ``system_problem`` card. This recovers the "resume claim committed, worker
  crashed before finishing continue_run" case without re-running the Agno call
  (duplicate resume tasks remain no-ops on the committed claim).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.inbox import MILO_UNAVAILABLE_REPLY
from app.domain.models import Assignment, Card, InboxEvent, Message, Request, Ticket
from app.domain.serialize import card_dict, request_dict, ticket_summary
from app.domain.tickets import (
    TERMINAL_TICKET_STAGES,
    create_system_problem_card,
    fail_attempt,
    mandate_of,
    stop_ticket,
)

DEFAULT_RUN_TIMEOUT_SECONDS = 1800
DEFAULT_QUEUE_TIMEOUT_SECONDS = 900
DEFAULT_PROCESSING_TIMEOUT_SECONDS = 1800
AWAITING_USER_STAGES = ("awaiting_answer", "awaiting_review")


def _env_seconds(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _normalize_utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def _message_for_ticket(session: Session, ticket: Ticket) -> Message | None:
    mandate = mandate_of(ticket)
    raw = mandate.get("message_id")
    parsed = parse_uuid(str(raw)) if raw is not None else None
    if parsed is None:
        return None
    message = session.get(Message, parsed)
    if message is None or message.project_id != ticket.project_id:
        return None
    return message


@dataclass
class WatchdogResult:
    failed_tickets: list[str] = field(default_factory=list)
    blocked_tickets: list[str] = field(default_factory=list)
    expired_requests: list[str] = field(default_factory=list)
    stopped_tickets: list[str] = field(default_factory=list)
    failed_messages: list[str] = field(default_factory=list)
    failed_events: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "failed_tickets": list(self.failed_tickets),
            "blocked_tickets": list(self.blocked_tickets),
            "expired_requests": list(self.expired_requests),
            "stopped_tickets": list(self.stopped_tickets),
            "failed_messages": list(self.failed_messages),
            "failed_events": list(self.failed_events),
            "failed_count": len(self.failed_tickets),
            "blocked_count": len(self.blocked_tickets),
            "expired_request_count": len(self.expired_requests),
            "stopped_count": len(self.stopped_tickets),
            "failed_message_count": len(self.failed_messages),
            "failed_event_count": len(self.failed_events),
        }


def _expire_requests(
    session: Session,
    *,
    now: datetime,
    project_id: uuid.UUID | None,
    result: WatchdogResult,
) -> None:
    query = select(Request).where(
        Request.status == "pending",
        Request.expires_at.is_not(None),
        Request.expires_at <= now,
    )
    if project_id is not None:
        query = query.where(Request.project_id == project_id)
    rows = list(
        session.scalars(
            query.with_for_update(skip_locked=True).execution_options(populate_existing=True)
        ).all()
    )
    for request in rows:
        if request.status != "pending":
            continue
        request.status = "expired"
        request.updated_at = now
        session.flush()
        card = session.scalar(
            select(Card)
            .where(Card.request_id == request.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if card is None and request.card_id is not None:
            card = session.get(Card, request.card_id)
        if card is not None and card.state == "pending":
            card.state = "expired"
            card.completed_at = now
            card.updated_at = now
            session.flush()
            append_event(
                session,
                card.project_id,
                "card.updated",
                conversation_id=card.conversation_id,
                ticket_id=card.ticket_id,
                data={"card": card_dict(card), "summary": "卡片已过期（Watchdog）"},
            )
        append_event(
            session,
            request.project_id,
            "request.updated",
            conversation_id=request.conversation_id,
            ticket_id=request.ticket_id,
            data={"request": request_dict(request), "summary": "请求已过期（Watchdog）"},
        )
        result.expired_requests.append(str(request.id))


def _assignment_run_anchor(assignment: Assignment, ticket: Ticket) -> datetime:
    """Latest run timer anchor: assignment start or last HITL resume time.

    ``resume_requirement`` records ``runtime.resumed_at`` when a claimed request
    continues a paused run; the watchdog must count the run timeout from that
    resume instead of the original pre-pause ``started_at``.
    """
    anchor = _normalize_utc(assignment.started_at or assignment.created_at)
    runtime = mandate_of(ticket).get("runtime")
    if isinstance(runtime, dict):
        raw = runtime.get("resumed_at")
        if isinstance(raw, str):
            try:
                resumed = _normalize_utc(datetime.fromisoformat(raw))
            except ValueError:
                resumed = None
            if resumed is not None and resumed > anchor:
                anchor = resumed
    return anchor


def _fail_timed_out_assignments(
    session: Session,
    *,
    now: datetime,
    run_cutoff: datetime,
    project_id: uuid.UUID | None,
    result: WatchdogResult,
) -> set[uuid.UUID]:
    conditions = [
        Assignment.status == "running",
        or_(
            and_(Assignment.started_at.is_not(None), Assignment.started_at <= run_cutoff),
            and_(Assignment.started_at.is_(None), Assignment.created_at <= run_cutoff),
        ),
    ]
    if project_id is not None:
        conditions.append(Assignment.project_id == project_id)
    assignments = list(
        session.scalars(
            select(Assignment)
            .where(*conditions)
            .order_by(Assignment.created_at.asc())
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).all()
    )
    processed: set[uuid.UUID] = set()
    for assignment in assignments:
        ticket = session.scalar(
            select(Ticket)
            .where(Ticket.id == assignment.ticket_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if ticket is None or ticket.stage in TERMINAL_TICKET_STAGES:
            continue
        if ticket.stage in AWAITING_USER_STAGES:
            # Waiting for an owner answer/approval is not a stuck run. The
            # dedicated stale-awaiting-answer check handles resume timeouts.
            continue
        if ticket.id in processed:
            continue
        if _assignment_run_anchor(assignment, ticket) > run_cutoff:
            # A resumed run restarts the timeout window from resumed_at.
            continue
        processed.add(ticket.id)
        message = _message_for_ticket(session, ticket)
        fail_attempt(
            session,
            ticket=ticket,
            assignment=assignment,
            message=message,
            error_code="watchdog_timeout",
            error_message="Watchdog 检测到执行超时，请重试或检查 Worker 状态",
            title="执行超时",
        )
        # Any other running assignments for the same ticket are failed too.
        others = list(
            session.scalars(
                select(Assignment).where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status == "running",
                    Assignment.id != assignment.id,
                )
            ).all()
        )
        for other in others:
            other.status = "failed"
            other.finished_at = now
            other.updated_at = now
            session.flush()
        result.failed_tickets.append(str(ticket.id))
    return processed


def _resume_stuck_anchor(session: Session, ticket: Ticket) -> datetime | None:
    """Latest time by which a pending resume should have finished, or None.

    Returns None when the ticket still has a pending request (waiting on the
    user is not stuck) or has no answered request to resume. For claimed
    requests the claim timestamp is authoritative; unclaimed answered requests
    fall back to answered_at/updated_at/created_at.
    """
    pending = session.scalar(
        select(Request.id)
        .where(Request.ticket_id == ticket.id, Request.status == "pending")
        .limit(1)
    )
    if pending is not None:
        return None
    answered = list(
        session.scalars(
            select(Request)
            .where(Request.ticket_id == ticket.id, Request.status == "answered")
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    if not answered:
        return None
    anchors: list[datetime] = []
    for request in answered:
        anchor: datetime | None = None
        payload = request.payload if isinstance(request.payload, dict) else {}
        runtime_meta = payload.get("_runtime") if isinstance(payload.get("_runtime"), dict) else {}
        claim = runtime_meta.get("worker_resume_claimed")
        if isinstance(claim, dict):
            raw_at = claim.get("at")
            if isinstance(raw_at, str):
                try:
                    anchor = _normalize_utc(datetime.fromisoformat(raw_at))
                except ValueError:
                    anchor = None
        if anchor is None:
            anchor = _normalize_utc(
                request.answered_at or request.updated_at or request.created_at
            )
        anchors.append(anchor)
    return max(anchors)


def _fail_stale_awaiting_answer(
    session: Session,
    *,
    now: datetime,
    queue_cutoff: datetime,
    project_id: uuid.UUID | None,
    already_processed: set[uuid.UUID],
    result: WatchdogResult,
) -> None:
    conditions = [
        Ticket.stage == "awaiting_answer",
        Ticket.cancel_requested_at.is_(None),
    ]
    if project_id is not None:
        conditions.append(Ticket.project_id == project_id)
    tickets = list(
        session.scalars(
            select(Ticket)
            .where(*conditions)
            .order_by(Ticket.updated_at.asc())
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).all()
    )
    for ticket in tickets:
        if ticket.id in already_processed or ticket.stage != "awaiting_answer":
            continue
        anchor = _resume_stuck_anchor(session, ticket)
        if anchor is None or anchor > queue_cutoff:
            continue
        assignments = list(
            session.scalars(
                select(Assignment)
                .where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status.in_(("queued", "running")),
                )
                .order_by(Assignment.attempt.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
        primary = assignments[0] if assignments else None
        message = _message_for_ticket(session, ticket)
        fail_attempt(
            session,
            ticket=ticket,
            assignment=primary,
            message=message,
            error_code="watchdog_resume_stuck",
            error_message="Watchdog 检测到 HITL 恢复超时，请重试或检查 Worker 状态",
            title="恢复超时",
        )
        for other in assignments[1:]:
            if other.status != "failed":
                other.status = "failed"
                other.finished_at = now
                other.updated_at = now
                session.flush()
        result.failed_tickets.append(str(ticket.id))


def _block_or_fail_stale_tickets(
    session: Session,
    *,
    now: datetime,
    queue_cutoff: datetime,
    project_id: uuid.UUID | None,
    already_processed: set[uuid.UUID],
    result: WatchdogResult,
) -> None:
    conditions = [
        Ticket.stage.in_(("queued", "working")),
        Ticket.updated_at <= queue_cutoff,
    ]
    if project_id is not None:
        conditions.append(Ticket.project_id == project_id)
    tickets = list(
        session.scalars(
            select(Ticket)
            .where(*conditions)
            .order_by(Ticket.updated_at.asc())
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).all()
    )
    for ticket in tickets:
        if ticket.id in already_processed or ticket.stage not in ("queued", "working"):
            continue
        message = _message_for_ticket(session, ticket)
        if ticket.cancel_requested_at is not None:
            # STOP was requested but watchdogs raced the cancel task: finish the
            # stop instead of failing/blocking (and never clear the STOP flag).
            stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
            result.stopped_tickets.append(str(ticket.id))
            continue
        if ticket.stage == "working":
            running = session.scalar(
                select(Assignment.id)
                .where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status == "running",
                )
                .limit(1)
            )
            if running is not None:
                continue
            for assignment in session.scalars(
                select(Assignment).where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status.in_(("queued", "running")),
                )
            ).all():
                assignment.status = "failed"
                assignment.finished_at = now
                assignment.updated_at = now
                session.flush()
            fail_attempt(
                session,
                ticket=ticket,
                assignment=None,
                message=message,
                error_code="watchdog_stuck",
                error_message="Watchdog 检测到工单卡住（无活跃执行），请重试",
                title="工单卡住",
            )
            result.failed_tickets.append(str(ticket.id))
            continue
        queued_assignments = list(
            session.scalars(
                select(Assignment).where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status.in_(("queued", "running")),
                )
            ).all()
        )
        for assignment in queued_assignments:
            assignment.status = "failed"
            assignment.finished_at = now
            assignment.updated_at = now
            session.flush()
        ticket.stage = "blocked"
        ticket.updated_at = now
        session.flush()
        create_system_problem_card(
            session,
            project_id=ticket.project_id,
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            title="工单卡住",
            detail="Watchdog 检测到排队超时，请重试或检查策略/Worker 状态",
            retryable=True,
            retry_target=f"ticket:{ticket.id}",
        )
        append_event(
            session,
            ticket.project_id,
            "ticket.updated",
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            data={"ticket": ticket_summary(ticket), "summary": "Watchdog 标记工单卡住"},
        )
        result.blocked_tickets.append(str(ticket.id))


def _fail_stale_processing(
    session: Session,
    *,
    now: datetime,
    processing_cutoff: datetime,
    project_id: uuid.UUID | None,
    result: WatchdogResult,
) -> None:
    """Converge crashed Milo streaming replies and inbox events stuck processing.

    A worker killed mid-stream leaves the bot ``messages`` row and/or the inbox
    event in ``processing`` forever (no path re-finalizes them). Fail the row
    (visible error + retryable system_problem card for the event) so the owner
    can retry instead of seeing an endless typing indicator.
    """
    from app.domain.inbox import (
        conversation_for_event,
        fail_inbox_event,
        finalize_milo_reply,
        message_for_event,
    )

    message_query = select(Message).where(
        Message.role == "bot",
        Message.agent_key == "milo",
        Message.status == "processing",
        Message.updated_at <= processing_cutoff,
    )
    if project_id is not None:
        message_query = message_query.where(Message.project_id == project_id)
    stale_messages = list(
        session.scalars(
            message_query.with_for_update(skip_locked=True).execution_options(
                populate_existing=True
            )
        ).all()
    )
    for reply in stale_messages:
        if reply.status != "processing":
            continue
        content = (reply.content or "").strip() or MILO_UNAVAILABLE_REPLY
        finalize_milo_reply(
            session,
            reply_id=reply.id,
            content=content,
            status="failed",
            error={
                "code": "watchdog_timeout",
                "message": "Milo 回复生成超时，请重试",
            },
        )
        append_event(
            session,
            reply.project_id,
            "bot.status",
            conversation_id=reply.conversation_id,
            data={"agent_key": "milo", "status": "blocked", "ticket_id": None},
        )
        result.failed_messages.append(str(reply.id))

    event_query = select(InboxEvent).where(
        InboxEvent.status == "processing",
        InboxEvent.received_at <= processing_cutoff,
    )
    if project_id is not None:
        event_query = event_query.where(InboxEvent.project_id == project_id)
    stale_events = list(
        session.scalars(
            event_query.with_for_update(skip_locked=True).execution_options(
                populate_existing=True
            )
        ).all()
    )
    for event in stale_events:
        if event.status != "processing":
            continue
        message = message_for_event(session, event)
        conversation = conversation_for_event(session, event, message)
        fail_inbox_event(
            session,
            event=event,
            message=message,
            conversation=conversation,
            error_code="watchdog_timeout",
            error_message="事件处理超时（Worker 可能已重启），请重试",
        )
        append_event(
            session,
            event.project_id,
            "bot.status",
            conversation_id=conversation.id if conversation is not None else None,
            data={"agent_key": "milo", "status": "blocked", "ticket_id": None},
        )
        result.failed_events.append(str(event.id))


def run_watchdog_tick(
    session: Session,
    *,
    now: datetime | None = None,
    project_id: uuid.UUID | None = None,
    run_timeout_seconds: int | None = None,
    queue_timeout_seconds: int | None = None,
    processing_timeout_seconds: int | None = None,
) -> WatchdogResult:
    current = _normalize_utc(now)
    run_timeout = (
        int(run_timeout_seconds)
        if run_timeout_seconds is not None
        else _env_seconds("WATCHDOG_RUN_TIMEOUT_SECONDS", DEFAULT_RUN_TIMEOUT_SECONDS)
    )
    queue_timeout = (
        int(queue_timeout_seconds)
        if queue_timeout_seconds is not None
        else _env_seconds("WATCHDOG_QUEUE_TIMEOUT_SECONDS", DEFAULT_QUEUE_TIMEOUT_SECONDS)
    )
    processing_timeout = (
        int(processing_timeout_seconds)
        if processing_timeout_seconds is not None
        else _env_seconds(
            "WATCHDOG_PROCESSING_TIMEOUT_SECONDS", DEFAULT_PROCESSING_TIMEOUT_SECONDS
        )
    )
    result = WatchdogResult()
    _expire_requests(session, now=current, project_id=project_id, result=result)
    processed = _fail_timed_out_assignments(
        session,
        now=current,
        run_cutoff=current - timedelta(seconds=max(run_timeout, 1)),
        project_id=project_id,
        result=result,
    )
    queue_cutoff = current - timedelta(seconds=max(queue_timeout, 1))
    _block_or_fail_stale_tickets(
        session,
        now=current,
        queue_cutoff=queue_cutoff,
        project_id=project_id,
        already_processed=processed,
        result=result,
    )
    _fail_stale_awaiting_answer(
        session,
        now=current,
        queue_cutoff=queue_cutoff,
        project_id=project_id,
        already_processed=processed,
        result=result,
    )
    _fail_stale_processing(
        session,
        now=current,
        processing_cutoff=current - timedelta(seconds=max(processing_timeout, 1)),
        project_id=project_id,
        result=result,
    )
    return result
