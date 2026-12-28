from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, psycopg_conninfo, sqlalchemy_database_url

ROOT = Path(__file__).resolve().parents[1]


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)
    assert "database_url" in str(excinfo.value).lower()


def test_settings_loads_placeholders_and_normalizes_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://USER:PASSWORD@127.0.0.1:5432/super_atoms")
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", "sk-unit-test-secret-1234567890")
    monkeypatch.setenv("SYSTEM_LLM_BASE_URL", "")
    monkeypatch.setenv("WORKER_QUEUES", "default, builds ,,")
    monkeypatch.setenv("WORKER_SHUTDOWN_GRACE_SECONDS", "")
    monkeypatch.setenv("DATA_DIR", "/tmp/super-atoms-data")
    monkeypatch.setenv("AGNO_TELEMETRY", "true")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql://USER:PASSWORD@127.0.0.1:5432/super_atoms"
    assert (
        settings.sqlalchemy_database_url
        == "postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/super_atoms"
    )
    assert settings.psycopg_conninfo == "postgresql://USER:PASSWORD@127.0.0.1:5432/super_atoms"
    assert settings.agno_telemetry is False
    assert settings.worker_queue_list == ["default", "builds"]
    assert settings.worker_shutdown_grace_seconds is None
    assert settings.system_llm_base_url is None
    assert settings.system_llm_api_key is not None
    assert settings.system_llm_api_key.get_secret_value() == "sk-unit-test-secret-1234567890"
    assert "sk-unit-test-secret-1234567890" not in repr(settings)


def test_data_dir_is_non_empty_and_rejects_blank_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://USER:PASSWORD@127.0.0.1:5432/super_atoms")

    monkeypatch.delenv("DATA_DIR", raising=False)
    assert Settings(_env_file=None).data_dir == Path("./data")

    for blank in ("", "   "):
        monkeypatch.setenv("DATA_DIR", blank)
        with pytest.raises(ValidationError) as excinfo:
            Settings(_env_file=None)
        assert "DATA_DIR must not be empty" in str(excinfo.value)

    monkeypatch.setenv("DATA_DIR", " /tmp/super-atoms-data ")
    assert Settings(_env_file=None).data_dir == Path("/tmp/super-atoms-data")


def test_frontend_dist_dir_empty_string_becomes_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://USER:PASSWORD@127.0.0.1:5432/super_atoms")
    monkeypatch.setenv("FRONTEND_DIST_DIR", "")
    assert Settings(_env_file=None).frontend_dist_dir is None

    monkeypatch.setenv("FRONTEND_DIST_DIR", "/app/frontend-dist")
    assert Settings(_env_file=None).frontend_dist_dir == Path("/app/frontend-dist")


def test_url_normalization_helpers() -> None:
    assert sqlalchemy_database_url("postgres://u@h/db") == "postgresql+psycopg://u@h/db"
    assert sqlalchemy_database_url("postgresql://u@h/db") == "postgresql+psycopg://u@h/db"
    assert (
        sqlalchemy_database_url("postgresql+psycopg://u@h/db")
        == "postgresql+psycopg://u@h/db"
    )
    assert psycopg_conninfo("postgresql+psycopg://u@h/db") == "postgresql://u@h/db"
    assert psycopg_conninfo("postgresql://u@h/db") == "postgresql://u@h/db"


def test_agno_telemetry_is_forced_false_before_agno_import() -> None:
    script = """
import os, types
os.environ["AGNO_TELEMETRY"] = "true"
import app
assert os.environ["AGNO_TELEMETRY"] == "false"
os.environ["AGNO_TELEMETRY"] = "true"
import app.core.config
assert os.environ["AGNO_TELEMETRY"] == "false"
from agno.agent._init import set_telemetry
agent = types.SimpleNamespace(telemetry=True)
set_telemetry(agent)
assert agent.telemetry is False
print("ok")
"""
    env = os.environ.copy()
    env["AGNO_TELEMETRY"] = "true"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().endswith("ok")


def test_public_app_domain_default_env_and_empty_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.delenv("PUBLIC_APP_DOMAIN", raising=False)
    assert Settings(_env_file=None).public_app_domain == "alfred-develop.online"

    monkeypatch.setenv("PUBLIC_APP_DOMAIN", " Apps.Example.COM. ")
    assert Settings(_env_file=None).public_app_domain == "apps.example.com"

    for blank in ("", "   "):
        monkeypatch.setenv("PUBLIC_APP_DOMAIN", blank)
        with pytest.raises(ValidationError) as excinfo:
            Settings(_env_file=None)
        assert "PUBLIC_APP_DOMAIN must not be empty" in str(excinfo.value)


def test_system_llm_extra_headers_parses_json_and_normalizes_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.setenv("SYSTEM_LLM_EXTRA_HEADERS", '{"x-opencode-session":"!uuidgen"}')
    assert Settings(_env_file=None).system_llm_extra_headers == {
        "x-opencode-session": "!uuidgen"
    }

    for blank in ("", "   ", "{}", "null"):
        monkeypatch.setenv("SYSTEM_LLM_EXTRA_HEADERS", blank)
        assert Settings(_env_file=None).system_llm_extra_headers is None

    monkeypatch.delenv("SYSTEM_LLM_EXTRA_HEADERS", raising=False)
    assert Settings(_env_file=None).system_llm_extra_headers is None


@pytest.mark.parametrize(
    "raw",
    [
        "not-json",
        '["x-opencode-session"]',
        '{"x-opencode-session": 123}',
        '{"Bad Header": "v"}',
        '{"x-test": "line1\\nline2"}',
    ],
)
def test_system_llm_extra_headers_rejects_invalid_shapes(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.setenv("SYSTEM_LLM_EXTRA_HEADERS", raw)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "header",
    [
        "Authorization",
        "Proxy-Authorization",
        "X-API-Key",
        "api-key",
        "apikey",
        "Cookie",
        "X-Auth-Token",
    ],
)
def test_system_llm_extra_headers_rejects_sensitive_headers(
    monkeypatch: pytest.MonkeyPatch, header: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.setenv(
        "SYSTEM_LLM_EXTRA_HEADERS",
        json.dumps({header: "Bearer must-not-be-stored"}),
    )
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_k8s_configmap_sets_watchdog_run_timeout() -> None:
    configmap = (ROOT / "deploy" / "k8s" / "configmap.yaml").read_text(encoding="utf-8")
    assert 'WATCHDOG_RUN_TIMEOUT_SECONDS: "1800"' in configmap


def test_builder_sandbox_url_default_and_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.delenv("BUILDER_SANDBOX_URL", raising=False)
    assert (
        Settings(_env_file=None).builder_sandbox_url
        == "http://builder-sandbox.super-atoms.svc.cluster.local:8080"
    )

    monkeypatch.setenv("BUILDER_SANDBOX_URL", "http://127.0.0.1:8180")
    assert Settings(_env_file=None).builder_sandbox_url == "http://127.0.0.1:8180"
