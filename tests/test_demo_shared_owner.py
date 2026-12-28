"""W7-IDENTITY: demo shared-owner mode (ADR-0017)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import query

from app.core.config import (
    DEMO_SHARED_OWNER_TOKEN_DEFAULT,
    Settings,
    reset_settings_cache,
)
from app.core.db import get_session_factory
from app.domain.workspace import ensure_owner, hash_owner_token
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def demo_shared_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_SHARED_OWNER", "true")
    monkeypatch.delenv("DEMO_SHARED_OWNER_TOKEN", raising=False)
    reset_settings_cache()


def test_demo_mode_shares_owner_cookie_and_workspace(
    provider_configured: str, demo_shared_owner: None
) -> None:
    with TestClient(create_app()) as client_a, TestClient(create_app()) as client_b:
        first = client_a.post("/api/session/bootstrap")
        assert first.status_code == 200, first.text
        body_a = first.json()
        assert body_a["owner_created"] is True
        assert body_a["features"]["demo_shared_owner"] is True
        set_cookie = first.headers["set-cookie"]
        lowered = set_cookie.lower()
        assert lowered.startswith("sa_owner=")
        assert "httponly" in lowered
        assert "secure" in lowered
        assert "samesite=lax" in lowered
        assert "path=/" in lowered
        assert "domain=" not in lowered

        second = client_b.post("/api/session/bootstrap")
        assert second.status_code == 200, second.text
        body_b = second.json()
        assert body_b["owner_created"] is False
        assert body_b["default_project"]["id"] == body_a["default_project"]["id"]
        assert body_b["features"]["demo_shared_owner"] is True
        assert second.headers["set-cookie"].split(";", 1)[0] == set_cookie.split(";", 1)[0]
        # The shared token only travels in the HttpOnly Set-Cookie header, never in JSON.
        assert DEMO_SHARED_OWNER_TOKEN_DEFAULT not in first.text
        assert DEMO_SHARED_OWNER_TOKEN_DEFAULT not in second.text

        expected_hash = hash_owner_token(DEMO_SHARED_OWNER_TOKEN_DEFAULT)
        assert query(provider_configured, "SELECT token_hash FROM owners") == [(expected_hash,)]
        assert query(
            provider_configured,
            "SELECT owner_token_hash, key, is_default FROM projects",
        ) == [(expected_hash, "SA", True)]

        cookie_a = set_cookie.split(";", 1)[0]
        cookie_b = second.headers["set-cookie"].split(";", 1)[0]
        headers_a = owner_headers(cookie_a)
        headers_b = owner_headers(cookie_b)

        created = client_a.post("/api/projects", headers=headers_a, json={"name": "共享演示项目"})
        assert created.status_code == 201, created.text
        project_id = created.json()["id"]

        assert client_b.get(f"/api/projects/{project_id}", headers=headers_b).status_code == 200
        listed_b = client_b.get("/api/projects", headers=headers_b).json()
        assert project_id in [item["id"] for item in listed_b["items"]]

        conversation = client_b.post(
            f"/api/projects/{project_id}/conversations",
            headers=headers_b,
            json={"title": "共享会话"},
        )
        assert conversation.status_code == 201, conversation.text
        conversation_id = conversation.json()["id"]
        conversations_a = client_a.get(
            f"/api/projects/{project_id}/conversations", headers=headers_a
        ).json()
        assert conversation_id in [item["id"] for item in conversations_a["items"]]

        # GET /api/session resolves to the shared owner even without a cookie.
        no_cookie = client_b.get("/api/session")
        assert no_cookie.status_code == 200, no_cookie.text
        session = no_cookie.json()
        assert session["default_project_id"] == body_a["default_project"]["id"]
        assert session["project_count"] == 2
        assert session["features"]["demo_shared_owner"] is True

        # An existing per-device cookie is ignored and never creates a new owner row.
        stale = client_a.post(
            "/api/session/bootstrap", headers={"Cookie": "sa_owner=stale-per-device-token"}
        )
        assert stale.status_code == 200, stale.text
        assert stale.json()["default_project"]["id"] == body_a["default_project"]["id"]
        assert stale.headers["set-cookie"].split(";", 1)[0] == cookie_a
        assert query(provider_configured, "SELECT count(*) FROM owners") == [(1,)]
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(2,)]


def test_demo_disabled_keeps_per_device_isolation(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEMO_SHARED_OWNER", raising=False)
    reset_settings_cache()
    with TestClient(create_app()) as client:
        body_a, cookie_a = bootstrap_cookie(client)
        body_b, cookie_b = bootstrap_cookie(client)

        assert cookie_a != cookie_b
        assert body_a["features"]["demo_shared_owner"] is False
        assert body_b["features"]["demo_shared_owner"] is False
        assert body_b["owner_created"] is True
        assert body_a["default_project"]["id"] != body_b["default_project"]["id"]

        created = client.post(
            "/api/projects", headers=owner_headers(cookie_a), json={"name": "A 私有项目"}
        )
        assert created.status_code == 201, created.text
        project_id = created.json()["id"]

        assert (
            client.get(f"/api/projects/{project_id}", headers=owner_headers(cookie_b)).status_code
            == 404
        )
        assert query(provider_configured, "SELECT count(*) FROM owners") == [(2,)]


def test_demo_mode_custom_token_and_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    monkeypatch.delenv("DEMO_SHARED_OWNER", raising=False)
    monkeypatch.delenv("DEMO_SHARED_OWNER_TOKEN", raising=False)

    settings = Settings(_env_file=None)
    assert settings.demo_shared_owner is False
    assert settings.demo_shared_owner_token.get_secret_value() == (
        DEMO_SHARED_OWNER_TOKEN_DEFAULT
    )
    assert DEMO_SHARED_OWNER_TOKEN_DEFAULT not in repr(settings)

    monkeypatch.setenv("DEMO_SHARED_OWNER", "true")
    monkeypatch.setenv("DEMO_SHARED_OWNER_TOKEN", " custom-demo-token ")
    settings = Settings(_env_file=None)
    assert settings.demo_shared_owner is True
    assert settings.demo_shared_owner_token.get_secret_value() == "custom-demo-token"
    assert "custom-demo-token" not in repr(settings)

    monkeypatch.setenv("DEMO_SHARED_OWNER_TOKEN", "   ")
    settings = Settings(_env_file=None)
    assert settings.demo_shared_owner_token.get_secret_value() == (
        DEMO_SHARED_OWNER_TOKEN_DEFAULT
    )


def test_configmap_enables_demo_shared_owner() -> None:
    configmap = (ROOT / "deploy" / "k8s" / "configmap.yaml").read_text(encoding="utf-8")
    assert 'DEMO_SHARED_OWNER: "true"' in configmap


def test_ensure_owner_is_conflict_safe_under_concurrency(provider_configured: str) -> None:
    token_hash = hash_owner_token("concurrent-shared-token")
    barrier = threading.Barrier(2)
    results: list[bool] = []
    errors: list[BaseException] = []

    def worker() -> None:
        session = get_session_factory()()
        try:
            barrier.wait(timeout=5)
            _, created = ensure_owner(session, token_hash)
            session.commit()
            results.append(created)
        except BaseException as exc:  # pragma: no cover - surfaced by assertion
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert errors == []
    assert sorted(results) == [False, True]
    assert query(
        provider_configured,
        "SELECT count(*) FROM owners WHERE token_hash = %s",
        (token_hash,),
    ) == [(1,)]
