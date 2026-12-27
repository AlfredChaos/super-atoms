from __future__ import annotations

import json

import pytest

from t0_05.providers import (
    DEFAULT_REQUIRED_CAPABILITIES,
    AgentModelConfig,
    ProviderConfig,
    ProviderError,
    build_model,
    llm_call_record,
    resolve_provider,
    seed_provider_configs,
    test_connection as probe_connection,
)

FULL_CAPS = {
    "tool_calling": True,
    "structured_output": True,
    "streaming": True,
    "vision": False,
}


def system_deepseek(**overrides) -> ProviderConfig:
    data = dict(
        id="sys_deepseek",
        kind="llm",
        scope="system",
        adapter="deepseek",
        label="DeepSeek",
        api_key_ref="DEEPSEEK_API_KEY",
        default_model="deepseek-chat",
        capabilities=FULL_CAPS,
        enabled=True,
        is_default=True,
    )
    data.update(overrides)
    return ProviderConfig(**data)


def owner_provider(owner: str = "owner_a", **overrides) -> ProviderConfig:
    data = dict(
        id="pc_owner_mock",
        kind="llm",
        scope="owner",
        owner_token_hash=owner,
        adapter="openai_like",
        label="Owner mock",
        base_url="http://127.0.0.1:1/v1",
        api_key_ref="MOCK_LLM_KEY",
        default_model="mock-model",
        capabilities=FULL_CAPS,
        enabled=True,
        is_default=True,
    )
    data.update(overrides)
    return ProviderConfig(**data)


def error_code(fn, *args, **kwargs) -> str:
    with pytest.raises(ProviderError) as exc_info:
        fn(*args, **kwargs)
    return exc_info.value.code


# ---------------------------------------------------------------------------
# Seeds and config invariants
# ---------------------------------------------------------------------------


def test_seed_provider_configs_has_one_system_default_per_kind():
    seeds = seed_provider_configs()
    llm_defaults = [p for p in seeds if p.kind == "llm" and p.scope == "system" and p.is_default]
    media_defaults = [p for p in seeds if p.kind == "media" and p.scope == "system" and p.is_default]
    assert [p.id for p in llm_defaults] == ["sys_deepseek"]
    assert [p.id for p in media_defaults] == ["sys_media_mock"]
    assert all(p.read_only for p in seeds)
    assert all(p.owner_token_hash is None for p in seeds)
    assert all(p.api_key_ref and "sk-" not in p.api_key_ref for p in seeds)
    deep = llm_defaults[0]
    assert deep.adapter == "deepseek"
    assert deep.default_model == "deepseek-chat"
    for cap in DEFAULT_REQUIRED_CAPABILITIES:
        assert deep.capabilities[cap] is True


def test_provider_config_scope_consistency():
    with pytest.raises(ValueError):
        ProviderConfig(
            id="bad",
            scope="system",
            owner_token_hash="owner_a",
            adapter="deepseek",
            label="bad",
            api_key_ref="KEY",
        )
    with pytest.raises(ValueError):
        ProviderConfig(
            id="bad",
            scope="owner",
            adapter="deepseek",
            label="bad",
            api_key_ref="KEY",
        )


# ---------------------------------------------------------------------------
# Resolution matrix: agent -> owner default -> system default -> explicit error
# ---------------------------------------------------------------------------


def test_resolution_matrix():
    # 1. Agent explicit (owner provider) wins over owner/system defaults.
    providers = [system_deepseek(), owner_provider()]
    resolved = resolve_provider(
        providers,
        owner_token_hash="owner_a",
        model_config=AgentModelConfig(
            provider_config_id="pc_owner_mock",
            model="agent-model",
            params={"temperature": 0.2},
        ),
        required_capabilities=("tool_calling", "structured_output"),
    )
    assert resolved.source == "agent_config"
    assert resolved.provider_id == "pc_owner_mock"
    assert resolved.adapter == "openai_like"
    assert resolved.model == "agent-model"
    assert resolved.params == {"temperature": 0.2}

    # 2. Agent explicit system provider + model override.
    resolved = resolve_provider(
        [system_deepseek(), owner_provider()],
        owner_token_hash="owner_a",
        model_config=AgentModelConfig(provider_config_id="sys_deepseek", model="deepseek-v4-pro"),
    )
    assert resolved.source == "agent_config"
    assert resolved.provider_id == "sys_deepseek"
    assert resolved.model == "deepseek-v4-pro"

    # 3. No agent override: owner default wins over system default.
    resolved = resolve_provider(
        [system_deepseek(), owner_provider()],
        owner_token_hash="owner_a",
        model_config=AgentModelConfig(),
    )
    assert resolved.source == "owner_default"
    assert resolved.provider_id == "pc_owner_mock"

    # 4. No owner default: system default.
    resolved = resolve_provider(
        [system_deepseek(), owner_provider(is_default=False)],
        owner_token_hash="owner_a",
    )
    assert resolved.source == "system_default"
    assert resolved.provider_id == "sys_deepseek"
    assert resolved.model == "deepseek-chat"

    # 5. Nothing configured: explicit error, no implicit model.
    assert error_code(resolve_provider, [], owner_token_hash="owner_a") == "provider_not_configured"

    # 6. Agent references a missing provider: no fallback to system/owner defaults.
    assert (
        error_code(
            resolve_provider,
            [system_deepseek(), owner_provider()],
            owner_token_hash="owner_a",
            model_config=AgentModelConfig(provider_config_id="pc_missing"),
        )
        == "provider_not_found"
    )

    # 7. Cross-owner reference is indistinguishable from missing (no leak, no fallback).
    assert (
        error_code(
            resolve_provider,
            [system_deepseek(), owner_provider(owner="owner_b")],
            owner_token_hash="owner_a",
            model_config=AgentModelConfig(provider_config_id="pc_owner_mock"),
        )
        == "provider_not_found"
    )

    # 7b. Owner A default is not selected for owner B.
    resolved = resolve_provider(
        [system_deepseek(), owner_provider(owner="owner_a")],
        owner_token_hash="owner_b",
    )
    assert resolved.source == "system_default"
    assert resolved.provider_id == "sys_deepseek"

    # 8. Explicitly selected disabled provider fails, even though defaults exist.
    disabled_explicit = owner_provider(id="pc_disabled", is_default=True, enabled=False)
    assert (
        error_code(
            resolve_provider,
            [system_deepseek(), owner_provider(), disabled_explicit],
            owner_token_hash="owner_a",
            model_config=AgentModelConfig(provider_config_id="pc_disabled"),
        )
        == "provider_disabled"
    )

    # 9. Disabled owner default fails, no silent fallback to system default.
    assert (
        error_code(
            resolve_provider,
            [system_deepseek(), owner_provider(enabled=False)],
            owner_token_hash="owner_a",
        )
        == "provider_disabled"
    )

    # 10. Disabled system default fails loudly.
    assert error_code(resolve_provider, [system_deepseek(enabled=False)], owner_token_hash="owner_a") == "provider_disabled"

    # 11. Insufficient capabilities fail, never silently switch provider/model.
    weak = owner_provider(
        id="pc_no_structured",
        capabilities={"tool_calling": True, "structured_output": False, "streaming": True},
    )
    with pytest.raises(ProviderError) as exc_info:
        resolve_provider(
            [system_deepseek(), weak],
            owner_token_hash="owner_a",
            model_config=AgentModelConfig(provider_config_id="pc_no_structured"),
            required_capabilities=("tool_calling", "structured_output"),
        )
    err = exc_info.value
    assert err.code == "provider_capability_missing"
    assert err.details["missing"] == ["structured_output"]
    assert err.details["adapter"] == "openai_like"

    # 12. Missing default_model and no agent model -> config invalid.
    assert (
        error_code(
            resolve_provider,
            [owner_provider(default_model=None)],
            owner_token_hash="owner_a",
        )
        == "provider_config_invalid"
    )

    # 13. Explicit wrong kind -> config invalid.
    media = ProviderConfig(
        id="pc_media",
        kind="media",
        scope="owner",
        owner_token_hash="owner_a",
        adapter="mock",
        label="media",
        api_key_ref="MOCK_MEDIA_API_KEY",
        default_model="mock-media-1",
    )
    assert (
        error_code(
            resolve_provider,
            [system_deepseek(), media],
            owner_token_hash="owner_a",
            model_config=AgentModelConfig(provider_config_id="pc_media"),
        )
        == "provider_config_invalid"
    )

    # 14. Multiple owner defaults -> config invalid, not arbitrary pick.
    assert (
        error_code(
            resolve_provider,
            [
                system_deepseek(),
                owner_provider(id="pc_a"),
                owner_provider(id="pc_b"),
            ],
            owner_token_hash="owner_a",
        )
        == "provider_config_invalid"
    )

    # 15. Media default resolves via system seed.
    media_seed = [p for p in seed_provider_configs() if p.kind == "media"][0]
    resolved = resolve_provider(
        [media_seed],
        owner_token_hash="owner_a",
        kind="media",
        required_capabilities=("image",),
    )
    assert resolved.source == "system_default"
    assert resolved.adapter == "mock"


# ---------------------------------------------------------------------------
# Adapter construction errors (dependency / key / config)
# ---------------------------------------------------------------------------


def test_missing_key_is_explicit_and_names_only_ref():
    providers = [system_deepseek()]
    resolved = resolve_provider(
        providers,
        owner_token_hash="owner_a",
        required_capabilities=("tool_calling",),
    )
    with pytest.raises(ProviderError) as exc_info:
        build_model(resolved, env={})
    err = exc_info.value
    assert err.code == "provider_key_missing"
    assert "DEEPSEEK_API_KEY" in err.message
    assert "sk-" not in json.dumps(err.to_dict())


def test_openai_like_requires_base_url():
    provider = owner_provider(base_url=None)
    resolved = resolve_provider([provider], owner_token_hash="owner_a")
    with pytest.raises(ProviderError) as exc_info:
        build_model(resolved, env={"MOCK_LLM_KEY": "dummy"})
    assert exc_info.value.code == "provider_config_invalid"


def test_missing_optional_dependency_is_explicit():
    provider = ProviderConfig(
        id="pc_anthropic",
        scope="owner",
        owner_token_hash="owner_a",
        adapter="anthropic",
        label="Anthropic",
        api_key_ref="ANTHROPIC_API_KEY",
        default_model="claude-sonnet-4-5",
        capabilities=FULL_CAPS,
        is_default=True,
    )
    resolved = resolve_provider([provider], owner_token_hash="owner_a")
    with pytest.raises(ProviderError) as exc_info:
        build_model(resolved, env={"ANTHROPIC_API_KEY": "dummy"})
    assert exc_info.value.code == "provider_dependency_missing"
    assert "anthropic" in str(exc_info.value).lower()


def test_unknown_adapter_is_explicit():
    provider = owner_provider(adapter="carrier_pigeon")
    resolved = resolve_provider([provider], owner_token_hash="owner_a")
    with pytest.raises(ProviderError) as exc_info:
        build_model(resolved, env={"MOCK_LLM_KEY": "dummy"})
    assert exc_info.value.code == "provider_adapter_unsupported"


def test_native_and_openai_like_models_constructed():
    from agno.models.deepseek import DeepSeek
    from agno.models.openai import OpenAILike

    ds = resolve_provider([system_deepseek()], owner_token_hash="owner_a")
    ds_model = build_model(ds, env={"DEEPSEEK_API_KEY": "sk-dummy-deepseek"})
    assert isinstance(ds_model, DeepSeek)
    assert ds_model.id == "deepseek-chat"

    ol = resolve_provider([owner_provider()], owner_token_hash="owner_a")
    ol_model = build_model(ol, env={"MOCK_LLM_KEY": "sk-dummy-mock"})
    assert isinstance(ol_model, OpenAILike)
    assert ol_model.id == "mock-model"


# ---------------------------------------------------------------------------
# probe_connection against local mock endpoint (no real network / real keys)
# ---------------------------------------------------------------------------


async def test_test_connection_openai_like_against_mock_endpoint(mock_llm):
    provider = owner_provider(base_url=mock_llm.base_url)
    resolved = resolve_provider(
        [provider],
        owner_token_hash="owner_a",
        required_capabilities=("tool_calling", "structured_output"),
    )
    result = await probe_connection(resolved, env={"MOCK_LLM_KEY": "sk-mock-not-real"})
    assert result["ok"] is True
    assert result["adapter"] == "openai_like"
    assert result["model"] == "mock-model"
    assert result["error"] is None
    assert result["latency_ms"] >= 0
    assert len(mock_llm.state.requests) == 1
    request = mock_llm.state.requests[0]
    assert request["model"] == "mock-model"
    assert request["has_auth_header"] is True
    assert request["tool_names"] == []

    override = await probe_connection(
        resolved,
        env={"MOCK_LLM_KEY": "sk-mock-not-real"},
        model_override="mock-model-override",
    )
    assert override["ok"] is True
    assert override["model"] == "mock-model-override"
    assert mock_llm.state.requests[-1]["model"] == "mock-model-override"


async def test_test_connection_deepseek_native_against_mock_base_url(mock_llm):
    # Native Agno DeepSeek adapter exercised against the local OpenAI-compatible
    # endpoint; real DeepSeek connectivity remains [未验证] without a real key.
    provider = system_deepseek(base_url=mock_llm.base_url)
    resolved = resolve_provider(
        [provider],
        owner_token_hash="owner_a",
        required_capabilities=("tool_calling", "structured_output"),
    )
    model = build_model(resolved, env={"DEEPSEEK_API_KEY": "sk-dummy-deepseek"})
    assert type(model).__name__ == "DeepSeek"
    result = await probe_connection(resolved, env={"DEEPSEEK_API_KEY": "sk-dummy-deepseek"})
    assert result["ok"] is True
    assert result["adapter"] == "deepseek"
    assert result["model"] == "deepseek-chat"
    assert mock_llm.state.requests[-1]["model"] == "deepseek-chat"


async def test_test_connection_real_deepseek_without_key_fails_fast():
    # Default base_url points to https://api.deepseek.com; without a key no
    # network call is made and the error is explicit.
    resolved = resolve_provider([system_deepseek()], owner_token_hash="owner_a")
    result = await probe_connection(resolved, env={})
    assert result["ok"] is False
    assert result["error"]["code"] == "provider_key_missing"
    assert "DEEPSEEK_API_KEY" in result["error"]["message"]


async def test_test_connection_never_leaks_secret(mock_llm, capsys):
    secret = "sk-super-secret-1234567890"
    provider = owner_provider(base_url=mock_llm.base_url)
    resolved = resolve_provider([provider], owner_token_hash="owner_a")
    mock_llm.state.fail_status = 401
    mock_llm.state.fail_message = f"invalid api key {secret} (Bearer {secret})"
    result = await probe_connection(resolved, env={"MOCK_LLM_KEY": secret})
    serialized = json.dumps(result)
    captured = capsys.readouterr()
    assert result["ok"] is False
    assert result["error"] is not None
    assert secret not in serialized
    assert "sk-super-secret" not in serialized
    assert result["error"]["code"] == "provider_auth_failed"
    assert secret not in captured.out
    assert secret not in captured.err


async def test_test_connection_success_does_not_leak_secret(mock_llm):
    secret = "sk-super-secret-success-987654"
    provider = owner_provider(base_url=mock_llm.base_url)
    resolved = resolve_provider([provider], owner_token_hash="owner_a")
    result = await probe_connection(resolved, env={"MOCK_LLM_KEY": secret})
    assert result["ok"] is True
    assert secret not in json.dumps(result)


def test_llm_call_record_shape_has_no_secret():
    provider = owner_provider()
    resolved = resolve_provider(
        [provider],
        owner_token_hash="owner_a",
        required_capabilities=DEFAULT_REQUIRED_CAPABILITIES,
    )
    record = llm_call_record(
        resolved,
        ok=True,
        latency_ms=12,
        run_id="run_1",
    )
    assert record["provider_config_id"] == "pc_owner_mock"
    assert record["adapter"] == "openai_like"
    assert record["model"] == "mock-model"
    assert record["source"] == "owner_default"
    assert record["capabilities"]["tool_calling"] is True
    assert record["required_capabilities"] == list(DEFAULT_REQUIRED_CAPABILITIES)
    assert record["run_id"] == "run_1"
    assert "MOCK_LLM_KEY" not in json.dumps(record)
