"""Schedules CRUD, cron preview and manual run-now (docs/api/07 §3)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.api.schemas_always_on import (
    ScheduleCreateRequest,
    ScheduleDeleteResponse,
    ScheduleListResponse,
    ScheduleOut,
    SchedulePatchRequest,
    SchedulePreviewRequest,
    SchedulePreviewResponse,
    ScheduleRunNowResponse,
)
from app.core.db import get_db
from app.domain.schedules import (
    create_schedule,
    delete_schedule,
    get_schedule_or_404,
    list_schedules,
    preview_next_runs,
    run_schedule_now,
    schedule_dict,
    update_schedule,
)

router = APIRouter(tags=["schedules"])


def _enqueue_process_inbox(*, inbox_event_id: str) -> None:
    from app.worker.tasks import enqueue_process_inbox

    enqueue_process_inbox(inbox_event_id=inbox_event_id)


@router.get(
    "/api/projects/{project_id}/schedules",
    response_model=ScheduleListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List project schedules",
)
def get_project_schedules(
    project_id: str,
    enabled: bool | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = list_schedules(
        session, project.id, enabled=enabled, limit=limit, cursor=cursor
    )
    return {"items": [schedule_dict(item) for item in items], "next_cursor": next_cursor}


@router.post(
    "/api/projects/{project_id}/schedules",
    response_model=ScheduleOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create a schedule",
)
def post_project_schedule(
    project_id: str,
    payload: ScheduleCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    schedule = create_schedule(
        session,
        project,
        name=payload.name,
        cron=payload.cron,
        timezone=payload.timezone,
        instruction=payload.instruction,
        enabled=payload.enabled,
    )
    session.commit()
    return schedule_dict(schedule)


@router.post(
    "/api/schedules/preview",
    response_model=SchedulePreviewResponse,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Preview next cron runs without saving",
)
def post_schedule_preview(
    payload: SchedulePreviewRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
) -> dict:
    return {
        "next_runs": preview_next_runs(
            payload.cron, payload.timezone, count=payload.count
        )
    }


@router.get(
    "/api/schedules/{schedule_id}",
    response_model=ScheduleOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get a schedule",
)
def get_schedule(
    schedule_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    schedule = get_schedule_or_404(session, owner_token_hash, schedule_id)
    return schedule_dict(schedule)


@router.patch(
    "/api/schedules/{schedule_id}",
    response_model=ScheduleOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update a schedule",
)
def patch_schedule(
    schedule_id: str,
    payload: SchedulePatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    schedule = get_schedule_or_404(session, owner_token_hash, schedule_id)
    fields = payload.model_fields_set
    update_schedule(
        session,
        schedule,
        name_set="name" in fields,
        name=payload.name,
        cron_set="cron" in fields,
        cron=payload.cron,
        timezone_set="timezone" in fields,
        timezone=payload.timezone,
        instruction_set="instruction" in fields,
        instruction=payload.instruction,
        enabled_set="enabled" in fields,
        enabled=payload.enabled,
    )
    session.commit()
    return schedule_dict(schedule)


@router.delete(
    "/api/schedules/{schedule_id}",
    response_model=ScheduleDeleteResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Delete a schedule",
)
def delete_schedule_endpoint(
    schedule_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    schedule = get_schedule_or_404(session, owner_token_hash, schedule_id)
    deleted_id = delete_schedule(session, schedule)
    session.commit()
    return {"deleted": True, "id": deleted_id}


@router.post(
    "/api/schedules/{schedule_id}/run-now",
    response_model=ScheduleRunNowResponse,
    status_code=202,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
    summary="Trigger a schedule once (explicit owner action)",
)
def run_schedule_now_endpoint(
    schedule_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    schedule = get_schedule_or_404(session, owner_token_hash, schedule_id)
    event = run_schedule_now(session, schedule)
    event_id = str(event.id)
    session.commit()
    _enqueue_process_inbox(inbox_event_id=event_id)
    return {"event_id": event_id, "queued": True}
