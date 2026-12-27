# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""Nova ticket attempts and HITL resume (S1-04).

Generation pipeline extension point (S1-05): ``_apply_nova_result`` handles the
completed branch and creates the bot reply message before
``_drain_followups_and_finalize`` marks the ticket ``done/delivered``. S1-05
should insert version/build/Pip orchestration before that final transition,
using the ticket's draft root (mandate ``runtime.root``) and the same
assignment/run ids.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.errors import RequestResolutionError
from app.agent_runtime.hitl import (
    create_requests_from_requirements,
    resume_from_request,
)
from app.agent_runtime.prompts import build_nova_instruction_prompt
from app.agent_runtime.types import RunResult
from app.core.db import get_session_factory, session_scope
from app.domain.events import append_event
from app.domain.inbox import mark_follow_up_status, pending_follow_ups
from app.domain.locks import lock_conversation, lock_project
from app.domain.models import (
    Assignment,
    Card,
    Message,
    Project,
    Request,
    Ticket,
)
from app.domain.serialize import message_dict
from app.domain.tickets import (
    TERMINAL_TICKET_STAGES,
    assignment_summary,
    fail_attempt,
    mandate_of,
    mark_attempt_done,
    record_pause,
    save_run_refs,
    start_attempt,
    stop_ticket,
)
from app.worker.common import (
    EventPersister,
    error_from_result,
    error_pair,
    get_runtime,
    redact_text,
)

logger = logging.getLogger("super_atoms.worker.attempt")

BOT_REPLY_LIMIT = 16000


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _lock_scope(session: Session, ticket: Ticket) -> None:
    if ticket.conversation_id is not None:
        lock_conversation(session, ticket.conversation_id)
    else:
        lock_project(session, ticket.project_id)


def _reload_ticket(session: Session, ticket_id: uuid.UUID) -> Ticket | None:
    return session.scalar(
        select(Ticket)
        .where(Ticket.id == ticket_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _reload_assignment(session: Session, assignment_id: uuid.UUID) -> Assignment | None:
    return session.scalar(
        select(Assignment)
        .where(Assignment.id == assignment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _reload_message(session: Session, message_id: Any) -> Message | None:
    parsed = _parse_uuid(message_id)
    if parsed is None:
        return None
    return session.scalar(
        select(Message)
        .where(Message.id == parsed)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _runtime_meta(ticket: Ticket) -> dict[str, Any]:
    mandate = mandate_of(ticket)
    runtime = mandate.get("runtime")
    return dict(runtime) if isinstance(runtime, dict) else {}


def _current_message_id(ticket: Ticket) -> uuid.UUID | None:
    runtime = _runtime_meta(ticket)
    raw = runtime.get("current_message_id") or mandate_of(ticket).get("message_id")
    return _parse_uuid(raw)


def _status_from_result(
    result: RunResult | None, call_error: tuple[str, str] | None
) -> tuple[str, str, str]:
    if call_error is not None:
        return "error", call_error[0], call_error[1]
    if result is None:
        return "error", "run_failed", "运行失败"
    status = str(getattr(result, "status", "error") or "error")
    if status == "error":
        code, message_text = error_from_result(result)
        return "error", code, message_text
    return status, "", ""


def _result_text(result: RunResult | None) -> str:
    content = getattr(result, "content", None)
    if isinstance(content, str) and content.strip():
        return content.strip()[:BOT_REPLY_LIMIT]
    structured = getattr(result, "structured_output", None)
    if structured is not None:
        summary = getattr(structured, "summary", None)
        if isinstance(summary, str) and summary.strip():
            return summary.strip()[:BOT_REPLY_LIMIT]
        if hasattr(structured, "model_dump"):
            return json.dumps(
                structured.model_dump(), ensure_ascii=False, default=str
            )[:BOT_REPLY_LIMIT]
        if isinstance(structured, dict):
            return json.dumps(structured, ensure_ascii=False, default=str)[
                :BOT_REPLY_LIMIT
            ]
    if isinstance(content, dict):
        return json.dumps(content, ensure_ascii=False, default=str)[:BOT_REPLY_LIMIT]
    return "任务已完成。"


def _nova_task_text(ticket: Ticket, message: Message | None) -> str:
    mandate = mandate_of(ticket)
    goal = str(mandate.get("goal") or "").strip()
    content = message.content.strip() if message is not None else ""
    if content and goal and content != goal:
        return f"Project goal:\n{goal}\n\nNew request:\n{content}"
    return content or goal or "Complete the ticket."


def _cancelled_check(ticket_id: uuid.UUID):
    def _check() -> bool:
        with session_scope() as session:
            flag = session.scalar(
                select(Ticket.cancel_requested_at).where(Ticket.id == ticket_id)
            )
            return flag is not None

    return _check


def _invoke_nova(
    runtime: Any,
    *,
    project: Project | None,
    ticket: Ticket,
    assignment: Assignment,
    task_text: str,
    acceptance: list[str] | None,
    root: str | None,
    session_id: str | None,
    run_id: str | None = None,
    persister: EventPersister,
) -> tuple[RunResult | None, tuple[str, str] | None]:
    prompt = build_nova_instruction_prompt(
        task=task_text,
        acceptance=acceptance,
        constraints=[
            "Work only through file tools in the draft tree.",
            "Do not run shell commands or deploy.",
        ],
    )
    owner_hash = project.owner_token_hash if project is not None else None
    try:
        result = runtime.start_run(
            {"project_id": str(ticket.project_id), "key": "nova"},
            prompt,
            session_id=session_id,
            run_id=run_id,
            user_id=owner_hash,
            project_id=str(ticket.project_id),
            ticket_id=str(ticket.id),
            assignment_id=str(assignment.id),
            root=root,
            event_callback=persister,
            cancel_check=_cancelled_check(ticket.id),
        )
    except Exception as exc:
        return None, error_pair("nova_failed", redact_text(str(exc)))
    persister.persist_result_events(result)
    return result, None


def _signal_cancels(runtime: Any, refs: list[tuple[str, str | None]]) -> None:
    for run_id, session_id in refs:
        try:
            runtime.cancel(run_id, session_id=session_id)
        except Exception as exc:  # cancellation is best effort
            logger.warning("failed to signal runtime cancel: %s", redact_text(str(exc)))


def _create_bot_reply(
    session: Session,
    *,
    ticket: Ticket,
    assignment: Assignment,
    message: Message | None,
    conversation_id: uuid.UUID | None,
    content: str,
) -> Message | None:
    if conversation_id is None:
        return None
    now = datetime.now(UTC)
    reply = Message(
        project_id=ticket.project_id,
        conversation_id=conversation_id,
        role="bot",
        agent_key="nova",
        status="completed",
        queue_order=0,
        reply_to_message_id=message.id if message is not None else None,
        content=content[:BOT_REPLY_LIMIT],
        created_at=now,
        updated_at=now,
    )
    session.add(reply)
    session.flush()
    append_event(
        session,
        ticket.project_id,
        "message.created",
        conversation_id=conversation_id,
        ticket_id=ticket.id,
        data={"message": message_dict(session, reply), "summary": "Nova 回复"},
    )
    return reply


def _complete_user_message(
    session: Session,
    *,
    message: Message | None,
    ticket: Ticket,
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


def _apply_nova_result(
    runtime: Any,
    *,
    ticket_id: uuid.UUID,
    assignment_id: uuid.UUID,
    message_id: uuid.UUID | None,
    result: RunResult | None,
    call_error: tuple[str, str] | None,
    persister: EventPersister,
) -> str:
    status, error_code, error_message = _status_from_result(result, call_error)
    if status == "paused" and result is not None and not result.requirements:
        status = "error"
        error_code = "paused_without_requirements"
        error_message = "运行暂停但未返回需要处理的请求"

    terminal_status = status
    if terminal_status not in ("completed", "paused", "cancelled"):
        terminal_status = "error"
    terminal_extra: dict[str, Any] | None = None
    if terminal_status == "paused" and result is not None:
        summaries: list[dict[str, Any]] = []
        for requirement in result.requirements:
            if hasattr(requirement, "to_dict"):
                summaries.append(requirement.to_dict())
            elif isinstance(requirement, dict):
                summaries.append(dict(requirement))
            else:
                summaries.append({"requirement_id": str(getattr(requirement, "id", ""))})
        terminal_extra = {"requirements": summaries}
    persister.ensure_terminal_events(
        terminal_status,
        detail=error_message if terminal_status in ("error", "cancelled") else None,
        extra=terminal_extra,
    )

    with session_scope() as session:
        probe = session.get(Ticket, ticket_id)
        if probe is None:
            return "not_found"
        _lock_scope(session, probe)
        ticket = _reload_ticket(session, ticket_id)
        if ticket is None:
            return "not_found"
        assignment = _reload_assignment(session, assignment_id)
        if assignment is None:
            return "not_found"
        conversation_id = ticket.conversation_id
        message = _reload_message(session, message_id)

        if ticket.stage in TERMINAL_TICKET_STAGES or ticket.outcome == "stopped":
            if ticket.outcome == "stopped" or ticket.cancel_requested_at is not None:
                if message is not None and message.status in ("processing", "queued"):
                    now = datetime.now(UTC)
                    message.status = "cancelled"
                    message.error = {"code": "stopped", "message": "运行已停止"}
                    message.updated_at = now
                    session.flush()
                    append_event(
                        session,
                        ticket.project_id,
                        "message.updated",
                        conversation_id=message.conversation_id,
                        ticket_id=ticket.id,
                        data={
                            "message": message_dict(session, message),
                            "summary": "消息因停止而取消",
                        },
                    )
                return "stopped"
            return "failed"
        if ticket.cancel_requested_at is not None or status == "cancelled":
            stop_ticket(session, ticket, conversation_id=conversation_id)
            return "stopped"

        if status == "error":
            if message is not None:
                mark_follow_up_status(ticket, message.id, "failed")
            fail_attempt(
                session,
                ticket=ticket,
                assignment=assignment,
                message=message,
                error_code=error_code,
                error_message=error_message,
            )
            return "failed"

        assert result is not None
        project = session.get(Project, ticket.project_id)
        owner_hash = project.owner_token_hash if project is not None else None

        if status == "paused":
            save_run_refs(
                session,
                ticket=ticket,
                assignment=assignment,
                run_id=result.run_id,
                session_id=result.session_id,
                root=result.root,
                agent_key="nova",
                agent_definition_id=assignment.agent_definition_id,
                user_id=result.user_id or owner_hash,
                current_message_id=message_id,
                state="paused",
            )
            created = create_requests_from_requirements(
                session,
                project_id=ticket.project_id,
                requirements=result.requirements,
                run_id=result.run_id,
                session_id=result.session_id,
                agent_key="nova",
                agent_definition_id=assignment.agent_definition_id,
                user_id=result.user_id or owner_hash,
                ticket_id=ticket.id,
                conversation_id=conversation_id,
                root=result.root,
            )
            pairs: list[tuple[Request, Card]] = []
            request_ids: list[str] = []
            for item in created:
                request = session.get(Request, uuid.UUID(item.request_id))
                card = session.get(Card, uuid.UUID(item.card_id))
                if request is not None and card is not None:
                    pairs.append((request, card))
                    request_ids.append(item.request_id)
            record_pause(
                session,
                ticket=ticket,
                assignment=assignment,
                created=pairs,
                pending_request_ids=request_ids,
            )
            return "paused"

        if status == "completed":
            save_run_refs(
                session,
                ticket=ticket,
                assignment=assignment,
                run_id=result.run_id,
                session_id=result.session_id,
                root=result.root,
                agent_key="nova",
                agent_definition_id=assignment.agent_definition_id,
                user_id=result.user_id or owner_hash,
                current_message_id=message_id,
                state="running",
            )
            if message is not None:
                mark_follow_up_status(ticket, message.id, "completed")
            _complete_user_message(session, message=message, ticket=ticket)
            _create_bot_reply(
                session,
                ticket=ticket,
                assignment=assignment,
                message=message,
                conversation_id=conversation_id,
                content=_result_text(result),
            )
            append_event(
                session,
                ticket.project_id,
                "assignment.updated",
                conversation_id=conversation_id,
                ticket_id=ticket.id,
                data={
                    "assignment": assignment_summary(assignment),
                    "summary": "运行返回结果",
                },
            )
            return "completed"

        # Unknown status is a failure, never silently accepted.
        if message is not None:
            mark_follow_up_status(ticket, message.id, "failed")
        fail_attempt(
            session,
            ticket=ticket,
            assignment=assignment,
            message=message,
            error_code="unknown_status",
            error_message=f"未知运行状态：{status}",
        )
        return "failed"


def _drain_followups_and_finalize(
    runtime: Any,
    *,
    ticket_id: uuid.UUID,
    assignment_id: uuid.UUID,
) -> str:
    for _ in range(100):
        with session_scope() as session:
            probe = session.get(Ticket, ticket_id)
            if probe is None:
                return "not_found"
            _lock_scope(session, probe)
            ticket = _reload_ticket(session, ticket_id)
            if ticket is None:
                return "not_found"
            assignment = _reload_assignment(session, assignment_id)
            if assignment is None:
                return "not_found"
            conversation_id = ticket.conversation_id
            if ticket.stage in TERMINAL_TICKET_STAGES:
                return ticket.outcome or "idempotent"
            if ticket.cancel_requested_at is not None:
                summary = stop_ticket(session, ticket, conversation_id=conversation_id)
                refs = summary.run_refs
                action_stopped = True
            else:
                action_stopped = False
                pending = pending_follow_ups(ticket)
                if not pending:
                    mark_attempt_done(session, ticket=ticket, assignment=assignment)
                    return "completed"
                entry = pending[0]
                entry_message_id = _parse_uuid(entry.get("message_id"))
                follow_message = _reload_message(session, entry_message_id)
                if follow_message is None or follow_message.status == "cancelled":
                    mark_follow_up_status(ticket, entry.get("message_id"), "cancelled")
                    session.flush()
                    continue
                mark_follow_up_status(ticket, entry_message_id, "processing")
                if follow_message.status == "queued":
                    follow_message.status = "processing"
                    follow_message.error = None
                    follow_message.updated_at = datetime.now(UTC)
                    session.flush()
                    append_event(
                        session,
                        ticket.project_id,
                        "message.updated",
                        conversation_id=follow_message.conversation_id,
                        ticket_id=ticket.id,
                        data={
                            "message": message_dict(session, follow_message),
                            "summary": "开始处理追问",
                        },
                    )
                project = session.get(Project, ticket.project_id)
                runtime_meta = _runtime_meta(ticket)
                mandate = mandate_of(ticket)
                root = runtime_meta.get("root")
                previous_session = runtime_meta.get("session_id")
                run_id = str(uuid.uuid4())
                session_id = previous_session or f"sess_{uuid.uuid4().hex[:16]}"
                owner_hash = project.owner_token_hash if project is not None else None
                save_run_refs(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                    session_id=session_id,
                    root=root,
                    agent_key="nova",
                    agent_definition_id=assignment.agent_definition_id,
                    user_id=owner_hash,
                    current_message_id=entry_message_id,
                    state="running",
                )
                task_text = _nova_task_text(ticket, follow_message)
                acceptance = (
                    list(mandate.get("acceptance"))
                    if isinstance(mandate.get("acceptance"), list)
                    else None
                )
                project_id = ticket.project_id
                message_id = entry_message_id
                ticket_snapshot = ticket
                assignment_snapshot = assignment
                project_snapshot = project
                session.flush()

        if action_stopped:
            _signal_cancels(runtime, refs)
            return "stopped"

        persister = EventPersister(
            project_id=project_id,
            conversation_id=conversation_id,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            agent_key="nova",
            message_id=message_id,
        )
        result, call_error = _invoke_nova(
            runtime,
            project=project_snapshot,
            ticket=ticket_snapshot,
            assignment=assignment_snapshot,
            task_text=task_text,
            acceptance=acceptance,
            root=root,
            session_id=session_id,
            run_id=run_id,
            persister=persister,
        )
        action = _apply_nova_result(
            runtime,
            ticket_id=ticket_id,
            assignment_id=assignment_id,
            message_id=message_id,
            result=result,
            call_error=call_error,
            persister=persister,
        )
        if action != "completed":
            return action
    return "max_followups"


def run_ticket_attempt(ticket_id_str: str, assignment_id_str: str | None = None) -> str:
    ticket_uuid = _parse_uuid(ticket_id_str)
    if ticket_uuid is None:
        return "invalid_ticket_id"
    assignment_filter = _parse_uuid(assignment_id_str)
    runtime = get_runtime()
    run_meta: dict[str, Any] | None = None
    stopped_refs: list[tuple[str, str | None]] = []

    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None:
            return "not_found"
        _lock_scope(session, probe)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        if ticket.stage in TERMINAL_TICKET_STAGES:
            return ticket.outcome or "idempotent"
        if assignment_filter is not None:
            assignment = _reload_assignment(session, assignment_filter)
        else:
            assignment = session.scalar(
                select(Assignment)
                .where(
                    Assignment.ticket_id == ticket.id,
                    Assignment.status.in_(("queued", "running")),
                )
                .order_by(Assignment.attempt.desc())
                .limit(1)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if assignment is None:
                assignment = session.scalar(
                    select(Assignment)
                    .where(Assignment.ticket_id == ticket.id)
                    .order_by(Assignment.attempt.desc())
                    .limit(1)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
        if assignment is None or assignment.project_id != ticket.project_id:
            return "no_assignment"
        if assignment.status in ("done", "failed", "cancelled"):
            return "idempotent"
        if ticket.stage in ("awaiting_answer", "awaiting_review"):
            return "waiting"
        if ticket.cancel_requested_at is not None:
            summary = stop_ticket(session, ticket, conversation_id=ticket.conversation_id)
            stopped_refs = summary.run_refs
        else:
            mandate = mandate_of(ticket)
            primary_message = _reload_message(session, mandate.get("message_id"))
            if primary_message is not None and primary_message.status == "cancelled":
                summary = stop_ticket(
                    session, ticket, conversation_id=ticket.conversation_id
                )
                stopped_refs = summary.run_refs
            elif primary_message is not None and primary_message.status == "completed":
                # Result already applied before a crash; only finish/drain.
                run_meta = None
            else:
                project = session.get(Project, ticket.project_id)
                runtime_meta = _runtime_meta(ticket)
                mandate = mandate_of(ticket)
                run_id = str(uuid.uuid4())
                session_id = runtime_meta.get("session_id") or f"sess_{uuid.uuid4().hex[:16]}"
                root = runtime_meta.get("root")
                owner_hash = project.owner_token_hash if project is not None else None
                save_run_refs(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    run_id=run_id,
                    session_id=session_id,
                    root=root,
                    agent_key="nova",
                    agent_definition_id=assignment.agent_definition_id,
                    user_id=owner_hash,
                    current_message_id=(
                        primary_message.id if primary_message is not None else None
                    ),
                    state="running",
                )
                start_attempt(
                    session,
                    ticket=ticket,
                    assignment=assignment,
                    message=primary_message,
                )
                run_meta = {
                    "project": project,
                    "ticket": ticket,
                    "assignment": assignment,
                    "task_text": _nova_task_text(ticket, primary_message),
                    "acceptance": (
                        list(mandate.get("acceptance"))
                        if isinstance(mandate.get("acceptance"), list)
                        else None
                    ),
                    "root": root,
                    "session_id": session_id,
                    "run_id": run_id,
                    "message_id": primary_message.id if primary_message is not None else None,
                    "conversation_id": ticket.conversation_id,
                    "project_id": ticket.project_id,
                }

    if stopped_refs:
        _signal_cancels(runtime, stopped_refs)
        return "stopped"

    if run_meta is not None:
        persister = EventPersister(
            project_id=run_meta["project_id"],
            conversation_id=run_meta["conversation_id"],
            ticket_id=ticket_uuid,
            assignment_id=assignment.id,
            agent_key="nova",
            message_id=run_meta["message_id"],
        )
        result, call_error = _invoke_nova(
            runtime,
            project=run_meta["project"],
            ticket=run_meta["ticket"],
            assignment=run_meta["assignment"],
            task_text=run_meta["task_text"],
            acceptance=run_meta["acceptance"],
            root=run_meta["root"],
            session_id=run_meta["session_id"],
            run_id=run_meta["run_id"],
            persister=persister,
        )
        action = _apply_nova_result(
            runtime,
            ticket_id=ticket_uuid,
            assignment_id=assignment.id,
            message_id=run_meta["message_id"],
            result=result,
            call_error=call_error,
            persister=persister,
        )
        if action != "completed":
            return action
    return _drain_followups_and_finalize(
        runtime,
        ticket_id=ticket_uuid,
        assignment_id=assignment.id,
    )


def resume_requirement(request_id_str: str) -> str:
    request_uuid = _parse_uuid(request_id_str)
    if request_uuid is None:
        return "invalid_request_id"
    runtime = get_runtime()
    session = get_session_factory()()
    resumed: Any = None
    context: dict[str, Any] = {}
    persister: EventPersister | None = None
    try:
        pre_request = session.get(Request, request_uuid)
        if pre_request is None:
            session.rollback()
            return "not_found"
        pre_ticket = (
            session.get(Ticket, pre_request.ticket_id)
            if pre_request.ticket_id is not None
            else None
        )
        if pre_ticket is not None:
            if pre_ticket.conversation_id is not None:
                lock_conversation(session, pre_ticket.conversation_id)
            else:
                lock_project(session, pre_ticket.project_id)
        request = session.scalar(
            select(Request)
            .where(Request.id == request_uuid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if request is None:
            session.rollback()
            return "not_found"
        if request.status != "answered":
            session.rollback()
            return "skipped"
        payload = dict(request.payload) if isinstance(request.payload, dict) else {}
        runtime_meta = dict(payload.get("_runtime") or {})
        if runtime_meta.get("worker_resume_claimed"):
            session.rollback()
            return "idempotent"
        ticket = session.get(Ticket, request.ticket_id) if request.ticket_id else None
        if ticket is None:
            session.rollback()
            return "no_ticket"
        if ticket.cancel_requested_at is not None or ticket.outcome == "stopped":
            session.rollback()
            return "stopped"
        if ticket.stage in TERMINAL_TICKET_STAGES:
            session.rollback()
            return "idempotent"
        assignment = session.scalar(
            select(Assignment)
            .where(Assignment.ticket_id == ticket.id)
            .order_by(Assignment.attempt.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if assignment is None or assignment.status in ("cancelled", "failed"):
            session.rollback()
            return "skipped"
        if not request.action:
            session.rollback()
            return "skipped"
        runtime_meta["worker_resume_claimed"] = {
            "at": datetime.now(UTC).isoformat(),
            "request_id": str(request.id),
        }
        payload["_runtime"] = runtime_meta
        request.payload = payload
        request.status = "pending"
        session.flush()

        project = session.get(Project, ticket.project_id)
        message_id = _current_message_id(ticket)
        context = {
            "ticket_id": ticket.id,
            "assignment_id": assignment.id,
            "project_id": ticket.project_id,
            "project": project,
            "conversation_id": ticket.conversation_id or request.conversation_id,
            "message_id": message_id,
            "action": request.action,
            "value": request.value,
            "root": runtime_meta.get("root"),
            "run_id": assignment.run_id,
            "session_id": assignment.session_id,
        }
        persister = EventPersister(
            project_id=context["project_id"],
            conversation_id=context["conversation_id"],
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
            agent_key="nova",
            message_id=message_id,
        )
        resumed = resume_from_request(
            session,
            runtime,
            request_uuid,
            context["action"],
            context["value"],
            root=context["root"],
            event_callback=persister,
        )
    except RequestResolutionError as exc:
        session.rollback()
        return f"skipped:{exc.code}"
    except Exception as exc:
        session.rollback()
        logger.exception("resume_requirement failed: %s", redact_text(str(exc)))
        return "error"
    finally:
        session.close()

    if resumed is None:
        return "error"
    if resumed.idempotent or (
        resumed.run_result is None and resumed.error is None
    ):
        return "idempotent"
    if resumed.error is not None or resumed.run_result is None:
        error = resumed.error or {"code": "resume_failed", "message": "恢复运行失败"}
        code, message_text = error_pair(error.get("code"), error.get("message"))
        persister.ensure_terminal_events("error", detail=message_text)
        failure_result = RunResult(
            run_id=str(context.get("run_id") or ""),
            session_id=str(context.get("session_id") or ""),
            user_id=None,
            agent_key="nova",
            agent_definition_id=None,
            status="error",
            error={"code": code, "message": message_text},
        )
        action = _apply_nova_result(
            runtime,
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
            message_id=context["message_id"],
            result=failure_result,
            call_error=None,
            persister=persister,
        )
        return action
    persister.persist_result_events(resumed.run_result)
    action = _apply_nova_result(
        runtime,
        ticket_id=context["ticket_id"],
        assignment_id=context["assignment_id"],
        message_id=context["message_id"],
        result=resumed.run_result,
        call_error=None,
        persister=persister,
    )
    if action == "completed":
        return _drain_followups_and_finalize(
            runtime,
            ticket_id=context["ticket_id"],
            assignment_id=context["assignment_id"],
        )
    return action


def retry_card_action(card_id_str: str, retry_target: str, project_id_str: str) -> str:
    """Minimal S1-04 retry: re-queue failed ticket or failed inbox event."""
    project_id = _parse_uuid(project_id_str)
    if project_id is None or not retry_target:
        return "ignored"
    target = retry_target.strip()
    if target.startswith("ticket:"):
        ticket_uuid = _parse_uuid(target.split(":", 1)[1])
        if ticket_uuid is None:
            return "invalid_target"
        assignment_id: uuid.UUID | None = None
        with session_scope() as session:
            probe = session.get(Ticket, ticket_uuid)
            if probe is None or probe.project_id != project_id:
                return "not_found"
            _lock_scope(session, probe)
            ticket = _reload_ticket(session, ticket_uuid)
            if ticket is None:
                return "not_found"
            if ticket.stage not in ("failed", "blocked"):
                return "idempotent"
            from app.domain.tickets import reset_ticket_for_retry

            assignment = reset_ticket_for_retry(session, ticket)
            if assignment is None:
                return "idempotent"
            assignment_id = assignment.id
        if assignment_id is not None:
            from app.worker import tasks

            tasks.enqueue_run_ticket_attempt(
                ticket_id=str(ticket_uuid), assignment_id=str(assignment_id)
            )
        return "requeued"
    if target.startswith("inbox:"):
        event_uuid = _parse_uuid(target.split(":", 1)[1])
        if event_uuid is None:
            return "invalid_target"
        with session_scope() as session:
            from app.domain.models import InboxEvent

            event = session.get(InboxEvent, event_uuid)
            if event is None or event.project_id != project_id:
                return "not_found"
            if event.status != "failed":
                return "idempotent"
            event.status = "received"
            event.processed_at = None
            payload = dict(event.payload) if isinstance(event.payload, dict) else {}
            payload["retry_requested"] = True
            payload.pop("error", None)
            event.payload = payload
            from app.domain.inbox import existing_ticket_for_event
            from app.domain.serialize import ticket_summary

            ticket = existing_ticket_for_event(session, event)
            if ticket is not None and ticket.stage == "failed":
                now = datetime.now(UTC)
                ticket.stage = "queued"
                ticket.outcome = None
                ticket.closed_at = None
                ticket.cancel_requested_at = None
                ticket.updated_at = now
                mandate = mandate_of(ticket)
                mandate.pop("error", None)
                runtime_meta = dict(mandate.get("runtime") or {})
                runtime_meta["state"] = "queued"
                mandate["runtime"] = runtime_meta
                ticket.mandate = mandate
                message_id = mandate.get("message_id")
                parsed_message_id = _parse_uuid(message_id)
                if parsed_message_id is not None:
                    message = session.get(Message, parsed_message_id)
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
                            data={
                                "message": message_dict(session, message),
                                "summary": "消息重试排队",
                            },
                        )
                append_event(
                    session,
                    ticket.project_id,
                    "ticket.updated",
                    conversation_id=ticket.conversation_id,
                    ticket_id=ticket.id,
                    data={"ticket": ticket_summary(ticket), "summary": "工单重试排队"},
                )
        from app.worker import tasks

        tasks.enqueue_process_inbox(inbox_event_id=str(event_uuid))
        return "requeued"
    logger.info("retry_card_action unsupported target: %s", redact_text(target))
    return "ignored"


def cancel_ticket(ticket_id_str: str, project_id_str: str, conversation_id_str: str) -> str:
    ticket_uuid = _parse_uuid(ticket_id_str)
    project_uuid = _parse_uuid(project_id_str)
    conversation_uuid = _parse_uuid(conversation_id_str)
    if ticket_uuid is None or project_uuid is None:
        return "invalid_id"
    refs: list[tuple[str, str | None]] = []
    changed = False
    next_event_id: uuid.UUID | None = None
    with session_scope() as session:
        probe = session.get(Ticket, ticket_uuid)
        if probe is None or probe.project_id != project_uuid:
            return "not_found"
        lock_key_conversation = (
            conversation_uuid if conversation_uuid is not None else probe.conversation_id
        )
        if lock_key_conversation is not None:
            lock_conversation(session, lock_key_conversation)
        else:
            lock_project(session, project_uuid)
        ticket = _reload_ticket(session, ticket_uuid)
        if ticket is None:
            return "not_found"
        effective_conversation_id = conversation_uuid or ticket.conversation_id
        summary = stop_ticket(
            session, ticket, conversation_id=effective_conversation_id
        )
        changed = summary.changed
        refs = summary.run_refs
        if changed and effective_conversation_id is not None:
            row = session.execute(
                _next_queued_event_query(project_uuid, effective_conversation_id)
            ).first()
            if row is not None:
                next_event_id = row[0]
    if changed:
        if refs:
            _signal_cancels(get_runtime(), refs)
        if next_event_id is not None:
            from app.worker import tasks

            tasks.enqueue_process_inbox(inbox_event_id=str(next_event_id))
        return "stopped"
    return "idempotent"


def _next_queued_event_query(project_id: uuid.UUID, conversation_id: uuid.UUID):
    from sqlalchemy import Text, and_, cast

    from app.domain.inbox import EXPLICIT_SOURCES, PENDING_EVENT_STATUSES
    from app.domain.models import InboxEvent

    return (
        select(InboxEvent.id)
        .join(
            Message,
            and_(
                InboxEvent.project_id == Message.project_id,
                InboxEvent.source_id == cast(Message.id, Text),
            ),
        )
        .where(
            InboxEvent.project_id == project_id,
            InboxEvent.source.in_(EXPLICIT_SOURCES),
            InboxEvent.status.in_(PENDING_EVENT_STATUSES),
            Message.project_id == project_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.status == "queued",
        )
        .order_by(Message.queue_order.asc(), Message.created_at.asc())
        .limit(1)
    )
