"""Per-agent tool grants endpoints (docs/api/04 §3, ADR-0008)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash
from app.api.schemas import ErrorEnvelope
from app.api.schemas_connectors import ToolGrantsPutRequest
from app.core.db import get_db
from app.domain.connectors import list_tool_grants, replace_tool_grants

router = APIRouter(tags=["tool-grants"])

_RESPONSES = {
    401: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
}


@router.get(
    "/api/agents/{agent_id}/tool-grants",
    responses=_RESPONSES,
    summary="List an agent's connector/media tool grants",
)
def get_agent_tool_grants(
    agent_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    return list_tool_grants(session, owner_token_hash, agent_id)


@router.put(
    "/api/agents/{agent_id}/tool-grants",
    responses=_RESPONSES,
    summary="Replace an agent's tool grants (default-deny, revision++)",
)
def put_agent_tool_grants(
    agent_id: str,
    payload: ToolGrantsPutRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    result = replace_tool_grants(session, owner_token_hash, agent_id, payload.grants)
    session.commit()
    return result
