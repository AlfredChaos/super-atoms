from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support import PYTHON, run_cmd

from app.core.config import reset_settings_cache
from app.main import create_app


@pytest.fixture(autouse=True)
def _clear_settings_after() -> None:
    reset_settings_cache()
    yield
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
    assert body["checks"]["system_provider"] == "not_implemented"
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
    assert body["checks"]["system_provider"] == "not_implemented"
    assert body["error"]["code"] == "service_unavailable"


def test_ready_503_when_migrations_missing(db_url: str) -> None:
    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["migrations"] in {"missing", "pending"}
    assert body["checks"]["system_provider"] == "not_implemented"
    assert body["error"]["code"] == "service_unavailable"


def test_ready_200_after_setup_and_never_fakes_system_provider(db_url: str) -> None:
    result = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert result.returncode == 0, result.stdout + result.stderr

    with TestClient(create_app()) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "ready",
        "checks": {
            "database": "ok",
            "migrations": "ok",
            "system_provider": "not_implemented",
            "asset_store": "ok",
        },
    }
    assert "system_default" not in body


def test_ready_503_when_asset_store_directory_is_not_writable(
    db_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = run_cmd([PYTHON, "-m", "app.db", "migrate"])
    assert result.returncode == 0, result.stdout + result.stderr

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
    assert body["checks"]["asset_store"] == "error"
    assert body["error"]["code"] == "service_unavailable"
