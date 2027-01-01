from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.static import (
    has_unsafe_segments,
    is_protected_path,
    resolve_frontend_dist,
    resolve_safe_file,
)
from app.core.config import reset_settings_cache
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
SPA_SENTINEL = "SUPER_ATOMS_SPA_SENTINEL"
TEST_APP_DOMAIN = "apps.example.test"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text(
        f"<!doctype html><title>{SPA_SENTINEL}</title><div id='root'></div>",
        encoding="utf-8",
    )
    (assets / "app.js").write_text("console.log('super-atoms');", encoding="utf-8")
    (assets / "styles.css").write_text("body{color:#222}", encoding="utf-8")
    (assets / "logo.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8"
    )
    (assets / "data.json").write_text('{"ok":true}', encoding="utf-8")
    return root


def _make_app(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    frontend_dist_dir: Path | str | None,
) -> FastAPI:
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:1/unused")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PUBLIC_APP_DOMAIN", TEST_APP_DOMAIN)
    if frontend_dist_dir is None:
        monkeypatch.delenv("FRONTEND_DIST_DIR", raising=False)
    else:
        monkeypatch.setenv("FRONTEND_DIST_DIR", str(frontend_dist_dir))
    reset_settings_cache()
    return create_app()


def test_static_disabled_when_frontend_dist_dir_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    application = _make_app(monkeypatch, tmp_path, None)
    with TestClient(application) as client:
        assert client.get("/").status_code == 404
        assert client.get("/projects/123").status_code == 404
        assert client.get("/health/live").status_code == 200
    assert set(application.openapi()["paths"]) == {
        "/health/live",
        "/health/ready",
        "/api/session/bootstrap",
        "/api/session",
        "/api/home",
        "/api/home/messages",
        "/api/projects",
        "/api/projects/{project_id}",
        "/api/projects/{project_id}/set-default",
        "/api/projects/{project_id}/overview",
        "/api/projects/{project_id}/issues",
        "/api/issues/{issue_id}",
        "/api/issues/{issue_id}/dependencies",
        "/api/issues/{issue_id}/dependencies/{depends_on_issue_id}",
        "/api/issues/{issue_id}/dispatch",
        "/api/projects/{project_id}/conversations",
        "/api/conversations/{conversation_id}",
        "/api/conversations/{conversation_id}/team",
        "/api/conversations/{conversation_id}/messages",
        "/api/conversations/{conversation_id}/stop",
        "/api/messages/{message_id}",
        "/api/projects/{project_id}/cards",
        "/api/cards/{card_id}",
        "/api/cards/{card_id}/actions",
        "/api/requests/{request_id}",
        "/api/requests/{request_id}/respond",
        "/api/projects/{project_id}/events",
        "/api/projects/{project_id}/versions",
        "/api/projects/{project_id}/versions/tree",
        "/api/projects/{project_id}/versions/{version_id}/preview-link",
        "/api/projects/{project_id}/versions/{version_id}/restore",
        "/api/versions/{version_id}",
        "/api/versions/{version_id}/files",
        "/api/versions/{version_id}/files/{path}",
        "/api/versions/{version_id}/diff",
        "/api/projects/{project_id}/publish",
        "/api/projects/{project_id}/unpublish",
        "/api/apps/{namespace}/state",
        "/api/apps/{namespace}/state/batch",
        "/api/apps/{namespace}/state/{key}",
        "/api/projects/{project_id}/agents",
        "/api/agents/{agent_id}",
        "/api/agents/{agent_id}/skills",
        "/api/skills/catalog",
        "/api/skills/catalog/{skill_id}",
        "/api/skills/catalog/{skill_id}/install",
        "/api/skills/installed",
        "/api/skills/installed/{owner_skill_id}",
        "/api/skills/installed/{owner_skill_id}/files/{path}",
        "/api/providers",
        "/api/providers/secret-refs",
        "/api/providers/{provider_id}",
        "/api/providers/{provider_id}/test",
        "/api/providers/{provider_id}/set-default",
        "/api/settings/llm",
        "/api/eval/suites",
        "/api/eval/runs",
        "/api/eval/runs/{run_id}",
        "/api/eval/runs/{run_id}/report",
        "/api/eval/runs/{run_id}/cancel",
        "/api/eval/summary",
        "/api/eval/disagreements",
        "/api/eval/disagreements/{disagreement_id}/resolve",
        "/api/projects/{project_id}/feedback",
        "/api/projects/{project_id}/decisions/{decision_id}/feedback",
        "/api/projects/{project_id}/schedules",
        "/api/schedules/{schedule_id}",
        "/api/schedules/{schedule_id}/run-now",
        "/api/schedules/preview",
        "/api/projects/{project_id}/webhooks",
        "/api/webhooks/{webhook_id}",
        "/api/webhooks/{webhook_id}/rotate-secret",
        "/api/projects/{project_id}/memory",
        "/api/projects/{project_id}/memory/{file}",
        "/api/projects/{project_id}/policy",
        "/api/projects/{project_id}/inbox-events",
        "/api/projects/{project_id}/tickets",
        "/api/tickets/{ticket_id}",
        "/api/tickets/{ticket_id}/stop",
        "/api/tickets/{ticket_id}/retry",
        "/api/projects/{project_id}/decisions",
        "/api/projects/{project_id}/needs-you",
        "/api/projects/{project_id}/outbox-messages",
        "/api/projects/{project_id}/look-around",
        "/api/projects/{project_id}/assets",
        "/api/projects/{project_id}/assets/generate",
        "/api/assets/{asset_id}",
        "/api/assets/{asset_id}/content",
        "/api/assets/{asset_id}/thumbnail",
        "/api/assets/{asset_id}/retry",
        "/api/assets/{asset_id}/cancel",
        "/api/projects/{project_id}/asset-jobs",
        "/api/asset-jobs/{job_id}",
        "/api/asset-jobs/{job_id}/retry",
        "/api/asset-jobs/{job_id}/cancel",
        "/api/projects/{project_id}/canvas",
        "/api/projects/{project_id}/canvas/viewport",
        "/api/projects/{project_id}/canvas/nodes",
        "/api/projects/{project_id}/canvas/nodes/{node_id}",
        "/api/projects/{project_id}/canvas/groups",
        "/api/projects/{project_id}/canvas/groups/{group_id}",
        "/api/connectors/toolkits",
        "/api/connectors/accounts",
        "/api/connectors/accounts/connect",
        "/api/connectors/accounts/{account_id}",
        "/api/connectors/accounts/{account_id}/verify",
        "/api/connectors/oauth/callback",
        "/api/connectors/oauth/mock-authorize",
        "/api/agents/{agent_id}/tool-grants",
    }


def test_static_disabled_when_directory_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    application = _make_app(monkeypatch, tmp_path, tmp_path / "missing-dist")
    with TestClient(application) as client:
        response = client.get("/")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
        assert client.get("/projects/123").status_code == 404
        assert client.get("/health/live").status_code == 200


def test_static_disabled_when_index_html_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    empty_dist = tmp_path / "empty-dist"
    (empty_dist / "assets").mkdir(parents=True)
    (empty_dist / "assets" / "app.js").write_text("x", encoding="utf-8")

    application = _make_app(monkeypatch, tmp_path, empty_dist)
    with TestClient(application) as client:
        assert client.get("/").status_code == 404
        assert client.get("/assets/app.js").status_code == 404
        assert client.get("/health/live").status_code == 200


def test_root_and_static_assets_have_correct_content_and_mime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    application = _make_app(monkeypatch, tmp_path, dist)
    with TestClient(application) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert index.headers["content-type"].startswith("text/html")
        assert index.headers.get("X-Request-Id")
        csp = index.headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "script-src 'self' https://static.cloudflareinsights.com" in csp
        assert "img-src 'self' data: blob:" in csp
        assert "connect-src 'self'" in csp
        assert "object-src 'none'" in csp
        assert "base-uri 'self'" in csp
        assert "frame-ancestors 'none'" in csp
        assert f"frame-src https://*.{TEST_APP_DOMAIN}" in csp
        assert index.headers["x-content-type-options"] == "nosniff"
        assert index.headers["referrer-policy"] == "no-referrer"
        assert SPA_SENTINEL in index.text

        explicit_index = client.get("/index.html")
        assert explicit_index.status_code == 200
        assert SPA_SENTINEL in explicit_index.text

        js = client.get("/assets/app.js")
        assert js.status_code == 200
        assert js.headers["content-type"].startswith("text/javascript")
        assert js.text == "console.log('super-atoms');"

        css = client.get("/assets/styles.css")
        assert css.status_code == 200
        assert css.headers["content-type"].startswith("text/css")
        assert css.text == "body{color:#222}"

        svg = client.get("/assets/logo.svg")
        assert svg.status_code == 200
        assert svg.headers["content-type"].startswith("image/svg+xml")

        data = client.get("/assets/data.json")
        assert data.status_code == 200
        assert data.headers["content-type"].startswith("application/json")
        assert data.json() == {"ok": True}

        missing_asset = client.get("/assets/missing.js")
        assert missing_asset.status_code == 404
        assert missing_asset.json()["error"]["code"] == "not_found"


def test_spa_history_routes_fall_back_to_index(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    application = _make_app(monkeypatch, tmp_path, dist)
    with TestClient(application) as client:
        for path in ("/projects/123", "/eval", "/projects/123?tab=files", "/skills"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.headers["content-type"].startswith("text/html")
            assert SPA_SENTINEL in response.text
            assert response.headers.get("X-Request-Id")

        head = client.head("/eval")
        assert head.status_code == 200
        assert head.content == b""
        assert head.headers["content-type"].startswith("text/html")


def test_protected_paths_are_not_hijacked_by_static_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    # A file inside dist must not make a protected API prefix servable.
    (dist / "api").mkdir()
    (dist / "api" / "nonexistent").write_text("SHOULD_NOT_SERVE", encoding="utf-8")
    (dist / "docs").mkdir()
    (dist / "docs" / "index.html").write_text(SPA_SENTINEL, encoding="utf-8")

    application = _make_app(monkeypatch, tmp_path, dist)
    with TestClient(application) as client:
        for path in (
            "/api/nonexistent",
            "/health/nope",
            "/internal/thing",
            "/mcp/foo",
            "/skills/foo",
            "/artifacts/foo",
        ):
            response = client.get(path)
            assert response.status_code == 404, path
            assert response.json()["error"]["code"] == "not_found", path
            assert SPA_SENTINEL not in response.text, path
            assert "SHOULD_NOT_SERVE" not in response.text, path

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        assert openapi.headers["content-type"].startswith("application/json")
        assert set(openapi.json()["paths"]) == {
        "/health/live",
        "/health/ready",
        "/api/session/bootstrap",
        "/api/session",
        "/api/home",
        "/api/home/messages",
        "/api/projects",
        "/api/projects/{project_id}",
        "/api/projects/{project_id}/set-default",
        "/api/projects/{project_id}/overview",
        "/api/projects/{project_id}/issues",
        "/api/issues/{issue_id}",
        "/api/issues/{issue_id}/dependencies",
        "/api/issues/{issue_id}/dependencies/{depends_on_issue_id}",
        "/api/issues/{issue_id}/dispatch",
        "/api/projects/{project_id}/conversations",
        "/api/conversations/{conversation_id}",
        "/api/conversations/{conversation_id}/team",
        "/api/conversations/{conversation_id}/messages",
        "/api/conversations/{conversation_id}/stop",
        "/api/messages/{message_id}",
        "/api/projects/{project_id}/cards",
        "/api/cards/{card_id}",
        "/api/cards/{card_id}/actions",
        "/api/requests/{request_id}",
        "/api/requests/{request_id}/respond",
        "/api/projects/{project_id}/events",
        "/api/projects/{project_id}/versions",
        "/api/projects/{project_id}/versions/tree",
        "/api/projects/{project_id}/versions/{version_id}/preview-link",
        "/api/projects/{project_id}/versions/{version_id}/restore",
        "/api/versions/{version_id}",
        "/api/versions/{version_id}/files",
        "/api/versions/{version_id}/files/{path}",
        "/api/versions/{version_id}/diff",
        "/api/projects/{project_id}/publish",
        "/api/projects/{project_id}/unpublish",
        "/api/apps/{namespace}/state",
        "/api/apps/{namespace}/state/batch",
        "/api/apps/{namespace}/state/{key}",
        "/api/projects/{project_id}/agents",
        "/api/agents/{agent_id}",
        "/api/agents/{agent_id}/skills",
        "/api/skills/catalog",
        "/api/skills/catalog/{skill_id}",
        "/api/skills/catalog/{skill_id}/install",
        "/api/skills/installed",
        "/api/skills/installed/{owner_skill_id}",
        "/api/skills/installed/{owner_skill_id}/files/{path}",
        "/api/providers",
        "/api/providers/secret-refs",
        "/api/providers/{provider_id}",
        "/api/providers/{provider_id}/test",
        "/api/providers/{provider_id}/set-default",
        "/api/settings/llm",
        "/api/eval/suites",
        "/api/eval/runs",
        "/api/eval/runs/{run_id}",
        "/api/eval/runs/{run_id}/report",
        "/api/eval/runs/{run_id}/cancel",
        "/api/eval/summary",
        "/api/eval/disagreements",
        "/api/eval/disagreements/{disagreement_id}/resolve",
        "/api/projects/{project_id}/feedback",
        "/api/projects/{project_id}/decisions/{decision_id}/feedback",
        "/api/projects/{project_id}/schedules",
        "/api/schedules/{schedule_id}",
        "/api/schedules/{schedule_id}/run-now",
        "/api/schedules/preview",
        "/api/projects/{project_id}/webhooks",
        "/api/webhooks/{webhook_id}",
        "/api/webhooks/{webhook_id}/rotate-secret",
        "/api/projects/{project_id}/memory",
        "/api/projects/{project_id}/memory/{file}",
        "/api/projects/{project_id}/policy",
        "/api/projects/{project_id}/inbox-events",
        "/api/projects/{project_id}/tickets",
        "/api/tickets/{ticket_id}",
        "/api/tickets/{ticket_id}/stop",
        "/api/tickets/{ticket_id}/retry",
        "/api/projects/{project_id}/decisions",
        "/api/projects/{project_id}/needs-you",
        "/api/projects/{project_id}/outbox-messages",
        "/api/projects/{project_id}/look-around",
        "/api/projects/{project_id}/assets",
        "/api/projects/{project_id}/assets/generate",
        "/api/assets/{asset_id}",
        "/api/assets/{asset_id}/content",
        "/api/assets/{asset_id}/thumbnail",
        "/api/assets/{asset_id}/retry",
        "/api/assets/{asset_id}/cancel",
        "/api/projects/{project_id}/asset-jobs",
        "/api/asset-jobs/{job_id}",
        "/api/asset-jobs/{job_id}/retry",
        "/api/asset-jobs/{job_id}/cancel",
        "/api/projects/{project_id}/canvas",
        "/api/projects/{project_id}/canvas/viewport",
        "/api/projects/{project_id}/canvas/nodes",
        "/api/projects/{project_id}/canvas/nodes/{node_id}",
        "/api/projects/{project_id}/canvas/groups",
        "/api/projects/{project_id}/canvas/groups/{group_id}",
        "/api/connectors/toolkits",
        "/api/connectors/accounts",
        "/api/connectors/accounts/connect",
        "/api/connectors/accounts/{account_id}",
        "/api/connectors/accounts/{account_id}/verify",
        "/api/connectors/oauth/callback",
        "/api/connectors/oauth/mock-authorize",
        "/api/agents/{agent_id}/tool-grants",
    }

        for docs_path in ("/docs", "/redoc"):
            docs = client.get(docs_path)
            assert docs.status_code == 200, docs_path
            assert docs.headers["content-type"].startswith("text/html")
            assert SPA_SENTINEL not in docs.text

        live = client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "alive", "service": "super-atoms"}


def test_traversal_and_symlink_escape_are_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    outside_secret = tmp_path / "outside-secret.txt"
    outside_secret.write_text("OUTSIDE-SECRET-DATA", encoding="utf-8")
    (dist / "leak.txt").symlink_to(outside_secret)
    (dist / "escape").symlink_to(tmp_path, target_is_directory=True)

    application = _make_app(monkeypatch, tmp_path, dist)
    with TestClient(application) as client:
        for path in ("/leak.txt", "/escape/outside-secret.txt"):
            response = client.get(path)
            assert response.status_code == 404, path
            assert response.json()["error"]["code"] == "not_found", path
            assert "OUTSIDE-SECRET-DATA" not in response.text


async def _raw_asgi_get(application: FastAPI, path: str) -> tuple[int, bytes]:
    messages: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8", "surrogateescape"),
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "root_path": "",
    }
    await application(scope, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return int(start["status"]), body


async def test_raw_unsafe_paths_are_rejected_not_served(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    (tmp_path / "outside-secret.txt").write_text("OUTSIDE-SECRET-DATA", encoding="utf-8")
    application = _make_app(monkeypatch, tmp_path, dist)
    for path in (
        "/../outside-secret.txt",
        "/assets/../../outside-secret.txt",
        "/assets\\..\\outside-secret.txt",
        "/assets/app.js\x00.png",
    ):
        status, body = await _raw_asgi_get(application, path)
        assert status == 404, path
        parsed = json.loads(body)
        assert parsed["error"]["code"] == "not_found", path
        assert b"OUTSIDE-SECRET-DATA" not in body


def test_static_path_helpers_and_dist_resolution(tmp_path: Path) -> None:
    root = tmp_path / "dist"
    root.mkdir()
    (root / "index.html").write_text("ok", encoding="utf-8")
    (root / "app.js").write_text("ok", encoding="utf-8")

    assert has_unsafe_segments("../etc/passwd") is True
    assert has_unsafe_segments("assets\\app.js") is True
    assert has_unsafe_segments("assets/app.js") is False
    assert is_protected_path("/api") is True
    assert is_protected_path("/api/projects") is True
    assert is_protected_path("/apiary") is False
    assert is_protected_path("/openapi.json") is True
    assert is_protected_path("/projects/123") is False
    assert is_protected_path("/skills") is False
    assert is_protected_path("/skills/foo") is True

    assert resolve_safe_file(root, "/app.js") == ("ok", (root / "app.js").resolve())
    assert resolve_safe_file(root, "/missing.js") == ("missing", None)
    assert resolve_safe_file(root, "/../app.js") == ("rejected", None)

    resolved = resolve_frontend_dist(root)
    assert resolved == (root.resolve(), (root / "index.html").resolve())
    assert resolve_frontend_dist(tmp_path / "missing") is None

    escaping = tmp_path / "escaping-dist"
    escaping.mkdir()
    outside = tmp_path / "outside-index.html"
    outside.write_text("outside", encoding="utf-8")
    (escaping / "index.html").symlink_to(outside)
    assert resolve_frontend_dist(escaping) is None


def test_openapi_export_still_works_with_static_enabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dist: Path
) -> None:
    application = _make_app(monkeypatch, tmp_path, dist)
    assert set(application.openapi()["paths"]) == {
        "/health/live",
        "/health/ready",
        "/api/session/bootstrap",
        "/api/session",
        "/api/home",
        "/api/home/messages",
        "/api/projects",
        "/api/projects/{project_id}",
        "/api/projects/{project_id}/set-default",
        "/api/projects/{project_id}/overview",
        "/api/projects/{project_id}/issues",
        "/api/issues/{issue_id}",
        "/api/issues/{issue_id}/dependencies",
        "/api/issues/{issue_id}/dependencies/{depends_on_issue_id}",
        "/api/issues/{issue_id}/dispatch",
        "/api/projects/{project_id}/conversations",
        "/api/conversations/{conversation_id}",
        "/api/conversations/{conversation_id}/team",
        "/api/conversations/{conversation_id}/messages",
        "/api/conversations/{conversation_id}/stop",
        "/api/messages/{message_id}",
        "/api/projects/{project_id}/cards",
        "/api/cards/{card_id}",
        "/api/cards/{card_id}/actions",
        "/api/requests/{request_id}",
        "/api/requests/{request_id}/respond",
        "/api/projects/{project_id}/events",
        "/api/projects/{project_id}/versions",
        "/api/projects/{project_id}/versions/tree",
        "/api/projects/{project_id}/versions/{version_id}/preview-link",
        "/api/projects/{project_id}/versions/{version_id}/restore",
        "/api/versions/{version_id}",
        "/api/versions/{version_id}/files",
        "/api/versions/{version_id}/files/{path}",
        "/api/versions/{version_id}/diff",
        "/api/projects/{project_id}/publish",
        "/api/projects/{project_id}/unpublish",
        "/api/apps/{namespace}/state",
        "/api/apps/{namespace}/state/batch",
        "/api/apps/{namespace}/state/{key}",
        "/api/projects/{project_id}/agents",
        "/api/agents/{agent_id}",
        "/api/agents/{agent_id}/skills",
        "/api/skills/catalog",
        "/api/skills/catalog/{skill_id}",
        "/api/skills/catalog/{skill_id}/install",
        "/api/skills/installed",
        "/api/skills/installed/{owner_skill_id}",
        "/api/skills/installed/{owner_skill_id}/files/{path}",
        "/api/providers",
        "/api/providers/secret-refs",
        "/api/providers/{provider_id}",
        "/api/providers/{provider_id}/test",
        "/api/providers/{provider_id}/set-default",
        "/api/settings/llm",
        "/api/eval/suites",
        "/api/eval/runs",
        "/api/eval/runs/{run_id}",
        "/api/eval/runs/{run_id}/report",
        "/api/eval/runs/{run_id}/cancel",
        "/api/eval/summary",
        "/api/eval/disagreements",
        "/api/eval/disagreements/{disagreement_id}/resolve",
        "/api/projects/{project_id}/feedback",
        "/api/projects/{project_id}/decisions/{decision_id}/feedback",
        "/api/projects/{project_id}/schedules",
        "/api/schedules/{schedule_id}",
        "/api/schedules/{schedule_id}/run-now",
        "/api/schedules/preview",
        "/api/projects/{project_id}/webhooks",
        "/api/webhooks/{webhook_id}",
        "/api/webhooks/{webhook_id}/rotate-secret",
        "/api/projects/{project_id}/memory",
        "/api/projects/{project_id}/memory/{file}",
        "/api/projects/{project_id}/policy",
        "/api/projects/{project_id}/inbox-events",
        "/api/projects/{project_id}/tickets",
        "/api/tickets/{ticket_id}",
        "/api/tickets/{ticket_id}/stop",
        "/api/tickets/{ticket_id}/retry",
        "/api/projects/{project_id}/decisions",
        "/api/projects/{project_id}/needs-you",
        "/api/projects/{project_id}/outbox-messages",
        "/api/projects/{project_id}/look-around",
        "/api/projects/{project_id}/assets",
        "/api/projects/{project_id}/assets/generate",
        "/api/assets/{asset_id}",
        "/api/assets/{asset_id}/content",
        "/api/assets/{asset_id}/thumbnail",
        "/api/assets/{asset_id}/retry",
        "/api/assets/{asset_id}/cancel",
        "/api/projects/{project_id}/asset-jobs",
        "/api/asset-jobs/{job_id}",
        "/api/asset-jobs/{job_id}/retry",
        "/api/asset-jobs/{job_id}/cancel",
        "/api/projects/{project_id}/canvas",
        "/api/projects/{project_id}/canvas/viewport",
        "/api/projects/{project_id}/canvas/nodes",
        "/api/projects/{project_id}/canvas/nodes/{node_id}",
        "/api/projects/{project_id}/canvas/groups",
        "/api/projects/{project_id}/canvas/groups/{group_id}",
        "/api/connectors/toolkits",
        "/api/connectors/accounts",
        "/api/connectors/accounts/connect",
        "/api/connectors/accounts/{account_id}",
        "/api/connectors/accounts/{account_id}/verify",
        "/api/connectors/oauth/callback",
        "/api/connectors/oauth/mock-authorize",
        "/api/agents/{agent_id}/tool-grants",
    }

    env = os.environ.copy()
    env["FRONTEND_DIST_DIR"] = str(dist)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/export_openapi.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    exported = json.loads(result.stdout)
    assert set(exported["paths"]) == {
        "/health/live",
        "/health/ready",
        "/api/session/bootstrap",
        "/api/session",
        "/api/home",
        "/api/home/messages",
        "/api/projects",
        "/api/projects/{project_id}",
        "/api/projects/{project_id}/set-default",
        "/api/projects/{project_id}/overview",
        "/api/projects/{project_id}/issues",
        "/api/issues/{issue_id}",
        "/api/issues/{issue_id}/dependencies",
        "/api/issues/{issue_id}/dependencies/{depends_on_issue_id}",
        "/api/issues/{issue_id}/dispatch",
        "/api/projects/{project_id}/conversations",
        "/api/conversations/{conversation_id}",
        "/api/conversations/{conversation_id}/team",
        "/api/conversations/{conversation_id}/messages",
        "/api/conversations/{conversation_id}/stop",
        "/api/messages/{message_id}",
        "/api/projects/{project_id}/cards",
        "/api/cards/{card_id}",
        "/api/cards/{card_id}/actions",
        "/api/requests/{request_id}",
        "/api/requests/{request_id}/respond",
        "/api/projects/{project_id}/events",
        "/api/projects/{project_id}/versions",
        "/api/projects/{project_id}/versions/tree",
        "/api/projects/{project_id}/versions/{version_id}/preview-link",
        "/api/projects/{project_id}/versions/{version_id}/restore",
        "/api/versions/{version_id}",
        "/api/versions/{version_id}/files",
        "/api/versions/{version_id}/files/{path}",
        "/api/versions/{version_id}/diff",
        "/api/projects/{project_id}/publish",
        "/api/projects/{project_id}/unpublish",
        "/api/apps/{namespace}/state",
        "/api/apps/{namespace}/state/batch",
        "/api/apps/{namespace}/state/{key}",
        "/api/projects/{project_id}/agents",
        "/api/agents/{agent_id}",
        "/api/agents/{agent_id}/skills",
        "/api/skills/catalog",
        "/api/skills/catalog/{skill_id}",
        "/api/skills/catalog/{skill_id}/install",
        "/api/skills/installed",
        "/api/skills/installed/{owner_skill_id}",
        "/api/skills/installed/{owner_skill_id}/files/{path}",
        "/api/providers",
        "/api/providers/secret-refs",
        "/api/providers/{provider_id}",
        "/api/providers/{provider_id}/test",
        "/api/providers/{provider_id}/set-default",
        "/api/settings/llm",
        "/api/eval/suites",
        "/api/eval/runs",
        "/api/eval/runs/{run_id}",
        "/api/eval/runs/{run_id}/report",
        "/api/eval/runs/{run_id}/cancel",
        "/api/eval/summary",
        "/api/eval/disagreements",
        "/api/eval/disagreements/{disagreement_id}/resolve",
        "/api/projects/{project_id}/feedback",
        "/api/projects/{project_id}/decisions/{decision_id}/feedback",
        "/api/projects/{project_id}/schedules",
        "/api/schedules/{schedule_id}",
        "/api/schedules/{schedule_id}/run-now",
        "/api/schedules/preview",
        "/api/projects/{project_id}/webhooks",
        "/api/webhooks/{webhook_id}",
        "/api/webhooks/{webhook_id}/rotate-secret",
        "/api/projects/{project_id}/memory",
        "/api/projects/{project_id}/memory/{file}",
        "/api/projects/{project_id}/policy",
        "/api/projects/{project_id}/inbox-events",
        "/api/projects/{project_id}/tickets",
        "/api/tickets/{ticket_id}",
        "/api/tickets/{ticket_id}/stop",
        "/api/tickets/{ticket_id}/retry",
        "/api/projects/{project_id}/decisions",
        "/api/projects/{project_id}/needs-you",
        "/api/projects/{project_id}/outbox-messages",
        "/api/projects/{project_id}/look-around",
        "/api/projects/{project_id}/assets",
        "/api/projects/{project_id}/assets/generate",
        "/api/assets/{asset_id}",
        "/api/assets/{asset_id}/content",
        "/api/assets/{asset_id}/thumbnail",
        "/api/assets/{asset_id}/retry",
        "/api/assets/{asset_id}/cancel",
        "/api/projects/{project_id}/asset-jobs",
        "/api/asset-jobs/{job_id}",
        "/api/asset-jobs/{job_id}/retry",
        "/api/asset-jobs/{job_id}/cancel",
        "/api/projects/{project_id}/canvas",
        "/api/projects/{project_id}/canvas/viewport",
        "/api/projects/{project_id}/canvas/nodes",
        "/api/projects/{project_id}/canvas/nodes/{node_id}",
        "/api/projects/{project_id}/canvas/groups",
        "/api/projects/{project_id}/canvas/groups/{group_id}",
        "/api/connectors/toolkits",
        "/api/connectors/accounts",
        "/api/connectors/accounts/connect",
        "/api/connectors/accounts/{account_id}",
        "/api/connectors/accounts/{account_id}/verify",
        "/api/connectors/oauth/callback",
        "/api/connectors/oauth/mock-authorize",
        "/api/agents/{agent_id}/tool-grants",
    }
