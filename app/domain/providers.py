"""System default Provider seed and system agent template seed (ADR-0006/0016)."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import uuid
from copy import deepcopy
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import session_scope
from app.core.errors import AppError
from app.domain.events import now_utc
from app.domain.models import AgentDefinition, AgentToolGrant, ProviderConfig
from app.domain.serialize import iso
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

    extra_headers = settings.system_llm_extra_headers
    provider = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.scope == "system",
            ProviderConfig.kind == "llm",
            ProviderConfig.is_default.is_(True),
        )
    )
    if provider is None:
        params: dict[str, Any] = {}
        if extra_headers:
            params["extra_headers"] = dict(extra_headers)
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
            params=params,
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
        params = dict(provider.params) if isinstance(provider.params, dict) else {}
        if extra_headers:
            params["extra_headers"] = dict(extra_headers)
        else:
            params.pop("extra_headers", None)
        provider.params = params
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


# ---------------------------------------------------------------------------
# Provider Registry API helpers (W2-05, docs/api/07, ADR-0006)
# ---------------------------------------------------------------------------

SUPPORTED_LLM_ADAPTERS: tuple[str, ...] = (
    "deepseek",
    "openrouter",
    "openai",
    "anthropic",
    "google",
    "gemini",
    "groq",
    "mistral",
    "ollama",
    "openai_like",
)
SUPPORTED_MEDIA_ADAPTERS: tuple[str, ...] = ("mock",)
DEFAULT_MEDIA_CAPABILITIES: dict[str, bool] = {"image": True, "video": True}
BASE_SECRET_REFS: tuple[str, ...] = (
    "SYSTEM_LLM_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "MISTRAL_API_KEY",
)
_BLOCKED_OWNER_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)
_BLOCKED_OWNER_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
_SECRET_PARAM_KEYS = frozenset(
    {"api_key", "apikey", "api-key", "authorization", "secret", "password"}
)
_CAPABILITY_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_PARAMS_BYTES = 4 * 1024
MAX_CAPABILITIES = 16


def _provider_validation_error(
    field: str, message: str, *, code: str = "validation_error", **details: Any
) -> AppError:
    return AppError(
        code,
        message,
        status_code=422,
        details={"field": field, **details},
    )


def _secret_ref_configured(ref: str, settings: Settings) -> bool:
    if ref == settings.system_llm_api_key_ref and has_system_llm_key(settings):
        return True
    value = os.environ.get(ref, "")
    return bool(value and value.strip())


def allowed_secret_ref_names(
    settings: Settings | None = None, *, scope: str = "owner"
) -> list[str]:
    """Secret reference names an owner/system provider may use.

    Owner scope never exposes operator/system secrets: the configured system
    ref, ``SYSTEM_LLM_API_KEY``, and any ``BASE_SECRET_REFS`` entry currently
    provided by the process environment are excluded. System seed rows keep
    operating on the full operator allowlist.
    """
    active = settings or get_settings()
    system_ref = (active.system_llm_api_key_ref or "").strip()
    candidates: list[str] = []
    if system_ref:
        candidates.append(system_ref)
    for ref in BASE_SECRET_REFS:
        if ref not in candidates:
            candidates.append(ref)
    if scope == "system":
        return candidates
    if scope != "owner":
        raise ValueError(f"unsupported secret scope: {scope!r}")
    owner_names: list[str] = []
    for ref in candidates:
        if ref == system_ref or ref == "SYSTEM_LLM_API_KEY":
            continue
        if _secret_ref_configured(ref, active):
            continue
        owner_names.append(ref)
    return owner_names


def owner_secret_ref_allowed(ref: str, settings: Settings | None = None) -> bool:
    """Runtime guard: owner providers may never resolve operator env secrets."""
    if not ref:
        return False
    if settings is None:
        try:
            settings = get_settings()
        except Exception:
            return False
    system_ref = (settings.system_llm_api_key_ref or "").strip()
    if ref == system_ref or ref in BASE_SECRET_REFS:
        return False
    return ref in allowed_secret_ref_names(settings, scope="owner")


def secret_ref_items(
    settings: Settings | None = None, *, scope: str = "owner"
) -> list[dict[str, Any]]:
    active = settings or get_settings()
    return [
        {
            "ref": ref,
            "configured": _secret_ref_configured(ref, active),
            "kind": "llm",
        }
        for ref in allowed_secret_ref_names(active, scope=scope)
    ]


def validate_api_key_ref(value: Any, *, scope: str = "owner") -> str:
    if not isinstance(value, str) or not value.strip():
        raise _provider_validation_error("api_key_ref", "api_key_ref is required")
    ref = value.strip()
    if ref not in allowed_secret_ref_names(scope=scope):
        # Never echo the offending value: it might be a pasted plaintext secret.
        raise AppError(
            "invalid_api_key_ref",
            "api_key_ref must reference a Secret name returned by /api/providers/secret-refs",
            status_code=422,
            details={"field": "api_key_ref"},
        )
    return ref


def _contains_secret_params(value: Any) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).strip().lower()
            if normalized in _SECRET_PARAM_KEYS or "api_key" in normalized:
                return True
            if _contains_secret_params(item):
                return True
    elif isinstance(value, list):
        return any(_contains_secret_params(item) for item in value)
    return False


def validate_params(value: Any, *, field: str = "params") -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _provider_validation_error(field, f"{field} must be an object")
    if _contains_secret_params(value):
        raise _provider_validation_error(
            field, f"{field} must not contain API keys or secrets; use api_key_ref"
        )
    try:
        serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise _provider_validation_error(field, f"{field} must be JSON serializable") from exc
    if len(serialized.encode("utf-8")) > MAX_PARAMS_BYTES:
        raise _provider_validation_error(
            field, f"{field} exceeds the 4KB limit", max_bytes=MAX_PARAMS_BYTES
        )
    return dict(value)


def _ip_is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return bool(
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
        and not getattr(address, "is_site_local", False)
    )


def _invalid_base_url(field: str, message: str) -> AppError:
    return _provider_validation_error(field, message, code="invalid_base_url")


def _validate_owner_base_url_target(parsed: Any, field: str) -> None:
    raw_host = (parsed.hostname or "").strip()
    if not raw_host:
        raise _invalid_base_url(field, f"{field} must be a valid http(s) URL")
    if "%" in raw_host:
        raise _invalid_base_url(field, f"{field} host is not allowed")
    host = raw_host.rstrip(".").lower()
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_is_public(literal):
            raise _invalid_base_url(field, f"{field} must not target a private or reserved address")
        return
    if host in _BLOCKED_OWNER_HOSTNAMES or host.endswith(_BLOCKED_OWNER_HOST_SUFFIXES):
        raise _invalid_base_url(field, f"{field} host is not allowed for owner providers")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise _invalid_base_url(field, f"{field} contains an invalid port") from exc
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        # Unresolvable hosts cannot be connected to; allow creation but the
        # runtime re-validates before any outbound request.
        return
    for info in addresses:
        raw_addr = str(info[4][0]).split("%", 1)[0]
        try:
            address = ipaddress.ip_address(raw_addr)
        except ValueError:
            continue
        if not _ip_is_public(address):
            raise _invalid_base_url(
                field, f"{field} must not resolve to a private or reserved address"
            )


def validate_base_url(
    value: Any, *, required: bool, field: str = "base_url", scope: str = "owner"
) -> str | None:
    if value is None:
        if required:
            raise _invalid_base_url(field, "openai_like providers require base_url")
        return None
    if not isinstance(value, str):
        raise _invalid_base_url(field, f"{field} must be a string")
    trimmed = value.strip()
    if not trimmed:
        if required:
            raise _invalid_base_url(field, "openai_like providers require base_url")
        return None
    if len(trimmed) > 500:
        raise _invalid_base_url(field, f"{field} exceeds 500 characters")
    parsed = urlsplit(trimmed)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise _invalid_base_url(field, f"{field} must be a valid http(s) URL")
    if parsed.username or parsed.password:
        raise _invalid_base_url(field, f"{field} must not contain credentials")
    if parsed.scheme == "http" and parsed.hostname.lower() not in _LOCAL_HOSTS:
        raise _invalid_base_url(
            field, f"{field} must use https (http is only allowed for localhost)"
        )
    if scope == "owner":
        _validate_owner_base_url_target(parsed, field)
    return trimmed


def validate_capabilities(
    value: Any,
    *,
    kind: str,
) -> dict[str, bool]:
    if value is None:
        if kind == "media":
            return dict(DEFAULT_MEDIA_CAPABILITIES)
        return dict(SYSTEM_LLM_CAPABILITIES)
    if not isinstance(value, dict):
        raise _provider_validation_error("capabilities", "capabilities must be an object")
    if len(value) > MAX_CAPABILITIES:
        raise _provider_validation_error(
            "capabilities", f"capabilities exceed {MAX_CAPABILITIES} entries"
        )
    normalized: dict[str, bool] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not _CAPABILITY_KEY_RE.fullmatch(key):
            raise _provider_validation_error(
                "capabilities", "capabilities keys must match ^[a-z][a-z0-9_]*$"
            )
        if not isinstance(item, bool):
            raise _provider_validation_error(
                "capabilities", f"capability {key} must be a boolean"
            )
        normalized[key] = item
    if kind == "llm":
        for required in ("tool_calling", "structured_output"):
            if required not in normalized:
                raise _provider_validation_error(
                    "capabilities", f"capabilities must explicitly declare {required}"
                )
    return normalized


def validate_provider_fields(
    *,
    kind: Any,
    adapter: Any,
    label: Any,
    base_url: Any,
    api_key_ref: Any,
    default_model: Any,
    params: Any,
    capabilities: Any,
    enabled: Any,
    scope: str = "owner",
) -> dict[str, Any]:
    if kind not in ("llm", "media"):
        raise _provider_validation_error("kind", "kind must be llm or media")
    if not isinstance(adapter, str) or not adapter.strip():
        raise _provider_validation_error("adapter", "adapter is required")
    adapter_name = adapter.strip()
    supported = SUPPORTED_LLM_ADAPTERS if kind == "llm" else SUPPORTED_MEDIA_ADAPTERS
    if adapter_name not in supported:
        raise _provider_validation_error(
            "adapter",
            f"adapter must be one of: {', '.join(supported)}",
        )
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80:
        raise _provider_validation_error("label", "label must be 1-80 characters")
    if not isinstance(default_model, str) or not 1 <= len(default_model.strip()) <= 200:
        raise _provider_validation_error(
            "default_model", "default_model must be 1-200 characters"
        )
    normalized_base_url = validate_base_url(
        base_url,
        required=(kind == "llm" and adapter_name == "openai_like"),
        scope=scope,
    )
    if kind == "media" and adapter_name == "mock" and (
        api_key_ref is None or (isinstance(api_key_ref, str) and not api_key_ref.strip())
    ):
        # The mock media adapter never calls a provider secret; allow an
        # omitted/empty reference (W2-N1). Real adapters still require one.
        normalized_ref = ""
    else:
        normalized_ref = validate_api_key_ref(api_key_ref, scope=scope)
    normalized_params = validate_params(params)
    normalized_capabilities = validate_capabilities(capabilities, kind=kind)
    if not isinstance(enabled, bool):
        raise _provider_validation_error("enabled", "enabled must be a boolean")
    return {
        "kind": kind,
        "adapter": adapter_name,
        "label": label.strip(),
        "base_url": normalized_base_url,
        "api_key_ref": normalized_ref,
        "default_model": default_model.strip(),
        "params": normalized_params,
        "capabilities": normalized_capabilities,
        "enabled": enabled,
    }


def provider_dict(provider: ProviderConfig) -> dict[str, Any]:
    return {
        "id": str(provider.id),
        "kind": provider.kind,
        "scope": provider.scope,
        "is_default": bool(provider.is_default),
        "adapter": provider.adapter,
        "label": provider.label,
        "base_url": provider.base_url,
        "api_key_ref": provider.api_key_ref,
        "default_model": provider.default_model,
        "params": dict(provider.params or {}),
        "capabilities": dict(provider.capabilities or {}),
        "enabled": bool(provider.enabled),
        "read_only": bool(provider.read_only),
        "created_at": iso(provider.created_at),
        "updated_at": iso(provider.updated_at),
    }


def find_visible_provider(
    session: Session, owner_token_hash: str, provider_id: Any
) -> ProviderConfig | None:
    if not isinstance(provider_id, str):
        provider_id = str(provider_id)
    try:
        parsed = uuid.UUID(provider_id)
    except (ValueError, AttributeError, TypeError):
        return None
    row = session.get(ProviderConfig, parsed)
    if row is None:
        return None
    if row.scope == "system":
        return row
    if row.scope == "owner" and row.owner_token_hash == owner_token_hash:
        return row
    return None


def get_visible_provider_or_404(
    session: Session, owner_token_hash: str, provider_id: Any
) -> ProviderConfig:
    row = find_visible_provider(session, owner_token_hash, provider_id)
    if row is None:
        raise AppError("provider_not_found", "Provider not found", status_code=404)
    return row


def require_owner_provider(provider: ProviderConfig) -> ProviderConfig:
    if provider.scope == "system" or provider.read_only:
        raise AppError(
            "system_provider_read_only",
            "System providers are read-only",
            status_code=403,
        )
    return provider


def list_providers(session: Session, owner_token_hash: str, kind: str) -> list[ProviderConfig]:
    if kind not in ("llm", "media"):
        raise _provider_validation_error("kind", "kind must be llm or media")
    rows = list(
        session.scalars(
            select(ProviderConfig)
            .where(
                ProviderConfig.kind == kind,
                or_(
                    ProviderConfig.scope == "system",
                    and_(
                        ProviderConfig.scope == "owner",
                        ProviderConfig.owner_token_hash == owner_token_hash,
                    ),
                ),
            )
            .order_by(
                case((ProviderConfig.scope == "system", 0), else_=1),
                ProviderConfig.created_at.asc(),
                ProviderConfig.id.asc(),
            )
        ).all()
    )
    return rows


def provider_list_payload(
    session: Session, owner_token_hash: str, kind: str
) -> dict[str, Any]:
    rows = list_providers(session, owner_token_hash, kind)
    system_default = next(
        (row for row in rows if row.scope == "system" and row.is_default), None
    )
    owner_default = next(
        (
            row
            for row in rows
            if row.scope == "owner"
            and row.owner_token_hash == owner_token_hash
            and row.is_default
        ),
        None,
    )
    return {
        "kind": kind,
        "items": [provider_dict(row) for row in rows],
        "system_default_provider_id": (
            str(system_default.id) if system_default is not None else None
        ),
        "owner_default_provider_id": (
            str(owner_default.id) if owner_default is not None else None
        ),
    }


def create_owner_provider(
    session: Session,
    owner_token_hash: str,
    fields: dict[str, Any],
) -> ProviderConfig:
    now = now_utc()
    provider = ProviderConfig(
        scope="owner",
        owner_token_hash=owner_token_hash,
        is_default=False,
        read_only=False,
        created_at=now,
        updated_at=now,
        **fields,
    )
    session.add(provider)
    session.flush()
    return provider


def update_owner_provider(
    session: Session, provider: ProviderConfig, fields: dict[str, Any]
) -> ProviderConfig:
    require_owner_provider(provider)
    for name in (
        "label",
        "base_url",
        "api_key_ref",
        "default_model",
        "params",
        "capabilities",
        "enabled",
    ):
        setattr(provider, name, fields[name])
    provider.updated_at = now_utc()
    session.flush()
    return provider


def provider_usage_reasons(
    session: Session, owner_token_hash: str, provider_id: uuid.UUID
) -> list[str]:
    reasons: list[str] = []
    provider = session.get(ProviderConfig, provider_id)
    if provider is not None and provider.scope == "owner" and provider.is_default:
        reasons.append("owner_default")
    agents = list(
        session.scalars(
            select(AgentDefinition).where(
                AgentDefinition.owner_token_hash == owner_token_hash,
                AgentDefinition.is_template.is_(False),
            )
        ).all()
    )
    target = str(provider_id)
    for agent in agents:
        config = agent.model_config if isinstance(agent.model_config, dict) else {}
        if str(config.get("provider_config_id") or "") == target:
            reasons.append("agent_model_config")
            break
    grant = session.scalar(
        select(AgentToolGrant.id)
        .join(AgentDefinition, AgentDefinition.id == AgentToolGrant.agent_definition_id)
        .where(
            AgentToolGrant.provider_config_id == provider_id,
            AgentDefinition.owner_token_hash == owner_token_hash,
        )
        .limit(1)
    )
    if grant is not None:
        reasons.append("agent_tool_grants")
    return reasons


def delete_provider(
    session: Session, owner_token_hash: str, provider: ProviderConfig
) -> None:
    require_owner_provider(provider)
    reasons = provider_usage_reasons(session, owner_token_hash, provider.id)
    if reasons:
        raise AppError(
            "provider_in_use",
            "Provider is still referenced and cannot be deleted",
            status_code=409,
            details={"reasons": reasons},
        )
    session.delete(provider)
    session.flush()


def set_owner_default_provider(
    session: Session, owner_token_hash: str, provider: ProviderConfig
) -> ProviderConfig:
    require_owner_provider(provider)
    session.execute(
        update(ProviderConfig)
        .where(
            ProviderConfig.scope == "owner",
            ProviderConfig.owner_token_hash == owner_token_hash,
            ProviderConfig.kind == provider.kind,
            ProviderConfig.is_default.is_(True),
            ProviderConfig.id != provider.id,
        )
        .values(is_default=False, updated_at=func.now())
    )
    session.flush()
    provider.is_default = True
    provider.updated_at = now_utc()
    session.flush()
    return provider


def clear_owner_default_provider(session: Session, owner_token_hash: str, kind: str) -> None:
    session.execute(
        update(ProviderConfig)
        .where(
            ProviderConfig.scope == "owner",
            ProviderConfig.owner_token_hash == owner_token_hash,
            ProviderConfig.kind == kind,
            ProviderConfig.is_default.is_(True),
        )
        .values(is_default=False, updated_at=func.now())
    )
    session.flush()


def compute_effective_model(
    session: Session,
    owner_token_hash: str,
    model_config: Any,
) -> dict[str, Any] | None:
    """Mirror ``agent_runtime.models.resolve_provider`` display resolution.

    A selected tier that is disabled/invalid yields ``None`` rather than a
    silent fallback, matching runtime behaviour.
    """
    if model_config is None:
        provider_id = None
        agent_model = None
    elif isinstance(model_config, dict):
        raw_id = model_config.get("provider_config_id")
        provider_id = str(raw_id) if raw_id else None
        raw_model = model_config.get("model")
        agent_model = str(raw_model) if raw_model else None
    else:
        return None

    selected: ProviderConfig | None = None
    source: str | None = None
    if provider_id:
        parsed = find_visible_provider(session, owner_token_hash, provider_id)
        if parsed is None or parsed.kind != "llm":
            return None
        selected = parsed
        source = "agent_config"
    else:
        owner_default = session.scalar(
            select(ProviderConfig).where(
                ProviderConfig.kind == "llm",
                ProviderConfig.scope == "owner",
                ProviderConfig.owner_token_hash == owner_token_hash,
                ProviderConfig.is_default.is_(True),
            )
        )
        if owner_default is not None:
            selected = owner_default
            source = "owner_default"
        else:
            system_default = session.scalar(
                select(ProviderConfig).where(
                    ProviderConfig.kind == "llm",
                    ProviderConfig.scope == "system",
                    ProviderConfig.is_default.is_(True),
                )
            )
            if system_default is not None:
                selected = system_default
                source = "system_default"
    if selected is None or source is None or not selected.enabled:
        return None
    model = agent_model or selected.default_model
    if not model:
        return None
    return {
        "provider_id": str(selected.id),
        "adapter": selected.adapter,
        "model": str(model),
        "source": source,
    }


def llm_settings_payload(session: Session, owner_token_hash: str) -> dict[str, Any]:
    owner_default = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.kind == "llm",
            ProviderConfig.scope == "owner",
            ProviderConfig.owner_token_hash == owner_token_hash,
            ProviderConfig.is_default.is_(True),
        )
    )
    system_default = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.kind == "llm",
            ProviderConfig.scope == "system",
            ProviderConfig.is_default.is_(True),
        )
    )
    effective = compute_effective_model(session, owner_token_hash, None)
    return {
        "owner_default_provider_id": str(owner_default.id) if owner_default else None,
        "system_default_provider_id": str(system_default.id) if system_default else None,
        "effective_provider_id": effective["provider_id"] if effective else None,
        "effective_model": effective["model"] if effective else None,
    }
