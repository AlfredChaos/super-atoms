"""HITL request endpoints (docs/api/03 §5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_request_or_404
from app.api.schemas import (
    ErrorEnvelope,
    RequestOut,
    RequestRespondRequest,
    RequestRespondResponse,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.requests import respond_to_request
from app.domain.serialize import card_dict, request_dict

router = APIRouter(tags=["requests"])


def _enqueue_resume_requirement(*, request_id: str) -> None:
    from app.worker.tasks import enqueue_resume_requirement

    enqueue_resume_requirement(request_id=request_id)


@router.get(
    "/api/requests/{request_id}",
    response_model=RequestOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get a HITL request",
)
def get_request(
    request_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    request = get_request_or_404(session, owner_token_hash, request_id)
    return request_dict(request)


@router.post(
    "/api/requests/{request_id}/respond",
    response_model=RequestRespondResponse,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        410: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Respond to an approval/question/OAuth request (idempotent)",
)
def respond_request(
    request_id: str,
    payload: RequestRespondRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    request = get_request_or_404(session, owner_token_hash, request_id)
    try:
        outcome = respond_to_request(
            session,
            request.id,
            action=payload.action,
            value=payload.value,
        )
    except AppError as exc:
        if exc.code == "request_expired":
            session.commit()
        else:
            session.rollback()
        raise
    response_body = {
        "request": request_dict(outcome.request),
        "card": card_dict(outcome.card) if outcome.card is not None else None,
        "accepted": outcome.accepted,
        "idempotent": outcome.idempotent,
    }
    session.commit()
    if outcome.enqueue_resume:
        _enqueue_resume_requirement(request_id=str(outcome.request.id))
    return response_body
