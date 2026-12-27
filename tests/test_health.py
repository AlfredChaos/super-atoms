from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support import PYTHON, run_cmd

from app.core.config import reset_settings_cache
from app.main import create_app

TEST_PROVIDER_KEY = "sk-test-provider-secret-1234567890"


@pytest.fixture(autouse=True)
def _clear_settings_after() -> None:
    reset_settings_cache()
    yield
    reset_settings_cache()


def _setup_with_provider(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    result = run_cmd(
        [PYTHON, "-m", "app.db", "setup"],
        env={
            "DATABASE_URL": db_url,
            "SYSTEM_LLM_API_KEY": TEST_PROVIDER_KEY,
            "SYSTEM_LLM_API_KEY_REF": "SYSTEM_LLM_API_KEY",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", TEST_PROVIDER_KEY)
    monkeypatch.setenv("SYSTEM_LLM_API_KEY_REF", "SYSTEM_LLM_API_KEY")
    reset_settings_cache()


def test_ready_503_when_database_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:1/unavailable")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()

    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"] == "error"
    assert body["checks"]["system_provider"] == "unknown"
    assert body["error"]["code"] == "service_unavailable"
    assert "postgresql://" not in response.text


def test_ready_503_without_database_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()

    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"] == "error"
    assert body["checks"]["system_provider"] == "unknown"
    assert body["error"]["code"] == "service_unavailable"


def test_ready_503_when_migrations_missing(db_url: str) -> None:
    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["migrations"] in {"missing", "pending"}
    assert body["checks"]["system_provider"] == "missing"
    assert body["error"]["code"] == "service_unavailable"


def test_ready_503_provider_not_configured_without_system_provider(db_url: str) -> None:
    result = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert result.returncode == 0, result.stdout + result.stderr

    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"] == {
        "database": "ok",
        "migrations": "ok",
        "system_provider": "missing",
        "asset_store": "ok",
    }
    assert body["error"]["code"] == "provider_not_configured"


def test_ready_200_after_provider_seed(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_with_provider(db_url, monkeypatch)

    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"] == {
        "database": "ok",
        "migrations": "ok",
        "system_provider": "ok",
        "asset_store": "ok",
    }
    system_default = body["system_default"]
    assert system_default["adapter"] == "deepseek"
    assert system_default["default_model"] == "deepseek-chat"
    assert system_default["provider_id"]
    assert TEST_PROVIDER_KEY not in response.text


def test_ready_503_when_system_provider_disabled(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_with_provider(db_url, monkeypatch)
    from support import execute

    execute(
        db_url,
        "UPDATE provider_configs SET enabled = false WHERE scope = 'system'",
    )
    with TestClient(create_app()) as client:
        # Startup seed re-enables on boot; disable after startup for the check.
        execute(db_url, "UPDATE provider_configs SET enabled = false WHERE scope = 'system'")
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["system_provider"] == "missing"
    assert body["error"]["code"] == "provider_not_configured"


def test_ready_503_when_asset_store_directory_is_not_writable(
    db_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _setup_with_provider(db_url, monkeypatch)

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("DATA_DIR", str(blocker / "assets"))
    reset_settings_cache()

    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["migrations"] == "ok"
    assert body["checks"]["system_provider"] == "ok"
    assert body["checks"]["asset_store"] == "error"
    assert body["error"]["code"] == "service_unavailable"
