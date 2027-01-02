"""Worker task registry.

- ``process_inbox(inbox_event_id)`` — Fast Path / direct pass / Milo decision
- ``run_ticket_attempt(ticket_id, assignment_id=None)`` — Nova attempt
- ``resume_requirement(request_id)`` — claim + HITL ``continue_run``
- ``cancel_ticket(ticket_id, project_id, conversation_id)`` — STOP finalize
- ``retry_card_action(card_id, retry_target, project_id)`` — retry dispatch
- ``build_version(version_id, build_id=None, ticket_id=None, assignment_id=None)``
  — builder-sandbox build/verify + builds/artifacts persistence (S1-05); for a
  queued manual-edit draft (no build_id/ticket_id) it also runs hard rules +
  Pip judge + finalize verified/failed (W8)
- ``run_eval(run_id)`` — Eval 2.0 suite run (mock or resolved Provider, W2-06)
- ``auto_name(project_id, conversation_id)`` — async project/conversation naming (W5-D)
"""

from __future__ import annotations

import asyncio
import atexit
import logging
import threading
from typing import Any

from procrastinate import JobContext
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.retry import RetryStrategy

from app.worker.app import get_defer_app, get_worker_app
from app.worker.common import context_job_id

logger = logging.getLogger("super_atoms.worker.tasks")

# Idempotent worker tasks are retried a bounded number of times on unexpected
# exceptions (linear backoff 2s, 4s, 6s). auto_name keeps retry=0 because a
# failed naming attempt leaves the placeholder name untouched.
TASK_RETRY_MAX_ATTEMPTS = 3
TASK_RETRY_WAIT_SECONDS = 2
TASK_RETRY_LINEAR_SECONDS = 2
IDEMPOTENT_RETRY = RetryStrategy(
    max_attempts=TASK_RETRY_MAX_ATTEMPTS,
    wait=TASK_RETRY_WAIT_SECONDS,
    linear_wait=TASK_RETRY_LINEAR_SECONDS,
)

app = get_worker_app()
# Enqueue-only app backed by SyncPsycopgConnector; never the worker async app.
defer_app = get_defer_app()
# Opens the sync enqueue pool once per app instance instead of per call; the
# previous per-call open/close plus global lock serialized every enqueue.
_defer_open_lock = threading.Lock()
_defer_open_app: Any = None


def _close_defer_app() -> None:
    global _defer_open_app
    app = _defer_open_app
    _defer_open_app = None
    if app is None:
        return
    close = getattr(app, "close", None)
    if not callable(close):
        return
    try:
        close()
    except Exception:
        logger.warning("failed to close defer app", exc_info=True)


def shutdown_defer_app() -> None:
    """Close the persistent enqueue pool (process exit / tests)."""
    with _defer_open_lock:
        _close_defer_app()


def _ensure_defer_open() -> Any:
    global _defer_open_app
    app = defer_app
    if _defer_open_app is not app:
        with _defer_open_lock:
            if _defer_open_app is not app:
                app.open()
                _defer_open_app = app
                if callable(getattr(app, "close", None)):
                    atexit.register(shutdown_defer_app)
    return app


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


@app.task(name="process_inbox", pass_context=True, retry=IDEMPOTENT_RETRY)
def process_inbox(context: JobContext, inbox_event_id: str) -> str:
    from app.worker.inbox_processor import process_inbox_event

    outcome = process_inbox_event(inbox_event_id)
    logger.info(
        "process_inbox completed",
        extra={
            "action": "process_inbox_completed",
            "task": "process_inbox",
            "job_id": context_job_id(context),
            "inbox_event_id": inbox_event_id,
            "outcome": outcome,
        },
    )
    return f"process_inbox:{inbox_event_id}:{outcome}"


@app.task(name="run_ticket_attempt", pass_context=True, retry=IDEMPOTENT_RETRY)
def run_ticket_attempt(
    context: JobContext,
    ticket_id: str,
    assignment_id: str | None = None,
) -> str:
    from app.worker.attempt import run_ticket_attempt as run_attempt

    outcome = run_attempt(ticket_id, assignment_id)
    logger.info(
        "run_ticket_attempt completed",
        extra={
            "action": "run_ticket_attempt_completed",
            "task": "run_ticket_attempt",
            "job_id": context_job_id(context),
            "ticket_id": ticket_id,
            "assignment_id": assignment_id,
            "outcome": outcome,
        },
    )
    return f"run_ticket_attempt:{ticket_id}:{outcome}"


@app.task(name="resume_requirement", pass_context=True, retry=IDEMPOTENT_RETRY)
def resume_requirement(context: JobContext, request_id: str) -> str:
    from app.worker.attempt import resume_requirement as resume

    outcome = resume(request_id)
    logger.info(
        "resume_requirement completed",
        extra={
            "action": "resume_requirement_completed",
            "task": "resume_requirement",
            "job_id": context_job_id(context),
            "request_id": request_id,
            "outcome": outcome,
        },
    )
    return f"resume_requirement:{request_id}:{outcome}"


@app.task(name="cancel_ticket", pass_context=True, retry=IDEMPOTENT_RETRY)
def cancel_ticket(
    context: JobContext,
    ticket_id: str,
    project_id: str,
    conversation_id: str,
) -> str:
    from app.worker.attempt import cancel_ticket as cancel

    outcome = cancel(ticket_id, project_id, conversation_id)
    logger.info(
        "cancel_ticket completed",
        extra={
            "action": "cancel_ticket_completed",
            "task": "cancel_ticket",
            "job_id": context_job_id(context),
            "ticket_id": ticket_id,
            "outcome": outcome,
        },
    )
    return f"cancel_ticket:{ticket_id}:{outcome}"


@app.task(name="build_version", pass_context=True, retry=IDEMPOTENT_RETRY)
def build_version(
    context: JobContext,
    version_id: str,
    build_id: str | None = None,
    ticket_id: str | None = None,
    assignment_id: str | None = None,
) -> str:
    from app.worker.version_pipeline import build_version as run_build
    from app.worker.version_pipeline import (
        evaluate_manual_edit_version,
        is_manual_edit_draft,
    )

    if build_id is None and ticket_id is None and is_manual_edit_draft(version_id):
        edit_outcome = evaluate_manual_edit_version(version_id=version_id)
        edit_build = edit_outcome.get("build")
        edit_error = edit_build.get("error") if isinstance(edit_build, dict) else None
        edit_error_code = edit_outcome.get("error_code")
        if edit_error_code is None and isinstance(edit_error, dict):
            edit_error_code = edit_error.get("code")
        logger.info(
            "build_version completed (manual edit)",
            extra={
                "action": "build_version_completed",
                "task": "build_version",
                "mode": "manual_edit",
                "job_id": context_job_id(context),
                "version_id": version_id,
                "status": edit_outcome.get("status"),
                "verdict": edit_outcome.get("verdict"),
                "duration_ms": (
                    edit_build.get("duration_ms") if isinstance(edit_build, dict) else None
                ),
                "error_code": edit_error_code,
            },
        )
        return f"build_version:{version_id}:manual_edit:{edit_outcome.get('status')}"

    outcome = run_build(
        version_id=version_id,
        build_id=build_id,
        ticket_id=ticket_id,
        assignment_id=assignment_id,
    )
    logger.info(
        "build_version completed",
        extra={
            "action": "build_version_completed",
            "task": "build_version",
            "job_id": context_job_id(context),
            "version_id": version_id,
            "build_id": outcome.build_id,
            "status": outcome.status,
            "duration_ms": outcome.duration_ms,
            "error_code": (
                outcome.error.get("code") if isinstance(outcome.error, dict) else None
            ),
        },
    )
    return f"build_version:{version_id}:{outcome.build_id}:{outcome.status}"


@app.task(name="retry_card_action", pass_context=True, retry=IDEMPOTENT_RETRY)
def retry_card_action(
    context: JobContext,
    card_id: str,
    retry_target: str,
    project_id: str,
) -> str:
    from app.worker.attempt import retry_card_action as retry

    outcome = retry(card_id, retry_target, project_id)
    logger.info(
        "retry_card_action completed",
        extra={
            "action": "retry_card_action_completed",
            "task": "retry_card_action",
            "job_id": context_job_id(context),
            "card_id": card_id,
            "retry_target": retry_target,
            "outcome": outcome,
        },
    )
    return f"retry_card_action:{card_id}:{retry_target}:{outcome}"


@app.task(name="run_eval", pass_context=True, retry=IDEMPOTENT_RETRY)
def run_eval(context: JobContext, run_id: str) -> str:
    from app.worker.eval_runner import run_eval as execute

    outcome = execute(run_id)
    logger.info(
        "run_eval completed",
        extra={
            "action": "run_eval_completed",
            "task": "run_eval",
            "job_id": context_job_id(context),
            "run_id": run_id,
            "status": outcome.get("status"),
        },
    )
    return f"run_eval:{run_id}:{outcome.get('status')}"


@app.task(name="asset_job", pass_context=True, retry=IDEMPOTENT_RETRY)
def asset_job(context: JobContext, job_id: str) -> str:
    from app.worker.asset_jobs import process_asset_job

    outcome = process_asset_job(job_id)
    logger.info(
        "asset_job completed",
        extra={
            "action": "asset_job_completed",
            "task": "asset_job",
            "job_id": context_job_id(context),
            "asset_job_id": job_id,
            "outcome": outcome,
        },
    )
    return f"asset_job:{job_id}:{outcome}"


@app.task(name="auto_name", pass_context=True, retry=0)
def auto_name(
    context: JobContext,
    project_id: str,
    conversation_id: str | None = None,
) -> str:
    from app.worker.naming import auto_name_project

    outcome = auto_name_project(project_id, conversation_id)
    logger.info(
        "auto_name completed",
        extra={
            "action": "auto_name_completed",
            "task": "auto_name",
            "job_id": context_job_id(context),
            "project_id": project_id,
            "conversation_id": conversation_id,
            "outcome": outcome,
        },
    )
    return f"auto_name:{project_id}:{outcome}"


def _defer(
    task: Any,
    task_name: str,
    *,
    queueing_lock: str | None = None,
    delay_seconds: int | None = None,
    **kwargs: Any,
) -> int | None:
    """Best-effort defer through the dedicated sync app (never the worker async app)."""
    try:
        options: dict[str, Any] = {}
        if queueing_lock:
            options["queueing_lock"] = queueing_lock
        if delay_seconds is not None and delay_seconds > 0:
            options["schedule_in"] = {"seconds": int(delay_seconds)}
        configured = task.configure(**options)
        job = configured.make_new_job(**kwargs)
        active_app = _ensure_defer_open()
        deferred = active_app.job_manager.defer_job(job)
        return int(deferred.id) if deferred.id is not None else None
    except AlreadyEnqueued:
        logger.info(
            "defer %s skipped: already enqueued (%s)",
            task_name,
            queueing_lock,
        )
        return None
    except Exception as exc:
        logger.warning(
            "failed to defer %s task: %r",
            task_name,
            exc,
            exc_info=True,
        )
        return None


def enqueue_process_inbox(inbox_event_id: str) -> int | None:
    return _defer(process_inbox, "process_inbox", inbox_event_id=inbox_event_id)


def enqueue_run_ticket_attempt(
    ticket_id: str,
    assignment_id: str | None = None,
    *,
    delay_seconds: int | None = None,
) -> int | None:
    kwargs: dict[str, Any] = {"ticket_id": ticket_id}
    if assignment_id is not None:
        kwargs["assignment_id"] = assignment_id
    if delay_seconds is not None and delay_seconds > 0:
        lock = f"run_ticket_attempt:{ticket_id}:{assignment_id or '-'}"
        return _defer(
            run_ticket_attempt,
            "run_ticket_attempt",
            queueing_lock=lock,
            delay_seconds=delay_seconds,
            **kwargs,
        )
    # Per-ticket queueing lock on the immediate path: duplicate follow-up /
    # retry enqueues collapse into one waiting job; the DB run claim fences
    # concurrent execution.
    return _defer(
        run_ticket_attempt,
        "run_ticket_attempt",
        queueing_lock=f"run_ticket_attempt:{ticket_id}",
        **kwargs,
    )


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


def enqueue_build_version(
    version_id: str,
    *,
    build_id: str | None = None,
    ticket_id: str | None = None,
    assignment_id: str | None = None,
) -> int | None:
    kwargs: dict[str, Any] = {"version_id": version_id}
    if build_id is not None:
        kwargs["build_id"] = build_id
    if ticket_id is not None:
        kwargs["ticket_id"] = ticket_id
    if assignment_id is not None:
        kwargs["assignment_id"] = assignment_id
    return _defer(build_version, "build_version", **kwargs)


def enqueue_asset_job(job_id: str) -> int | None:
    return _defer(
        asset_job,
        "asset_job",
        queueing_lock=f"asset_job:{job_id}",
        job_id=job_id,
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


def enqueue_run_eval(run_id: str) -> int | None:
    return _defer(run_eval, "run_eval", run_id=run_id)


def enqueue_auto_name(project_id: str, conversation_id: str | None = None) -> int | None:
    lock = f"auto_name:{project_id}:{conversation_id or 'project'}"
    kwargs: dict[str, Any] = {"project_id": project_id}
    if conversation_id is not None:
        kwargs["conversation_id"] = conversation_id
    return _defer(auto_name, "auto_name", queueing_lock=lock, **kwargs)
