"""Console/always-on endpoints: memory, policy, inbox/tickets/decisions/needs-you,
outbox messages and look around (docs/api/02 §3, docs/api/07 §5/§7).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.api.schemas_always_on import (
    DecisionListResponse,
    InboxEventListResponse,
    LookAroundResponse,
    MemoryFileOut,
    MemoryFilePutRequest,
    MemoryFilesResponse,
    NeedsYouResponse,
    OutboxMessageCreateRequest,
    OutboxMessageListResponse,
    OutboxMessageOut,
    PolicyOut,
    PolicyPatchRequest,
    TicketDetailResponse,
    TicketListResponse,
    TicketOut,
    TicketStopRequest,
    TicketStopResponse,
)
from app.core.db import get_db
from app.domain import console as console_domain
from app.domain import memory as memory_domain
from app.domain import outbox as outbox_domain
from app.domain import policy as policy_domain
from app.domain.lookaround import run_look_around
from app.domain.serialize import card_dict

router = APIRouter(tags=["console"])


def _enqueue_cancel_ticket(*, ticket_id: str, project_id: str, conversation_id: str) -> None:
    from app.worker.tasks import enqueue_cancel_ticket

    enqueue_cancel_ticket(
        ticket_id=ticket_id,
        project_id=project_id,
        conversation_id=conversation_id,
    )


def _enqueue_run_ticket_attempt(
    *, ticket_id: str, assignment_id: str | None = None
) -> None:
    from app.worker.tasks import enqueue_run_ticket_attempt

    enqueue_run_ticket_attempt(ticket_id=ticket_id, assignment_id=assignment_id)


# --------------------------------------------------------------------------- #
# Memory four files
# --------------------------------------------------------------------------- #
@router.get(
    "/api/projects/{project_id}/memory",
    response_model=MemoryFilesResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get project memory file summaries (four files)",
)
def get_project_memory(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    return {"files": memory_domain.list_memory_files(session, project.id)}


@router.get(
    "/api/projects/{project_id}/memory/{file}",
    response_model=MemoryFileOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get one project memory file",
)
def get_project_memory_file(
    project_id: str,
    file: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    return memory_domain.get_memory_file(session, project.id, file)


@router.put(
    "/api/projects/{project_id}/memory/{file}",
    response_model=MemoryFileOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update one project memory file (<=64 KB)",
)
def put_project_memory_file(
    project_id: str,
    file: str,
    payload: MemoryFilePutRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    result = memory_domain.put_memory_file(
        session, project, file, content=payload.content
    )
    session.commit()
    return result


# --------------------------------------------------------------------------- #
# Policy
# --------------------------------------------------------------------------- #
@router.get(
    "/api/projects/{project_id}/policy",
    response_model=PolicyOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get project policy",
)
def get_project_policy(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    policy = policy_domain.get_policy(session, project)
    session.commit()
    return policy_domain.policy_dict(policy)


@router.patch(
    "/api/projects/{project_id}/policy",
    response_model=PolicyOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update project policy (non-retroactive)",
)
def patch_project_policy(
    project_id: str,
    payload: PolicyPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    fields = payload.model_fields_set
    policy = policy_domain.update_policy(
        session,
        project,
        accept_mode_set="accept_mode" in fields,
        accept_mode=payload.accept_mode,
        allowed_sources_set="allowed_sources" in fields,
        allowed_sources=payload.allowed_sources,
        paused_set="paused" in fields,
        paused=payload.paused,
        rules_set="rules" in fields,
        rules=payload.rules,
        daily_token_budget_set="daily_token_budget" in fields,
        daily_token_budget=payload.daily_token_budget,
    )
    session.commit()
    return policy_domain.policy_dict(policy)


# --------------------------------------------------------------------------- #
# Console: inbox events / tickets / decisions / needs-you
# --------------------------------------------------------------------------- #
@router.get(
    "/api/projects/{project_id}/inbox-events",
    response_model=InboxEventListResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="List project inbox events (newest first)",
)
def get_project_inbox_events(
    project_id: str,
    source: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = console_domain.list_inbox_events(
        session,
        project.id,
        source=source,
        status=status,
        limit=limit,
        cursor=cursor,
    )
    return {
        "items": [console_domain.inbox_event_dict(item) for item in items],
        "next_cursor": next_cursor,
    }


@router.get(
    "/api/projects/{project_id}/tickets",
    response_model=TicketListResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="List project tickets (newest first)",
)
def get_project_tickets(
    project_id: str,
    stage: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    issue_id: str | None = Query(default=None),
    conversation_id: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = console_domain.list_tickets(
        session,
        project.id,
        stage=stage,
        outcome=outcome,
        issue_id=issue_id,
        conversation_id=conversation_id,
        limit=limit,
        cursor=cursor,
    )
    latest = console_domain.latest_assignments_for_tickets(session, [item.id for item in items])
    return {
        "items": [console_domain.ticket_dict(item, latest.get(item.id)) for item in items],
        "next_cursor": next_cursor,
    }


@router.get(
    "/api/tickets/{ticket_id}",
    response_model=TicketDetailResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get ticket detail with assignments/requests/cards/versions",
)
def get_ticket(
    ticket_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    ticket = console_domain.get_ticket_or_404(session, owner_token_hash, ticket_id)
    return console_domain.ticket_detail(session, ticket)


@router.post(
    "/api/tickets/{ticket_id}/stop",
    response_model=TicketStopResponse,
    response_model_exclude_none=True,
    responses={
        202: {
            "model": TicketStopResponse,
            "description": (
                "Active ticket is stopping (stopping=true; "
                "finalized asynchronously by worker)"
            ),
        },
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
    },
    summary="Stop active ticket execution (async finalize via worker)",
)
def post_ticket_stop(
    ticket_id: str,
    response: Response,
    payload: TicketStopRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    ticket = console_domain.get_ticket_or_404(session, owner_token_hash, ticket_id)
    cancel_queued = payload.cancel_queued if payload is not None else True
    body, status_code, enqueue = console_domain.stop_ticket_api(
        session, ticket, cancel_queued=cancel_queued
    )
    session.commit()
    response.status_code = status_code
    if enqueue is not None:
        enqueue_ticket_id, enqueue_project_id, enqueue_conversation_id = enqueue
        _enqueue_cancel_ticket(
            ticket_id=enqueue_ticket_id,
            project_id=enqueue_project_id,
            conversation_id=enqueue_conversation_id,
        )
    return body


@router.post(
    "/api/tickets/{ticket_id}/retry",
    response_model=TicketOut,
    status_code=202,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
    summary="Retry a failed/blocked ticket",
)
def post_ticket_retry(
    ticket_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    ticket = console_domain.get_ticket_or_404(session, owner_token_hash, ticket_id)
    locked, assignment = console_domain.retry_ticket_api(session, ticket)
    body = console_domain.ticket_dict(locked, assignment)
    session.commit()
    _enqueue_run_ticket_attempt(ticket_id=str(locked.id), assignment_id=str(assignment.id))
    return body


@router.get(
    "/api/projects/{project_id}/decisions",
    response_model=DecisionListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List Milo decisions (newest first)",
)
def get_project_decisions(
    project_id: str,
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = console_domain.list_decisions(
        session, project.id, limit=limit, cursor=cursor
    )
    return {
        "items": [console_domain.decision_dict(item) for item in items],
        "next_cursor": next_cursor,
    }


@router.get(
    "/api/projects/{project_id}/needs-you",
    response_model=NeedsYouResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Aggregate owner-pending requests and stuck cards",
)
def get_project_needs_you(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    return console_domain.needs_you_payload(session, project.id)


# --------------------------------------------------------------------------- #
# Outbox messages and Look around
# --------------------------------------------------------------------------- #
@router.get(
    "/api/projects/{project_id}/outbox-messages",
    response_model=OutboxMessageListResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="List outbox notifications (newest first)",
)
def get_project_outbox_messages(
    project_id: str,
    channel: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = outbox_domain.list_outbox_messages(
        session,
        project.id,
        channel=channel,
        status=status,
        limit=limit,
        cursor=cursor,
    )
    return {
        "items": [outbox_domain.outbox_dict(item) for item in items],
        "next_cursor": next_cursor,
    }


@router.post(
    "/api/projects/{project_id}/outbox-messages",
    response_model=OutboxMessageOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Write an outbox notification (ui sent; email/composio placeholder)",
)
def post_project_outbox_message(
    project_id: str,
    payload: OutboxMessageCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    message = outbox_domain.write_outbox_message(
        session, project.id, channel=payload.channel, payload=payload.payload
    )
    body = outbox_domain.outbox_dict(message)
    session.commit()
    return body


@router.post(
    "/api/projects/{project_id}/look-around",
    response_model=LookAroundResponse,
    status_code=201,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Run read-only look around and return a suggestion_chips card",
)
def post_project_look_around(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    card = run_look_around(session, project)
    body = {"card": card_dict(card), "read_only": True}
    session.commit()
    return body
