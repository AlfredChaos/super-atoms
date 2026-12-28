"""W3-01 security acceptance: Cookie attributes and Host/namespace isolation.

Proves the anonymous owner cookie is host-only + HttpOnly/Secure/SameSite=Lax,
never issued or accepted on app subdomains (``pv-*`` / ``<slug>``), dashboard
hosts reject ``/api/apps`` with 404, and namespace/Host mismatches are rejected.
"""

from __future__ import annotations

import hashlib

from api_helpers import owner_headers
from fastapi.testclient import TestClient
from s1_06_helpers import (
    APP_DOMAIN,
    app_host,
    bootstrap_project,
    create_preview_host,
    publish_app,
)
from support import query

from app.main import create_app


def test_owner_cookie_attributes_and_hash_only_storage(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        response = client.post("/api/session/bootstrap")
        assert response.status_code == 200, response.text
        set_cookie = response.headers["set-cookie"]
        lowered = set_cookie.lower()
        assert lowered.startswith("sa_owner=")
        assert "httponly" in lowered
        assert "secure" in lowered
        assert "samesite=lax" in lowered
        assert "path=/" in lowered
        assert "domain=" not in lowered
        assert "expires=" not in lowered

        cookie_pair = set_cookie.split(";", 1)[0]
        token = cookie_pair.split("=", 1)[1]
        assert len(token) >= 32
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

        rows = query(provider_configured, "SELECT token_hash FROM owners")
        assert rows == [(token_hash,)]
        assert all(token not in row[0] for row in rows)
        assert token not in response.text

        # Valid cookie authenticates; missing/invalid cookie is 401.
        assert client.get("/api/session", headers={"Cookie": cookie_pair}).status_code == 200
        assert client.get("/api/session").status_code == 401
        assert (
            client.get(
                "/api/session", headers={"Cookie": "sa_owner=not-a-real-token"}
            ).status_code
            == 401
        )

        # Reuse does not mint a second owner or a new Set-Cookie.
        second = client.post(
            "/api/session/bootstrap", headers={"Cookie": cookie_pair}
        )
        assert second.status_code == 200
        assert second.json()["owner_created"] is False
        assert "set-cookie" not in second.headers
        assert query(provider_configured, "SELECT count(*) FROM owners") == [(1,)]


def test_app_subdomains_never_receive_or_accept_owner_cookie(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, cookie_pair = bootstrap_project(client, name="W3 Host 隔离项目")
        pid = project["id"]
        token = cookie_pair.split("=", 1)[1]
        version_id = publish_app(
            client, headers, provider_configured, pid, slug="w3-sec-app"
        )
        preview_label, preview_host = create_preview_host(
            client, headers, provider_configured, pid, version_id=version_id
        )
        publish_label = "w3-sec-app"
        publish_host = f"{publish_label}.{APP_DOMAIN}"
        client.cookies.clear()

        # Both published and preview app origins serve content and atomsdb,
        # never set sa_owner, never expose CORS, and carry CSP + nosniff.
        for label, host in ((publish_label, publish_host), (preview_label, preview_host)):
            host_headers = {"Host": host}
            index = client.get("/", headers=host_headers)
            assert index.status_code == 200, (host, index.text)
            assert "set-cookie" not in index.headers
            assert "access-control-allow-origin" not in index.headers
            assert "content-security-policy" in index.headers
            assert index.headers["x-content-type-options"] == "nosniff"
            assert token not in index.text

            sdk = client.get("/sdk.js", headers=host_headers)
            assert sdk.status_code == 200
            assert "set-cookie" not in sdk.headers
            assert sdk.headers["x-content-type-options"] == "nosniff"
            assert "window.atomsdb" in sdk.text

            # App state works anonymously, even if a dashboard cookie is sent;
            # the response must not echo data from the owner session.
            put = client.put(
                f"/api/apps/{label}/state/k1",
                headers={**host_headers, "Cookie": cookie_pair},
                json={"client_id": "w3-client", "value": "anon-value"},
            )
            assert put.status_code == 200, (host, put.text)
            assert "set-cookie" not in put.headers
            assert "access-control-allow-origin" not in put.headers
            assert put.headers["cache-control"] == "no-store"
            assert put.headers["x-content-type-options"] == "nosniff"
            assert token not in put.text

            # App subdomain cannot reach owner APIs even with a valid cookie.
            for method, path, kwargs in (
                ("GET", "/api/projects", {}),
                ("GET", f"/api/projects/{pid}", {}),
                ("GET", "/api/session", {}),
                ("POST", "/api/projects", {"json": {"name": "inject"}}),
                ("POST", "/api/session/bootstrap", {"json": {}}),
                ("GET", "/api/webhooks/00000000-0000-0000-0000-000000000000", {}),
            ):
                response = client.request(
                    method,
                    path,
                    headers={**host_headers, "Cookie": cookie_pair, "Origin": "http://testserver"},
                    **kwargs,
                )
                assert response.status_code == 401, (host, path, response.text)
                assert response.json()["error"]["code"] == "unauthorized"
                assert "set-cookie" not in response.headers
                assert "access-control-allow-origin" not in response.headers
                assert token not in response.text
                assert pid not in response.text

            # Namespace must match Host: another app namespace is rejected.
            mismatch = client.get(
                "/api/apps/w3-other-app/state?client_id=w3-client",
                headers={**host_headers, "Cookie": cookie_pair},
            )
            assert mismatch.status_code == 404
            assert mismatch.json()["error"]["code"] == "namespace_host_mismatch"
            assert mismatch.headers["cache-control"] == "no-store"
            assert "set-cookie" not in mismatch.headers

            # Health probes are dashboard-only.
            health = client.get("/health/live", headers=host_headers)
            assert health.status_code == 404
            assert health.json()["error"]["code"] == "not_found"
            assert "set-cookie" not in health.headers

        # Dashboard host with the same owner cookie still works and cannot
        # serve app data or /sdk.js.
        dashboard = client.get(
            f"/api/projects/{pid}",
            headers={"Cookie": cookie_pair, "Host": "testserver", "Origin": "http://testserver"},
        )
        assert dashboard.status_code == 200
        assert dashboard.json()["id"] == pid

        for method, path, kwargs in (
            ("GET", "/api/apps/w3-sec-app/state?client_id=w3-client", {}),
            (
                "PUT",
                "/api/apps/w3-sec-app/state/k1",
                {"json": {"client_id": "w3-client", "value": "x"}},
            ),
            (
                "POST",
                "/api/apps/w3-sec-app/state/batch",
                {"json": {"client_id": "w3-client", "operations": []}},
            ),
        ):
            dashboard_apps = client.request(
                method,
                path,
                headers={"Cookie": cookie_pair, "Host": "testserver", "Origin": "http://testserver"},
                **kwargs,
            )
            assert dashboard_apps.status_code == 404
            assert dashboard_apps.json()["error"]["code"] == "namespace_host_mismatch"
            assert dashboard_apps.headers["cache-control"] == "no-store"
            assert "set-cookie" not in dashboard_apps.headers

        dashboard_sdk = client.get("/sdk.js", headers={"Host": "testserver"})
        assert dashboard_sdk.status_code == 404
        assert dashboard_sdk.json()["error"]["code"] == "not_found"
        assert "window.atomsdb" not in dashboard_sdk.text

        # Unknown/invisible app host cannot act as dashboard or app data origin.
        ghost = client.get(
            f"/api/projects/{pid}",
            headers={**app_host("ghost-host"), "Cookie": cookie_pair},
        )
        assert ghost.status_code == 404
        assert ghost.json()["error"]["code"] == "app_not_found"
        assert pid not in ghost.text
        assert "set-cookie" not in ghost.headers

        # Unknown non-app Host falls back to dashboard for dev compatibility,
        # but app data API still rejects namespace/Host mismatch (accepted risk
        # documented in the W3 matrix; Ingress only routes configured hosts).
        fallback_apps = client.get(
            "/api/apps/w3-sec-app/state?client_id=w3-client",
            headers={"Host": "other.example.com"},
        )
        assert fallback_apps.status_code == 404
        assert fallback_apps.json()["error"]["code"] == "namespace_host_mismatch"

        # Preview host does not serve the published namespace.
        cross_namespace = client.get(
            f"/api/apps/{publish_label}/state?client_id=w3-client",
            headers={"Host": preview_host},
        )
        assert cross_namespace.status_code == 404
        assert cross_namespace.json()["error"]["code"] == "namespace_host_mismatch"

        # Cookie set by bootstrap is a host-only cookie: assert the app host
        # never receives the dashboard cookie via Set-Cookie and that app data
        # written anonymously is not keyed by owner token.
        anon = client.get(
            f"/api/apps/{publish_label}/state/k1?client_id=w3-client",
            headers={"Host": publish_host},
        )
        assert anon.status_code == 200
        assert anon.json()["value"] == "anon-value"
        assert token not in anon.text
        assert cookie_pair
        assert owner_headers(cookie_pair)["Origin"]
