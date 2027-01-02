"""CAP-10a PR1 (#191): storage/count quotas and owner isolation."""

from __future__ import annotations

import io

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from s1_02_helpers import insert_version
from support import execute, query
from test_w8_manual_edit import EDITED_APP_TSX, _setup_project

from app.core.config import reset_settings_cache
from app.main import create_app


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 80, 20)).save(buf, format="PNG")
    return buf.getvalue()


def _limits(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    reset_settings_cache()


@pytest.fixture
def no_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.assets._enqueue_asset_job", lambda *_, **__: None)
    monkeypatch.setattr("app.api.versions._enqueue_manual_edit_version", lambda *_, **__: None)


def test_count_and_storage_quotas_reject_and_isolate_owners(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    png = _png()
    with TestClient(create_app()) as client:
        _, cookie_a = bootstrap_cookie(client)
        headers_a = owner_headers(cookie_a)
        _, cookie_b = bootstrap_cookie(client)
        headers_b = owner_headers(cookie_b)

        # Project count quota (default project counts as 1): owner A hits 2, B unaffected.
        _limits(monkeypatch, QUOTA_MAX_PROJECTS_PER_OWNER=2)
        created_a = client.post("/api/projects", headers=headers_a, json={"name": "配额 A"})
        assert created_a.status_code == 201, created_a.text
        pid_a = created_a.json()["id"]
        blocked = client.post("/api/projects", headers=headers_a, json={"name": "配额 A2"})
        assert blocked.status_code == 429, blocked.text
        error = blocked.json()["error"]
        assert error["code"] == "count_quota_exceeded"
        assert error["details"]["scope"] == "projects"
        assert error["details"]["limit"] == 2 and error["details"]["used"] == 2
        assert "上限" in error["message"]
        created_b = client.post("/api/projects", headers=headers_b, json={"name": "配额 B"})
        assert created_b.status_code == 201, created_b.text
        pid_b = created_b.json()["id"]

        # Asset count quota per project: owner A blocked, owner B allowed.
        _limits(monkeypatch, QUOTA_MAX_PROJECTS_PER_OWNER=0, QUOTA_MAX_ASSETS_PER_PROJECT=1)
        up_a = client.post(
            f"/api/projects/{pid_a}/assets",
            headers=headers_a,
            files={"file": ("a.png", png, "image/png")},
        )
        assert up_a.status_code == 202, up_a.text
        blocked_asset = client.post(
            f"/api/projects/{pid_a}/assets",
            headers=headers_a,
            files={"file": ("b.png", png, "image/png")},
        )
        assert blocked_asset.status_code == 429, blocked_asset.text
        error = blocked_asset.json()["error"]
        assert error["code"] == "count_quota_exceeded"
        assert error["details"]["scope"] == "assets"
        assert error["details"]["limit"] == 1 and error["details"]["used"] == 1
        up_b = client.post(
            f"/api/projects/{pid_b}/assets",
            headers=headers_b,
            files={"file": ("b.png", png, "image/png")},
        )
        assert up_b.status_code == 202, up_b.text

        # Owner storage quota: limit equals owner A's usage, so A is blocked while a
        # fresh owner C (0 used) can still upload the same file.
        used_a = int(
            query(
                provider_configured,
                "SELECT COALESCE(SUM(a.bytes), 0) FROM assets a "
                "JOIN projects p ON p.id = a.project_id "
                "WHERE p.owner_token_hash = (SELECT owner_token_hash FROM projects WHERE id = %s)",
                (pid_a,),
            )[0][0]
        )
        assert used_a == len(png)
        _limits(
            monkeypatch, QUOTA_MAX_ASSETS_PER_PROJECT=0, QUOTA_OWNER_STORAGE_BYTES=used_a
        )
        blocked_storage = client.post(
            f"/api/projects/{pid_a}/assets",
            headers=headers_a,
            files={"file": ("c.png", png, "image/png")},
        )
        assert blocked_storage.status_code == 413, blocked_storage.text
        error = blocked_storage.json()["error"]
        assert error["code"] == "storage_quota_exceeded"
        assert error["details"]["scope"] == "owner"
        assert error["details"]["limit_bytes"] == used_a
        assert error["details"]["used_bytes"] == used_a
        assert "配额" in error["message"]

        body_c, cookie_c = bootstrap_cookie(client)
        headers_c = owner_headers(cookie_c)
        fresh_project = body_c["default_project"]["id"]
        up_c = client.post(
            f"/api/projects/{fresh_project}/assets",
            headers=headers_c,
            files={"file": ("c.png", png, "image/png")},
        )
        assert up_c.status_code == 202, up_c.text

        # App storage quota uses per-project usage.
        _limits(
            monkeypatch,
            QUOTA_OWNER_STORAGE_BYTES=0,
            QUOTA_MAX_ASSETS_PER_PROJECT=0,
            QUOTA_APP_STORAGE_BYTES=used_a,
        )
        blocked_app = client.post(
            f"/api/projects/{pid_a}/assets",
            headers=headers_a,
            files={"file": ("d.png", png, "image/png")},
        )
        assert blocked_app.status_code == 413, blocked_app.text
        error = blocked_app.json()["error"]
        assert error["code"] == "storage_quota_exceeded"
        assert error["details"]["scope"] == "app"
        assert error["details"]["limit_bytes"] == used_a


def test_version_and_published_app_count_quotas(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, no_enqueue: None
) -> None:
    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        headers, pid1, source_id = setup["headers"], setup["project_id"], setup["source_id"]

        _limits(monkeypatch, QUOTA_MAX_VERSIONS_PER_PROJECT=1)
        blocked = client.put(
            f"/api/versions/{source_id}/files/src/App.tsx",
            headers=headers,
            json={"content": EDITED_APP_TSX},
        )
        assert blocked.status_code == 429, blocked.text
        error = blocked.json()["error"]
        assert error["code"] == "count_quota_exceeded"
        assert error["details"]["scope"] == "versions"
        assert error["details"]["limit"] == 1 and error["details"]["used"] == 1

        _limits(monkeypatch, QUOTA_MAX_VERSIONS_PER_PROJECT=0)
        allowed = client.put(
            f"/api/versions/{source_id}/files/src/App.tsx",
            headers=headers,
            json={"content": EDITED_APP_TSX},
        )
        assert allowed.status_code == 201, allowed.text

        # Published app quota: pid1 is already published; publishing a second app is 429.
        _limits(
            monkeypatch,
            QUOTA_MAX_VERSIONS_PER_PROJECT=0,
            QUOTA_MAX_PUBLISHED_APPS_PER_OWNER=1,
        )
        second = client.post("/api/projects", headers=headers, json={"name": "第二应用"})
        assert second.status_code == 201, second.text
        pid2 = second.json()["id"]
        v2 = insert_version(provider_configured, pid2, number=1, status="verified")
        execute(
            provider_configured,
            "UPDATE versions SET pages = '[{\"path\": \"/\"}]'::jsonb WHERE id = %s",
            (v2,),
        )
        blocked_publish = client.post(
            f"/api/projects/{pid2}/publish", headers=headers, json={"version_id": v2}
        )
        assert blocked_publish.status_code == 429, blocked_publish.text
        error = blocked_publish.json()["error"]
        assert error["code"] == "count_quota_exceeded"
        assert error["details"]["scope"] == "apps"
        assert error["details"]["limit"] == 1 and error["details"]["used"] == 1

        execute(
            provider_configured,
            "UPDATE projects SET published_version_id = NULL WHERE id = %s",
            (pid1,),
        )
        published = client.post(
            f"/api/projects/{pid2}/publish", headers=headers, json={"version_id": v2}
        )
        assert published.status_code == 200, published.text
