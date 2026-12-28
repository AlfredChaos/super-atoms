"""W2-04 connector accounts, OAuth mock flow and tool-grant API tests (docs/api/07, 04)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from s1_02_helpers import bootstrap_owner, create_project
from support import query

from app.core.config import get_settings, reset_settings_cache
from app.core.db import get_session_factory
from app.domain.models import ConnectorAccount
from app.main import create_app


def _two_owners(
    provider_configured: str,
) -> tuple[TestClient, dict[str, str], TestClient, dict[str, str]]:
    app = create_app()
    client_a = TestClient(app)
    client_b = TestClient(app)
    client_a.__enter__()
    client_b.__enter__()
    return client_a, bootstrap_owner(client_a), client_b, bootstrap_owner(client_b)


def _set_demo_enabled(monkeypatch) -> None:
    monkeypatch.setenv("DEMO_TOOLS_ENABLED", "true")
    reset_settings_cache()


def test_toolkits_mock_connect_accounts_verify_delete_cascade(
    provider_configured, monkeypatch
) -> None:
    _set_demo_enabled(monkeypatch)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)

        toolkits = client.get("/api/connectors/toolkits", headers=headers)
        assert toolkits.status_code == 200, toolkits.text
        items = {item["toolkit"]: item for item in toolkits.json()["items"]}
        assert set(items) == {"gmail", "google_calendar", "slack"}
        assert items["gmail"]["auth_type"] == "oauth"
        assert items["gmail"]["is_mock"] is True
        assert [tool["name"] for tool in items["gmail"]["tools"]] == [
            "GMAIL_FETCH_EMAILS",
            "GMAIL_SEND_EMAIL",
        ]
        assert {tool["kind"] for tool in items["slack"]["tools"]} == {"read", "write"}

        connected = client.post(
            "/api/connectors/accounts/connect", headers=headers, json={"toolkit": "gmail"}
        )
        assert connected.status_code == 201, connected.text
        body = connected.json()
        assert body["mode"] == "mock"
        assert body["auth_url"] is None
        account = body["account"]
        assert account["status"] == "connected"
        assert account["is_mock"] is True
        assert account["toolkit"] == "gmail"
        # internal mock session details never leak
        assert "session_token" not in json.dumps(account)
        assert "mcp_url" not in json.dumps(account)

        listed = client.get("/api/connectors/accounts", headers=headers).json()
        listed_ids = [item["id"] for item in listed["items"]]
        assert account["id"] in listed_ids
        fetched = client.get(f"/api/connectors/accounts/{account['id']}", headers=headers)
        assert fetched.status_code == 200 and fetched.json()["id"] == account["id"]

        # PUT grants with omitted write_policy -> default approval; revision++
        put = client.put(
            f"/api/agents/{agents['milo']}/tool-grants",
            headers=headers,
            json={
                "grants": [
                    {
                        "kind": "connector",
                        "connector_account_id": account["id"],
                        "tools": ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
                    }
                ]
            },
        )
        assert put.status_code == 200, put.text
        grant_body = put.json()
        assert grant_body["revision"] >= 2
        grant = grant_body["items"][0]
        assert grant["write_policy"] == "approval"
        assert grant["enabled"] is True
        assert grant["agent_definition_id"] == agents["milo"]
        assert grant["toolkit"] == "gmail"

        listed_grants = client.get(f"/api/agents/{agents['milo']}/tool-grants", headers=headers)
        assert listed_grants.status_code == 200
        assert listed_grants.json()["revision"] == grant_body["revision"]
        assert [item["id"] for item in listed_grants.json()["items"]] == [grant["id"]]

        events = query(
            provider_configured,
            "SELECT type, payload->>'changed' FROM project_events "
            "WHERE project_id = %s AND type = 'agent.updated' ORDER BY seq DESC LIMIT 1",
            (project["id"],),
        )
        assert events and "tool_grants" in events[0][1]

        verified = client.post(
            f"/api/connectors/accounts/{account['id']}/verify", headers=headers
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["ok"] is True
        assert verified.json()["checked_at"]

        deleted = client.delete(f"/api/connectors/accounts/{account['id']}", headers=headers)
        assert deleted.status_code == 200, deleted.text
        assert deleted.json() == {
            "removed": True,
            "account_id": account["id"],
            "affected_agent_ids": [agents["milo"]],
        }
        gone = client.get(f"/api/connectors/accounts/{account['id']}", headers=headers)
        assert gone.status_code == 404
        assert (
            client.get(f"/api/agents/{agents['milo']}/tool-grants", headers=headers).json()["items"]
            == []
        )

        unknown = client.post(
            "/api/connectors/accounts/connect", headers=headers, json={"toolkit": "notion"}
        )
        assert unknown.status_code == 422
        assert unknown.json()["error"]["code"] == "unsupported_toolkit"


def test_oauth_mock_connect_callback_success_cancel_and_browser_redirect(
    provider_configured, monkeypatch
) -> None:
    monkeypatch.setenv("DEMO_TOOLS_ENABLED", "false")
    reset_settings_cache()
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        connect = client.post(
            "/api/connectors/accounts/connect", headers=headers, json={"toolkit": "gmail"}
        )
        assert connect.status_code == 202, connect.text
        body = connect.json()
        assert body["mode"] == "oauth"
        assert body["request_id"] and body["card_id"] and body["expires_at"]
        auth_url = body["auth_url"]
        assert auth_url.startswith("http")
        state = parse_qs(urlparse(auth_url).query)["state"][0]

        # pending account + request + connector_auth card exist
        accounts = client.get("/api/connectors/accounts", headers=headers).json()["items"]
        assert len(accounts) == 1 and accounts[0]["status"] == "pending"
        assert accounts[0]["is_mock"] is True
        request_row = client.get(f"/api/requests/{body['request_id']}", headers=headers).json()
        assert request_row["kind"] == "oauth" and request_row["status"] == "pending"
        assert request_row["payload"]["auth_url"] == auth_url
        card_row = client.get(f"/api/cards/{body['card_id']}", headers=headers).json()
        assert card_row["kind"] == "connector_auth" and card_row["state"] == "pending"
        assert card_row["request_id"] == body["request_id"]

        # Console NeedsYou exposes the OAuth authorization URL directly (W2-N2).
        needs_you = client.get(
            f"/api/projects/{request_row['project_id']}/needs-you", headers=headers
        )
        assert needs_you.status_code == 200, needs_you.text
        oauth_item = next(
            item
            for item in needs_you.json()["items"]
            if item["request_id"] == body["request_id"]
        )
        assert oauth_item["kind"] == "oauth"
        assert oauth_item["auth_url"] == auth_url
        assert oauth_item["conversation_id"] is None

        # invalid state is rejected explicitly (no internal details)
        bad = client.get(
            "/api/connectors/oauth/callback?state=bogus&code=mock-code",
            headers={"Accept": "application/json"},
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "invalid_oauth_state"

        ok = client.get(
            f"/api/connectors/oauth/callback?state={state}&code=mock-code",
            headers={"Accept": "application/json"},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["ok"] is True
        account = ok.json()["account"]
        assert account["status"] == "connected" and account["is_mock"] is True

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
            f"/api/connectors/oauth/callback?state={state}&code=mock-code",
            headers={"Accept": "application/json"},
        )
        assert replay.status_code == 400

        # provider error -> request/card cancelled, account error
        connect2 = client.post(
            "/api/connectors/accounts/connect", headers=headers, json={"toolkit": "slack"}
        )
        assert connect2.status_code == 202
        body2 = connect2.json()
        state2 = parse_qs(urlparse(body2["auth_url"]).query)["state"][0]
        denied = client.get(
            f"/api/connectors/oauth/callback?state={state2}&error=access_denied",
            headers={"Accept": "application/json"},
        )
        assert denied.status_code == 200
        assert denied.json()["ok"] is False and denied.json()["status"] == "error"
        assert (
            client.get(f"/api/requests/{body2['request_id']}", headers=headers).json()["status"]
            == "cancelled"
        )
        assert (
            client.get(f"/api/cards/{body2['card_id']}", headers=headers).json()["state"]
            == "cancelled"
        )
        slack_accounts = [
            item
            for item in client.get("/api/connectors/accounts", headers=headers).json()["items"]
            if item["toolkit"] == "slack"
        ]
        assert slack_accounts and slack_accounts[0]["status"] == "error"

        # browser flow redirects to the workbench
        connect3 = client.post(
            "/api/connectors/accounts/connect", headers=headers, json={"toolkit": "google_calendar"}
        )
        assert connect3.status_code == 202
        body3 = connect3.json()
        state3 = parse_qs(urlparse(body3["auth_url"]).query)["state"][0]
        browser = client.get(
            f"/api/connectors/oauth/callback?state={state3}&code=mock-code",
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        assert browser.status_code == 302
        assert "connector=google_calendar" in browser.headers["location"]
        assert "status=connected" in browser.headers["location"]


def test_composio_without_key_is_explicit_503_and_never_fakes_connected(
    provider_configured, monkeypatch
) -> None:
    monkeypatch.setenv("CONNECTOR_PROVIDER", "composio")
    monkeypatch.setenv("DEMO_TOOLS_ENABLED", "false")
    monkeypatch.delenv("COMPOSIO_API_KEY", raising=False)
    monkeypatch.delenv("COMPOSIO_MCP_URL_TEMPLATE", raising=False)
    monkeypatch.delenv("COMPOSIO_OAUTH_URL_TEMPLATE", raising=False)
    reset_settings_cache()
    assert get_settings().connector_provider == "composio"
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        response = client.post(
            "/api/connectors/accounts/connect", headers=headers, json={"toolkit": "gmail"}
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "connector_unavailable"
        assert client.get("/api/connectors/accounts", headers=headers).json()["items"] == []
        toolkit_items = {
            item["toolkit"]: item
            for item in client.get("/api/connectors/toolkits", headers=headers).json()["items"]
        }
        assert toolkit_items["gmail"]["is_mock"] is True
        assert toolkit_items["gmail"]["available"] is False


def test_grants_validation_media_and_cross_owner_isolation(
    provider_configured, monkeypatch
) -> None:
    _set_demo_enabled(monkeypatch)
    client_a, headers_a, client_b, headers_b = _two_owners(provider_configured)
    try:
        project_a, agents_a = create_project(client_a, headers_a, provider_configured)
        _project_b, agents_b = create_project(client_b, headers_b, provider_configured)
        connect = client_a.post(
            "/api/connectors/accounts/connect", headers=headers_a, json={"toolkit": "gmail"}
        ).json()
        account_id = connect["account"]["id"]
        # second account with a write tool for merging/default checks
        slack = client_a.post(
            "/api/connectors/accounts/connect", headers=headers_a, json={"toolkit": "slack"}
        ).json()["account"]

        url = f"/api/agents/{agents_a['milo']}/tool-grants"

        # cross-owner agent and account are 404 (existence not leaked)
        assert client_b.get(url, headers=headers_b).status_code == 404
        assert (
            client_b.put(
                url, headers=headers_b, json={"grants": []}
            ).status_code
            == 404
        )
        cross_account = client_b.put(
            f"/api/agents/{agents_b['milo']}/tool-grants",
            headers=headers_b,
            json={
                "grants": [
                    {
                        "kind": "connector",
                        "connector_account_id": account_id,
                        "tools": ["GMAIL_FETCH_EMAILS"],
                    }
                ]
            },
        )
        assert cross_account.status_code == 404
        assert cross_account.json()["error"]["code"] == "connector_account_not_found"

        def put_grants(grants):
            return client_a.put(url, headers=headers_a, json={"grants": grants})

        # wildcard / unknown / mismatched kind / empty tools
        wildcard = put_grants(
            [{"kind": "connector", "connector_account_id": account_id, "tools": ["*"]}]
        )
        assert wildcard.status_code == 422 and wildcard.json()["error"]["code"] == "invalid_grant"
        unknown = put_grants(
            [
                {
                    "kind": "connector",
                    "connector_account_id": account_id,
                    "tools": ["GMAIL_NOPE"],
                }
            ]
        )
        assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "tool_not_allowed"
        empty = put_grants(
            [{"kind": "connector", "connector_account_id": account_id, "tools": []}]
        )
        assert empty.status_code == 422 and empty.json()["error"]["code"] == "invalid_grant"
        wrong_field = put_grants(
            [
                {
                    "kind": "media",
                    "connector_account_id": account_id,
                    "tools": ["generate_image"],
                }
            ]
        )
        assert wrong_field.status_code == 422
        assert wrong_field.json()["error"]["code"] == "invalid_grant"
        too_many = put_grants(
            [
                {
                    "kind": "connector",
                    "connector_account_id": account_id,
                    "tools": ["GMAIL_FETCH_EMAILS"],
                }
                for _ in range(21)
            ]
        )
        assert too_many.status_code == 422
        assert too_many.json()["error"]["code"] == "invalid_grant"

        # disabled account cannot be granted
        pending = ConnectorAccount(
            owner_token_hash=query(
                provider_configured,
                "SELECT owner_token_hash FROM projects WHERE id = %s",
                (project_a["id"],),
            )[0][0],
            toolkit="gmail",
            external_account_id="pending_x",
            display_name="pending",
            status="pending",
            scopes=[],
            metadata_json={},
            is_mock=True,
        )
        session = get_session_factory()()
        try:
            session.add(pending)
            session.commit()
            pending_id = str(pending.id)
        finally:
            session.close()
        not_connected = put_grants(
            [
                {
                    "kind": "connector",
                    "connector_account_id": pending_id,
                    "tools": ["GMAIL_FETCH_EMAILS"],
                }
            ]
        )
        assert not_connected.status_code == 422
        assert not_connected.json()["error"]["code"] == "connector_account_not_connected"

        # duplicate target merges tools; deny wins; enabled is preserved
        merged = put_grants(
            [
                {
                    "kind": "connector",
                    "connector_account_id": account_id,
                    "tools": ["GMAIL_FETCH_EMAILS"],
                    "write_policy": "approval",
                },
                {
                    "kind": "connector",
                    "connector_account_id": account_id,
                    "tools": ["GMAIL_SEND_EMAIL"],
                    "write_policy": "deny",
                    "enabled": False,
                },
            ]
        )
        assert merged.status_code == 200, merged.text
        assert len(merged.json()["items"]) == 1
        item = merged.json()["items"][0]
        assert item["tools"] == ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"]
        assert item["write_policy"] == "deny"
        assert item["enabled"] is False

        # media provider grants
        owner_hash = query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (project_a["id"],),
        )[0][0]
        session = get_session_factory()()
        try:
            from app.domain.models import ProviderConfig

            media = ProviderConfig(
                owner_token_hash=owner_hash,
                scope="owner",
                kind="media",
                adapter="mock",
                label="Mock Media",
                api_key_ref="MOCK_MEDIA_KEY",
                default_model=None,
                params={},
                capabilities={"image": True, "video": True},
                enabled=True,
                is_default=False,
                read_only=False,
            )
            llm = ProviderConfig(
                owner_token_hash=owner_hash,
                scope="owner",
                kind="llm",
                adapter="deepseek",
                label="Owner LLM",
                api_key_ref="DEEPSEEK_API_KEY",
                default_model="deepseek-chat",
                params={},
                capabilities={"tool_calling": True, "structured_output": True},
                enabled=True,
                is_default=False,
                read_only=False,
            )
            session.add_all([media, llm])
            session.commit()
            media_id, llm_id = str(media.id), str(llm.id)
        finally:
            session.close()

        media_grant = put_grants(
            [
                {
                    "kind": "media",
                    "provider_config_id": media_id,
                    "tools": ["generate_image", "generate_video"],
                },
                {
                    "kind": "connector",
                    "connector_account_id": slack["id"],
                    "tools": ["SLACK_LIST_CHANNELS"],
                },
            ]
        )
        assert media_grant.status_code == 200, media_grant.text
        grants = media_grant.json()["items"]
        by_kind = {grant["kind"]: grant for grant in grants}
        assert by_kind["media"]["toolkit"] == "media"
        assert by_kind["media"]["write_policy"] == "approval"
        assert by_kind["connector"]["toolkit"] == "slack"
        assert by_kind["media"]["connector_account_id"] is None
        assert by_kind["media"]["provider_config_id"] == media_id

        bad_media = put_grants(
            [
                {
                    "kind": "media",
                    "provider_config_id": media_id,
                    "tools": ["GMAIL_FETCH_EMAILS"],
                }
            ]
        )
        assert bad_media.status_code == 422
        assert bad_media.json()["error"]["code"] == "tool_not_allowed"
        wrong_provider = put_grants(
            [
                {
                    "kind": "media",
                    "provider_config_id": llm_id,
                    "tools": ["generate_image"],
                }
            ]
        )
        assert wrong_provider.status_code == 404
        assert wrong_provider.json()["error"]["code"] == "provider_not_found"

        # cross-owner grant listing stays 404
        assert client_b.get(url, headers=headers_b).status_code == 404
    finally:
        client_a.__exit__(None, None, None)
        client_b.__exit__(None, None, None)
