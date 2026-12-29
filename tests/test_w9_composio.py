"""W9-C real Composio connectors: REST client, OAuth link/callback, session MCP.

Uses a local fake Composio HTTP server (``COMPOSIO_API_BASE``) so the real
``app.domain.composio_client`` code path is exercised without touching the
network or a real API key.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from fastapi.testclient import TestClient
from s1_02_helpers import QueueRecorder, bootstrap_owner, create_project, install_recorder
from support import query

from app.agent_runtime.errors import MCPConfigurationError
from app.agent_runtime.mcp import build_mcp_tools_for_agent
from app.core.config import reset_settings_cache
from app.core.db import get_session_factory
from app.core.errors import AppError
from app.domain import composio_client
from app.domain.models import ConnectorAccount
from app.main import create_app

TEST_API_KEY = "composio-test-key-not-real"


def _header(request: dict[str, Any], name: str) -> str | None:
    for key, value in request["headers"].items():
        if key.lower() == name.lower():
            return value
    return None


def _item_slug(item: dict[str, Any]) -> str:
    toolkit = item.get("toolkit")
    if isinstance(toolkit, dict):
        return str(toolkit.get("slug") or "")
    return str(toolkit or "")


class FakeComposio:
    """In-process fake of the Composio v3.1 REST endpoints we call."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.auth_configs: dict[str, list[dict[str, Any]]] = {}
        self.connected_accounts: dict[str, dict[str, Any]] = {}
        self.list_accounts: list[dict[str, Any]] = []
        self.fail_routes: dict[tuple[str, str], int] = {}
        self.delete_status = 200
        self.session_count = 0
        self.link_response: dict[str, Any] = {
            "redirect_url": "https://connect.composio.dev/link/default",
            "link_token": "lt_default_token",
            "connected_account_id": "ca_from_link",
            "expires_at": "2026-12-29T10:00:00Z",
        }
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _record(self, method: str) -> tuple[Any, Any]:
                parsed = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                fake.requests.append(
                    {
                        "method": method,
                        "path": parsed.path,
                        "query": parse_qs(parsed.query),
                        "headers": dict(self.headers),
                        "body": body,
                    }
                )
                return parsed, body

            def _send(self, status: int, payload: Any | None = None) -> None:
                data = json.dumps(payload if payload is not None else {}).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _fail_if_scripted(self, method: str, path: str) -> bool:
                status = fake.fail_routes.get((method, path))
                if status is None:
                    return False
                self._send(status, {"error": f"injected failure for {TEST_API_KEY}"})
                return True

            def do_GET(self) -> None:
                parsed, _ = self._record("GET")
                if self._fail_if_scripted("GET", parsed.path):
                    return
                if parsed.path == "/auth_configs":
                    slugs = parse_qs(parsed.query).get("toolkit_slug", [""])
                    self._send(200, {"items": fake.auth_configs.get(slugs[0], [])})
                    return
                if parsed.path == "/connected_accounts":
                    params = parse_qs(parsed.query)
                    user_id = params.get("user_ids", [""])[0]
                    slug = params.get("toolkit_slugs", [""])[0]
                    items = [
                        item
                        for item in fake.list_accounts
                        if (not user_id or item.get("user_id") == user_id)
                        and (not slug or _item_slug(item) == slug)
                    ]
                    self._send(200, {"items": items})
                    return
                if parsed.path.startswith("/connected_accounts/"):
                    ca_id = unquote(parsed.path.rsplit("/", 1)[1])
                    account = fake.connected_accounts.get(ca_id)
                    if account is None:
                        self._send(404, {"error": "connected_account_not_found"})
                    else:
                        self._send(200, account)
                    return
                self._send(404, {"error": "not_found"})

            def do_POST(self) -> None:
                parsed, body = self._record("POST")
                if self._fail_if_scripted("POST", parsed.path):
                    return
                if parsed.path == "/auth_configs":
                    slug = str((body or {}).get("toolkit", {}).get("slug") or "")
                    config = {
                        "id": f"ac_created_{slug}",
                        "toolkit": {"slug": slug},
                        "is_composio_managed": True,
                        "auth_scheme": "OAUTH2",
                    }
                    fake.auth_configs.setdefault(slug, []).append(config)
                    self._send(201, {"auth_config": config})
                    return
                if parsed.path == "/connected_accounts/link":
                    self._send(201, fake.link_response)
                    return
                if parsed.path == "/tool_router/session":
                    fake.session_count += 1
                    session_id = f"sess_{fake.session_count}"
                    self._send(
                        201,
                        {
                            "session_id": session_id,
                            "mcp": {
                                "type": "http",
                                "url": (
                                    f"https://mcp.composio.test/tool_router/{session_id}/mcp"
                                ),
                            },
                            "tool_router_tools": [],
                            "config": {},
                        },
                    )
                    return
                self._send(404, {"error": "not_found"})

            def do_DELETE(self) -> None:
                parsed, _ = self._record("DELETE")
                if self._fail_if_scripted("DELETE", parsed.path):
                    return
                if parsed.path.startswith("/connected_accounts/"):
                    if fake.delete_status != 200:
                        self._send(fake.delete_status, {"error": "delete_failed"})
                        return
                    ca_id = unquote(parsed.path.rsplit("/", 1)[1])
                    fake.connected_accounts.pop(ca_id, None)
                    self._send(200, {"deleted": True, "id": ca_id})
                    return
                self._send(404, {"error": "not_found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def requests_for(self, method: str, path: str) -> list[dict[str, Any]]:
        return [
            item
            for item in self.requests
            if item["method"] == method and item["path"] == path
        ]


@pytest.fixture
def fake_composio(monkeypatch: pytest.MonkeyPatch):
    fake = FakeComposio()
    fake.start()
    monkeypatch.setenv("CONNECTOR_PROVIDER", "composio")
    monkeypatch.setenv("COMPOSIO_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("COMPOSIO_API_BASE", fake.base_url)
    monkeypatch.setenv("DEMO_TOOLS_ENABLED", "false")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://atoms.test")
    reset_settings_cache()
    composio_client.clear_auth_config_cache()
    try:
        yield fake
    finally:
        composio_client.clear_auth_config_cache()
        reset_settings_cache()
        fake.close()


def _connect(client: TestClient, headers: dict[str, str], toolkit: str) -> dict[str, Any]:
    response = client.post(
        "/api/connectors/accounts/connect", headers=headers, json={"toolkit": toolkit}
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["mode"] == "oauth"
    return body


def _last_link(fake: FakeComposio) -> dict[str, Any]:
    attempts = fake.requests_for("POST", "/connected_accounts/link")
    assert attempts, "expected a Composio connect link request"
    return attempts[-1]


def _state_from_link(fake: FakeComposio) -> str:
    callback_url = str(_last_link(fake)["body"]["callback_url"])
    assert callback_url.startswith("https://atoms.test/api/connectors/oauth/callback?state=")
    return parse_qs(urlparse(callback_url).query)["state"][0]


def _owner_hash(db_url: str, project_id: str) -> str:
    return str(
        query(
            db_url,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
    )


def _db_account_metadata(db_url: str, account_id: str) -> dict[str, Any]:
    rows = query(
        db_url,
        "SELECT metadata FROM connector_accounts WHERE id = %s",
        (account_id,),
    )
    assert rows
    return rows[0][0]


def test_composio_connect_and_callback_success_creates_session(
    provider_configured, fake_composio, monkeypatch
) -> None:
    fake_composio.auth_configs["gmail"] = [
        {
            "id": "ac_gmail_managed",
            "toolkit": {"slug": "gmail"},
            "auth_scheme": "OAUTH2",
            "is_composio_managed": True,
        }
    ]
    fake_composio.link_response = {
        "redirect_url": "https://connect.composio.dev/link/gmail-abc",
        "link_token": "lt_secret_token",
        "connected_account_id": "ca_from_link",
        "expires_at": "2026-12-29T10:00:00Z",
    }
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        body = _connect(client, headers, "gmail")
        assert body["auth_url"] == "https://connect.composio.dev/link/gmail-abc"
        assert body["request_id"] and body["card_id"]

        link = _last_link(fake_composio)
        assert link["body"]["auth_config_id"] == "ac_gmail_managed"
        assert link["body"]["user_id"].startswith("sa-")
        assert link["body"]["user_id"] != link["body"]["user_id"].replace("sa-", "")
        assert _header(link, "x-api-key") == TEST_API_KEY
        state = _state_from_link(fake_composio)

        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert len(accounts) == 1
        pending = accounts[0]
        assert pending["status"] == "pending"
        assert pending["is_mock"] is False
        assert pending["metadata"]["provider"] == "composio"
        assert pending["metadata"]["toolkit"] == "gmail"
        assert pending["metadata"]["auth_config_id"] == "ac_gmail_managed"
        assert pending["metadata"]["composio_slug"] == "gmail"
        assert pending["metadata"]["composio_user_id"] == link["body"]["user_id"]
        # internal link/session fields never leak through the API
        serialized = json.dumps(pending)
        assert "link_token" not in serialized
        assert "mcp_url" not in serialized

        stored = _db_account_metadata(provider_configured, pending["id"])
        assert stored["link_token"] == "lt_secret_token"
        assert stored["connected_account_id"] == "ca_from_link"

        request_row = client.get(f"/api/requests/{body['request_id']}", headers=headers).json()
        assert request_row["status"] == "pending"
        assert request_row["payload"]["auth_url"] == body["auth_url"]
        card_row = client.get(f"/api/cards/{body['card_id']}", headers=headers).json()
        assert card_row["state"] == "pending"
        assert card_row["payload"]["auth_url"] == body["auth_url"]

        # Composio reports the account ACTIVE for the expected toolkit.
        fake_composio.connected_accounts["ca_active_1"] = {
            "id": "ca_active_1",
            "status": "ACTIVE",
            "toolkit": {"slug": "gmail"},
            "user_id": link["body"]["user_id"],
        }
        callback = client.get(
            "/api/connectors/oauth/callback",
            params={
                "state": state,
                "status": "success",
                "connected_account_id": "ca_active_1",
            },
            headers={"Accept": "application/json"},
        )
        assert callback.status_code == 200, callback.text
        payload = callback.json()
        assert payload["ok"] is True
        account = payload["account"]
        assert account["status"] == "connected"
        assert account["is_mock"] is False
        assert account["toolkit"] == "gmail"
        assert account["external_account_id"] == "ca_active_1"
        assert account["display_name"] == "gmail@composio"
        assert "mcp_url" not in json.dumps(account)
        assert "session_id" not in json.dumps(account)
        assert "link_token" not in json.dumps(account)

        session_reqs = fake_composio.requests_for("POST", "/tool_router/session")
        assert len(session_reqs) == 1
        session_body = session_reqs[0]["body"]
        assert session_body["user_id"] == link["body"]["user_id"]
        assert session_body["toolkits"] == {"enable": ["gmail"]}
        assert session_body["connected_accounts"] == {"gmail": ["ca_active_1"]}
        assert session_body["tools"] == {
            "gmail": {"enable": ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"]}
        }
        assert session_body["manage_connections"] == {"enable": False}
        assert session_body["workbench"] == {"enable": False}
        assert session_body["search"] == {"enable": False}
        assert _header(session_reqs[0], "x-api-key") == TEST_API_KEY

        metadata = _db_account_metadata(provider_configured, account["id"])
        assert metadata["mcp_url"] == "https://mcp.composio.test/tool_router/sess_1/mcp"
        assert metadata["session_id"] == "sess_1"
        assert "link_token" not in metadata

        request_after = client.get(f"/api/requests/{body['request_id']}", headers=headers).json()
        assert request_after["status"] == "answered"
        card_after = client.get(f"/api/cards/{body['card_id']}", headers=headers).json()
        assert card_after["state"] == "completed"
        event_types = {
            row[0]
            for row in query(
                provider_configured,
                "SELECT type FROM project_events WHERE project_id = %s",
                (request_after["project_id"],),
            )
        }
        assert {"request.created", "card.created", "request.updated", "card.updated"} <= event_types

        # one-time state cannot be replayed
        replay = client.get(
            "/api/connectors/oauth/callback",
            params={
                "state": state,
                "status": "success",
                "connected_account_id": "ca_active_1",
            },
            headers={"Accept": "application/json"},
        )
        assert replay.status_code == 400
        assert replay.json()["error"]["code"] == "invalid_oauth_state"


def test_composio_google_calendar_slug_mapping_and_auth_config_creation(
    provider_configured, fake_composio
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        _connect(client, headers, "google_calendar")

        auth_get = fake_composio.requests_for("GET", "/auth_configs")
        assert auth_get
        assert auth_get[-1]["query"]["toolkit_slug"] == ["googlecalendar"]
        assert auth_get[-1]["query"]["is_composio_managed"] == ["true"]

        auth_post = fake_composio.requests_for("POST", "/auth_configs")
        assert len(auth_post) == 1
        assert auth_post[0]["body"]["toolkit"] == {"slug": "googlecalendar"}
        assert auth_post[0]["body"]["auth_config"]["type"] == "use_composio_managed_auth"
        assert auth_post[0]["body"]["auth_config"]["name"] == "super-atoms googlecalendar"

        link = _last_link(fake_composio)
        assert link["body"]["auth_config_id"] == "ac_created_googlecalendar"

        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert accounts[0]["metadata"]["composio_slug"] == "googlecalendar"

        # second connect for the same toolkit reuses the cached managed auth config
        _connect(client, headers, "google_calendar")
        assert len(fake_composio.requests_for("POST", "/auth_configs")) == 1


def test_resolve_auth_config_and_upstream_errors_never_leak_key(
    provider_configured, fake_composio, caplog, monkeypatch
) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    fake_composio.auth_configs["slack"] = [
        {"id": "ac_slack_managed", "toolkit": {"slug": "slack"}, "is_composio_managed": True}
    ]
    assert composio_client.resolve_auth_config(settings, "slack") == "ac_slack_managed"
    assert composio_client.resolve_auth_config(settings, "slack") == "ac_slack_managed"
    assert len(fake_composio.requests_for("GET", "/auth_configs")) == 1

    # non-2xx maps to connector_unavailable 503 and redacts the API key
    fake_composio.fail_routes[("GET", "/auth_configs")] = 500
    fake_composio.auth_configs["gmail"] = []
    composio_client.clear_auth_config_cache()
    with (
        caplog.at_level("WARNING", logger="super_atoms.composio"),
        pytest.raises(AppError) as exc_info,
    ):
        composio_client.resolve_auth_config(settings, "gmail")
    error = exc_info.value
    assert error.code == "connector_unavailable"
    assert error.status_code == 503
    assert TEST_API_KEY not in str(error)
    assert TEST_API_KEY not in json.dumps(error.details or {})
    assert TEST_API_KEY not in caplog.text

    # missing key is explicit too
    monkeypatch.delenv("COMPOSIO_API_KEY", raising=False)
    reset_settings_cache()
    with pytest.raises(AppError) as missing:
        composio_client.resolve_auth_config(get_settings(), "gmail")
    assert missing.value.code == "connector_unavailable"
    assert missing.value.status_code == 503


@pytest.mark.parametrize(
    ("callback_params", "ca_payload", "expected_error_code"),
    [
        (
            {"status": "failed", "connected_account_id": "ca_x"},
            None,
            "oauth_failed",
        ),
        (
            {"status": "success", "connected_account_id": "ca_init"},
            {"id": "ca_init", "status": "INITIALIZING", "toolkit": {"slug": "gmail"}},
            "oauth_failed",
        ),
        (
            {"status": "success", "connected_account_id": "ca_wrong_toolkit"},
            {"id": "ca_wrong_toolkit", "status": "ACTIVE", "toolkit": {"slug": "slack"}},
            "oauth_failed",
        ),
        (
            {"status": "success"},
            None,
            "oauth_failed",
        ),
        (
            {"status": "success", "connected_account_id": "ca_denied", "error": "access_denied"},
            None,
            "oauth_denied",
        ),
    ],
)
def test_composio_callback_failures_never_mark_connected(
    provider_configured,
    fake_composio,
    callback_params: dict[str, str],
    ca_payload: dict[str, Any] | None,
    expected_error_code: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        body = _connect(client, headers, "gmail")
        state = _state_from_link(fake_composio)
        if ca_payload is not None:
            fake_composio.connected_accounts[str(ca_payload["id"])] = ca_payload
        response = client.get(
            "/api/connectors/oauth/callback",
            params={"state": state, **callback_params},
            headers={"Accept": "application/json"},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["ok"] is False
        assert payload["status"] == "error"
        assert payload["error"]["code"] == expected_error_code

        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert len(accounts) == 1
        assert accounts[0]["status"] == "error"
        assert accounts[0]["is_mock"] is False
        request_row = client.get(f"/api/requests/{body['request_id']}", headers=headers).json()
        assert request_row["status"] == "cancelled"
        card_row = client.get(f"/api/cards/{body['card_id']}", headers=headers).json()
        assert card_row["state"] == "cancelled"
        assert fake_composio.requests_for("POST", "/tool_router/session") == []


def test_composio_callback_browser_failure_redirects(fake_composio, provider_configured) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        _connect(client, headers, "slack")
        state = _state_from_link(fake_composio)
        response = client.get(
            "/api/connectors/oauth/callback",
            params={"state": state, "status": "failed"},
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "connector=slack" in response.headers["location"]
        assert "status=error" in response.headers["location"]


def test_card_complete_activates_when_active_account_exists_else_explicit_error(
    provider_configured, fake_composio, monkeypatch
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    fake_composio.link_response = {
        "redirect_url": "https://connect.composio.dev/link/gmail-card",
        "link_token": "lt_card",
        "connected_account_id": "ca_card_pending",
        "expires_at": "2026-12-29T10:00:00Z",
    }
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        body = _connect(client, headers, "gmail")
        account_id = client.get("/api/connectors/accounts", headers=headers).json()["items"][0][
            "id"
        ]

        # No ACTIVE account yet -> explicit 422, request/account stay pending.
        missing = client.post(
            f"/api/requests/{body['request_id']}/respond",
            headers=headers,
            json={"action": "complete"},
        )
        assert missing.status_code == 422, missing.text
        assert missing.json()["error"]["code"] == "connector_account_not_connected"
        request_row = client.get(f"/api/requests/{body['request_id']}", headers=headers).json()
        assert request_row["status"] == "pending"
        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert accounts[0]["status"] == "pending"
        assert fake_composio.requests_for("POST", "/tool_router/session") == []

        # Once the linked account is ACTIVE, card complete creates the session.
        link = _last_link(fake_composio)
        fake_composio.connected_accounts["ca_card_pending"] = {
            "id": "ca_card_pending",
            "status": "ACTIVE",
            "toolkit": {"slug": "gmail"},
            "user_id": link["body"]["user_id"],
        }
        completed = client.post(
            f"/api/requests/{body['request_id']}/respond",
            headers=headers,
            json={"action": "complete"},
        )
        assert completed.status_code == 200, completed.text
        result = completed.json()
        assert result["request"]["status"] == "answered"
        assert result["card"]["state"] == "completed"
        account = client.get(f"/api/connectors/accounts/{account_id}", headers=headers).json()
        assert account["status"] == "connected"
        assert account["external_account_id"] == "ca_card_pending"
        metadata = _db_account_metadata(provider_configured, account_id)
        assert metadata["mcp_url"] == "https://mcp.composio.test/tool_router/sess_1/mcp"
        assert len(recorder.for_task("resume_requirement")) == 1


def test_card_complete_falls_back_to_user_toolkit_account_list(
    provider_configured, fake_composio, monkeypatch
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    fake_composio.link_response = {
        "redirect_url": "https://connect.composio.dev/link/slack-card",
        "link_token": "lt_slack",
        "connected_account_id": "ca_stale_missing",
        "expires_at": "2026-12-29T10:00:00Z",
    }
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        body = _connect(client, headers, "slack")
        link = _last_link(fake_composio)
        user_id = link["body"]["user_id"]
        fake_composio.list_accounts = [
            {
                "id": "ca_slack_old",
                "status": "ACTIVE",
                "toolkit": {"slug": "slack"},
                "user_id": user_id,
                "created_at": "2026-12-28T00:00:00Z",
            },
            {
                "id": "ca_slack_new",
                "status": "ACTIVE",
                "toolkit": {"slug": "slack"},
                "user_id": user_id,
                "created_at": "2026-12-29T00:00:00Z",
            },
            {
                "id": "ca_slack_other_user",
                "status": "ACTIVE",
                "toolkit": {"slug": "slack"},
                "user_id": "someone-else",
                "created_at": "2026-12-30T00:00:00Z",
            },
        ]
        response = client.post(
            f"/api/requests/{body['request_id']}/respond",
            headers=headers,
            json={"action": "complete"},
        )
        assert response.status_code == 200, response.text
        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert accounts[0]["status"] == "connected"
        assert accounts[0]["external_account_id"] == "ca_slack_new"
        list_reqs = fake_composio.requests_for("GET", "/connected_accounts")
        assert list_reqs
        assert list_reqs[-1]["query"]["user_ids"] == [user_id]
        assert list_reqs[-1]["query"]["toolkit_slugs"] == ["slack"]
        session_body = fake_composio.requests_for("POST", "/tool_router/session")[0]["body"]
        assert session_body["connected_accounts"] == {"slack": ["ca_slack_new"]}


def test_card_cancel_marks_pending_composio_account_error(
    provider_configured, fake_composio, monkeypatch
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        body = _connect(client, headers, "google_calendar")
        cancelled = client.post(
            f"/api/requests/{body['request_id']}/respond",
            headers=headers,
            json={"action": "cancel"},
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["card"]["state"] == "cancelled"
        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert accounts[0]["status"] == "error"


def test_build_mcp_tools_uses_composio_mcp_url_and_api_key_header(
    provider_configured, fake_composio
) -> None:
    fake_composio.auth_configs["gmail"] = [
        {"id": "ac_gmail_managed", "toolkit": {"slug": "gmail"}, "is_composio_managed": True}
    ]
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        account = ConnectorAccount(
            owner_token_hash=_owner_hash(provider_configured, project["id"]),
            toolkit="gmail",
            external_account_id="ca_active_1",
            display_name="gmail@composio",
            status="connected",
            scopes=["gmail.readonly"],
            metadata_json={
                "provider": "composio",
                "toolkit": "gmail",
                "composio_user_id": "sa-test",
                "composio_slug": "gmail",
                "connected_account_id": "ca_active_1",
                "session_id": "sess_1",
                "mcp_url": "https://mcp.composio.test/tool_router/sess_1/mcp",
            },
            is_mock=False,
        )
        session = get_session_factory()()
        try:
            session.add(account)
            session.commit()
        finally:
            session.close()
        put = client.put(
            f"/api/agents/{agents['milo']}/tool-grants",
            headers=headers,
            json={
                "grants": [
                    {
                        "kind": "connector",
                        "connector_account_id": str(account.id),
                        "tools": ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
                    }
                ]
            },
        )
        assert put.status_code == 200, put.text

        calls: list[dict[str, Any]] = []

        class FakeMCP:
            def __init__(self, **kwargs: Any) -> None:
                self.kwargs = kwargs

        def fake_factory(**kwargs: Any) -> FakeMCP:
            calls.append(kwargs)
            return FakeMCP(**kwargs)

        session = get_session_factory()()
        try:
            constructed = build_mcp_tools_for_agent(
                session,
                agent_definition_id=agents["milo"],
                owner_token_hash=_owner_hash(provider_configured, project["id"]),
                mcp_factory=fake_factory,
            )
        finally:
            session.close()
        assert len(constructed) == 1
        assert constructed[0].is_mock is False
        call = calls[-1]
        assert call["url"] == "https://mcp.composio.test/tool_router/sess_1/mcp"
        assert call["include_tools"] == ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"]
        headers_from_provider = call["header_provider"]()
        assert headers_from_provider["x-api-key"] == TEST_API_KEY
        assert headers_from_provider["x-connector-account"] == str(account.id)
        assert headers_from_provider["x-mock-connector"] == "false"

        # Real account without COMPOSIO_API_KEY fails explicitly, never silently.
        import os

        old_key = os.environ.pop("COMPOSIO_API_KEY")
        reset_settings_cache()
        try:
            session = get_session_factory()()
            try:
                with pytest.raises(MCPConfigurationError) as exc_info:
                    build_mcp_tools_for_agent(
                        session,
                        agent_definition_id=agents["milo"],
                        owner_token_hash=_owner_hash(provider_configured, project["id"]),
                        mcp_factory=fake_factory,
                    )
                assert exc_info.value.code == "connector_unavailable"
            finally:
                session.close()
        finally:
            os.environ["COMPOSIO_API_KEY"] = old_key
            reset_settings_cache()


def test_verify_composio_account_probes_mcp_with_api_key_header(
    provider_configured, fake_composio, monkeypatch
) -> None:
    probes: list[tuple[str, dict[str, Any]]] = []

    def fake_probe(url: str, headers: dict[str, Any], **_kwargs: Any) -> tuple[bool, str | None]:
        probes.append((url, dict(headers)))
        return fake_probe.result

    fake_probe.result = (True, None)  # type: ignore[attr-defined]
    monkeypatch.setattr("app.connector_probe.probe_mcp_endpoint", fake_probe)

    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        account = ConnectorAccount(
            owner_token_hash=_owner_hash(provider_configured, project["id"]),
            toolkit="gmail",
            external_account_id="ca_active_1",
            display_name="gmail@composio",
            status="connected",
            scopes=[],
            metadata_json={
                "provider": "composio",
                "toolkit": "gmail",
                "mcp_url": "https://mcp.composio.test/tool_router/sess_1/mcp",
            },
            is_mock=False,
        )
        session = get_session_factory()()
        try:
            session.add(account)
            session.commit()
        finally:
            session.close()

        ok = client.post(
            f"/api/connectors/accounts/{account.id}/verify", headers=headers
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["ok"] is True
        url, probe_headers = probes[-1]
        assert url == "https://mcp.composio.test/tool_router/sess_1/mcp"
        assert probe_headers["x-api-key"] == TEST_API_KEY
        assert probe_headers["x-connector-account"] == str(account.id)
        assert probe_headers["x-mock-connector"] == "false"

        fake_probe.result = (False, "tools/list handshake failed")  # type: ignore[attr-defined]
        failed = client.post(
            f"/api/connectors/accounts/{account.id}/verify", headers=headers
        )
        assert failed.status_code == 200
        body = failed.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "connector_auth_failed"
        assert "handshake" in body["error"]["message"]


def test_delete_composio_account_is_best_effort(
    provider_configured, fake_composio, monkeypatch
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    fake_composio.link_response = {
        "redirect_url": "https://connect.composio.dev/link/delete-me",
        "link_token": "lt_delete",
        "connected_account_id": "ca_delete_1",
        "expires_at": "2026-12-29T10:00:00Z",
    }
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        body = _connect(client, headers, "gmail")
        state = _state_from_link(fake_composio)
        link = _last_link(fake_composio)
        fake_composio.connected_accounts["ca_delete_1"] = {
            "id": "ca_delete_1",
            "status": "ACTIVE",
            "toolkit": {"slug": "gmail"},
            "user_id": link["body"]["user_id"],
        }
        callback = client.get(
            "/api/connectors/oauth/callback",
            params={
                "state": state,
                "status": "success",
                "connected_account_id": "ca_delete_1",
            },
            headers={"Accept": "application/json"},
        )
        assert callback.status_code == 200 and callback.json()["ok"] is True
        account_id = callback.json()["account"]["id"]

        deleted = client.delete(f"/api/connectors/accounts/{account_id}", headers=headers)
        assert deleted.status_code == 200, deleted.text
        deletes = fake_composio.requests_for("DELETE", "/connected_accounts/ca_delete_1")
        assert len(deletes) == 1
        assert _header(deletes[0], "x-api-key") == TEST_API_KEY
        gone = client.get(f"/api/connectors/accounts/{account_id}", headers=headers)
        assert gone.status_code == 404

        # Upstream delete failure does not block local deletion.
        body2 = _connect(client, headers, "gmail")
        state2 = _state_from_link(fake_composio)
        fake_composio.connected_accounts["ca_delete_2"] = {
            "id": "ca_delete_2",
            "status": "ACTIVE",
            "toolkit": {"slug": "gmail"},
            "user_id": _last_link(fake_composio)["body"]["user_id"],
        }
        callback2 = client.get(
            "/api/connectors/oauth/callback",
            params={
                "state": state2,
                "status": "success",
                "connected_account_id": "ca_delete_2",
            },
            headers={"Accept": "application/json"},
        )
        assert callback2.status_code == 200 and callback2.json()["ok"] is True
        account2_id = callback2.json()["account"]["id"]
        fake_composio.delete_status = 500
        deleted2 = client.delete(f"/api/connectors/accounts/{account2_id}", headers=headers)
        assert deleted2.status_code == 200, deleted2.text
        assert deleted2.json()["removed"] is True
        assert body and body2
