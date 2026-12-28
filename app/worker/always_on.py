"""Always-on worker tasks: schedule scan, watchdog tick, outbox dispatch and look around.

Registered on the shared Procrastinate app. Tasks are idempotent and at-least-once
safe: schedule ticks dedupe on schedule id + scheduled_for, outbox delivery only
touches pending UI messages, watchdog skips terminal/blocked tickets.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from procrastinate import JobContext

from app.worker.app import get_worker_app

logger = logging.getLogger("super_atoms.worker.always_on")

app = get_worker_app()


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
        return result.as_dict()


def dispatch_outbox_once(*, limit: int = 100) -> dict[str, Any]:
    from app.core.db import session_scope
    from app.domain.outbox import dispatch_outbox

    with session_scope() as session:
        rows = dispatch_outbox(session, limit=limit)
        ids = [str(row.id) for row in rows]
    return {"dispatched": len(ids), "ids": ids}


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


def _job_id(context: JobContext | None) -> int | None:
    job = getattr(context, "job", None)
    return getattr(job, "id", None)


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
    extra: dict[str, Any] = {"action": action, "job_id": _job_id(context)}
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


@app.task(name="dispatch_outbox", pass_context=True)
def dispatch_outbox_task(context: JobContext) -> dict[str, Any]:
    outcome = dispatch_outbox_once()
    logger.info(
        "dispatch_outbox completed",
        extra=_log_extra("dispatch_outbox_completed", context, outcome),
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


@app.periodic(cron="* * * * *", periodic_id="dispatch_outbox")
@app.task(name="dispatch_outbox_periodic", pass_context=True)
def dispatch_outbox_periodic(context: JobContext, timestamp: int) -> dict[str, Any]:
    del timestamp
    return dispatch_outbox_task(context)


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


def enqueue_look_around(project_id: str) -> int | None:
    from app.worker.tasks import _defer

    return _defer(look_around_task, "look_around", project_id=project_id)


__all__ = [
    "app",
    "dispatch_outbox_once",
    "dispatch_outbox_task",
    "enqueue_dispatch_outbox",
    "enqueue_look_around",
    "enqueue_schedule_scan",
    "enqueue_watchdog_tick",
    "look_around_all",
    "look_around_project",
    "look_around_task",
    "schedule_scan",
    "schedule_scan_once",
    "watchdog_tick",
    "watchdog_tick_once",
]
