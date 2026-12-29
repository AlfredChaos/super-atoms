"""Project agent configuration helpers (docs/api/04, ADR-0008/0012)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event, now_utc
from app.domain.models import (
    AgentDefinition,
    AgentSkillBinding,
    AgentToolGrant,
    OwnerSkill,
    ProviderConfig,
)
from app.domain.providers import compute_effective_model, find_visible_provider
from app.domain.serialize import iso

MAX_INSTRUCTIONS_CHARS = 32_000
MAX_SOUL_CHARS = 4_000
MAX_MODEL_PARAMS_BYTES = 4 * 1024
MAX_AGENT_SKILLS = 20
_SECRET_PARAM_KEYS = frozenset(
    {"api_key", "apikey", "api-key", "authorization", "secret", "password"}
)


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return None


def get_agent_or_404(
    session: Session, owner_token_hash: str, agent_id: str
) -> AgentDefinition:
    parsed = _parse_uuid(agent_id)
    if parsed is None:
        raise AppError("agent_not_found", "Agent not found", status_code=404)
    agent = session.scalar(
        select(AgentDefinition).where(
            AgentDefinition.id == parsed,
            AgentDefinition.is_template.is_(False),
            AgentDefinition.owner_token_hash == owner_token_hash,
        )
    )
    if agent is None:
        raise AppError("agent_not_found", "Agent not found", status_code=404)
    return agent


def agent_skills(
    session: Session, agent_definition_id: Any, owner_token_hash: str
) -> list[dict[str, Any]]:
    rows = list(
        session.scalars(
            select(OwnerSkill)
            .join(
                AgentSkillBinding,
                AgentSkillBinding.owner_skill_id == OwnerSkill.id,
            )
            .where(
                AgentSkillBinding.agent_definition_id == agent_definition_id,
                OwnerSkill.owner_token_hash == owner_token_hash,
            )
            .order_by(OwnerSkill.slug.asc(), OwnerSkill.id.asc())
        ).all()
    )
    return [
        {
            "owner_skill_id": str(row.id),
            "slug": row.slug,
            "name": row.name,
        }
        for row in rows
    ]


def agent_tool_grants(session: Session, agent_definition_id: Any) -> list[dict[str, Any]]:
    rows = list(
        session.scalars(
            select(AgentToolGrant)
            .where(AgentToolGrant.agent_definition_id == agent_definition_id)
            .order_by(AgentToolGrant.created_at.asc(), AgentToolGrant.id.asc())
        ).all()
    )
    return [
        {
            "id": str(row.id),
            "agent_definition_id": str(row.agent_definition_id),
            "kind": row.kind,
            "connector_account_id": (
                str(row.connector_account_id) if row.connector_account_id else None
            ),
            "provider_config_id": (
                str(row.provider_config_id) if row.provider_config_id else None
            ),
            "toolkit": row.toolkit,
            "tools": list(row.tools or []),
            "write_policy": row.write_policy,
            "enabled": bool(row.enabled),
        }
        for row in rows
    ]


def _model_config_dict(agent: AgentDefinition) -> dict[str, Any]:
    config = agent.model_config if isinstance(agent.model_config, dict) else {}
    params = config.get("params") if isinstance(config.get("params"), dict) else {}
    return {
        "provider_config_id": config.get("provider_config_id") or None,
        "model": config.get("model") or None,
        "params": dict(params),
    }


def agent_dict(
    session: Session,
    agent: AgentDefinition,
    owner_token_hash: str,
    *,
    include_tool_grants: bool = True,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(agent.id),
        "project_id": str(agent.project_id) if agent.project_id else None,
        "key": agent.key,
        "name": agent.name,
        "role": agent.role,
        "description": agent.description,
        "avatar": agent.avatar,
        "instructions": agent.instructions,
        "soul": str(getattr(agent, "soul", "") or ""),
        "model_config": _model_config_dict(agent),
        "effective_model": compute_effective_model(
            session, owner_token_hash, agent.model_config
        ),
        "tools_whitelist": list(agent.tools_whitelist or []),
        "revision": int(agent.revision),
        "skills": agent_skills(session, agent.id, owner_token_hash),
        "created_at": iso(agent.created_at),
        "updated_at": iso(agent.updated_at),
    }
    if include_tool_grants:
        data["tool_grants"] = agent_tool_grants(session, agent.id)
    return data


def _invalid_agent(field: str, message: str, **details: Any) -> AppError:
    return AppError(
        "invalid_agent",
        message,
        status_code=422,
        details={"field": field, **details},
    )


def validate_agent_instructions(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _invalid_agent("instructions", "instructions must be a non-empty string")
    if len(value) > MAX_INSTRUCTIONS_CHARS:
        raise _invalid_agent(
            "instructions",
            f"instructions must be at most {MAX_INSTRUCTIONS_CHARS} characters",
            max_chars=MAX_INSTRUCTIONS_CHARS,
        )
    return value


def validate_agent_soul(value: Any) -> str:
    if not isinstance(value, str):
        raise _invalid_agent("soul", "soul must be a string")
    if len(value) > MAX_SOUL_CHARS:
        raise _invalid_agent(
            "soul",
            f"soul must be at most {MAX_SOUL_CHARS} characters",
            max_chars=MAX_SOUL_CHARS,
        )
    return value


def _contains_secret_keys(value: Any) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).strip().lower()
            if normalized in _SECRET_PARAM_KEYS or "api_key" in normalized:
                return True
            if _contains_secret_keys(item):
                return True
    elif isinstance(value, list):
        return any(_contains_secret_keys(item) for item in value)
    return False


def validate_agent_model_config(
    session: Session, owner_token_hash: str, value: Any
) -> dict[str, Any]:
    if value is None:
        return {"provider_config_id": None, "model": None, "params": {}}
    if not isinstance(value, dict):
        raise _invalid_agent("model_config", "model_config must be an object")
    unknown = sorted(set(value) - {"provider_config_id", "model", "params"})
    if unknown:
        raise _invalid_agent(
            "model_config",
            "model_config accepts only provider_config_id, model and params",
            fields=unknown,
        )

    provider_id: str | None = None
    raw_provider_id = value.get("provider_config_id")
    if raw_provider_id not in (None, ""):
        if not isinstance(raw_provider_id, str):
            raise _invalid_agent(
                "model_config.provider_config_id",
                "provider_config_id must be a provider id string",
            )
        parsed = _parse_uuid(raw_provider_id)
        provider: ProviderConfig | None = None
        if parsed is not None:
            provider = find_visible_provider(session, owner_token_hash, raw_provider_id)
        if provider is None:
            raise _invalid_agent(
                "model_config.provider_config_id",
                "Provider config was not found for this owner",
                reason="provider_not_found",
            )
        if provider.kind != "llm":
            raise _invalid_agent(
                "model_config.provider_config_id",
                "Only llm providers can be selected for an agent",
                reason="provider_kind_invalid",
            )
        if not provider.enabled:
            raise _invalid_agent(
                "model_config.provider_config_id",
                "Provider config is disabled",
                reason="provider_disabled",
            )
        provider_id = str(provider.id)

    model: str | None = None
    raw_model = value.get("model")
    if raw_model not in (None, ""):
        if not isinstance(raw_model, str):
            raise _invalid_agent("model_config.model", "model must be a string")
        trimmed_model = raw_model.strip()
        if not trimmed_model:
            raise _invalid_agent("model_config.model", "model must not be blank")
        if len(trimmed_model) > 200:
            raise _invalid_agent(
                "model_config.model", "model must be at most 200 characters"
            )
        model = trimmed_model

    params = value.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise _invalid_agent("model_config.params", "params must be an object")
    if _contains_secret_keys(params):
        raise _invalid_agent(
            "model_config.params",
            "params must not contain API keys or secrets",
        )
    try:
        serialized = json.dumps(params, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise _invalid_agent(
            "model_config.params", "params must be JSON serializable"
        ) from exc
    if len(serialized.encode("utf-8")) > MAX_MODEL_PARAMS_BYTES:
        raise _invalid_agent(
            "model_config.params",
            "params exceeds the 4KB limit",
            max_bytes=MAX_MODEL_PARAMS_BYTES,
        )
    return {
        "provider_config_id": provider_id,
        "model": model,
        "params": dict(params),
    }


def _append_agent_updated(
    session: Session, agent: AgentDefinition, changed: list[str]
) -> None:
    if agent.project_id is None:
        return
    append_event(
        session,
        agent.project_id,
        "agent.updated",
        data={
            "agent_id": str(agent.id),
            "revision": int(agent.revision),
            "changed": changed,
        },
    )


def update_agent_config(
    session: Session,
    agent: AgentDefinition,
    owner_token_hash: str,
    *,
    instructions_provided: bool,
    instructions: Any,
    model_config_provided: bool,
    model_config: Any,
    soul_provided: bool = False,
    soul: Any = None,
) -> list[str]:
    changed: list[str] = []
    new_instructions: str | None = None
    new_model_config: dict[str, Any] | None = None
    new_soul: str | None = None
    if instructions_provided:
        new_instructions = validate_agent_instructions(instructions)
    if model_config_provided:
        new_model_config = validate_agent_model_config(session, owner_token_hash, model_config)
    if soul_provided:
        new_soul = validate_agent_soul(soul)
    if not instructions_provided and not model_config_provided and not soul_provided:
        raise AppError(
            "invalid_agent",
            "At least one of instructions, model_config or soul is required",
            status_code=422,
        )
    if new_instructions is not None:
        agent.instructions = new_instructions
        changed.append("instructions")
    if new_model_config is not None:
        agent.model_config = new_model_config
        changed.append("model_config")
    if new_soul is not None:
        agent.soul = new_soul
        changed.append("soul")
    agent.revision = int(agent.revision) + 1
    agent.updated_at = now_utc()
    session.flush()
    _append_agent_updated(session, agent, changed)
    session.flush()
    return changed


def set_agent_skills(
    session: Session,
    agent: AgentDefinition,
    owner_token_hash: str,
    skill_ids: Any,
) -> list[dict[str, Any]]:
    if not isinstance(skill_ids, list):
        raise AppError(
            "validation_error",
            "skill_ids must be a list",
            status_code=422,
            details={"field": "skill_ids"},
        )
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in skill_ids:
        if not isinstance(raw, str) or not raw.strip():
            raise AppError(
                "validation_error",
                "skill_ids entries must be non-empty strings",
                status_code=422,
                details={"field": "skill_ids"},
            )
        candidate = raw.strip()
        if candidate not in seen:
            seen.add(candidate)
            deduped.append(candidate)
    if len(deduped) > MAX_AGENT_SKILLS:
        raise AppError(
            "validation_error",
            f"An agent can bind at most {MAX_AGENT_SKILLS} skills",
            status_code=422,
            details={"field": "skill_ids", "max": MAX_AGENT_SKILLS},
        )

    resolved: list[OwnerSkill] = []
    for raw_id in deduped:
        parsed = _parse_uuid(raw_id)
        row = None
        if parsed is not None:
            row = session.scalar(
                select(OwnerSkill).where(
                    OwnerSkill.id == parsed,
                    OwnerSkill.owner_token_hash == owner_token_hash,
                )
            )
        if row is None:
            raise AppError(
                "skill_not_installed",
                "Skill is not installed for this owner",
                status_code=422,
                details={"field": "skill_ids"},
            )
        resolved.append(row)

    session.execute(
        delete(AgentSkillBinding).where(
            AgentSkillBinding.agent_definition_id == agent.id
        )
    )
    session.flush()
    for row in resolved:
        session.add(
            AgentSkillBinding(
                agent_definition_id=agent.id,
                owner_skill_id=row.id,
            )
        )
    agent.revision = int(agent.revision) + 1
    agent.updated_at = now_utc()
    session.flush()
    _append_agent_updated(session, agent, ["skills"])
    session.flush()
    resolved.sort(key=lambda row: (row.slug, str(row.id)))
    return [
        {
            "owner_skill_id": str(row.id),
            "slug": row.slug,
            "name": row.name,
        }
        for row in resolved
    ]
