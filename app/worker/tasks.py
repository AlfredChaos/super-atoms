"""Worker task registry.

S0-01 registers ``ping`` to prove startup, queue consumption and graceful
shutdown. S1-02 adds a minimal set of placeholder tasks and enqueue helpers
used by the API so writes can be queued before the real workers land in
S1-04/S1-05:

- ``process_inbox(inbox_event_id)`` — real Inbox → Milo → Ticket pipeline (S1-04)
- ``resume_requirement(request_id)`` — Agno ``continue_run`` resume (S1-04/05)
- ``cancel_ticket(ticket_id, project_id, conversation_id)`` — dispatch.cancel (S1-04)
- ``retry_card_action(card_id, retry_target, project_id)`` — card retry (S1-04/05)

The placeholders log and return immediately; S1-04/S1-05 replace their bodies
(keeping names/params) without changing the API layer.
"""

from __future__ import annotations

import asyncio
import logging

from procrastinate import JobContext

from app.worker.app import get_worker_app

logger = logging.getLogger("super_atoms.worker.tasks")

app = get_worker_app()


@app.task(name="ping", pass_context=True)
async def ping(context: JobContext, message: str = "pong", delay: float = 0.0) -> str:
    if delay > 0:
        await asyncio.sleep(delay)
    job_id = context.job.id
    logger.info(
        "ping task completed",
        extra={"action": "ping_completed", "task": "ping", "job_id": job_id},
    )
    return f"pong:{message}"


@app.task(name="process_inbox", pass_context=True)
def process_inbox(context: JobContext, inbox_event_id: str) -> str:
    """Placeholder: S1-04 replaces with the real Inbox processing pipeline."""
    logger.info(
        "process_inbox placeholder completed",
        extra={
            "action": "process_inbox_placeholder",
            "task": "process_inbox",
            "job_id": context.job.id,
            "inbox_event_id": inbox_event_id,
        },
    )
    return f"process_inbox:{inbox_event_id}"


@app.task(name="resume_requirement", pass_context=True)
def resume_requirement(context: JobContext, request_id: str) -> str:
    """Placeholder: S1-04/05 replaces with Agno continue_run."""
    logger.info(
        "resume_requirement placeholder completed",
        extra={
            "action": "resume_requirement_placeholder",
            "task": "resume_requirement",
            "job_id": context.job.id,
            "request_id": request_id,
        },
    )
    return f"resume_requirement:{request_id}"


@app.task(name="cancel_ticket", pass_context=True)
def cancel_ticket(
    context: JobContext,
    ticket_id: str,
    project_id: str,
    conversation_id: str,
) -> str:
    """Placeholder: S1-04 replaces with dispatch.cancel."""
    logger.info(
        "cancel_ticket placeholder completed",
        extra={
            "action": "cancel_ticket_placeholder",
            "task": "cancel_ticket",
            "job_id": context.job.id,
            "ticket_id": ticket_id,
            "project_id": project_id,
            "conversation_id": conversation_id,
        },
    )
    return f"cancel_ticket:{ticket_id}"


@app.task(name="retry_card_action", pass_context=True)
def retry_card_action(
    context: JobContext,
    card_id: str,
    retry_target: str,
    project_id: str,
) -> str:
    """Placeholder: S1-04/05 replaces with the concrete retry dispatch."""
    logger.info(
        "retry_card_action placeholder completed",
        extra={
            "action": "retry_card_action_placeholder",
            "task": "retry_card_action",
            "job_id": context.job.id,
            "card_id": card_id,
            "retry_target": retry_target,
            "project_id": project_id,
        },
    )
    return f"retry_card_action:{card_id}:{retry_target}"


def _defer(task, task_name: str, **kwargs: str) -> int | None:
    """Best-effort defer; logs and returns None if the queue schema is absent."""
    try:
        with app.open():
            job_id = task.defer(**kwargs)
        return int(job_id) if job_id is not None else None
    except Exception as exc:
        logger.warning("failed to defer %s task: %s", task_name, exc)
        return None


def enqueue_process_inbox(inbox_event_id: str) -> int | None:
    return _defer(process_inbox, "process_inbox", inbox_event_id=inbox_event_id)


def enqueue_resume_requirement(request_id: str) -> int | None:
    return _defer(resume_requirement, "resume_requirement", request_id=request_id)


def enqueue_cancel_ticket(
    ticket_id: str, project_id: str, conversation_id: str
) -> int | None:
    return _defer(
        cancel_ticket,
        "cancel_ticket",
        ticket_id=ticket_id,
        project_id=project_id,
        conversation_id=conversation_id,
    )


def enqueue_retry_card_action(
    card_id: str, retry_target: str, project_id: str
) -> int | None:
    return _defer(
        retry_card_action,
        "retry_card_action",
        card_id=card_id,
        retry_target=retry_target,
        project_id=project_id,
    )
