"""Always-on worker tasks: schedule scan, watchdog tick, outbox dispatch and look around.

Registered on the shared Procrastinate app. Tasks are idempotent and at-least-once
safe: schedule ticks dedupe on schedule id + scheduled_for, outbox delivery only
touches pending UI messages, watchdog skips terminal/blocked tickets.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from procrastinate import JobContext

from app.worker.app import get_worker_app
from app.worker.common import context_job_id

logger = logging.getLogger("super_atoms.worker.always_on")

DEFAULT_STALLED_JOB_TIMEOUT_SECONDS = 60
DEFAULT_STALLED_JOB_MAX_ATTEMPTS = 3

app = get_worker_app()


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return default


def recover_stalled_jobs_once(
    *,
    timeout_seconds: int | None = None,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    """Requeue Procrastinate ``doing`` jobs whose worker died/stopped heartbeating.

    Procrastinate only prunes stalled workers at startup and never re-delivers a
    SIGKILLed job by itself. A job is stalled when its worker is missing or its
    heartbeat is older than ``timeout_seconds``. Bounded per-job recoveries:
    after ``max_attempts`` resets the job is closed as ``failed`` instead of
    looping forever. Jobs with a matching ``todo`` queueing_lock are skipped
    (the waiting job already covers the work).
    """
    from sqlalchemy import text

    from app.core.db import session_scope

    timeout = (
        int(timeout_seconds)
        if timeout_seconds is not None
        else _env_int("WORKER_STALLED_JOB_TIMEOUT_SECONDS", DEFAULT_STALLED_JOB_TIMEOUT_SECONDS)
    )
    limit_attempts = (
        int(max_attempts)
        if max_attempts is not None
        else _env_int("WORKER_STALLED_JOB_MAX_ATTEMPTS", DEFAULT_STALLED_JOB_MAX_ATTEMPTS)
    )
    stalled_cte = """
        WITH stalled AS (
            SELECT j.id, j.attempts
            FROM procrastinate_jobs j
            LEFT JOIN procrastinate_workers w ON w.id = j.worker_id
            WHERE j.status = 'doing'
              AND (
                  j.worker_id IS NULL
                  OR w.id IS NULL
                  OR w.last_heartbeat < now() - (:timeout * interval '1 second')
              )
              AND NOT EXISTS (
                  SELECT 1 FROM procrastinate_jobs o
                  WHERE o.status = 'todo'
                    AND o.queueing_lock IS NOT NULL
                    AND o.queueing_lock = j.queueing_lock
              )
            FOR UPDATE OF j SKIP LOCKED
        )
    """
    requeued: list[int] = []
    exhausted: list[int] = []
    with session_scope() as session:
        rows = session.execute(
            text(
                stalled_cte
                + "UPDATE procrastinate_jobs j SET status = 'todo', worker_id = NULL, "
                "scheduled_at = now(), attempts = j.attempts + 1 "
                "FROM stalled s WHERE j.id = s.id AND s.attempts < :max_attempts "
                "RETURNING j.id"
            ),
            {"timeout": timeout, "max_attempts": limit_attempts},
        ).all()
        requeued = [int(row[0]) for row in rows]
        rows = session.execute(
            text(
                stalled_cte
                + "UPDATE procrastinate_jobs j SET status = 'failed', worker_id = NULL, "
                "attempts = j.attempts + 1 "
                "FROM stalled s WHERE j.id = s.id AND s.attempts >= :max_attempts "
                "RETURNING j.id"
            ),
            {"timeout": timeout, "max_attempts": limit_attempts},
        ).all()
        exhausted = [int(row[0]) for row in rows]
    return {
        "requeued": requeued,
        "failed_exhausted": exhausted,
        "created": len(requeued) + len(exhausted),
    }


def recover_stale_asset_jobs_once(
    *, stale_seconds: int | None = None, limit: int = 50
) -> dict[str, Any]:
    """Re-enqueue ``running`` asset jobs whose lease expired (worker crash)."""
    from sqlalchemy import select

    from app.core.db import session_scope
    from app.domain.models import AssetJob
    from app.worker.asset_jobs import asset_job_stale_seconds

    stale = (
        int(stale_seconds)
        if stale_seconds is not None
        else _env_int("ASSET_JOB_STALE_SECONDS", asset_job_stale_seconds())
    )
    cutoff = datetime.now(UTC) - timedelta(seconds=max(stale, 1))
    job_ids: list[str] = []
    with session_scope() as session:
        jobs = list(
            session.scalars(
                select(AssetJob)
                .where(AssetJob.status == "running", AssetJob.started_at <= cutoff)
                .order_by(AssetJob.started_at.asc())
                .limit(limit)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            ).all()
        )
        job_ids = [str(job.id) for job in jobs]
    if job_ids:
        from app.worker import tasks as worker_tasks

        for job_id in job_ids:
            worker_tasks.enqueue_asset_job(job_id=job_id)
    return {"created": len(job_ids), "job_ids": job_ids}


def schedule_scan_once(*, now: datetime | None = None) -> dict[str, Any]:
    from app.core.db import session_scope
    from app.domain.schedules import scan_due_schedules

    with session_scope() as session:
        events = scan_due_schedules(session, now=now)
        event_ids = [str(event.id) for event in events]
    if event_ids:
        from app.worker import tasks as worker_tasks

        for event_id in event_ids:
            worker_tasks.enqueue_process_inbox(inbox_event_id=event_id)
    return {"created": len(event_ids), "event_ids": event_ids}


def watchdog_tick_once(
    *,
    now: datetime | None = None,
    project_id: str | None = None,
    run_timeout_seconds: int | None = None,
    queue_timeout_seconds: int | None = None,
) -> dict[str, Any]:
    from app.core.db import session_scope
    from app.domain.ids import parse_uuid
    from app.domain.watchdog import run_watchdog_tick

    parsed_project = parse_uuid(project_id) if project_id else None
    with session_scope() as session:
        result = run_watchdog_tick(
            session,
            now=now,
            project_id=parsed_project,
            run_timeout_seconds=run_timeout_seconds,
            queue_timeout_seconds=queue_timeout_seconds,
        )
        outcome = result.as_dict()
    asset_recovery = recover_stale_asset_jobs_once()
    outcome["recovered_asset_jobs"] = asset_recovery["job_ids"]
    outcome["recovered_asset_job_count"] = asset_recovery["created"]
    return outcome


def dispatch_outbox_once(*, limit: int = 100) -> dict[str, Any]:
    from app.core.db import session_scope
    from app.domain.outbox import dispatch_outbox

    with session_scope() as session:
        rows = dispatch_outbox(session, limit=limit)
        ids = [str(row.id) for row in rows]
    return {"dispatched": len(ids), "ids": ids}


def retention_gc_once(
    *,
    owner_token_hash: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run one retention/GC pass (CAP-10b, docs/engineering/limits.md §10)."""
    from app.core.db import session_scope
    from app.domain.retention import run_retention_gc

    with session_scope() as session:
        return run_retention_gc(session, owner_token_hash=owner_token_hash, now=now)


def runtime_watchdog_once(
    *,
    owner_token_hash: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Converge expired runtime rows (CAP-10c, docs/engineering/limits.md §11)."""
    from app.core.db import session_scope
    from app.domain.runtime import run_runtime_watchdog

    with session_scope() as session:
        return run_runtime_watchdog(session, owner_token_hash=owner_token_hash, now=now)


def look_around_project(project_id: str) -> dict[str, Any]:
    from app.core.db import session_scope
    from app.domain.ids import parse_uuid
    from app.domain.lookaround import run_look_around
    from app.domain.models import Project

    parsed = parse_uuid(project_id)
    if parsed is None:
        return {"card_id": None, "project_id": project_id, "reason": "invalid_project_id"}
    with session_scope() as session:
        project = session.get(Project, parsed)
        if project is None:
            return {"card_id": None, "project_id": project_id, "reason": "project_not_found"}
        card = run_look_around(session, project)
        return {"card_id": str(card.id), "project_id": str(project.id)}


def look_around_all(*, limit: int = 200) -> dict[str, Any]:
    from sqlalchemy import select

    from app.core.db import session_scope
    from app.domain.lookaround import run_look_around
    from app.domain.models import Project

    card_ids: list[str] = []
    with session_scope() as session:
        projects = list(
            session.scalars(
                select(Project)
                .order_by(Project.last_activity_at.desc())
                .limit(min(max(limit, 1), 1000))
            ).all()
        )
        for project in projects:
            card = run_look_around(session, project)
            card_ids.append(str(card.id))
    return {"created": len(card_ids), "card_ids": card_ids}


_LOG_RECORD_RESERVED = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "asctime",
    }
)


def _log_extra(
    action: str, context: JobContext | None, outcome: dict[str, Any]
) -> dict[str, Any]:
    # Logging rejects extra keys that overwrite LogRecord attributes; the
    # outcome's business ``created`` counter is emitted as ``created_count``.
    extra: dict[str, Any] = {"action": action, "job_id": context_job_id(context)}
    for key, value in outcome.items():
        if key == "created":
            extra["created_count"] = value
        elif key in _LOG_RECORD_RESERVED:
            extra[f"outcome_{key}"] = value
        else:
            extra[key] = value
    return extra


@app.task(name="schedule_scan", pass_context=True)
def schedule_scan(context: JobContext) -> dict[str, Any]:
    outcome = schedule_scan_once()
    logger.info(
        "schedule_scan completed",
        extra=_log_extra("schedule_scan_completed", context, outcome),
    )
    return outcome


@app.task(name="watchdog_tick", pass_context=True)
def watchdog_tick(context: JobContext) -> dict[str, Any]:
    outcome = watchdog_tick_once()
    logger.info(
        "watchdog_tick completed",
        extra=_log_extra("watchdog_tick_completed", context, outcome),
    )
    return outcome


@app.task(name="recover_stalled_jobs", pass_context=True)
def recover_stalled_jobs(context: JobContext) -> dict[str, Any]:
    outcome = recover_stalled_jobs_once()
    logger.info(
        "recover_stalled_jobs completed",
        extra=_log_extra("recover_stalled_jobs_completed", context, outcome),
    )
    return outcome


@app.task(name="dispatch_outbox", pass_context=True)
def dispatch_outbox_task(context: JobContext) -> dict[str, Any]:
    outcome = dispatch_outbox_once()
    logger.info(
        "dispatch_outbox completed",
        extra=_log_extra("dispatch_outbox_completed", context, outcome),
    )
    return outcome


@app.task(name="retention_gc", pass_context=True)
def retention_gc(context: JobContext) -> dict[str, Any]:
    outcome = retention_gc_once()
    log_outcome = dict(outcome)
    log_outcome["failures"] = len(outcome.get("failures") or [])
    logger.info(
        "retention_gc completed",
        extra=_log_extra("retention_gc_completed", context, log_outcome),
    )
    return outcome


@app.task(name="runtime_watchdog", pass_context=True)
def runtime_watchdog(context: JobContext) -> dict[str, Any]:
    outcome = runtime_watchdog_once()
    logger.info(
        "runtime_watchdog completed",
        extra=_log_extra("runtime_watchdog_completed", context, outcome),
    )
    return outcome


@app.task(name="look_around", pass_context=True)
def look_around_task(context: JobContext, project_id: str) -> dict[str, Any]:
    outcome = look_around_project(project_id)
    logger.info(
        "look_around completed",
        extra=_log_extra("look_around_completed", context, outcome),
    )
    return outcome


@app.periodic(cron="* * * * *", periodic_id="schedule_scan")
@app.task(name="schedule_scan_periodic", pass_context=True)
def schedule_scan_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return schedule_scan(context)


@app.periodic(cron="*/5 * * * *", periodic_id="watchdog_tick")
@app.task(name="watchdog_tick_periodic", pass_context=True)
def watchdog_tick_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return watchdog_tick(context)


@app.periodic(cron="* * * * *", periodic_id="recover_stalled_jobs")
@app.task(name="recover_stalled_jobs_periodic", pass_context=True)
def recover_stalled_jobs_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return recover_stalled_jobs(context)


@app.periodic(cron="* * * * *", periodic_id="dispatch_outbox")
@app.task(name="dispatch_outbox_periodic", pass_context=True)
def dispatch_outbox_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return dispatch_outbox_task(context)


@app.periodic(cron="17 * * * *", periodic_id="retention_gc")
@app.task(name="retention_gc_periodic", pass_context=True)
def retention_gc_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return retention_gc(context)


@app.periodic(cron="* * * * *", periodic_id="runtime_watchdog")
@app.task(name="runtime_watchdog_periodic", pass_context=True)
def runtime_watchdog_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return runtime_watchdog(context)


@app.periodic(cron="0 9 * * *", periodic_id="look_around_scan")
@app.task(name="look_around_scan_periodic", pass_context=True)
def look_around_scan_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    outcome = look_around_all()
    logger.info(
        "look_around_scan completed",
        extra=_log_extra("look_around_scan_completed", context, outcome),
    )
    return outcome


def enqueue_schedule_scan() -> int | None:
    from app.worker.tasks import _defer

    return _defer(schedule_scan, "schedule_scan")


def enqueue_watchdog_tick() -> int | None:
    from app.worker.tasks import _defer

    return _defer(watchdog_tick, "watchdog_tick")


def enqueue_dispatch_outbox() -> int | None:
    from app.worker.tasks import _defer

    return _defer(dispatch_outbox_task, "dispatch_outbox")


def enqueue_retention_gc() -> int | None:
    from app.worker.tasks import _defer

    return _defer(retention_gc, "retention_gc")


def enqueue_runtime_watchdog() -> int | None:
    from app.worker.tasks import _defer

    return _defer(runtime_watchdog, "runtime_watchdog")


def enqueue_look_around(project_id: str) -> int | None:
    from app.worker.tasks import _defer

    return _defer(look_around_task, "look_around", project_id=project_id)


__all__ = [
    "app",
    "dispatch_outbox_once",
    "dispatch_outbox_task",
    "enqueue_dispatch_outbox",
    "enqueue_look_around",
    "enqueue_retention_gc",
    "enqueue_runtime_watchdog",
    "enqueue_schedule_scan",
    "enqueue_watchdog_tick",
    "look_around_all",
    "look_around_project",
    "look_around_task",
    "recover_stale_asset_jobs_once",
    "recover_stalled_jobs",
    "recover_stalled_jobs_once",
    "recover_stalled_jobs_periodic",
    "retention_gc",
    "retention_gc_once",
    "retention_gc_periodic",
    "runtime_watchdog",
    "runtime_watchdog_once",
    "runtime_watchdog_periodic",
    "schedule_scan",
    "schedule_scan_once",
    "watchdog_tick",
    "watchdog_tick_once",
]
