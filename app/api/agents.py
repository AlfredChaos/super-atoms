"""Agent configuration and skill binding APIs (docs/api/04)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.api.schemas_agents import (
    AgentListResponse,
    AgentOut,
    AgentPatchRequest,
    AgentSkillsPutRequest,
    AgentSkillsPutResponse,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.agents import (
    agent_dict,
    get_agent_or_404,
    set_agent_skills,
    update_agent_config,
)
from app.domain.conversations import project_agents
from app.domain.serialize import sort_team_agents

router = APIRouter(tags=["agents"])

READONLY_AGENT_FIELDS = (
    "key",
    "name",
    "role",
    "description",
    "avatar",
    "tools_whitelist",
    "revision",
    "skills",
    "tool_grants",
    "project_id",
    "is_template",
    "template_key",
    "owner_token_hash",
    "created_at",
    "updated_at",
)


@router.get(
    "/api/projects/{project_id}/agents",
    response_model=AgentListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List project agents in Milo/Nova/Pip/Scout order",
)
def list_project_agents(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    # Default projects bootstrapped by S1-01 heal here once (same helper as chat).
    agents = sort_team_agents(project_agents(session, project.id))
    session.commit()
    return {
        "items": [
            agent_dict(session, agent, owner_token_hash, include_tool_grants=False)
            for agent in agents
        ]
    }


@router.get(
    "/api/agents/{agent_id}",
    response_model=AgentOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get full agent configuration including skills and tool grants",
)
def get_agent(
    agent_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    agent = get_agent_or_404(session, owner_token_hash, agent_id)
    return agent_dict(session, agent, owner_token_hash)


@router.patch(
    "/api/agents/{agent_id}",
    response_model=AgentOut,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update agent instructions/model_config (read-only fields rejected)",
)
def patch_agent(
    agent_id: str,
    payload: AgentPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    agent = get_agent_or_404(session, owner_token_hash, agent_id)
    fields = set(payload.model_fields_set)
    if "api_key" in fields:
        raise AppError(
            "invalid_api_key_ref",
            "api_key is not accepted; provide only a secret reference via api_key_ref",
            status_code=422,
        )
    readonly = [name for name in READONLY_AGENT_FIELDS if name in fields]
    if readonly:
        raise AppError(
            "readonly_field",
            f"Fields are read-only: {', '.join(readonly)}",
            status_code=422,
            details={"fields": readonly},
        )
    update_agent_config(
        session,
        agent,
        owner_token_hash,
        instructions_provided="instructions" in fields,
        instructions=payload.instructions,
        model_config_provided="agent_model_config" in fields,
        model_config=payload.agent_model_config,
        soul_provided="soul" in fields,
        soul=payload.soul,
    )
    session.commit()
    return agent_dict(session, agent, owner_token_hash)


@router.put(
    "/api/agents/{agent_id}/skills",
    response_model=AgentSkillsPutResponse,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Replace an agent's bound installed skills (max 20)",
)
def put_agent_skills(
    agent_id: str,
    payload: AgentSkillsPutRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    agent = get_agent_or_404(session, owner_token_hash, agent_id)
    items = set_agent_skills(
        session, agent, owner_token_hash, payload.skill_ids
    )
    session.commit()
    return {"items": items, "revision": int(agent.revision)}
