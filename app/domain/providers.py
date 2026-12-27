"""System default Provider seed and system agent template seed (ADR-0006/0016)."""

from __future__ import annotations

import uuid
from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import session_scope
from app.domain.models import AgentDefinition, ProviderConfig
from app.domain.templates import AGENT_TEMPLATES

# Stable IDs make repeated seeds/readiness output deterministic.
SYSTEM_DEFAULT_LLM_ID = uuid.uuid5(uuid.NAMESPACE_URL, "super-atoms:system:llm:default")
TEMPLATE_ID_NAMESPACE = "super-atoms:agent-template:"

SYSTEM_LLM_CAPABILITIES: dict[str, bool] = {
    "tool_calling": True,
    "structured_output": True,
    "streaming": True,
    "vision": False,
}

_ADAPTER_LABELS = {
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "openai_like": "OpenAI-compatible",
    "anthropic": "Anthropic",
    "google": "Google",
    "gemini": "Gemini",
    "groq": "Groq",
    "mistral": "Mistral",
    "openrouter": "OpenRouter",
}


def has_system_llm_key(settings: Settings) -> bool:
    secret = settings.system_llm_api_key
    if secret is None:
        return False
    return bool(secret.get_secret_value().strip())


def template_id(key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{TEMPLATE_ID_NAMESPACE}{key}")


def label_for_adapter(adapter: str) -> str:
    return _ADAPTER_LABELS.get(adapter, adapter.replace("_", " ").title())


def find_system_default_llm(session: Session) -> ProviderConfig | None:
    return session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.scope == "system",
            ProviderConfig.kind == "llm",
            ProviderConfig.is_default.is_(True),
            ProviderConfig.enabled.is_(True),
        )
    )


def system_provider_configured(session: Session, settings: Settings) -> ProviderConfig | None:
    """Return the enabled system default LLM row only when the env key is present."""
    if not has_system_llm_key(settings):
        return None
    return find_system_default_llm(session)


def seed_system_provider(session: Session, settings: Settings) -> ProviderConfig | None:
    """Upsert the system default LLM provider from ``SYSTEM_LLM_*`` env.

    Only ``api_key_ref`` (the Secret name) is stored; the plaintext key never
    reaches the database or logs. When ``SYSTEM_LLM_API_KEY`` is missing/empty
    nothing is created.
    """
    if not has_system_llm_key(settings):
        return None

    provider = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.scope == "system",
            ProviderConfig.kind == "llm",
            ProviderConfig.is_default.is_(True),
        )
    )
    if provider is None:
        provider = ProviderConfig(
            id=SYSTEM_DEFAULT_LLM_ID,
            kind="llm",
            scope="system",
            owner_token_hash=None,
            adapter=settings.system_llm_adapter,
            label=label_for_adapter(settings.system_llm_adapter),
            base_url=settings.system_llm_base_url,
            api_key_ref=settings.system_llm_api_key_ref,
            default_model=settings.system_llm_model,
            params={},
            capabilities=dict(SYSTEM_LLM_CAPABILITIES),
            enabled=True,
            is_default=True,
            read_only=True,
        )
        session.add(provider)
    else:
        provider.owner_token_hash = None
        provider.adapter = settings.system_llm_adapter
        provider.label = label_for_adapter(settings.system_llm_adapter)
        provider.base_url = settings.system_llm_base_url
        provider.api_key_ref = settings.system_llm_api_key_ref
        provider.default_model = settings.system_llm_model
        provider.params = provider.params if isinstance(provider.params, dict) else {}
        provider.capabilities = dict(SYSTEM_LLM_CAPABILITIES)
        provider.enabled = True
        provider.is_default = True
        provider.read_only = True
    session.flush()
    return provider


def seed_agent_templates(session: Session) -> int:
    """Upsert the four read-only system templates (Milo/Nova/Pip/Scout)."""
    count = 0
    for tpl in AGENT_TEMPLATES:
        existing = session.scalar(
            select(AgentDefinition).where(
                AgentDefinition.is_template.is_(True),
                AgentDefinition.template_key == tpl["key"],
            )
        )
        values: dict[str, Any] = {
            "project_id": None,
            "owner_token_hash": None,
            "is_template": True,
            "template_key": tpl["key"],
            "key": tpl["key"],
            "name": tpl["name"],
            "role": tpl["role"],
            "description": tpl["description"],
            "avatar": tpl["avatar"],
            "instructions": tpl["instructions"],
            "model_config": deepcopy(tpl["model_config"]),
            "tools_whitelist": list(tpl["tools_whitelist"]),
            "triggers": list(tpl["triggers"]),
            "revision": int(tpl["revision"]),
        }
        if existing is None:
            session.add(AgentDefinition(id=template_id(tpl["key"]), **values))
        else:
            for field, value in values.items():
                setattr(existing, field, value)
        count += 1
    session.flush()
    return count


def seed_system_defaults(settings: Settings | None = None) -> dict[str, Any]:
    """Idempotent seed used by ``app.db setup`` and app startup."""
    active = settings or get_settings()
    with session_scope(active) as session:
        provider = seed_system_provider(session, active)
        templates = seed_agent_templates(session)
    return {
        "system_provider": provider is not None,
        "agent_templates": templates,
    }
