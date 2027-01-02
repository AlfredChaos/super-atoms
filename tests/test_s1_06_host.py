from __future__ import annotations

import base64
import json
from typing import Any

from fastapi.testclient import TestClient
from s1_06_helpers import (
    APP_DOMAIN,
    ASSET_SENTINEL,
    INDEX_SENTINEL,
    PNG_BYTES,
    app_host,
    bootstrap_project,
    create_preview_host,
    insert_artifact,
    insert_version,
    publish_app,
)

from app.main import create_app


def _assert_no_cookie_or_cors(response: Any) -> None:
    assert "set-cookie" not in response.headers
    for name in response.headers:
        assert not name.lower().startswith("access-control-")


def test_preview_and_publish_host_serve_l0_static_dist(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client, name="L0 静态待办")
        project_id = project["id"]
        static_files = [
            {
                "path": "index.html",
                "encoding": "utf8",
                "content": (
                    "<!doctype html><html lang='zh-CN'><head>"
                    "<meta charset='utf-8'><title>待办清单</title>"
                    "<link rel='stylesheet' href='./styles.css'></head>"
                    "<body><main><h1>待办清单</h1><p>纯静态页面</p></main>"
                    "<script type='module' src='./app.js'></script></body></html>"
                ),
            },
            {
                "path": "styles.css",
                "encoding": "utf8",
                "content": "body { margin: 0; }\n",
            },
            {
                "path": "app.js",
                "encoding": "utf8",
                "content": "localStorage.setItem('todos', '[]');\n",
            },
            {
                "path": "assets/logo.png",
                "encoding": "base64",
                "content": base64.b64encode(PNG_BYTES).decode("ascii"),
            },
        ]
        version_id = insert_version(provider_configured, project_id, number=1)
        insert_artifact(
            provider_configured, project_id, version_id, files=static_files
        )
        preview = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert preview.status_code == 200, preview.text
        preview_host = f"pv-{preview.json()['preview_slug']}.{APP_DOMAIN}"
        published = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "l0-static-todo"},
        )
        assert published.status_code == 200, published.text
        publish_host = f"l0-static-todo.{APP_DOMAIN}"

        for host in (preview_host, publish_host):
            index = client.get("/", headers={"Host": host})
            assert index.status_code == 200, index.text
            assert "待办清单" in index.text
            assert index.headers["content-type"].startswith("text/html")
            assert index.headers["cache-control"] == "no-store"
            css = client.get("/styles.css", headers={"Host": host})
            assert css.status_code == 200, css.text
            assert css.text == "body { margin: 0; }\n"
            assert css.headers["content-type"].startswith("text/css")
            assert css.headers["cache-control"] == "public, max-age=300"
            js = client.get("/app.js", headers={"Host": host})
            assert js.status_code == 200, js.text
            assert "localStorage.setItem" in js.text
            assert js.headers["content-type"].startswith("text/javascript")
            assert js.headers["cache-control"] == "public, max-age=300"
            png = client.get("/assets/logo.png", headers={"Host": host})
            assert png.status_code == 200
            assert png.content == PNG_BYTES
            assert png.headers["content-type"] == "image/png"
            assert (
                png.headers["cache-control"]
                == "public, max-age=31536000, immutable"
            )


def test_pwa_host_cache_headers_apply_to_preview_and_publish(
    provider_configured: str,
) -> None:
    manifest = {
        "name": "PWA 待办",
        "short_name": "待办",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "theme_color": "#2b2620",
        "background_color": "#f7f3ec",
        "icons": [{"src": "./icons/icon-192.png", "sizes": "192x192"}],
    }
    icon_b64 = base64.b64encode(PNG_BYTES).decode("ascii")
    pwa_files = [
        {
            "path": "index.html",
            "encoding": "utf8",
            "content": (
                "<!doctype html><html><head>"
                '<link rel="manifest" href="./manifest.webmanifest">'
                '<link rel="stylesheet" href="./styles.css"></head>'
                '<body><main>PWA</main><script src="./app.js"></script></body></html>'
            ),
        },
        {
            "path": "manifest.webmanifest",
            "encoding": "utf8",
            "content": json.dumps(manifest, ensure_ascii=False),
        },
        {
            "path": "sw.js",
            "encoding": "utf8",
            "content": "self.addEventListener('fetch', () => {});\n",
        },
        {
            "path": "service-worker.js",
            "encoding": "utf8",
            "content": "self.addEventListener('fetch', () => {});\n",
        },
        {"path": "styles.css", "encoding": "utf8", "content": "body{margin:0}\n"},
        {
            "path": "app.js",
            "encoding": "utf8",
            "content": "navigator.serviceWorker?.register('./sw.js');\n",
        },
        {"path": "icons/icon-192.png", "encoding": "base64", "content": icon_b64},
        {
            "path": "assets/app-abc123.js",
            "encoding": "utf8",
            "content": ASSET_SENTINEL,
        },
    ]
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client, name="PWA 缓存头")
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)
        insert_artifact(
            provider_configured, project_id, version_id, files=pwa_files
        )
        preview = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert preview.status_code == 200, preview.text
        preview_host = f"pv-{preview.json()['preview_slug']}.{APP_DOMAIN}"
        published = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "pwa-todo"},
        )
        assert published.status_code == 200, published.text
        publish_host = f"pwa-todo.{APP_DOMAIN}"
        client.cookies.clear()

        for host in (preview_host, publish_host):
            host_headers = {"Host": host}
            index = client.get("/", headers=host_headers)
            assert index.status_code == 200, index.text
            assert index.headers["cache-control"] == "no-store"

            manifest_response = client.get(
                "/manifest.webmanifest", headers=host_headers
            )
            assert manifest_response.status_code == 200, manifest_response.text
            assert manifest_response.headers["content-type"].startswith(
                "application/manifest+json"
            )
            assert manifest_response.headers["cache-control"] == "no-cache"
            assert manifest_response.json()["display"] == "standalone"

            for sw_path in ("/sw.js", "/service-worker.js"):
                sw = client.get(sw_path, headers=host_headers)
                assert sw.status_code == 200, sw.text
                assert sw.headers["content-type"].startswith("text/javascript")
                assert sw.headers["cache-control"] == "no-cache"
                assert "addEventListener" in sw.text

            icon = client.get("/icons/icon-192.png", headers=host_headers)
            assert icon.status_code == 200
            assert icon.content == PNG_BYTES
            assert icon.headers["content-type"] == "image/png"
            assert icon.headers["cache-control"] == "public, max-age=300"

            css = client.get("/styles.css", headers=host_headers)
            assert css.status_code == 200
            assert css.headers["cache-control"] == "public, max-age=300"

            asset = client.get("/assets/app-abc123.js", headers=host_headers)
            assert asset.status_code == 200
            assert asset.headers["cache-control"] == (
                "public, max-age=31536000, immutable"
            )


def test_preview_host_serves_dist_headers_and_caching(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        slug_label, host = create_preview_host(
            client, headers, provider_configured, project["id"]
        )
        assert slug_label.startswith("pv-")
        client.cookies.clear()

        index = client.get("/", headers={"Host": host})
        assert index.status_code == 200, index.text
        assert INDEX_SENTINEL in index.text
        assert index.headers["content-type"].startswith("text/html")
        assert index.headers["content-type"].endswith("charset=utf-8")
        assert index.headers["cache-control"] == "no-store"
        csp = index.headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "connect-src 'self'" in csp
        assert "frame-ancestors 'self'" in csp
        assert "script-src 'self'" in csp
        assert "cloudflareinsights" not in csp
        assert "frame-src" not in csp
        assert "object-src 'none'" in csp
        assert index.headers["x-content-type-options"] == "nosniff"
        assert index.headers["x-request-id"].startswith("req_")
        _assert_no_cookie_or_cors(index)

        asset = client.get("/assets/app-abc123.js", headers={"Host": host})
        assert asset.status_code == 200, asset.text
        assert asset.text == ASSET_SENTINEL
        assert asset.headers["content-type"].startswith("text/javascript")
        assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert "content-security-policy" in asset.headers
        _assert_no_cookie_or_cors(asset)

        png = client.get("/assets/logo.png", headers={"Host": host})
        assert png.status_code == 200
        assert png.content == PNG_BYTES
        assert png.headers["content-type"] == "image/png"
        assert png.headers["cache-control"] == "public, max-age=31536000, immutable"

        spa = client.get("/projects/123?tab=preview", headers={"Host": host})
        assert spa.status_code == 200
        assert INDEX_SENTINEL in spa.text
        assert spa.headers["cache-control"] == "no-store"

        explicit_index = client.get("/index.html", headers={"Host": host})
        assert explicit_index.status_code == 200
        assert INDEX_SENTINEL in explicit_index.text
        assert explicit_index.headers["cache-control"] == "no-store"

        head = client.head("/", headers={"Host": host})
        assert head.status_code == 200
        assert head.content == b""
        assert int(head.headers["content-length"]) > len(INDEX_SENTINEL)
        assert head.headers["content-type"].startswith("text/html")

        missing_asset = client.get("/assets/missing.js", headers={"Host": host})
        assert missing_asset.status_code == 404
        assert INDEX_SENTINEL not in missing_asset.text
        body = missing_asset.json()
        assert body["error"]["code"] == "not_found"
        assert body["request_id"] == missing_asset.headers["x-request-id"]
        assert "content-security-policy" in missing_asset.headers
        _assert_no_cookie_or_cors(missing_asset)

        missing_file = client.get("/missing.png", headers={"Host": host})
        assert missing_file.status_code == 404
        assert INDEX_SENTINEL not in missing_file.text
        assert missing_file.json()["error"]["code"] == "not_found"

        missing_spa_ext = client.get("/deep/link/file.js", headers={"Host": host})
        assert missing_spa_ext.status_code == 404


def test_preview_rotate_and_disable_hide_old_host_and_reenable_works(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)
        insert_artifact(provider_configured, project_id, version_id)

        first = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert first.status_code == 200
        old_host = f"pv-{first.json()['preview_slug']}.{APP_DOMAIN}"
        rotated = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": True},
        )
        assert rotated.status_code == 200
        new_host = f"pv-{rotated.json()['preview_slug']}.{APP_DOMAIN}"
        assert new_host != old_host
        client.cookies.clear()

        old_response = client.get("/", headers={"Host": old_host})
        assert old_response.status_code == 404
        assert old_response.json()["error"]["code"] == "app_not_found"
        assert INDEX_SENTINEL not in old_response.text
        assert old_response.json()["request_id"] == old_response.headers["x-request-id"]
        _assert_no_cookie_or_cors(old_response)

        new_response = client.get("/", headers={"Host": new_host})
        assert new_response.status_code == 200
        assert INDEX_SENTINEL in new_response.text

        disabled = client.delete(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
        )
        assert disabled.status_code == 200
        hidden = client.get("/", headers={"Host": new_host})
        assert hidden.status_code == 404
        assert hidden.json()["error"]["code"] == "app_not_found"

        reenabled = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert reenabled.status_code == 200
        assert reenabled.json()["preview_slug"] == rotated.json()["preview_slug"]
        visible = client.get("/", headers={"Host": new_host})
        assert visible.status_code == 200
        assert INDEX_SENTINEL in visible.text

        # Unverified versions never become visible even if a preview_slug is set.
        draft_id = insert_version(
            provider_configured,
            project_id,
            number=2,
            status="draft",
            preview_slug="draftpreview123456",
            preview_enabled=True,
        )
        insert_artifact(provider_configured, project_id, draft_id)
        draft_host = f"pv-draftpreview123456.{APP_DOMAIN}"
        draft_response = client.get("/", headers={"Host": draft_host})
        assert draft_response.status_code == 404
        assert draft_response.json()["error"]["code"] == "app_not_found"


def test_published_host_serves_live_version_and_unpublish_404(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        insert_artifact(
            provider_configured,
            project_id,
            v1,
            files=[
                {
                    "path": "index.html",
                    "encoding": "utf8",
                    "content": "<html><body>PUBLISHED_V1</body></html>",
                },
                {
                    "path": "assets/v1.js",
                    "encoding": "utf8",
                    "content": "console.log('v1');",
                },
            ],
        )
        v2 = insert_version(provider_configured, project_id, number=2)
        insert_artifact(
            provider_configured,
            project_id,
            v2,
            files=[
                {
                    "path": "index.html",
                    "encoding": "utf8",
                    "content": "<html><body>PUBLISHED_V2</body></html>",
                },
                {
                    "path": "assets/v2.js",
                    "encoding": "utf8",
                    "content": "console.log('v2');",
                },
            ],
        )

        first = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "shanye-coffee"},
        )
        assert first.status_code == 200, first.text
        host = f"shanye-coffee.{APP_DOMAIN}"
        client.cookies.clear()

        live = client.get("/", headers={"Host": host})
        assert live.status_code == 200
        assert "PUBLISHED_V1" in live.text
        assert "PUBLISHED_V2" not in live.text
        assert live.headers["cache-control"] == "no-store"
        assert "connect-src 'self'" in live.headers["content-security-policy"]
        _assert_no_cookie_or_cors(live)

        asset = client.get("/assets/v1.js", headers={"Host": host})
        assert asset.status_code == 200
        assert asset.text == "console.log('v1');"
        assert client.get("/assets/v2.js", headers={"Host": host}).status_code == 404
        assert client.get("/some/spa/route", headers={"Host": host}).text.count(
            "PUBLISHED_V1"
        ) == 1

        updated = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v2},
        )
        assert updated.status_code == 200, updated.text
        live2 = client.get("/", headers={"Host": host})
        assert live2.status_code == 200
        assert "PUBLISHED_V2" in live2.text
        assert "PUBLISHED_V1" not in live2.text

        unpublished = client.post(
            f"/api/projects/{project_id}/unpublish",
            headers=headers,
            json={},
        )
        assert unpublished.status_code == 200
        gone = client.get("/", headers={"Host": host})
        assert gone.status_code == 404
        assert gone.json()["error"]["code"] == "app_not_found"
        _assert_no_cookie_or_cors(gone)
        api_gone = client.get(
            "/api/apps/shanye-coffee/state?client_id=client-1",
            headers={"Host": host},
        )
        assert api_gone.status_code == 404
        assert api_gone.json()["error"]["code"] == "app_not_found"

        republished = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1},
        )
        assert republished.status_code == 200
        back = client.get("/", headers={"Host": host})
        assert back.status_code == 200
        assert "PUBLISHED_V1" in back.text

        # Slug set via PATCH but never published -> Host 404 app_not_found.
        draft_project, draft_headers, _ = bootstrap_project(client, name="未发布项目")
        patched = client.patch(
            f"/api/projects/{draft_project['id']}",
            headers=draft_headers,
            json={"slug": "not-live-yet"},
        )
        assert patched.status_code == 200
        not_live = client.get(
            "/", headers={"Host": f"not-live-yet.{APP_DOMAIN}"}
        )
        assert not_live.status_code == 404
        assert not_live.json()["error"]["code"] == "app_not_found"


def test_app_host_owner_apis_require_dashboard_and_ignore_cookie(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, cookie_pair = bootstrap_project(client)
        project_id = project["id"]
        publish_app(
            client,
            headers,
            provider_configured,
            project_id,
            slug="secure-app",
        )
        client.cookies.clear()
        app_headers = {
            **app_host("secure-app"),
            "Cookie": cookie_pair,
            "Origin": "http://testserver",
        }

        for method, path in (
            ("GET", "/api/projects"),
            ("GET", f"/api/projects/{project_id}"),
            ("GET", "/api/session"),
            ("GET", "/api/home"),
            ("GET", "/api/conversations/00000000-0000-0000-0000-000000000000"),
            ("GET", "/api/versions/00000000-0000-0000-0000-000000000000"),
            ("GET", "/api/health"),
            ("GET", "/api/unknown"),
        ):
            response = client.request(method, path, headers=app_headers)
            assert response.status_code == 401, (path, response.text)
            assert response.json()["error"]["code"] == "unauthorized"
            assert response.json()["request_id"] == response.headers["x-request-id"]
            assert project_id not in response.text
            assert "secure-app" not in response.text
            _assert_no_cookie_or_cors(response)
            assert "content-security-policy" in response.headers

        bootstrap = client.post("/api/session/bootstrap", headers=app_headers, json={})
        assert bootstrap.status_code == 401
        assert bootstrap.json()["error"]["code"] == "unauthorized"
        _assert_no_cookie_or_cors(bootstrap)

        create_project = client.post(
            "/api/projects", headers=app_headers, json={"name": "注入"}
        )
        assert create_project.status_code == 401
        assert create_project.json()["error"]["code"] == "unauthorized"
        _assert_no_cookie_or_cors(create_project)

        # Unknown/invisible app host also never reaches owner APIs (404 app_not_found).
        ghost_headers = {
            **app_host("ghost-app"),
            "Cookie": cookie_pair,
            "Origin": "http://testserver",
        }
        ghost = client.get("/api/projects", headers=ghost_headers)
        assert ghost.status_code == 404
        assert ghost.json()["error"]["code"] == "app_not_found"

        # Dashboard host with the same cookie still works.
        dashboard = client.get(
            f"/api/projects/{project_id}",
            headers={
                "Cookie": cookie_pair,
                "Host": "testserver",
                "Origin": "http://testserver",
            },
        )
        assert dashboard.status_code == 200
        assert dashboard.json()["id"] == project_id


def test_dashboard_apps_api_mismatch_sdk_not_served_and_unknown_hosts(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, cookie_pair = bootstrap_project(client)
        for method, path, kwargs in (
            ("get", "/api/apps/foo/state?client_id=c1", {}),
            ("get", "/api/apps/pv-abc/state/key?client_id=c1", {}),
            ("put", "/api/apps/foo/state/k", {"json": {"client_id": "c1", "value": 1}}),
            ("post", "/api/apps/foo/state/batch", {"json": {"client_id": "c1", "operations": []}}),
            ("get", "/api/apps/foo/anything-else", {}),
        ):
            response = getattr(client, method)(path, headers=headers, **kwargs)
            assert response.status_code == 404, (path, response.text)
            assert response.json()["error"]["code"] == "namespace_host_mismatch"
            assert response.json()["request_id"] == response.headers["x-request-id"]
            assert response.headers["cache-control"] == "no-store"
            _assert_no_cookie_or_cors(response)

        sdk = client.get("/sdk.js", headers={"Host": "testserver"})
        assert sdk.status_code == 404
        assert sdk.json()["error"]["code"] == "not_found"
        assert "window.atomsdb" not in sdk.text

        # Unknown Host falls back to dashboard (local/dev compatibility), but
        # /api/apps/* still fails with namespace_host_mismatch.
        health = client.get("/health/live", headers={"Host": "other.example.com"})
        assert health.status_code == 200
        mismatch = client.get(
            "/api/apps/foo/state?client_id=c1",
            headers={"Host": "other.example.com"},
        )
        assert mismatch.status_code == 404
        assert mismatch.json()["error"]["code"] == "namespace_host_mismatch"

        # Dashboard APIs remain unchanged.
        session = client.get(f"/api/projects/{project['id']}", headers=headers)
        assert session.status_code == 200
        assert cookie_pair


def test_app_host_sdk_js_served_and_invisible_host_not(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        _label, host = create_preview_host(
            client, headers, provider_configured, project["id"]
        )
        client.cookies.clear()

        sdk = client.get("/sdk.js", headers={"Host": host})
        assert sdk.status_code == 200, sdk.text
        assert sdk.headers["content-type"] == "application/javascript; charset=utf-8"
        assert sdk.headers["cache-control"] == "no-store"
        assert "content-security-policy" in sdk.headers
        assert sdk.headers["x-content-type-options"] == "nosniff"
        assert "window.atomsdb" in sdk.text
        assert "atomsdb:client_id" in sdk.text
        assert "localStorage" in sdk.text
        assert "crypto.randomUUID" in sdk.text
        assert "/api/apps/" in sdk.text
        _assert_no_cookie_or_cors(sdk)

        head = client.head("/sdk.js", headers={"Host": host})
        assert head.status_code == 200
        assert head.content == b""
        assert head.headers["content-type"] == "application/javascript; charset=utf-8"

        invisible = client.get(
            "/sdk.js", headers={"Host": f"ghost-app.{APP_DOMAIN}"}
        )
        assert invisible.status_code == 404
        assert invisible.json()["error"]["code"] == "app_not_found"


def test_app_host_reserved_unknown_subdomains_and_errors(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _project, _headers, _ = bootstrap_project(client)
        client.cookies.clear()

        for label in ("ghost-app", "www", "api", "admin", "super-atoms"):
            if label == "super-atoms":
                continue  # `super-atoms` is the canonical dashboard hostname.
            host = f"{label}.{APP_DOMAIN}"
            root = client.get("/", headers={"Host": host})
            assert root.status_code == 404, (label, root.text)
            assert root.json()["error"]["code"] == "app_not_found"
            assert root.json()["request_id"] == root.headers["x-request-id"]
            _assert_no_cookie_or_cors(root)
            assert "content-security-policy" in root.headers
            api = client.get("/api/projects", headers={"Host": host})
            assert api.status_code == 404
            assert api.json()["error"]["code"] == "app_not_found"

        # Invalid/missing artifact on a visible published app -> safe 404.
        project, headers, _ = bootstrap_project(client, name="缺 artifact")
        version_id = insert_version(provider_configured, project["id"], number=1)
        published = client.post(
            f"/api/projects/{project['id']}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "no-artifact"},
        )
        assert published.status_code == 200
        host = f"no-artifact.{APP_DOMAIN}"
        missing_dist = client.get("/", headers={"Host": host})
        assert missing_dist.status_code == 404
        body = missing_dist.json()
        assert body["error"]["code"] in {"not_found", "app_not_found"}
        assert "artifacts" not in missing_dist.text
        assert "Traceback" not in missing_dist.text

        # Non-GET/HEAD on app static paths -> 405 envelope.
        method = client.post("/", headers={"Host": host})
        assert method.status_code == 405
        assert method.json()["error"]["code"] == "bad_request"
        _assert_no_cookie_or_cors(method)

        # Unsafe artifact paths are rejected and never served.
        corrupt_project, corrupt_headers, _ = bootstrap_project(client, name="坏路径")
        corrupt_version = insert_version(
            provider_configured, corrupt_project["id"], number=1
        )
        insert_artifact(
            provider_configured,
            corrupt_project["id"],
            corrupt_version,
            files=[
                {
                    "path": "../outside-secret.txt",
                    "encoding": "utf8",
                    "content": "OUTSIDE-SECRET-DATA",
                },
                {
                    "path": "index.html",
                    "encoding": "utf8",
                    "content": "<html><body>SAFE_INDEX</body></html>",
                },
                {
                    "path": "assets/broken.bin",
                    "encoding": "base64",
                    "content": "!!!not-base64!!!",
                },
            ],
        )
        client.post(
            f"/api/projects/{corrupt_project['id']}/publish",
            headers=corrupt_headers,
            json={"version_id": corrupt_version, "slug": "corrupt-app"},
        )
        corrupt_host = f"corrupt-app.{APP_DOMAIN}"
        index = client.get("/", headers={"Host": corrupt_host})
        assert index.status_code == 200
        assert "SAFE_INDEX" in index.text
        assert "OUTSIDE-SECRET-DATA" not in index.text
        broken = client.get("/assets/broken.bin", headers={"Host": corrupt_host})
        assert broken.status_code == 404
        assert "OUTSIDE-SECRET-DATA" not in broken.text


async def _raw_asgi_get(
    application: Any, path: str, *, host: str
) -> tuple[int, bytes, dict[str, str]]:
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
        "headers": [(b"host", host.encode("utf-8"))],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "root_path": "",
    }
    await application(scope, receive, send)
    start = next(
        message for message in messages if message["type"] == "http.response.start"
    )
    body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in start["headers"]
    }
    return int(start["status"]), body, headers


async def test_raw_unsafe_paths_on_app_host_are_rejected(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        _label, host = create_preview_host(
            client, headers, provider_configured, project["id"]
        )
    application = create_app()
    for path in (
        "/../outside-secret.txt",
        "/assets/../../outside-secret.txt",
        "/assets\\..\\outside-secret.txt",
        "/assets/app-abc123.js\x00.png",
    ):
        status, body, response_headers = await _raw_asgi_get(
            application, path, host=host
        )
        assert status == 404, (path, body)
        parsed = json.loads(body)
        assert parsed["error"]["code"] == "not_found", path
        assert parsed["request_id"] == response_headers["x-request-id"]
        assert b"OUTSIDE-SECRET-DATA" not in body


def test_published_app_host_rejects_dashboard_health_probes(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        publish_app(
            client,
            headers,
            provider_configured,
            project["id"],
            slug="shanye-coffee",
        )
        client.cookies.clear()
        host_headers = {"Host": f"shanye-coffee.{APP_DOMAIN}"}
        for path in ("/health", "/health/live", "/health/ready"):
            response = client.get(path, headers=host_headers)
            assert response.status_code == 404, (path, response.text)
            assert response.json()["error"]["code"] == "not_found"
            assert "checks" not in response.text
            assert "system_default" not in response.text
            _assert_no_cookie_or_cors(response)
        index = client.get("/", headers=host_headers)
        assert index.status_code == 200
        assert INDEX_SENTINEL in index.text


def test_app_host_health_and_atomsdb_with_owner_cookie(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, cookie_pair = bootstrap_project(client)
        label, _host = create_preview_host(
            client, headers, provider_configured, project["id"]
        )
        client.cookies.clear()
        mixed_headers = {**app_host(label), "Cookie": cookie_pair}

        # Dashboard-only health probes are not exposed on app subdomains.
        for path in ("/health", "/health/live", "/health/ready"):
            hidden = client.get(path, headers=mixed_headers)
            assert hidden.status_code == 404, (path, hidden.text)
            assert hidden.json()["error"]["code"] == "not_found"
            assert hidden.json()["request_id"] == hidden.headers["x-request-id"]
            assert "content-security-policy" in hidden.headers
            _assert_no_cookie_or_cors(hidden)
            assert "system_default" not in hidden.text
            assert "checks" not in hidden.text

        state = client.get(
            f"/api/apps/{label}/state?client_id=client-1",
            headers=mixed_headers,
        )
        assert state.status_code == 200, state.text
        assert state.json() == {
            "namespace": label,
            "client_id": "client-1",
            "items": [],
            "total": 0,
        }
        assert state.headers["cache-control"] == "no-store"
        assert "content-security-policy" in state.headers
        _assert_no_cookie_or_cors(state)

        # Invisible app hosts also reject dashboard health probes.
        for path in ("/health/live", "/health/ready"):
            invisible_health = client.get(
                path, headers={"Host": f"ghost.{APP_DOMAIN}"}
            )
            assert invisible_health.status_code == 404, (path, invisible_health.text)
            assert invisible_health.json()["error"]["code"] == "not_found"
            _assert_no_cookie_or_cors(invisible_health)

        # Dashboard Host keeps both probes.
        dashboard_headers = {"Host": f"super-atoms.{APP_DOMAIN}"}
        dashboard_live = client.get("/health/live", headers=dashboard_headers)
        assert dashboard_live.status_code == 200
        assert dashboard_live.json() == {"status": "alive", "service": "super-atoms"}
        dashboard_csp = dashboard_live.headers["content-security-policy"]
        assert "script-src 'self' https://static.cloudflareinsights.com" in dashboard_csp
        assert "default-src 'self'" in dashboard_csp
        assert "frame-ancestors 'none'" in dashboard_csp
        assert "object-src 'none'" in dashboard_csp
        assert f"frame-src https://*.{APP_DOMAIN}" in dashboard_csp
        assert dashboard_live.headers["x-content-type-options"] == "nosniff"
        assert dashboard_live.headers["referrer-policy"] == "no-referrer"
        dashboard_ready = client.get("/health/ready", headers=dashboard_headers)
        assert dashboard_ready.status_code == 200, dashboard_ready.text
        assert dashboard_ready.json()["status"] == "ready"
