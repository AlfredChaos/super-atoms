"""Minimal Provider Registry spike (ADR-0006 / ADR-0016).

Resolution order: Agent explicit -> owner default -> system default -> explicit error.
No silent fallback to another model/provider at any step.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping

from pydantic import BaseModel, Field, model_validator

DEFAULT_REQUIRED_CAPABILITIES: tuple[str, ...] = (
    "tool_calling",
    "structured_output",
    "streaming",
)

# Agno 3.3.6 native provider classes. Adapters outside this map (and not
# `openai_like`) fail explicitly; adding one is a single registration here.
AGNO_ADAPTERS: dict[str, tuple[str, str]] = {
    "deepseek": ("agno.models.deepseek", "DeepSeek"),
    "openrouter": ("agno.models.openrouter", "OpenRouter"),
    "openai": ("agno.models.openai", "OpenAIChat"),
    "anthropic": ("agno.models.anthropic", "Claude"),
    "google": ("agno.models.google", "Gemini"),
    "groq": ("agno.models.groq", "Groq"),
    "mistral": ("agno.models.mistral", "MistralChat"),
    "ollama": ("agno.models.ollama", "Ollama"),
}

MEDIA_ADAPTERS = {"mock"}


class ProviderError(Exception):
    """Explicit, user-visible provider failure with a stable error code."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = {k: v for k, v in details.items() if v is not None}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


class ProviderConfig(BaseModel):
    """One row of `provider_configs`; never stores a plaintext key."""

    id: str
    kind: Literal["llm", "media"] = "llm"
    scope: Literal["system", "owner"]
    owner_token_hash: str | None = None
    adapter: str
    label: str
    base_url: str | None = None
    api_key_ref: str
    default_model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, bool] = Field(default_factory=dict)
    enabled: bool = True
    is_default: bool = False
    read_only: bool = False

    @model_validator(mode="after")
    def _scope_consistency(self) -> "ProviderConfig":
        if self.scope == "system":
            if self.owner_token_hash is not None:
                raise ValueError("system provider must not have owner_token_hash")
            self.read_only = True
        if self.scope == "owner" and not self.owner_token_hash:
            raise ValueError("owner provider requires owner_token_hash")
        return self


class AgentModelConfig(BaseModel):
    provider_config_id: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


@dataclass
class ResolvedProvider:
    provider: ProviderConfig
    source: Literal["agent_config", "owner_default", "system_default"]
    model: str
    params: dict[str, Any]
    capabilities: dict[str, bool]
    required_capabilities: tuple[str, ...] = field(default_factory=tuple)

    @property
    def adapter(self) -> str:
        return self.provider.adapter

    @property
    def provider_id(self) -> str:
        return self.provider.id

    @property
    def api_key_ref(self) -> str:
        return self.provider.api_key_ref

    @property
    def base_url(self) -> str | None:
        return self.provider.base_url

    def public_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider.id,
            "provider_config_id": self.provider.id,
            "scope": self.provider.scope,
            "source": self.source,
            "adapter": self.provider.adapter,
            "model": self.model,
            "base_url": self.provider.base_url,
            "api_key_ref": self.provider.api_key_ref,
            "capabilities": dict(self.capabilities),
            "required_capabilities": list(self.required_capabilities),
            "params": dict(self.params),
        }


def seed_provider_configs() -> list[ProviderConfig]:
    """Minimal idempotent system seeds (ADR-0016): one default per kind."""

    return [
        ProviderConfig(
            id="sys_deepseek",
            kind="llm",
            scope="system",
            adapter="deepseek",
            label="DeepSeek (system default)",
            api_key_ref="DEEPSEEK_API_KEY",
            default_model="deepseek-chat",
            capabilities={
                "tool_calling": True,
                "structured_output": True,
                "streaming": True,
                "vision": False,
            },
            enabled=True,
            is_default=True,
            read_only=True,
        ),
        ProviderConfig(
            id="sys_media_mock",
            kind="media",
            scope="system",
            adapter="mock",
            label="Mock media (system default)",
            api_key_ref="MOCK_MEDIA_API_KEY",
            default_model="mock-media-1",
            capabilities={"image": True, "video": True},
            enabled=True,
            is_default=True,
            read_only=True,
        ),
    ]


def _is_visible(provider: ProviderConfig, owner_token_hash: str | None) -> bool:
    if provider.scope == "system":
        return True
    return owner_token_hash is not None and provider.owner_token_hash == owner_token_hash


def resolve_provider(
    providers: list[ProviderConfig],
    *,
    owner_token_hash: str | None,
    kind: Literal["llm", "media"] = "llm",
    model_config: AgentModelConfig | None = None,
    required_capabilities: tuple[str, ...] | list[str] = (),
) -> ResolvedProvider:
    """Resolve Agent -> owner default -> system default, failing loudly."""

    required = tuple(required_capabilities)
    selected: ProviderConfig | None = None
    source: Literal["agent_config", "owner_default", "system_default"]
    agent_model: str | None = None
    agent_params: dict[str, Any] = {}

    if model_config is not None and model_config.provider_config_id:
        wanted_id = model_config.provider_config_id
        match = next((p for p in providers if p.id == wanted_id), None)
        # Cross-owner references look identical to missing ones (no existence leak).
        if match is None or not _is_visible(match, owner_token_hash):
            raise ProviderError(
                "provider_not_found",
                f"Provider config {wanted_id} was not found for this owner.",
                provider_config_id=wanted_id,
            )
        if match.kind != kind:
            raise ProviderError(
                "provider_config_invalid",
                f"Provider config {wanted_id} has kind={match.kind}, expected kind={kind}.",
                provider_config_id=wanted_id,
            )
        selected = match
        source = "agent_config"
        agent_model = model_config.model
        agent_params = dict(model_config.params)
    else:
        owner_defaults = [
            p
            for p in providers
            if p.kind == kind
            and p.scope == "owner"
            and p.owner_token_hash == owner_token_hash
            and p.is_default
        ]
        if len(owner_defaults) > 1:
            raise ProviderError(
                "provider_config_invalid",
                "Multiple owner default providers exist for this kind.",
                kind=kind,
                provider_ids=[p.id for p in owner_defaults],
            )
        if owner_defaults:
            selected = owner_defaults[0]
            source = "owner_default"
        else:
            system_defaults = [
                p for p in providers if p.kind == kind and p.scope == "system" and p.is_default
            ]
            if len(system_defaults) > 1:
                raise ProviderError(
                    "provider_config_invalid",
                    "Multiple system default providers exist for this kind.",
                    kind=kind,
                    provider_ids=[p.id for p in system_defaults],
                )
            if system_defaults:
                selected = system_defaults[0]
                source = "system_default"

    if selected is None:
        raise ProviderError(
            "provider_not_configured",
            f"No {kind} provider configured (no agent override, owner default, or system default).",
            kind=kind,
        )

    # A selected-but-disabled provider never falls through to the next tier.
    if not selected.enabled:
        raise ProviderError(
            "provider_disabled",
            f"Provider config {selected.id} is disabled.",
            provider_config_id=selected.id,
            source=source,
        )

    model = agent_model or selected.default_model
    if not model:
        raise ProviderError(
            "provider_config_invalid",
            f"Provider config {selected.id} has no default_model and the Agent did not set a model.",
            provider_config_id=selected.id,
        )

    missing = [cap for cap in required if selected.capabilities.get(cap) is not True]
    if missing:
        raise ProviderError(
            "provider_capability_missing",
            (
                f"Provider config {selected.id} ({selected.adapter}) does not declare required "
                f"capabilities: {', '.join(missing)}."
            ),
            provider_config_id=selected.id,
            adapter=selected.adapter,
            missing=missing,
            declared=dict(selected.capabilities),
        )

    merged_params = {**selected.params, **agent_params}
    return ResolvedProvider(
        provider=selected,
        source=source,
        model=model,
        params=merged_params,
        capabilities=dict(selected.capabilities),
        required_capabilities=required,
    )


def resolve_secret(api_key_ref: str, env: Mapping[str, str] | None = None) -> str:
    source = env if env is not None else os.environ
    value = source.get(api_key_ref)
    if not value:
        raise ProviderError(
            "provider_key_missing",
            f"Secret ref {api_key_ref} is not configured in the environment.",
            api_key_ref=api_key_ref,
        )
    return value


def build_model(
    resolved: ResolvedProvider,
    *,
    env: Mapping[str, str] | None = None,
    model_override: str | None = None,
) -> Any:
    """Construct an Agno Model from a resolved provider config.

    Missing optional SDK dependencies and missing keys produce explicit errors;
    `openai_like` requires a base_url. No provider is silently substituted.
    """

    provider = resolved.provider
    model_id = model_override or resolved.model
    adapter = provider.adapter

    if adapter == "mock":
        if provider.kind != "media":
            raise ProviderError(
                "provider_adapter_unsupported",
                "The mock adapter is only defined for media providers in this spike.",
                provider_config_id=provider.id,
            )
        return {"adapter": "mock", "provider_id": provider.id, "model": model_id}

    key = resolve_secret(provider.api_key_ref, env=env)

    if adapter == "openai_like":
        if not provider.base_url:
            raise ProviderError(
                "provider_config_invalid",
                "openai_like providers require base_url.",
                provider_config_id=provider.id,
            )
        try:
            from agno.models.openai import OpenAILike
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise ProviderError(
                "provider_dependency_missing",
                f"Agno openai extra is not installed: {exc}",
                provider_config_id=provider.id,
                adapter=adapter,
            ) from exc
        try:
            return OpenAILike(
                id=model_id,
                api_key=key,
                base_url=provider.base_url,
                **resolved.params,
            )
        except Exception as exc:
            raise ProviderError(
                "provider_config_invalid",
                f"Failed to construct OpenAILike model: {exc}",
                provider_config_id=provider.id,
                adapter=adapter,
            ) from exc

    if adapter not in AGNO_ADAPTERS:
        raise ProviderError(
            "provider_adapter_unsupported",
            f"Adapter {adapter!r} is not registered in the spike registry.",
            provider_config_id=provider.id,
            adapter=adapter,
        )

    module_name, class_name = AGNO_ADAPTERS[adapter]
    try:
        module = importlib.import_module(module_name)
        model_cls = getattr(module, class_name)
    except ImportError as exc:
        raise ProviderError(
            "provider_dependency_missing",
            f"Agno adapter {adapter!r} requires an uninstalled dependency: {exc}",
            provider_config_id=provider.id,
            adapter=adapter,
        ) from exc
    except AttributeError as exc:
        raise ProviderError(
            "provider_adapter_unsupported",
            f"Agno adapter {adapter!r} class {class_name} is unavailable in this Agno version.",
            provider_config_id=provider.id,
            adapter=adapter,
        ) from exc

    kwargs: dict[str, Any] = {"id": model_id, "api_key": key}
    if provider.base_url:
        kwargs["base_url"] = provider.base_url
    kwargs.update(resolved.params)
    try:
        return model_cls(**kwargs)
    except TypeError as exc:
        raise ProviderError(
            "provider_config_invalid",
            f"Invalid params for adapter {adapter!r}: {exc}",
            provider_config_id=provider.id,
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
    if "message" in safe and isinstance(safe["message"], str):
        safe["message"] = scrub_secrets(safe["message"], secrets)
    if "details" in safe and isinstance(safe["details"], dict):
        safe["details"] = {
            k: scrub_secrets(v, secrets) if isinstance(v, str) else v
            for k, v in safe["details"].items()
        }
    return safe


def _classify_exception(exc: Exception) -> tuple[str, str]:
    name = type(exc).__name__
    message = str(exc)
    lowered = message.lower()
    try:
        import openai

        if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
            return "provider_auth_failed", str(exc)
        if isinstance(exc, openai.APITimeoutError):
            return "provider_timeout", str(exc)
        if isinstance(exc, (openai.APIConnectionError, openai.APIStatusError)):
            return "provider_connection_failed", str(exc)
    except ImportError:  # pragma: no cover
        pass
    try:
        from agno.exceptions import ModelAuthenticationError, ModelProviderError

        if isinstance(exc, ModelAuthenticationError):
            return "provider_auth_failed", str(exc)
        if isinstance(exc, ModelProviderError):
            return "provider_connection_failed", str(exc)
    except ImportError:  # pragma: no cover
        pass
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "provider_timeout", message or "request timed out"
    if isinstance(exc, (ConnectionError, OSError)):
        return "provider_connection_failed", message
    if any(token in lowered for token in ("401", "invalid api key", "unauthorized", "authentication", "permission denied")):
        return "provider_auth_failed", message
    if "timeout" in lowered or "timed out" in lowered:
        return "provider_timeout", message
    if "authentication" in name.lower() or "auth" in name.lower():
        return "provider_auth_failed", message
    return "provider_connection_failed", message or f"{name}"


@contextmanager
def _suppress_agno_logs():
    """Agno logs raw provider errors (which could echo secrets). Probe errors are returned
    as scrubbed structured results instead; production should install a global redacting
    log filter (see T0-05 report)."""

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


async def _run_minimal_agent(model: Any, timeout: float) -> str:
    from agno.agent import Agent

    agent = Agent(model=model, telemetry=False, markdown=False, debug_mode=False)
    result = await asyncio.wait_for(agent.arun("Reply with the single word: pong"), timeout=timeout)
    status = getattr(result, "status", None)
    status_value = getattr(status, "value", status)
    content = getattr(result, "content", None)
    text = str(content).strip() if content is not None else ""
    # Agno swallows provider exceptions and returns RunStatus.ERROR with the raw
    # provider error as content; never treat that as a successful probe.
    if status_value is not None and str(status_value).lower() == "error":
        raise RuntimeError(text or "Agent run failed")
    if not text:
        raise RuntimeError("Empty response from provider")
    return text


def _extract_secret_for_redaction(provider: ProviderConfig, env: Mapping[str, str] | None) -> str | None:
    source = env if env is not None else os.environ
    return source.get(provider.api_key_ref)


async def test_connection(
    resolved: ResolvedProvider,
    *,
    env: Mapping[str, str] | None = None,
    model_override: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Minimal provider probe. Never returns or logs the plaintext key."""

    started = time.perf_counter()
    secrets: list[str] = []
    secret = _extract_secret_for_redaction(resolved.provider, env)
    if secret:
        secrets.append(secret)
    adapter = resolved.provider.adapter
    effective_model = model_override or resolved.model

    try:
        model = build_model(resolved, env=env, model_override=model_override)
        if resolved.provider.kind == "media":
            text = "ok"  # mock media adapter accepts the probe
        else:
            with _suppress_agno_logs():
                text = await _run_minimal_agent(model, timeout)
        elapsed = int((time.perf_counter() - started) * 1000)
        return {
            "ok": True,
            "latency_ms": elapsed,
            "adapter": adapter,
            "model": effective_model,
            "error": None,
            "response_preview": scrub_secrets(text[:40], secrets),
        }
    except ProviderError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        return {
            "ok": False,
            "latency_ms": elapsed,
            "adapter": adapter,
            "model": effective_model,
            "error": _sanitize_error_payload(exc.to_dict(), secrets),
        }
    except Exception as exc:  # noqa: BLE001 - mapped to structured probe result
        elapsed = int((time.perf_counter() - started) * 1000)
        code, message = _classify_exception(exc)
        return {
            "ok": False,
            "latency_ms": elapsed,
            "adapter": adapter,
            "model": effective_model,
            "error": _sanitize_error_payload({"code": code, "message": message}, secrets),
        }


def llm_call_record(
    resolved: ResolvedProvider,
    *,
    ok: bool,
    latency_ms: int,
    model: str | None = None,
    run_id: str | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Shape of an `llm_calls` audit row (storage is out of scope for this spike)."""

    return {
        "run_id": run_id,
        "provider_config_id": resolved.provider.id,
        "adapter": resolved.provider.adapter,
        "model": model or resolved.model,
        "source": resolved.source,
        "capabilities": dict(resolved.capabilities),
        "required_capabilities": list(resolved.required_capabilities),
        "ok": ok,
        "latency_ms": latency_ms,
        "error": error,
    }
