from __future__ import annotations

import asyncio
import json
import os
import uuid

import pytest
from runtime_support import TEST_SECRET, configure_system_provider
from sqlalchemy.orm import Session

from app.agent_runtime.errors import ProviderResolutionError
from app.agent_runtime.models import (
    resolve_provider,
    resolve_secret,
)
from app.agent_runtime.models import test_connection as probe_connection

CAPS = {
    "tool_calling": True,
    "structured_output": True,
    "streaming": True,
    "vision": False,
}


def _provider(
    session: Session,
    *,
    scope: str = "owner",
    owner_token_hash: str | None = "owner_hash_test",
    adapter: str = "openai_like",
    default_model: str | None = "mock-model",
    base_url: str | None = "http://127.0.0.1:1/v1",
    api_key_ref: str = "SYSTEM_LLM_API_KEY",
    capabilities: dict[str, bool] | None = None,
    enabled: bool = True,
    is_default: bool = False,
    kind: str = "llm",
):
    from app.domain.models import ProviderConfig

    provider = ProviderConfig(
        id=uuid.uuid4(),
        kind=kind,
        scope=scope,
        owner_token_hash=owner_token_hash if scope == "owner" else None,
        adapter=adapter,
        label="Test Provider",
        base_url=base_url,
        api_key_ref=api_key_ref,
        default_model=default_model,
        params={},
        capabilities=dict(capabilities if capabilities is not None else CAPS),
        enabled=enabled,
        is_default=is_default,
        read_only=(scope == "system"),
    )
    session.add(provider)
    session.flush()
    return provider


def test_resolution_order_agent_then_owner_then_system(runtime_env, db_url) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        owner_provider = _provider(session, is_default=True, default_model="owner-model")
        explicit = _provider(session, default_model="explicit-model")
        session.commit()

        # system default (configured by runtime_env) when no owner default exists
        # use another owner so owner_provider does not apply
        resolved_system = resolve_provider(
            session, owner_token_hash="other_owner", model_config=None
        )
        assert resolved_system.source == "system_default"
        assert resolved_system.adapter == "openai_like"

        resolved_owner = resolve_provider(
            session, owner_token_hash="owner_hash_test", model_config=None
        )
        assert resolved_owner.source == "owner_default"
        assert resolved_owner.provider.id == owner_provider.id
        assert resolved_owner.model == "owner-model"

        resolved_agent = resolve_provider(
            session,
            owner_token_hash="owner_hash_test",
            model_config={
                "provider_config_id": str(explicit.id),
                "model": "agent-model",
                "params": {"temperature": 0.2},
            },
        )
        assert resolved_agent.source == "agent_config"
        assert resolved_agent.model == "agent-model"
        assert resolved_agent.params["temperature"] == 0.2

        # system provider can be selected explicitly too
        system_provider = resolve_provider(
            session, owner_token_hash="owner_hash_test", model_config=None
        )
        assert system_provider.provider.scope == "owner"
    finally:
        session.close()


def test_provider_failures_are_explicit_no_fallback(runtime_env, db_url) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        _provider(session, enabled=False, is_default=True)
        session.commit()
        with pytest.raises(ProviderResolutionError) as exc:
            resolve_provider(session, owner_token_hash="owner_hash_test")
        assert exc.value.code == "provider_disabled"

        # explicit missing/cross-owner does not fall back to the system default
        with pytest.raises(ProviderResolutionError) as exc:
            resolve_provider(
                session,
                owner_token_hash="owner_hash_test",
                model_config={"provider_config_id": str(uuid.uuid4())},
            )
        assert exc.value.code == "provider_not_found"

        other_owner = _provider(session, owner_token_hash="other_owner")
        session.commit()
        with pytest.raises(ProviderResolutionError) as exc:
            resolve_provider(
                session,
                owner_token_hash="owner_hash_test",
                model_config={"provider_config_id": str(other_owner.id)},
            )
        assert exc.value.code == "provider_not_found"

        # capability check on explicit provider
        no_structured = _provider(
            session,
            capabilities={**CAPS, "structured_output": False},
        )
        session.commit()
        with pytest.raises(ProviderResolutionError) as exc:
            resolve_provider(
                session,
                owner_token_hash="owner_hash_test",
                model_config={"provider_config_id": str(no_structured.id)},
                required_capabilities=("structured_output",),
            )
        assert exc.value.code == "provider_capability_missing"
        assert exc.value.details["missing"] == ["structured_output"]

        # explicit provider missing default model
        no_model = _provider(session, default_model=None)
        session.commit()
        with pytest.raises(ProviderResolutionError) as exc:
            resolve_provider(
                session,
                owner_token_hash="owner_hash_test",
                model_config={"provider_config_id": str(no_model.id)},
            )
        assert exc.value.code == "provider_config_invalid"

        # no provider at all for a different kind
        with pytest.raises(ProviderResolutionError) as exc:
            resolve_provider(session, owner_token_hash="owner_hash_test", kind="media")
        assert exc.value.code == "provider_not_configured"
    finally:
        session.close()


def test_resolve_secret_and_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYSTEM_LLM_API_KEY", raising=False)
    from app.core.config import reset_settings_cache

    reset_settings_cache()
    with pytest.raises(ProviderResolutionError) as exc:
        resolve_secret("SYSTEM_LLM_API_KEY", env={})
    assert exc.value.code == "provider_key_missing"
    assert "SYSTEM_LLM_API_KEY" in exc.value.message
    assert TEST_SECRET not in exc.value.message


def test_test_connection_ok_and_auth_error_redaction(
    runtime_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        resolved = resolve_provider(session, owner_token_hash="owner_hash_test")
    finally:
        session.close()

    ok = asyncio.run(probe_connection(resolved, timeout=5))
    assert ok["ok"] is True
    assert ok["response_preview"] == "pong"
    assert ok["adapter"] == "openai_like"

    # Auth error echoes the secret; result must scrub it and never log it.
    runtime_env.state.fail_status = 401
    runtime_env.state.fail_message = f"invalid api key {TEST_SECRET} (Bearer {TEST_SECRET})"
    failed = asyncio.run(probe_connection(resolved, timeout=5))
    runtime_env.state.reset()
    assert failed["ok"] is False
    assert failed["error"]["code"] == "provider_auth_failed"
    serialized = json.dumps(failed)
    assert TEST_SECRET not in serialized
    assert "***" in serialized


def test_build_model_openai_like_requires_base_url(runtime_env, db_url) -> None:
    from app.agent_runtime.models import build_model
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        broken = _provider(session, base_url=None, is_default=True)
        # disable existing owner default conflict not present; explicit select
        session.commit()
        resolved = resolve_provider(
            session,
            owner_token_hash="owner_hash_test",
            model_config={"provider_config_id": str(broken.id)},
        )
        with pytest.raises(ProviderResolutionError) as exc:
            build_model(resolved)
        assert exc.value.code == "provider_config_invalid"
    finally:
        session.close()


def test_build_model_passes_headers_and_expands_uuidgen(runtime_env, db_url) -> None:
    from dataclasses import replace

    from app.agent_runtime.factory import cache_key
    from app.agent_runtime.models import build_model
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        base = resolve_provider(session, owner_token_hash="owner_hash_test")
    finally:
        session.close()

    params = {
        "extra_headers": {
            "x-opencode-session": "!uuidgen",
            "X-Static": "static-value",
        }
    }
    resolved = replace(base, params=params)

    model1 = build_model(resolved)
    model2 = build_model(resolved)
    headers1 = model1.extra_headers
    assert headers1["X-Static"] == "static-value"
    session_header = headers1["x-opencode-session"]
    assert session_header != "!uuidgen"
    assert str(uuid.UUID(session_header)) == session_header
    assert model2.extra_headers == headers1
    # The raw sentinel stays in params so cache keys never embed the generated UUID.
    assert resolved.params["extra_headers"]["x-opencode-session"] == "!uuidgen"

    default_model = build_model(
        replace(base, params={"default_headers": {"x-opencode-session": "!uuidgen"}})
    )
    assert default_model.default_headers == {"x-opencode-session": session_header}

    definition = {
        "id": "agent-1",
        "revision": 1,
        "model_config": {},
        "tools_whitelist": [],
    }
    key_before = cache_key(definition, owner_token_hash="owner_hash_test", resolved=resolved)
    build_model(resolved)
    key_after = cache_key(definition, owner_token_hash="owner_hash_test", resolved=resolved)
    assert key_before == key_after
    different_header = replace(
        base, params={"extra_headers": {"x-opencode-session": "different"}}
    )
    no_headers = replace(base, params={})
    assert key_before != cache_key(
        definition,
        owner_token_hash="owner_hash_test",
        resolved=different_header,
    )
    assert key_before != cache_key(
        definition,
        owner_token_hash="owner_hash_test",
        resolved=no_headers,
    )


def test_build_model_without_headers_keeps_defaults(runtime_env, db_url) -> None:
    from app.agent_runtime.models import build_model
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        resolved = resolve_provider(session, owner_token_hash="owner_hash_test")
    finally:
        session.close()

    model = build_model(resolved)
    assert model.extra_headers is None
    assert model.default_headers is None


def test_build_model_rejects_sensitive_headers_and_scrubs_errors(
    runtime_env, db_url, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    import agno.models.openai as openai_module

    from app.agent_runtime.models import build_model
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        base = resolve_provider(session, owner_token_hash="owner_hash_test")
    finally:
        session.close()

    sensitive_value = "Bearer header-secret-value-999"
    with pytest.raises(ProviderResolutionError) as exc:
        build_model(
            replace(base, params={"extra_headers": {"Authorization": sensitive_value}})
        )
    assert exc.value.code == "provider_config_invalid"
    assert sensitive_value not in exc.value.message
    assert TEST_SECRET not in exc.value.message

    static_header = "header-config-value-12345"

    class FailingModel:
        def __init__(self, **kwargs):
            raise RuntimeError(
                f"boom key={kwargs.get('api_key')} header={static_header}"
            )

    monkeypatch.setattr(openai_module, "OpenAILike", FailingModel)
    with pytest.raises(ProviderResolutionError) as exc:
        build_model(
            replace(base, params={"extra_headers": {"x-custom": static_header}})
        )
    assert exc.value.code == "provider_config_invalid"
    assert static_header not in exc.value.message
    assert TEST_SECRET not in exc.value.message
    assert "***" in exc.value.message


def test_test_connection_sends_extra_headers_with_process_uuid(
    runtime_env, db_url
) -> None:
    from dataclasses import replace

    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        base = resolve_provider(session, owner_token_hash="owner_hash_test")
    finally:
        session.close()
    resolved = replace(
        base, params={"extra_headers": {"x-opencode-session": "!uuidgen"}}
    )

    first = asyncio.run(probe_connection(resolved, timeout=5))
    second = asyncio.run(probe_connection(resolved, timeout=5))
    assert first["ok"] is True
    assert second["ok"] is True
    headers1 = runtime_env.state.requests[0]["headers"]
    headers2 = runtime_env.state.requests[1]["headers"]
    session_header = headers1["x-opencode-session"]
    assert session_header != "!uuidgen"
    assert str(uuid.UUID(session_header)) == session_header
    assert headers2["x-opencode-session"] == session_header


def test_test_connection_scrubs_header_values_in_errors(runtime_env, db_url) -> None:
    from dataclasses import replace

    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        base = resolve_provider(session, owner_token_hash="owner_hash_test")
    finally:
        session.close()
    header_value = "header-error-secret-54321"
    resolved = replace(base, params={"extra_headers": {"x-custom": header_value}})
    runtime_env.state.fail_status = 401
    runtime_env.state.fail_message = f"bad header {header_value} key {TEST_SECRET}"
    failed = asyncio.run(probe_connection(resolved, timeout=5))
    runtime_env.state.reset()
    assert failed["ok"] is False
    serialized = json.dumps(failed)
    assert header_value not in serialized
    assert TEST_SECRET not in serialized
    assert "***" in serialized


def test_unsupported_adapter_and_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", TEST_SECRET)
    from app.core.config import reset_settings_cache

    reset_settings_cache()

    class DummyProvider:
        id = uuid.uuid4()
        kind = "llm"
        scope = "owner"
        owner_token_hash = "x"
        adapter = "carrier_pigeon"
        label = "Dummy"
        base_url = None
        api_key_ref = "SYSTEM_LLM_API_KEY"
        default_model = "dummy"
        enabled = True
        is_default = False
        read_only = False

        def __init__(self) -> None:
            self.params: dict = {}
            self.capabilities = dict(CAPS)

    from app.agent_runtime.models import ResolvedProvider, build_model

    resolved = ResolvedProvider(
        provider=DummyProvider(),
        source="agent_config",
        model="dummy",
        params={},
        capabilities=CAPS,
        required_capabilities=(),
    )
    with pytest.raises(ProviderResolutionError) as exc:
        build_model(resolved)
    assert exc.value.code == "provider_adapter_unsupported"


def test_system_provider_configured_reflects_env(migrated_db) -> None:
    from app.core.db import get_session_factory
    from app.domain.providers import has_system_llm_key, seed_system_defaults

    seed_system_defaults()
    from app.core.config import get_settings

    assert has_system_llm_key(get_settings()) is False
    session = get_session_factory()()
    try:
        resolved_fail = None
        try:
            resolve_provider(session, owner_token_hash="owner_hash_test")
        except ProviderResolutionError as exc:
            resolved_fail = exc.code
        assert resolved_fail == "provider_not_configured"
    finally:
        session.close()
    # helper exported for tests sanity
    assert isinstance(configure_system_provider, object)


@pytest.mark.skipif(
    not (os.environ.get("RUN_REAL_DEEPSEEK_SMOKE") and os.environ.get("DEEPSEEK_API_KEY")),
    reason="real DeepSeek smoke skipped (set RUN_REAL_DEEPSEEK_SMOKE=1 and DEEPSEEK_API_KEY)",
)
def test_real_deepseek_smoke_optional() -> None:
    from app.agent_runtime.models import ResolvedProvider

    class RealProvider:
        id = uuid.uuid4()
        kind = "llm"
        scope = "system"
        owner_token_hash = None
        adapter = "deepseek"
        label = "DeepSeek"
        base_url = None
        api_key_ref = "DEEPSEEK_API_KEY"
        default_model = "deepseek-chat"
        enabled = True
        is_default = True
        read_only = True

        def __init__(self) -> None:
            self.params = {"temperature": 0}
            self.capabilities = dict(CAPS)

    resolved = ResolvedProvider(
        provider=RealProvider(),
        source="system_default",
        model="deepseek-chat",
        params={"temperature": 0},
        capabilities=dict(CAPS),
        required_capabilities=(),
    )
    result = asyncio.run(
        probe_connection(
            resolved,
            env=os.environ,
            timeout=30,
        )
    )
    assert result["ok"] is True, result
