# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
"""Schedules CRUD, cron/timezone validation, next-run computation and due scan (docs/api/07 §3).

Schedules never carry an executor/agent field: a due or manually triggered
schedule writes an Inbox event (source=schedule) and Milo takes over
(ADR-0011). ``run-now`` marks the event payload ``explicit: true`` so the
Fast Path executes it even when the project policy is ``observe``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter as croniter_cls
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.inbox import ensure_inbox_created_event
from app.domain.models import InboxEvent, Project, Schedule
from app.domain.pagination import decode_cursor, encode_cursor
from app.domain.serialize import iso

MAX_SCHEDULE_NAME = 120
MAX_SCHEDULE_INSTRUCTION = 4000
MAX_PREVIEW_COUNT = 50
SCHEDULE_PAGE_LIMIT = 200


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_cron(raw: Any) -> str:
    if not isinstance(raw, str):
        raise AppError(
            "invalid_schedule",
            "cron must be a 5-field cron string",
            status_code=422,
            details={"field": "cron"},
        )
    cron = raw.strip()
    if len(cron.split()) != 5:
        raise AppError(
            "invalid_schedule",
            "cron must have exactly 5 fields (minute hour day month weekday)",
            status_code=422,
            details={"field": "cron"},
        )
    try:
        valid = croniter_cls.is_valid(cron)
    except Exception as exc:  # pragma: no cover - croniter raises for malformed input
        raise AppError(
            "invalid_schedule",
            "Invalid cron expression",
            status_code=422,
            details={"field": "cron"},
        ) from exc
    if not valid:
        raise AppError(
            "invalid_schedule",
            "Invalid cron expression",
            status_code=422,
            details={"field": "cron"},
        )
    return cron


def _validate_timezone(raw: Any) -> tuple[str, ZoneInfo]:
    if not isinstance(raw, str) or not raw.strip():
        raise AppError(
            "invalid_schedule",
            "timezone must be an IANA timezone name",
            status_code=422,
            details={"field": "timezone"},
        )
    name = raw.strip()
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AppError(
            "invalid_schedule",
            f"Unknown timezone: {name}",
            status_code=422,
            details={"field": "timezone"},
        ) from exc
    return name, zone


def validate_cron_timezone(cron: Any, timezone: Any) -> tuple[str, str, ZoneInfo]:
    valid_cron = _validate_cron(cron)
    tz_name, zone = _validate_timezone(timezone)
    return valid_cron, tz_name, zone


def _wall_key(value: datetime) -> tuple[int, int, int, int, int, int]:
    """Local wall-clock identity used to collapse DST fall-back repeats."""
    return (value.year, value.month, value.day, value.hour, value.minute, value.second)


def _wall_dedupe_instant(scheduled_for: datetime, zone: ZoneInfo) -> datetime:
    """Map a UTC instant to the first UTC instant with its local wall clock.

    During a fall-back repeated hour the same local wall clock occurs twice
    (different UTC offsets); both map to the same instant here so scan dedupe
    keys stay one event per local wall-clock trigger.
    """
    return scheduled_for.astimezone(zone).replace(fold=0).astimezone(UTC)


def _upcoming_runs(
    cron: str,
    zone: ZoneInfo,
    base: datetime,
    limit: int,
) -> list[datetime]:
    """Return the next ``limit`` UTC runs, one per distinct local wall clock.

    croniter emits both 01:30 occurrences on a DST fall-back day. Schedules are
    defined by local wall-clock time, so the repeated wall clock fires once:
    candidates whose local wall key is not after the base wall clock (the
    repeated fold) or was already produced are skipped.
    """
    base_local = base.astimezone(zone)
    base_wall = _wall_key(base_local)
    iterator = croniter_cls(cron, base_local)
    seen: set[tuple[int, int, int, int, int, int]] = set()
    runs: list[datetime] = []
    attempts = 0
    max_attempts = max(limit * 8 + 16, 32)
    while len(runs) < limit:
        attempts += 1
        if attempts > max_attempts:
            raise AppError(
                "invalid_schedule",
                "Cron expression has no upcoming run",
                status_code=422,
                details={"field": "cron"},
            )
        nxt = iterator.get_next(datetime)
        if nxt.tzinfo is None:
            nxt = nxt.replace(tzinfo=zone)
        local = nxt.astimezone(zone)
        wall = _wall_key(local)
        if wall <= base_wall or wall in seen:
            continue
        seen.add(wall)
        runs.append(local.astimezone(UTC))
    return runs


def next_run_after(cron: str, timezone: str, after: datetime | None = None) -> datetime:
    valid_cron, _tz_name, zone = validate_cron_timezone(cron, timezone)
    base = _normalize_utc(after) if after is not None else datetime.now(UTC)
    return _upcoming_runs(valid_cron, zone, base, 1)[0]


def preview_next_runs(
    cron: str,
    timezone: str,
    count: int = 5,
    *,
    after: datetime | None = None,
) -> list[str]:
    valid_cron, _tz_name, zone = validate_cron_timezone(cron, timezone)
    bounded = min(max(int(count), 1), MAX_PREVIEW_COUNT)
    base = _normalize_utc(after) if after is not None else datetime.now(UTC)
    runs = _upcoming_runs(valid_cron, zone, base, bounded)
    return [iso(run) or "" for run in runs]


def schedule_dict(schedule: Schedule) -> dict[str, Any]:
    return {
        "id": str(schedule.id),
        "project_id": str(schedule.project_id),
        "name": schedule.name,
        "cron": schedule.cron,
        "timezone": schedule.timezone,
        "instruction": schedule.instruction,
        "enabled": bool(schedule.enabled),
        "next_run_at": iso(schedule.next_run_at),
        "last_run_at": iso(schedule.last_run_at),
        "created_at": iso(schedule.created_at),
        "updated_at": iso(schedule.updated_at),
    }


def get_schedule_or_404(session: Session, owner_token_hash: str, schedule_id: str) -> Schedule:
    parsed = parse_uuid(schedule_id)
    if parsed is None:
        raise AppError("schedule_not_found", "Schedule not found", status_code=404)
    schedule = session.scalar(
        select(Schedule)
        .join(Project, Project.id == Schedule.project_id)
        .where(Schedule.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if schedule is None:
        raise AppError("schedule_not_found", "Schedule not found", status_code=404)
    return schedule


def list_schedules(
    session: Session,
    project_id: uuid.UUID,
    *,
    enabled: bool | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[Schedule], str | None]:
    query = select(Schedule).where(Schedule.project_id == project_id)
    if enabled is not None:
        query = query.where(Schedule.enabled.is_(enabled))
    cursor_data = decode_cursor(cursor)
    if cursor_data:
        try:
            cursor_time = datetime.fromisoformat(str(cursor_data["t"]))
            if cursor_time.tzinfo is None:
                cursor_time = cursor_time.replace(tzinfo=UTC)
            cursor_id = uuid.UUID(str(cursor_data["i"]))
        except Exception as exc:
            raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
        from sqlalchemy import tuple_

        query = query.where(
            tuple_(Schedule.created_at, Schedule.id)
            < (cursor_time.astimezone(UTC), cursor_id)
        )
    bounded = min(max(int(limit), 1), SCHEDULE_PAGE_LIMIT)
    rows = list(
        session.scalars(
            query.order_by(Schedule.created_at.desc(), Schedule.id.desc()).limit(bounded + 1)
        ).all()
    )
    has_more = len(rows) > bounded
    items = rows[:bounded]
    next_cursor: str | None = None
    if has_more and items:
        oldest = items[-1]
        next_cursor = encode_cursor(
            {"t": _normalize_utc(oldest.created_at).isoformat(), "i": str(oldest.id)}
        )
    return items, next_cursor


def _validate_name(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AppError(
            "validation_error", "name must not be empty", status_code=422, details={"field": "name"}
        )
    name = raw.strip()
    if len(name) > MAX_SCHEDULE_NAME:
        raise AppError(
            "validation_error",
            f"name must be at most {MAX_SCHEDULE_NAME} characters",
            status_code=422,
            details={"field": "name"},
        )
    return name


def _validate_instruction(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AppError(
            "validation_error",
            "instruction must not be empty",
            status_code=422,
            details={"field": "instruction"},
        )
    instruction = raw.strip()
    if len(instruction) > MAX_SCHEDULE_INSTRUCTION:
        raise AppError(
            "validation_error",
            f"instruction must be at most {MAX_SCHEDULE_INSTRUCTION} characters",
            status_code=422,
            details={"field": "instruction"},
        )
    return instruction


def create_schedule(
    session: Session,
    project: Project,
    *,
    name: str,
    cron: str,
    timezone: str,
    instruction: str,
    enabled: bool = True,
) -> Schedule:
    clean_name = _validate_name(name)
    clean_instruction = _validate_instruction(instruction)
    clean_cron, clean_tz, _zone = validate_cron_timezone(cron, timezone)
    now = datetime.now(UTC)
    schedule = Schedule(
        project_id=project.id,
        name=clean_name,
        cron=clean_cron,
        timezone=clean_tz,
        instruction=clean_instruction,
        enabled=bool(enabled),
        next_run_at=next_run_after(clean_cron, clean_tz, after=now) if enabled else None,
        created_at=now,
        updated_at=now,
    )
    session.add(schedule)
    session.flush()
    append_event(
        session,
        project.id,
        "schedule.created",
        data={
            "schedule": schedule_dict(schedule),
            "summary": f"创建定时任务：{schedule.name}",
        },
    )
    return schedule


def update_schedule(
    session: Session,
    schedule: Schedule,
    *,
    name_set: bool = False,
    name: Any = None,
    cron_set: bool = False,
    cron: Any = None,
    timezone_set: bool = False,
    timezone: Any = None,
    instruction_set: bool = False,
    instruction: Any = None,
    enabled_set: bool = False,
    enabled: Any = None,
) -> Schedule:
    now = datetime.now(UTC)
    changed: list[str] = []
    new_cron = schedule.cron
    new_tz = schedule.timezone
    recompute = False

    if name_set:
        schedule.name = _validate_name(name)
        changed.append("name")
    if instruction_set:
        schedule.instruction = _validate_instruction(instruction)
        changed.append("instruction")
    if cron_set:
        new_cron = _validate_cron(cron)
        schedule.cron = new_cron
        changed.append("cron")
        recompute = True
    if timezone_set:
        new_tz, _zone = _validate_timezone(timezone)
        schedule.timezone = new_tz
        changed.append("timezone")
        recompute = True
    if enabled_set:
        if not isinstance(enabled, bool):
            raise AppError(
                "validation_error",
                "enabled must be a boolean",
                status_code=422,
                details={"field": "enabled"},
            )
        schedule.enabled = enabled
        changed.append("enabled")
        recompute = True
    if recompute or cron_set or timezone_set:
        # Recompute on any cron/timezone/enabled change; disabled keeps null.
        if schedule.enabled:
            schedule.next_run_at = next_run_after(new_cron, new_tz, after=now)
        else:
            schedule.next_run_at = None
    if changed:
        schedule.updated_at = now
        session.flush()
        append_event(
            session,
            schedule.project_id,
            "schedule.updated",
            data={
                "schedule": schedule_dict(schedule),
                "changed_fields": changed,
                "summary": f"更新定时任务：{schedule.name}",
            },
        )
    return schedule


def delete_schedule(session: Session, schedule: Schedule) -> str:
    schedule_id = str(schedule.id)
    project_id = schedule.project_id
    session.delete(schedule)
    session.flush()
    append_event(
        session,
        project_id,
        "schedule.deleted",
        data={"schedule_id": schedule_id, "summary": "删除定时任务"},
    )
    return schedule_id


def _schedule_event(
    schedule: Schedule,
    *,
    dedupe_key: str,
    payload: dict[str, Any],
) -> InboxEvent:
    return InboxEvent(
        project_id=schedule.project_id,
        source="schedule",
        source_id=str(schedule.id),
        dedupe_key=dedupe_key,
        text=schedule.instruction,
        payload=payload,
        thread_key=None,
        status="received",
    )


def run_schedule_now(session: Session, schedule: Schedule) -> InboxEvent:
    """Explicit owner trigger: writes an explicit schedule event without moving next_run_at."""
    if not schedule.enabled:
        raise AppError(
            "schedule_disabled",
            "Enable the schedule before running it",
            status_code=409,
            details={"schedule_id": str(schedule.id)},
        )
    now = datetime.now(UTC)
    event = _schedule_event(
        schedule,
        dedupe_key=f"schedule:manual:{schedule.id}:{uuid.uuid4()}",
        payload={
            "schedule_id": str(schedule.id),
            "triggered_by": "manual",
            "explicit": True,
        },
    )
    session.add(event)
    schedule.last_run_at = now
    schedule.updated_at = now
    session.flush()
    ensure_inbox_created_event(session, event)
    return event


def scan_due_schedules(
    session: Session,
    *,
    now: datetime | None = None,
    limit: int = 100,
) -> list[InboxEvent]:
    """Lock due schedules, write deduped schedule Inbox events and advance next_run_at."""
    current = _normalize_utc(now) if now is not None else datetime.now(UTC)
    bounded = min(max(int(limit), 1), 500)
    schedules = list(
        session.scalars(
            select(Schedule)
            .where(
                Schedule.enabled.is_(True),
                Schedule.next_run_at.is_not(None),
                Schedule.next_run_at <= current,
            )
            .order_by(Schedule.next_run_at.asc(), Schedule.id.asc())
            .limit(bounded)
            .with_for_update(skip_locked=True)
        ).all()
    )
    events: list[InboxEvent] = []
    for schedule in schedules:
        scheduled_for = _normalize_utc(schedule.next_run_at) if schedule.next_run_at else current
        try:
            _tz_name, zone = _validate_timezone(schedule.timezone)
            dedupe_instant = _wall_dedupe_instant(scheduled_for, zone)
        except AppError:
            zone = None
            dedupe_instant = scheduled_for
        dedupe_key = f"schedule:tick:{schedule.id}:{dedupe_instant.isoformat()}"
        existing = session.scalar(
            select(InboxEvent).where(
                InboxEvent.project_id == schedule.project_id,
                InboxEvent.dedupe_key == dedupe_key,
            )
        )
        if existing is None:
            event = _schedule_event(
                schedule,
                dedupe_key=dedupe_key,
                payload={
                    "schedule_id": str(schedule.id),
                    "triggered_by": "tick",
                    "scheduled_for": iso(scheduled_for),
                    "explicit": False,
                },
            )
            session.add(event)
            session.flush()
            ensure_inbox_created_event(session, event)
            events.append(event)
        schedule.last_run_at = current
        try:
            next_run = next_run_after(schedule.cron, schedule.timezone, after=current)
            # A delayed scan may run inside the repeated fall-back hour after
            # dispatching the first fold; skip the second fold of that same
            # local wall clock instead of scheduling it for later in the hour.
            if zone is not None:
                scheduled_wall = _wall_key(scheduled_for.astimezone(zone))
                guard = 0
                while _wall_key(next_run.astimezone(zone)) <= scheduled_wall and guard < 4:
                    next_run = next_run_after(
                        schedule.cron, schedule.timezone, after=next_run
                    )
                    guard += 1
            schedule.next_run_at = next_run
        except AppError:
            # Corrupted cron/timezone must not hot-loop the scanner.
            schedule.enabled = False
            schedule.next_run_at = None
        schedule.updated_at = current
        session.flush()
        append_event(
            session,
            schedule.project_id,
            "schedule.updated",
            data={
                "schedule": schedule_dict(schedule),
                "changed_fields": ["last_run_at", "next_run_at"],
                "summary": f"定时任务已触发：{schedule.name}",
            },
        )
    return events
