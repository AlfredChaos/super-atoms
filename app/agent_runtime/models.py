"""Provider resolution (Agent -> owner default -> system default), capability
checks, adapter construction, and connection probing.

No silent fallback: once a tier is selected, any failure (disabled, missing
model, missing capability, missing key, missing SDK) is raised as an explicit
``ProviderResolutionError``. Secrets are only read from the environment (or the
settings SecretStr for the system default) and never logged or returned.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import os
import re
import time
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.errors import ProviderResolutionError, StructuredOutputError
from app.core.config import normalize_extra_headers

# Re-exported for callers that only import models.py.
__all__ = [
    "AGNO_ADAPTERS",
    "ProviderResolutionError",
    "ResolvedProvider",
    "StructuredOutputError",
    "build_model",
    "classify_exception",
    "llm_call_record",
    "required_capabilities_for_agent",
    "resolve_provider",
    "resolve_secret",
    "scrub_secrets",
    "test_connection",
]

DEFAULT_REQUIRED_CAPABILITIES: tuple[str, ...] = ("tool_calling", "structured_output")

# Agno 3.3.6 native provider classes (T0-05). Adapters not listed here and not
# ``openai_like`` fail explicitly; adding one is a single registration.
AGNO_ADAPTERS: dict[str, tuple[str, str]] = {
    "deepseek": ("agno.models.deepseek", "DeepSeek"),
    "openrouter": ("agno.models.openrouter", "OpenRouter"),
    "openai": ("agno.models.openai", "OpenAIChat"),
    "anthropic": ("agno.models.anthropic", "Claude"),
    "google": ("agno.models.google", "Gemini"),
    "gemini": ("agno.models.google", "Gemini"),
    "groq": ("agno.models.groq", "Groq"),
    "mistral": ("agno.models.mistral", "MistralChat"),
    "ollama": ("agno.models.ollama", "Ollama"),
}

_AGENT_REQUIRED_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "milo": ("structured_output",),
    "pip": ("structured_output", "tool_calling"),
    "nova": ("tool_calling",),
    "scout": ("tool_calling",),
}


def required_capabilities_for_agent(
    agent_key: str | None,
    *,
    output_schema: Any | None = None,
    has_tools: bool = False,
) -> tuple[str, ...]:
    """Capabilities needed for a system agent run (T0-05 recommendation)."""
    required: set[str] = set(_AGENT_REQUIRED_CAPABILITIES.get(agent_key or "", ()))
    if output_schema is not None:
        required.add("structured_output")
    if has_tools:
        required.add("tool_calling")
    return tuple(sorted(required))


@dataclass(frozen=True)
class ResolvedProvider:
    """Resolved provider + model selection, safe to log/serialize (no key)."""

    provider: Any  # app.domain.models.ProviderConfig
    source: Literal["agent_config", "owner_default", "system_default"]
    model: str
    params: dict[str, Any] = field(default_factory=dict)
    capabilities: dict[str, bool] = field(default_factory=dict)
    required_capabilities: tuple[str, ...] = field(default_factory=tuple)

    @property
    def adapter(self) -> str:
        return str(self.provider.adapter)

    @property
    def provider_id(self) -> str:
        return str(self.provider.id)

    @property
    def api_key_ref(self) -> str:
        return str(self.provider.api_key_ref)

    @property
    def base_url(self) -> str | None:
        return self.provider.base_url

    def public_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "provider_config_id": self.provider_id,
            "scope": self.provider.scope,
            "source": self.source,
            "adapter": self.adapter,
            "model": self.model,
            "base_url": self.provider.base_url,
            "api_key_ref": self.api_key_ref,
            "capabilities": dict(self.capabilities),
            "required_capabilities": list(self.required_capabilities),
            "params": dict(self.params),
        }


def _model_config_parts(model_config: Any) -> tuple[str | None, str | None, dict[str, Any]]:
    if model_config is None:
        return None, None, {}
    if isinstance(model_config, Mapping):
        provider_id = model_config.get("provider_config_id")
        model = model_config.get("model")
        params = model_config.get("params") or {}
        return (
            str(provider_id) if provider_id else None,
            str(model) if model else None,
            dict(params) if isinstance(params, Mapping) else {},
        )
    raise ProviderResolutionError(
        "provider_config_invalid", "Agent model_config must be an object."
    )


def _visible(provider: Any, owner_token_hash: str | None) -> bool:
    if provider.scope == "system":
        return True
    return owner_token_hash is not None and provider.owner_token_hash == owner_token_hash


def resolve_provider(
    session: Session,
    *,
    owner_token_hash: str | None,
    model_config: Mapping[str, Any] | None = None,
    kind: str = "llm",
    required_capabilities: tuple[str, ...] | list[str] = (),
    expected_adapter: str | None = None,
) -> ResolvedProvider:
    """Resolve Agent explicit -> owner default -> system default; fail loudly."""
    from app.domain.models import ProviderConfig

    required = tuple(dict.fromkeys(required_capabilities))
    agent_provider_id, agent_model, agent_params = _model_config_parts(model_config)
    selected: Any | None = None
    source: Literal["agent_config", "owner_default", "system_default"]

    if agent_provider_id:
        try:
            wanted_uuid = uuid.UUID(agent_provider_id)
        except ValueError as exc:
            raise ProviderResolutionError(
                "provider_config_invalid",
                "model_config.provider_config_id is not a valid provider id.",
                provider_config_id=agent_provider_id,
            ) from exc
        match = session.get(ProviderConfig, wanted_uuid)
        # Missing and cross-owner look identical (no existence leak, no fallback).
        if match is None or not _visible(match, owner_token_hash):
            raise ProviderResolutionError(
                "provider_not_found",
                f"Provider config {agent_provider_id} was not found for this owner.",
                provider_config_id=agent_provider_id,
            )
        if match.kind != kind:
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"Provider config {match.id} has kind={match.kind}, expected kind={kind}.",
                provider_config_id=str(match.id),
            )
        if expected_adapter and match.adapter != expected_adapter:
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"Provider config {match.id} adapter is {match.adapter!r}, "
                f"expected {expected_adapter!r}.",
                provider_config_id=str(match.id),
            )
        selected = match
        source = "agent_config"
    else:
        owner_defaults = list(
            session.scalars(
                select(ProviderConfig).where(
                    ProviderConfig.kind == kind,
                    ProviderConfig.scope == "owner",
                    ProviderConfig.owner_token_hash == owner_token_hash,
                    ProviderConfig.is_default.is_(True),
                )
            ).all()
        )
        if len(owner_defaults) > 1:
            raise ProviderResolutionError(
                "provider_config_invalid",
                "Multiple owner default providers exist for this kind.",
                kind=kind,
                provider_ids=[str(p.id) for p in owner_defaults],
            )
        if owner_defaults:
            selected = owner_defaults[0]
            source = "owner_default"
        else:
            system_defaults = list(
                session.scalars(
                    select(ProviderConfig).where(
                        ProviderConfig.kind == kind,
                        ProviderConfig.scope == "system",
                        ProviderConfig.is_default.is_(True),
                    )
                ).all()
            )
            if len(system_defaults) > 1:
                raise ProviderResolutionError(
                    "provider_config_invalid",
                    "Multiple system default providers exist for this kind.",
                    kind=kind,
                    provider_ids=[str(p.id) for p in system_defaults],
                )
            if system_defaults:
                selected = system_defaults[0]
                source = "system_default"

    if selected is None:
        raise ProviderResolutionError(
            "provider_not_configured",
            f"No {kind} provider configured (no agent override, owner default, or system default).",
            kind=kind,
        )

    if expected_adapter and selected.adapter != expected_adapter:
        raise ProviderResolutionError(
            "provider_config_invalid",
            f"Provider config {selected.id} adapter is {selected.adapter!r}, "
            f"expected {expected_adapter!r}.",
            provider_config_id=str(selected.id),
        )
    if not selected.enabled:
        # Selected but disabled never falls through to the next tier.
        raise ProviderResolutionError(
            "provider_disabled",
            f"Provider config {selected.id} is disabled.",
            provider_config_id=str(selected.id),
            source=source,
        )

    model = agent_model or selected.default_model
    if not model:
        raise ProviderResolutionError(
            "provider_config_invalid",
            f"Provider config {selected.id} has no default_model and the Agent did "
            "not set a model.",
            provider_config_id=str(selected.id),
        )

    capabilities = dict(selected.capabilities or {})
    missing = [cap for cap in required if capabilities.get(cap) is not True]
    if missing:
        raise ProviderResolutionError(
            "provider_capability_missing",
            f"Provider config {selected.id} ({selected.adapter}) does not declare "
            "required "
            f"capabilities: {', '.join(missing)}.",
            provider_config_id=str(selected.id),
            adapter=selected.adapter,
            missing=missing,
            declared=capabilities,
        )

    merged_params = {**dict(selected.params or {}), **agent_params}
    return ResolvedProvider(
        provider=selected,
        source=source,
        model=str(model),
        params=merged_params,
        capabilities=capabilities,
        required_capabilities=required,
    )


def resolve_secret(
    api_key_ref: str,
    env: Mapping[str, str] | None = None,
    *,
    scope: str = "system",
) -> str:
    """Read a provider secret from the environment (or settings fallback).

    Owner-scoped providers are checked against the owner secret allowlist and
    never fall back to operator/system environment secrets. Only the secret
    *reference* name is ever reported on failure.
    """
    if scope == "owner":
        from app.domain.providers import owner_secret_ref_allowed

        if not owner_secret_ref_allowed(api_key_ref):
            raise ProviderResolutionError(
                "provider_key_missing",
                f"Secret ref {api_key_ref} is not available to owner-scoped providers.",
                api_key_ref=api_key_ref,
            )
    source: Mapping[str, str] = env if env is not None else os.environ
    value = source.get(api_key_ref)
    if not value and scope != "owner":
        try:
            from app.core.config import get_settings

            settings = get_settings()
            if api_key_ref == settings.system_llm_api_key_ref and settings.system_llm_api_key:
                value = settings.system_llm_api_key.get_secret_value()
        except Exception:
            value = None
    if not value or not str(value).strip():
        raise ProviderResolutionError(
            "provider_key_missing",
            f"Secret ref {api_key_ref} is not configured in the environment.",
            api_key_ref=api_key_ref,
        )
    return str(value)


_HEADER_PARAM_KEYS = ("extra_headers", "default_headers")
_UUIDGEN_SENTINEL = "!uuidgen"


@lru_cache(maxsize=1)
def _process_uuid() -> str:
    """Return the stable UUID4 used for ``!uuidgen`` header values in this process."""
    return str(uuid.uuid4())


def _resolve_header_value(value: str) -> str:
    if value == _UUIDGEN_SENTINEL:
        return _process_uuid()
    return value


def _prepare_header_params(
    params: Mapping[str, Any],
    *,
    provider_id: str,
    adapter: str,
) -> tuple[dict[str, Any], list[str]]:
    """Validate header params and expand ``!uuidgen`` without mutating input."""
    prepared = dict(params)
    scrub_values: list[str] = []
    for key in _HEADER_PARAM_KEYS:
        raw = prepared.get(key)
        if raw is None:
            continue
        if not isinstance(raw, Mapping):
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"{key} must be an object of header name/value strings.",
                provider_config_id=provider_id,
                adapter=adapter,
            )
        try:
            validated = normalize_extra_headers(dict(raw))
        except ValueError as exc:
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"Invalid {key}: {exc}",
                provider_config_id=provider_id,
                adapter=adapter,
            ) from exc
        if validated is None:
            prepared.pop(key, None)
            continue
        resolved = {
            name: _resolve_header_value(value)
            for name, value in validated.items()
        }
        prepared[key] = resolved
        scrub_values.extend(value for value in resolved.values() if len(value) >= 4)
    return prepared, scrub_values


def _header_params_for_model(
    params: Mapping[str, Any],
    model_cls: Any,
    *,
    provider_id: str,
    adapter: str,
) -> dict[str, Any]:
    fields = getattr(model_cls, "__dataclass_fields__", None)
    if not isinstance(fields, Mapping):
        return dict(params)
    extra = params.get("extra_headers")
    default = params.get("default_headers")
    out = {key: value for key, value in params.items() if key not in _HEADER_PARAM_KEYS}
    supports_extra = "extra_headers" in fields
    supports_default = "default_headers" in fields
    if extra is not None:
        if supports_extra:
            out["extra_headers"] = dict(extra)
        elif supports_default:
            merged = dict(default or {})
            merged.update(extra)
            default = merged
        else:
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"Adapter {adapter!r} does not support extra_headers.",
                provider_config_id=provider_id,
                adapter=adapter,
            )
    if default is not None:
        if supports_default:
            out["default_headers"] = dict(default)
        elif supports_extra:
            out["extra_headers"] = dict(default)
        else:
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"Adapter {adapter!r} does not support default_headers.",
                provider_config_id=provider_id,
                adapter=adapter,
            )
    return out


def build_model(
    resolved: ResolvedProvider,
    *,
    env: Mapping[str, str] | None = None,
    model_override: str | None = None,
) -> Any:
    """Construct an Agno model from a resolved provider (no silent substitution)."""
    provider = resolved.provider
    provider_id = str(provider.id)
    model_id = model_override or resolved.model
    adapter = str(provider.adapter)

    if adapter == "mock":
        raise ProviderResolutionError(
            "provider_adapter_unsupported",
            "The mock adapter is not an LLM execution adapter.",
            provider_config_id=provider_id,
            adapter=adapter,
        )

    if adapter == "openai_like" and not getattr(provider, "base_url", None):
        raise ProviderResolutionError(
            "provider_config_invalid",
            "openai_like providers require base_url.",
            provider_config_id=provider_id,
        )
    if adapter not in AGNO_ADAPTERS and adapter != "openai_like":
        raise ProviderResolutionError(
            "provider_adapter_unsupported",
            f"Adapter {adapter!r} is not registered.",
            provider_config_id=provider_id,
            adapter=adapter,
        )

    provider_scope = str(getattr(provider, "scope", "system") or "system")
    if provider_scope == "owner" and getattr(provider, "base_url", None):
        from app.core.errors import AppError
        from app.domain.providers import validate_base_url

        try:
            validate_base_url(provider.base_url, required=False, scope="owner")
        except AppError as exc:
            raise ProviderResolutionError(
                "provider_config_invalid",
                exc.message,
                provider_config_id=provider_id,
                adapter=adapter,
            ) from exc

    key = resolve_secret(str(provider.api_key_ref), env=env, scope=provider_scope)
    prepared_params, header_scrub = _prepare_header_params(
        resolved.params, provider_id=provider_id, adapter=adapter
    )
    scrub_targets = [key, *header_scrub]
    try:
        if adapter == "openai_like":
            if not provider.base_url:
                raise ProviderResolutionError(
                    "provider_config_invalid",
                    "openai_like providers require base_url.",
                    provider_config_id=provider_id,
                )
            from agno.models.openai import OpenAILike

            try:
                model_params = _header_params_for_model(
                    prepared_params, OpenAILike, provider_id=provider_id, adapter=adapter
                )
                return OpenAILike(
                    id=model_id,
                    api_key=key,
                    base_url=provider.base_url,
                    **model_params,
                )
            except ProviderResolutionError:
                raise
            except Exception as exc:
                raise ProviderResolutionError(
                    "provider_config_invalid",
                    f"Failed to construct OpenAILike model: "
                    f"{scrub_secrets(str(exc), scrub_targets)}",
                    provider_config_id=provider_id,
                    adapter=adapter,
                ) from exc

        if adapter not in AGNO_ADAPTERS:
            raise ProviderResolutionError(
                "provider_adapter_unsupported",
                f"Adapter {adapter!r} is not registered.",
                provider_config_id=str(provider.id),
                adapter=adapter,
            )
        module_name, class_name = AGNO_ADAPTERS[adapter]
        try:
            module = importlib.import_module(module_name)
            model_cls = getattr(module, class_name)
        except ImportError as exc:
            raise ProviderResolutionError(
                "provider_dependency_missing",
                f"Agno adapter {adapter!r} requires an uninstalled dependency.",
                provider_config_id=str(provider.id),
                adapter=adapter,
            ) from exc
        except AttributeError as exc:
            raise ProviderResolutionError(
                "provider_adapter_unsupported",
                f"Agno adapter {adapter!r} class {class_name} is unavailable.",
                provider_config_id=str(provider.id),
                adapter=adapter,
            ) from exc

        kwargs: dict[str, Any] = {"id": model_id, "api_key": key}
        if provider.base_url:
            kwargs["base_url"] = provider.base_url
        kwargs.update(
            _header_params_for_model(
                prepared_params, model_cls, provider_id=provider_id, adapter=adapter
            )
        )
        try:
            return model_cls(**kwargs)
        except TypeError as exc:
            raise ProviderResolutionError(
                "provider_config_invalid",
                f"Invalid params for adapter {adapter!r}: "
                f"{scrub_secrets(str(exc), scrub_targets)}",
                provider_config_id=provider_id,
                adapter=adapter,
            ) from exc
    except ProviderResolutionError:
        raise
    except Exception as exc:
        raise ProviderResolutionError(
            "provider_connection_failed",
            f"Could not construct provider adapter {adapter!r}: "
            f"{scrub_secrets(str(exc), scrub_targets)}",
            provider_config_id=provider_id,
            adapter=adapter,
        ) from exc


_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
)


def scrub_secrets(text: str, secrets: list[str] | tuple[str, ...] = ()) -> str:
    out = text
    for secret in secrets:
        if secret:
            out = out.replace(secret, "***")
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("***", out)
    return out


def _sanitize_error_payload(payload: dict[str, Any], secrets: list[str]) -> dict[str, Any]:
    safe = dict(payload)
    if isinstance(safe.get("message"), str):
        safe["message"] = scrub_secrets(safe["message"], secrets)
    if isinstance(safe.get("details"), dict):
        safe["details"] = {
            key: scrub_secrets(value, secrets) if isinstance(value, str) else value
            for key, value in safe["details"].items()
        }
    return safe


def classify_exception(exc: Exception) -> tuple[str, str]:
    """Map provider/SDK exceptions to stable probe error codes."""
    name = type(exc).__name__
    message = str(exc) or name
    lowered = message.lower()
    try:
        import openai

        if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
            return "provider_auth_failed", message
        if isinstance(exc, openai.APITimeoutError):
            return "provider_timeout", message
        if isinstance(exc, (openai.APIConnectionError, openai.APIStatusError)):
            return "provider_connection_failed", message
    except ImportError:  # pragma: no cover
        pass
    try:
        from agno.exceptions import ModelAuthenticationError, ModelProviderError

        if isinstance(exc, ModelAuthenticationError):
            return "provider_auth_failed", message
        if isinstance(exc, ModelProviderError):
            return "provider_connection_failed", message
    except ImportError:  # pragma: no cover
        pass
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "provider_timeout", message or "request timed out"
    if isinstance(exc, (ConnectionError, OSError)):
        return "provider_connection_failed", message
    if any(
        token in lowered
        for token in (
            "401",
            "invalid api key",
            "unauthorized",
            "authentication",
            "permission denied",
        )
    ):
        return "provider_auth_failed", message
    if "timeout" in lowered or "timed out" in lowered:
        return "provider_timeout", message
    if "authentication" in name.lower() or "auth" in name.lower():
        return "provider_auth_failed", message
    return "provider_connection_failed", message


@contextmanager
def suppress_agno_logs():
    """Temporarily silence Agno loggers that could echo raw provider errors."""
    loggers = [logging.getLogger(name) for name in ("agno", "agno-team", "agno-workflow")]
    saved = [(lg, lg.level, lg.disabled) for lg in loggers]
    for lg in loggers:
        lg.disabled = True
    try:
        yield
    finally:
        for lg, level, disabled in saved:
            lg.setLevel(level)
            lg.disabled = disabled


async def _run_minimal_agent(
    model: Any,
    timeout: float,  # noqa: ASYNC109 - timeout applies to asyncio.wait_for
) -> str:
    from agno.agent import Agent

    agent = Agent(model=model, telemetry=False, markdown=False, debug_mode=False)
    result = await asyncio.wait_for(agent.arun("Reply with the single word: pong"), timeout=timeout)
    status = getattr(result, "status", None)
    status_value = getattr(status, "value", status)
    content = getattr(result, "content", None)
    text = str(content).strip() if content is not None else ""
    # Agno swallows provider exceptions and returns RunStatus.ERROR with raw error text.
    if status_value is not None and str(status_value).lower() == "error":
        raise RuntimeError(text or "Agent run failed")
    if not text:
        raise RuntimeError("Empty response from provider")
    return text


async def test_connection(
    resolved: ResolvedProvider,
    *,
    env: Mapping[str, str] | None = None,
    model_override: str | None = None,
    timeout: float = 15.0,  # noqa: ASYNC109 - timeout applies to asyncio.wait_for
    model: Any | None = None,
) -> dict[str, Any]:
    """Minimal provider probe returning a scrubbed structured result.

    ``model`` allows tests to inject a fake Agno model without network access.
    """
    started = time.perf_counter()
    secrets: list[str] = []
    source: Mapping[str, str] = env if env is not None else os.environ
    raw_secret = source.get(str(resolved.provider.api_key_ref))
    if raw_secret:
        secrets.append(str(raw_secret))
    for key in _HEADER_PARAM_KEYS:
        raw_headers = resolved.params.get(key)
        if isinstance(raw_headers, Mapping):
            for value in raw_headers.values():
                if isinstance(value, str):
                    resolved_value = _resolve_header_value(value)
                    if len(resolved_value) >= 4:
                        secrets.append(resolved_value)
    adapter = resolved.adapter
    effective_model = model_override or resolved.model

    def elapsed_ms() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        active_model = model
        if active_model is None:
            active_model = build_model(resolved, env=env, model_override=model_override)
        with suppress_agno_logs():
            text = await _run_minimal_agent(active_model, timeout)
        return {
            "ok": True,
            "latency_ms": elapsed_ms(),
            "adapter": adapter,
            "model": effective_model,
            "error": None,
            "response_preview": scrub_secrets(text[:40], secrets),
        }
    except ProviderResolutionError as exc:
        return {
            "ok": False,
            "latency_ms": elapsed_ms(),
            "adapter": adapter,
            "model": effective_model,
            "error": _sanitize_error_payload(exc.to_dict(), secrets),
        }
    except Exception as exc:
        code, message = classify_exception(exc)
        return {
            "ok": False,
            "latency_ms": elapsed_ms(),
            "adapter": adapter,
            "model": effective_model,
            "error": _sanitize_error_payload({"code": code, "message": message}, secrets),
        }


def llm_call_record(
    resolved: ResolvedProvider,
    *,
    ok: bool,
    latency_ms: int | None,
    model: str | None = None,
    run_id: str | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    error: str | None = None,
) -> dict[str, Any]:
    """Shape of an ``llm_calls`` audit row (no secrets)."""
    return {
        "run_id": run_id,
        "provider_config_id": resolved.provider.id,
        "provider": resolved.provider.label,
        "adapter": resolved.adapter,
        "model": model or resolved.model,
        "source": resolved.source,
        "capabilities": dict(resolved.capabilities),
        "required_capabilities": list(resolved.required_capabilities),
        "ok": ok,
        "latency_ms": latency_ms,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "error": error,
    }
