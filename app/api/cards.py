"""Card list/detail/actions endpoints (docs/api/03 §4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_card_or_404, get_owner_token_hash, get_project_or_404
from app.api.schemas import (
    CardActionRequest,
    CardListResponse,
    CardOut,
    ErrorEnvelope,
)
from app.core.db import get_db
from app.domain.cards import act_on_card, list_cards
from app.domain.serialize import card_dict

router = APIRouter(tags=["cards"])


def _enqueue_retry_card_action(
    *, card_id: str, retry_target: str, project_id: str
) -> None:
    from app.worker.tasks import enqueue_retry_card_action

    enqueue_retry_card_action(
        card_id=card_id,
        retry_target=retry_target,
        project_id=project_id,
    )


@router.get(
    "/api/projects/{project_id}/cards",
    response_model=CardListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List project cards (newest first)",
)
def list_project_cards(
    project_id: str,
    state: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    conversation_id: str | None = Query(default=None),
    ticket_id: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = list_cards(
        session,
        project.id,
        state=state,
        kind=kind,
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        limit=limit,
        cursor=cursor,
    )
    return {"items": [card_dict(card) for card in items], "next_cursor": next_cursor}


@router.get(
    "/api/cards/{card_id}",
    response_model=CardOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get a card",
)
def get_card(
    card_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    card = get_card_or_404(session, owner_token_hash, card_id)
    return card_dict(card)


@router.post(
    "/api/cards/{card_id}/actions",
    response_model=CardOut,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Apply a non-request action (dismiss/retry) to a card",
)
def post_card_action(
    card_id: str,
    payload: CardActionRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    card = get_card_or_404(session, owner_token_hash, card_id)
    outcome = act_on_card(
        session,
        card.id,
        action=payload.action,
        payload=payload.payload,
    )
    session.commit()
    if outcome.retry is not None:
        retry_card_id, retry_target, project_id = outcome.retry
        _enqueue_retry_card_action(
            card_id=retry_card_id,
            retry_target=retry_target,
            project_id=project_id,
        )
    return card_dict(outcome.card)
