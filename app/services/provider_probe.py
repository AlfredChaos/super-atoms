"""Provider connection probe service (W2-05, docs/api/07).

This module is the thin bridge between the API/domain layer and
``app.agent_runtime.models`` (which owns Agno adapter construction). The
runtime import is intentionally lazy so importing ``app.main`` never loads Agno
or ``app.agent_runtime`` at startup.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.domain.models import ProviderConfig

PROBE_TIMEOUT_SECONDS = 5.0


def _result(
    *,
    ok: bool,
    latency_ms: int,
    adapter: str,
    model: str,
    error: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "ok": ok,
        "latency_ms": latency_ms,
        "adapter": adapter,
        "model": model,
        "error": error,
    }


def _sanitize_message(message: str, secret_values: list[str]) -> str:
    from app.agent_runtime.models import scrub_secrets

    return scrub_secrets(message, secret_values)


def probe_provider(
    provider: ProviderConfig,
    *,
    model_override: str | None = None,
    timeout: float = PROBE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run a minimal, secret-safe connection test for one provider row."""
    adapter = str(provider.adapter)
    effective_model = model_override or provider.default_model or ""
    if provider.kind == "media":
        if adapter != "mock":
            return _result(
                ok=False,
                latency_ms=0,
                adapter=adapter,
                model=effective_model,
                error={
                    "code": "provider_adapter_unsupported",
                    "message": f"Media adapter {adapter!r} does not support connection tests.",
                },
            )
        return _result(
            ok=True,
            latency_ms=0,
            adapter=adapter,
            model=effective_model or "mock",
            error=None,
        )

    from app.agent_runtime.models import (
        ProviderResolutionError,
        ResolvedProvider,
        resolve_secret,
        test_connection,
    )

    secrets: list[str] = []
    try:
        raw_secret = resolve_secret(
            str(provider.api_key_ref),
            scope=str(getattr(provider, "scope", "system") or "system"),
        )
    except ProviderResolutionError:
        raw_secret = None
    if raw_secret:
        secrets.append(raw_secret)
    # Build a ResolvedProvider directly from this row: the caller already
    # validated ownership/visibility, and layer-0 session lookup is unnecessary.

    resolved = ResolvedProvider(
        provider=provider,
        source="agent_config",
        model=effective_model or str(provider.default_model or ""),
        params=dict(provider.params or {}),
        capabilities=dict(provider.capabilities or {}),
        required_capabilities=(),
    )
    if not provider.enabled:
        return _result(
            ok=False,
            latency_ms=0,
            adapter=adapter,
            model=effective_model,
            error={
                "code": "provider_disabled",
                "message": "Provider config is disabled.",
            },
        )
    if not resolved.model:
        return _result(
            ok=False,
            latency_ms=0,
            adapter=adapter,
            model=effective_model,
            error={
                "code": "provider_config_invalid",
                "message": "Provider has no default_model and no model override was given.",
            },
        )
    try:
        outcome = asyncio.run(
            test_connection(
                resolved,
                model_override=model_override,
                timeout=timeout,
            )
        )
    except ProviderResolutionError as exc:
        raw_error = exc.to_dict()
        return _result(
            ok=False,
            latency_ms=0,
            adapter=adapter,
            model=effective_model,
            error={
                "code": raw_error.get("code", "provider_config_invalid"),
                "message": _sanitize_message(
                    str(raw_error.get("message", "Provider configuration error")), secrets
                ),
            },
        )
    except Exception as exc:  # pragma: no cover - defensive boundary
        return _result(
            ok=False,
            latency_ms=0,
            adapter=adapter,
            model=effective_model,
            error={
                "code": "provider_connection_failed",
                "message": _sanitize_message(
                    str(exc) or type(exc).__name__, secrets
                ),
            },
        )
    ok = bool(outcome.get("ok"))
    error = outcome.get("error")
    if error is not None:
        if isinstance(error, dict):
            error = {
                "code": str(error.get("code", "provider_connection_failed")),
                "message": _sanitize_message(
                    str(error.get("message", "Provider test failed")), secrets
                ),
            }
        else:
            error = {"code": "provider_connection_failed", "message": "Provider test failed"}
    return _result(
        ok=ok,
        latency_ms=int(outcome.get("latency_ms") or 0),
        adapter=adapter,
        model=str(outcome.get("model") or effective_model),
        error=error,
    )
