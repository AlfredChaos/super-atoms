from __future__ import annotations

import logging

import pytest
from support import PYTHON, execute, query, run_cmd

SECRET = "sk-super-secret-plaintext-987654321"


def test_provider_seed_is_idempotent_and_stores_only_key_ref(db_url: str) -> None:
    env = {
        "DATABASE_URL": db_url,
        "SYSTEM_LLM_API_KEY": SECRET,
        "SYSTEM_LLM_API_KEY_REF": "SYSTEM_LLM_API_KEY",
    }
    first = run_cmd([PYTHON, "-m", "app.db", "setup"], env=env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert SECRET not in first.stdout + first.stderr

    second = run_cmd([PYTHON, "-m", "app.db", "seed"], env=env)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "system_provider: configured" in second.stdout
    assert SECRET not in second.stdout + second.stderr

    rows = query(
        db_url,
        "SELECT id::text, kind, scope, owner_token_hash, adapter, label, base_url, "
        "api_key_ref, default_model, params, capabilities, enabled, is_default, read_only "
        "FROM provider_configs",
    )
    assert len(rows) == 1
    (
        provider_id,
        kind,
        scope,
        owner_token_hash,
        adapter,
        label,
        base_url,
        api_key_ref,
        default_model,
        params,
        capabilities,
        enabled,
        is_default,
        read_only,
    ) = rows[0]
    assert str(provider_id)
    assert kind == "llm"
    assert scope == "system"
    assert owner_token_hash is None
    assert adapter == "deepseek"
    assert label == "DeepSeek"
    assert base_url is None
    assert api_key_ref == "SYSTEM_LLM_API_KEY"
    assert default_model == "deepseek-chat"
    assert params == {}
    assert capabilities == {
        "tool_calling": True,
        "structured_output": True,
        "streaming": True,
        "vision": False,
    }
    assert enabled is True
    assert is_default is True
    assert read_only is True

    dump = query(db_url, "SELECT row_to_json(provider_configs)::text FROM provider_configs")[0][0]
    assert SECRET not in dump
    assert "api_key" not in dump.replace("api_key_ref", "")

    # Re-seeding after a missing row restores the same stable system provider id.
    execute(db_url, "DELETE FROM provider_configs")
    restored = run_cmd([PYTHON, "-m", "app.db", "seed"], env=env)
    assert restored.returncode == 0, restored.stdout + restored.stderr
    restored_rows = query(db_url, "SELECT id::text FROM provider_configs")
    assert restored_rows == [(provider_id,)]

    # Changing adapter/model/ref updates the single row in place.
    updated_env = {
        "DATABASE_URL": db_url,
        "SYSTEM_LLM_API_KEY": SECRET,
        "SYSTEM_LLM_API_KEY_REF": "CUSTOM_LLM_KEY",
        "SYSTEM_LLM_MODEL": "deepseek-reasoner",
        "SYSTEM_LLM_BASE_URL": "https://api.example.com/v1",
    }
    updated = run_cmd([PYTHON, "-m", "app.db", "seed"], env=updated_env)
    assert updated.returncode == 0, updated.stdout + updated.stderr
    rows = query(
        db_url,
        "SELECT id::text, api_key_ref, default_model, base_url FROM provider_configs",
    )
    assert rows == [
        (provider_id, "CUSTOM_LLM_KEY", "deepseek-reasoner", "https://api.example.com/v1")
    ]


def test_provider_seed_writes_removes_and_preserves_extra_headers(db_url: str) -> None:
    base_env = {
        "DATABASE_URL": db_url,
        "SYSTEM_LLM_API_KEY": SECRET,
        "SYSTEM_LLM_API_KEY_REF": "SYSTEM_LLM_API_KEY",
        "SYSTEM_LLM_EXTRA_HEADERS": '{"x-opencode-session":"!uuidgen"}',
    }
    setup = run_cmd([PYTHON, "-m", "app.db", "setup"], env=base_env)
    assert setup.returncode == 0, setup.stdout + setup.stderr
    assert SECRET not in setup.stdout + setup.stderr

    rows = query(db_url, "SELECT params FROM provider_configs")
    assert rows == [({"extra_headers": {"x-opencode-session": "!uuidgen"}},)]

    again = run_cmd([PYTHON, "-m", "app.db", "seed"], env=base_env)
    assert again.returncode == 0, again.stdout + again.stderr
    assert SECRET not in again.stdout + again.stderr
    assert query(db_url, "SELECT params FROM provider_configs") == [
        ({"extra_headers": {"x-opencode-session": "!uuidgen"}},)
    ]

    execute(
        db_url,
        "UPDATE provider_configs SET params = params || '{\"temperature\": 0.2}'::jsonb",
    )
    preserved = run_cmd([PYTHON, "-m", "app.db", "seed"], env=base_env)
    assert preserved.returncode == 0, preserved.stdout + preserved.stderr
    assert query(db_url, "SELECT params FROM provider_configs") == [
        (
            {
                "temperature": 0.2,
                "extra_headers": {"x-opencode-session": "!uuidgen"},
            },
        )
    ]

    cleared_env = {**base_env, "SYSTEM_LLM_EXTRA_HEADERS": ""}
    cleared = run_cmd([PYTHON, "-m", "app.db", "seed"], env=cleared_env)
    assert cleared.returncode == 0, cleared.stdout + cleared.stderr
    assert query(db_url, "SELECT params FROM provider_configs") == [
        ({"temperature": 0.2},)
    ]


def test_seed_without_api_key_creates_no_system_provider(db_url: str) -> None:
    result = run_cmd(
        [PYTHON, "-m", "app.db", "seed"],
        env={"DATABASE_URL": db_url, "SYSTEM_LLM_API_KEY": ""},
    )
    # Tables are not migrated yet; setup first with an empty key.
    assert result.returncode != 0

    setup = run_cmd(
        [PYTHON, "-m", "app.db", "setup"],
        env={"DATABASE_URL": db_url, "SYSTEM_LLM_API_KEY": ""},
    )
    assert setup.returncode == 0, setup.stdout + setup.stderr
    seed = run_cmd(
        [PYTHON, "-m", "app.db", "seed"],
        env={"DATABASE_URL": db_url, "SYSTEM_LLM_API_KEY": ""},
    )
    assert seed.returncode == 0, seed.stdout + seed.stderr
    assert "system_provider: not_configured" in seed.stdout
    assert query(db_url, "SELECT count(*) FROM provider_configs") == [(0,)]
    assert query(
        db_url, "SELECT count(*) FROM agent_definitions WHERE is_template = true"
    ) == [(4,)]


def test_seed_never_logs_plaintext_key(
    provider_configured: str, caplog: pytest.LogCaptureFixture
) -> None:
    from app.domain.providers import seed_system_defaults

    with caplog.at_level(logging.DEBUG):
        result = seed_system_defaults()
    assert result["system_provider"] is True
    assert SECRET not in caplog.text
    assert "sk-test-provider-secret" not in caplog.text
    dump = query(
        provider_configured, "SELECT row_to_json(provider_configs)::text FROM provider_configs"
    )
    for (row_text,) in dump:
        assert "sk-test-provider-secret" not in row_text
