from __future__ import annotations

import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from s1_06_helpers import (
    APP_DOMAIN,
    bootstrap_project,
    default_dist_files,
    events_of,
    insert_artifact,
    insert_version,
)
from support import execute, query

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.domain.models import Project
from app.domain.publishing import publish_project
from app.main import create_app

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$")


def test_preview_link_requires_verified_version_and_ownership(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        project_id = project["id"]
        draft_id = insert_version(
            provider_configured, project_id, number=1, status="draft"
        )
        failed_id = insert_version(
            provider_configured, project_id, number=2, status="failed"
        )
        verified_id = insert_version(
            provider_configured, project_id, number=3, status="verified"
        )

        for version_id in (draft_id, failed_id):
            response = client.post(
                f"/api/projects/{project_id}/versions/{version_id}/preview-link",
                headers=headers,
                json={"rotate": False},
            )
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "version_not_verified"
            assert query(
                provider_configured,
                "SELECT preview_slug FROM versions WHERE id = %s",
                (version_id,),
            ) == [(None,)]

        missing_version = client.post(
            f"/api/projects/{project_id}/versions/00000000-0000-0000-0000-000000000000/preview-link",
            headers=headers,
            json={},
        )
        assert missing_version.status_code == 404
        assert missing_version.json()["error"]["code"] == "version_not_found"

        bad_version = client.post(
            f"/api/projects/{project_id}/versions/not-a-uuid/preview-link",
            headers=headers,
            json={},
        )
        assert bad_version.status_code == 404
        assert bad_version.json()["error"]["code"] == "version_not_found"

        missing_project = client.post(
            f"/api/projects/00000000-0000-0000-0000-000000000000/versions/{verified_id}/preview-link",
            headers=headers,
            json={},
        )
        assert missing_project.status_code == 404
        assert missing_project.json()["error"]["code"] == "project_not_found"

        # Another project's version must not be reachable through this project.
        other, _other_headers, _ = bootstrap_project(client, name="另一个项目")
        other_version = insert_version(
            provider_configured, other["id"], number=1, status="verified"
        )
        cross_project = client.post(
            f"/api/projects/{project_id}/versions/{other_version}/preview-link",
            headers=headers,
            json={},
        )
        assert cross_project.status_code == 404
        assert cross_project.json()["error"]["code"] == "version_not_found"

        unauthenticated = client.post(
            f"/api/projects/{other['id']}/versions/{other_version}/preview-link",
            headers={"Origin": "http://testserver"},
            json={},
        )
        assert unauthenticated.status_code == 401
        assert unauthenticated.json()["error"]["code"] == "unauthenticated"


def test_preview_link_create_idempotent_rotate_disable_and_events(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(
            provider_configured, project_id, number=1, status="verified"
        )

        created = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["version_id"] == version_id
        assert body["preview_enabled"] is True
        assert len(body["preview_slug"]) >= 16
        assert re.fullmatch(r"[0-9a-f]{16,}", body["preview_slug"])
        expected_url = f"https://pv-{body['preview_slug']}.{APP_DOMAIN}"
        assert body["preview_url"] == expected_url
        assert body["preview_expires_at"] is not None
        assert set(body) == {
            "version_id",
            "preview_slug",
            "preview_url",
            "preview_enabled",
            "preview_expires_at",
        }

        row = query(
            provider_configured,
            "SELECT preview_slug, preview_enabled FROM versions WHERE id = %s",
            (version_id,),
        )[0]
        assert row == (body["preview_slug"], True)

        preview_events = events_of(provider_configured, project_id, "preview.updated")
        assert len(preview_events) == 1
        assert preview_events[0]["payload"] == {
            "version_id": version_id,
            "preview_slug": body["preview_slug"],
            "preview_url": expected_url,
            "preview_enabled": True,
            "preview_expires_at": body["preview_expires_at"],
        }
        version_events = events_of(provider_configured, project_id, "version.updated")
        assert len(version_events) == 1
        assert version_events[0]["payload"]["version"]["preview_url"] == expected_url
        assert version_events[0]["payload"]["version"]["preview_slug"] == body["preview_slug"]

        # Idempotent: same URL, no new events.
        again = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={},
        )
        assert again.status_code == 200
        assert again.json() == body
        assert len(events_of(provider_configured, project_id, "preview.updated")) == 1
        assert len(events_of(provider_configured, project_id, "version.updated")) == 1

        # Rotate: new slug and new event; old slug stops matching.
        rotated = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": True},
        )
        assert rotated.status_code == 200, rotated.text
        rotated_body = rotated.json()
        assert rotated_body["preview_enabled"] is True
        assert rotated_body["preview_slug"] != body["preview_slug"]
        assert rotated_body["preview_url"] == (
            f"https://pv-{rotated_body['preview_slug']}.{APP_DOMAIN}"
        )
        preview_events = events_of(provider_configured, project_id, "preview.updated")
        assert len(preview_events) == 2
        assert preview_events[1]["payload"]["preview_slug"] == rotated_body["preview_slug"]
        assert preview_events[1]["payload"]["preview_url"] == rotated_body["preview_url"]

        # DELETE disables preview, keeps stored slug, emits preview.updated with null URL.
        disabled = client.delete(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
        )
        assert disabled.status_code == 200, disabled.text
        assert disabled.json() == {
            "version_id": version_id,
            "preview_enabled": False,
        }
        assert query(
            provider_configured,
            "SELECT preview_slug, preview_enabled FROM versions WHERE id = %s",
            (version_id,),
        ) == [(rotated_body["preview_slug"], False)]
        preview_events = events_of(provider_configured, project_id, "preview.updated")
        assert len(preview_events) == 3
        assert preview_events[2]["payload"] == {
            "version_id": version_id,
            "preview_slug": rotated_body["preview_slug"],
            "preview_url": None,
            "preview_enabled": False,
            "preview_expires_at": None,
        }
        version_events = events_of(provider_configured, project_id, "version.updated")
        assert version_events[-1]["payload"]["version"]["preview_url"] is None
        assert version_events[-1]["payload"]["version"]["preview_enabled"] is False

        # Idempotent DELETE: no new events.
        disabled_again = client.delete(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
        )
        assert disabled_again.status_code == 200
        assert disabled_again.json()["preview_enabled"] is False
        assert len(events_of(provider_configured, project_id, "preview.updated")) == 3

        # Re-enable with rotate=false reuses the stored slug.
        reenabled = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert reenabled.status_code == 200
        assert reenabled.json()["preview_slug"] == rotated_body["preview_slug"]
        assert reenabled.json()["preview_url"] == rotated_body["preview_url"]
        assert reenabled.json()["preview_enabled"] is True
        assert len(events_of(provider_configured, project_id, "preview.updated")) == 4

        # Published pointers were never touched by preview-link operations.
        project_row = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_entry_route, published_at "
            "FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert project_row == (None, None, None, None)


def test_preview_link_does_not_change_published_version(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        insert_artifact(provider_configured, project_id, v1)
        v2 = insert_version(provider_configured, project_id, number=2)

        published = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "stable-app"},
        )
        assert published.status_code == 200, published.text
        before = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_at::text, "
            "published_entry_route FROM projects WHERE id = %s",
            (project_id,),
        )[0]

        preview = client.post(
            f"/api/projects/{project_id}/versions/{v2}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert preview.status_code == 200, preview.text
        after = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_at::text, "
            "published_entry_route FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert after == before
        assert after[1] == v1

        # Rotating and disabling preview on the published version also leaves it live.
        rotate = client.post(
            f"/api/projects/{project_id}/versions/{v1}/preview-link",
            headers=headers,
            json={"rotate": True},
        )
        assert rotate.status_code == 200
        disable = client.delete(
            f"/api/projects/{project_id}/versions/{v1}/preview-link",
            headers=headers,
        )
        assert disable.status_code == 200
        after2 = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_at::text, "
            "published_entry_route FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert after2 == before


def test_publish_status_latest_verified_and_update_available(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]

        empty = client.get(f"/api/projects/{project_id}/publish", headers=headers)
        assert empty.status_code == 200, empty.text
        assert empty.json() == {
            "project_id": project_id,
            "slug": None,
            "published_version_id": None,
            "published_url": None,
            "published_entry_route": None,
            "published_at": None,
            "head_version_id": None,
            "latest_verified_version_id": None,
            "update_available": False,
        }

        v1 = insert_version(provider_configured, project_id, number=1)
        v2 = insert_version(provider_configured, project_id, number=2)
        insert_version(provider_configured, project_id, number=3, status="draft")
        insert_version(provider_configured, project_id, number=4, status="failed")
        # Number is authoritative even if created_at is older.
        execute(
            provider_configured,
            "UPDATE versions SET created_at = now() - interval '1 day' WHERE id = %s",
            (v2,),
        )

        status = client.get(f"/api/projects/{project_id}/publish", headers=headers).json()
        assert status["latest_verified_version_id"] == v2
        assert status["update_available"] is True
        assert status["published_version_id"] is None

        # Publish the older verified version: update is still available.
        published_v1 = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "shanye-coffee"},
        )
        assert published_v1.status_code == 200, published_v1.text
        body = published_v1.json()
        assert body["published_version_id"] == v1
        assert body["published_url"] == f"https://shanye-coffee.{APP_DOMAIN}"
        assert body["published_entry_route"] == "/"
        assert body["published_at"] is not None
        assert body["latest_verified_version_id"] == v2
        assert body["update_available"] is True

        # Publish the latest verified version: update_available becomes false.
        published_v2 = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v2},
        )
        assert published_v2.status_code == 200, published_v2.text
        body2 = published_v2.json()
        assert body2["published_version_id"] == v2
        assert body2["slug"] == "shanye-coffee"
        assert body2["update_available"] is False

        # A newer verified version makes an update available again.
        v5 = insert_version(provider_configured, project_id, number=5)
        status2 = client.get(f"/api/projects/{project_id}/publish", headers=headers).json()
        assert status2["latest_verified_version_id"] == v5
        assert status2["update_available"] is True

        # Head version is surfaced in the publish status.
        execute(
            provider_configured,
            "UPDATE projects SET head_version_id = %s WHERE id = %s",
            (v2, project_id),
        )
        status3 = client.get(f"/api/projects/{project_id}/publish", headers=headers).json()
        assert status3["head_version_id"] == v2


def test_publish_default_version_selection_and_errors(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        # 1) No versions at all -> 404 version_not_found.
        empty_project, headers, _ = bootstrap_project(client, name="空项目")
        response = client.post(
            f"/api/projects/{empty_project['id']}/publish",
            headers=headers,
            json={},
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "version_not_found"

        # 2) Head is preferred over newer verified versions.
        project, headers, _ = bootstrap_project(client, name="head 优先")
        v1 = insert_version(provider_configured, project["id"], number=1)
        insert_version(provider_configured, project["id"], number=2)
        execute(
            provider_configured,
            "UPDATE projects SET head_version_id = %s WHERE id = %s",
            (v1, project["id"]),
        )
        head_publish = client.post(
            f"/api/projects/{project['id']}/publish",
            headers=headers,
            json={"slug": "head-app"},
        )
        assert head_publish.status_code == 200, head_publish.text
        assert head_publish.json()["published_version_id"] == v1
        assert head_publish.json()["update_available"] is True

        # 3) Head empty -> latest verified.
        project2, headers2, _ = bootstrap_project(client, name="latest 兜底")
        insert_version(provider_configured, project2["id"], number=1, status="draft")
        v3 = insert_version(provider_configured, project2["id"], number=3)
        latest_publish = client.post(
            f"/api/projects/{project2['id']}/publish",
            headers=headers2,
            json={"slug": "latest-app"},
        )
        assert latest_publish.status_code == 200, latest_publish.text
        assert latest_publish.json()["published_version_id"] == v3

        # 4) Head points at an unverified version -> 409 version_not_verified.
        project3, headers3, _ = bootstrap_project(client, name="head draft")
        insert_version(provider_configured, project3["id"], number=1)
        v_draft = insert_version(provider_configured, project3["id"], number=2, status="draft")
        execute(
            provider_configured,
            "UPDATE projects SET head_version_id = %s WHERE id = %s",
            (v_draft, project3["id"]),
        )
        bad_head = client.post(
            f"/api/projects/{project3['id']}/publish",
            headers=headers3,
            json={"slug": "draft-head"},
        )
        assert bad_head.status_code == 409
        assert bad_head.json()["error"]["code"] == "version_not_verified"

        # 5) Explicit unverified version -> 409; missing/foreign -> 404.
        explicit_draft = client.post(
            f"/api/projects/{project3['id']}/publish",
            headers=headers3,
            json={"version_id": v_draft, "slug": "x-draft"},
        )
        assert explicit_draft.status_code == 409
        assert explicit_draft.json()["error"]["code"] == "version_not_verified"

        explicit_missing = client.post(
            f"/api/projects/{project3['id']}/publish",
            headers=headers3,
            json={"version_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert explicit_missing.status_code == 404
        assert explicit_missing.json()["error"]["code"] == "version_not_found"

        explicit_cross = client.post(
            f"/api/projects/{project3['id']}/publish",
            headers=headers3,
            json={"version_id": v1},
        )
        assert explicit_cross.status_code == 404
        assert explicit_cross.json()["error"]["code"] == "version_not_found"

        missing_project = client.post(
            "/api/projects/00000000-0000-0000-0000-000000000000/publish",
            headers=headers3,
            json={},
        )
        assert missing_project.status_code == 404
        assert missing_project.json()["error"]["code"] == "project_not_found"

        unauth = client.post(
            f"/api/projects/{project3['id']}/publish",
            headers={"Origin": "http://testserver"},
            json={},
        )
        assert unauth.status_code == 401


def test_publish_entry_route_validation_and_pages_formats(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            pages=[{"path": "/", "title": "首页"}, {"path": "/about"}, "/contact"],
        )

        default = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "multi-page"},
        )
        assert default.status_code == 200, default.text
        assert default.json()["published_entry_route"] == "/"

        about = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "entry_route": "/about"},
        )
        assert about.status_code == 200, about.text
        assert about.json()["published_entry_route"] == "/about"

        # pages items may be plain strings too.
        contact = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "entry_route": "/contact"},
        )
        assert contact.status_code == 200, contact.text
        assert contact.json()["published_entry_route"] == "/contact"

        for bad_route in ("/missing", "", "/about/"):
            bad = client.post(
                f"/api/projects/{project_id}/publish",
                headers=headers,
                json={"version_id": version_id, "entry_route": bad_route},
            )
            assert bad.status_code == 409, (bad_route, bad.text)
            assert bad.json()["error"]["code"] == "entry_route_not_found"

        # Empty pages: "/" is not present -> 409.
        no_pages_version = insert_version(
            provider_configured, project_id, number=2, pages=[]
        )
        no_pages = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": no_pages_version},
        )
        assert no_pages.status_code == 409
        assert no_pages.json()["error"]["code"] == "entry_route_not_found"


def test_publish_slug_validation_and_generation(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)

        invalid_slugs = [
            "ab",
            "a",
            "-abc",
            "abc-",
            "Abc",
            "abc_def",
            "abc.def",
            "a" * 25,
            "abc def",
        ]
        for slug in invalid_slugs:
            response = client.post(
                f"/api/projects/{project_id}/publish",
                headers=headers,
                json={"version_id": version_id, "slug": slug},
            )
            assert response.status_code == 422, (slug, response.text)
            assert response.json()["error"]["code"] == "invalid_slug", slug

        reserved = [
            "www",
            "app",
            "api",
            "admin",
            "super-atoms",
            "auth",
            "docs",
            "help",
            "status",
            "assets",
            "static",
            "cdn",
            "mail",
            "preview",
            "pv",
            "pv-demo",
            "pv-123abc",
        ]
        for slug in reserved:
            response = client.post(
                f"/api/projects/{project_id}/publish",
                headers=headers,
                json={"version_id": version_id, "slug": slug},
            )
            assert response.status_code == 422, (slug, response.text)
            assert response.json()["error"]["code"] == "slug_reserved", slug

        # Boundary lengths and characters are accepted.
        for slug in ("abc", "a" * 24, "abc-123", "0app0"):
            execute(
                provider_configured,
                "UPDATE projects SET published_at = NULL, published_version_id = NULL, "
                "slug = NULL WHERE id = %s",
                (project_id,),
            )
            response = client.post(
                f"/api/projects/{project_id}/publish",
                headers=headers,
                json={"version_id": version_id, "slug": slug},
            )
            assert response.status_code == 200, (slug, response.text)
            assert response.json()["slug"] == slug

        # Fresh project: omitted slug generates app-<hex>.
        generated_project, generated_headers, _ = bootstrap_project(
            client, name="自动 slug"
        )
        generated_version = insert_version(
            provider_configured, generated_project["id"], number=1
        )
        generated = client.post(
            f"/api/projects/{generated_project['id']}/publish",
            headers=generated_headers,
            json={"version_id": generated_version},
        )
        assert generated.status_code == 200, generated.text
        slug = generated.json()["slug"]
        assert SLUG_RE.fullmatch(slug)
        assert slug.startswith("app-")
        assert generated.json()["published_url"] == f"https://{slug}.{APP_DOMAIN}"

        # Taken slug by another project -> 409 slug_taken (no state change).
        taken_project, taken_headers, _ = bootstrap_project(client, name="占用测试")
        taken_version = insert_version(
            provider_configured, taken_project["id"], number=1
        )
        taken = client.post(
            f"/api/projects/{taken_project['id']}/publish",
            headers=taken_headers,
            json={"version_id": taken_version, "slug": slug},
        )
        assert taken.status_code == 409
        assert taken.json()["error"]["code"] == "slug_taken"
        assert query(
            provider_configured,
            "SELECT published_version_id FROM projects WHERE id = %s",
            (taken_project["id"],),
        ) == [(None,)]


def test_first_publish_slug_changes_and_post_publish_lock(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        v2 = insert_version(provider_configured, project_id, number=2)

        patched = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "pre-publish"},
        )
        assert patched.status_code == 200, patched.text

        # Before first publish, publish with a different slug updates projects.slug.
        first = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "final-slug"},
        )
        assert first.status_code == 200, first.text
        assert first.json()["slug"] == "final-slug"
        assert query(
            provider_configured,
            "SELECT slug FROM projects WHERE id = %s",
            (project_id,),
        ) == [("final-slug",)]
        published_at_before = query(
            provider_configured,
            "SELECT published_at FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
        assert published_at_before is not None

        # Once published, a different slug is locked for publish/PATCH/unpublish.
        locked_publish = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v2, "slug": "other-slug"},
        )
        assert locked_publish.status_code == 409
        assert locked_publish.json()["error"]["code"] == "slug_locked"

        locked_patch = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "other-slug"},
        )
        assert locked_patch.status_code == 409
        assert locked_patch.json()["error"]["code"] == "slug_locked"

        # Same slug or omitted slug still updates the live version.
        same = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v2, "slug": "final-slug"},
        )
        assert same.status_code == 200, same.text
        assert same.json()["published_version_id"] == v2
        omitted = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1},
        )
        assert omitted.status_code == 200, omitted.text
        assert omitted.json()["published_version_id"] == v1
        assert omitted.json()["slug"] == "final-slug"

        # After unpublish, slug remains locked (published_at kept).
        published_at_before_unpublish = query(
            provider_configured,
            "SELECT published_at FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
        unpublished = client.post(
            f"/api/projects/{project_id}/unpublish",
            headers=headers,
            json={},
        )
        assert unpublished.status_code == 200, unpublished.text
        from app.domain.serialize import iso

        assert unpublished.json()["published_at"] == iso(published_at_before_unpublish)
        assert unpublished.json()["slug"] == "final-slug"

        locked_after_unpublish = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v2, "slug": "new-after-unpublish"},
        )
        assert locked_after_unpublish.status_code == 409
        assert locked_after_unpublish.json()["error"]["code"] == "slug_locked"

        locked_patch_after = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "new-after-unpublish"},
        )
        assert locked_patch_after.status_code == 409
        assert locked_patch_after.json()["error"]["code"] == "slug_locked"

        same_slug_patch = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "final-slug"},
        )
        assert same_slug_patch.status_code == 200
        assert same_slug_patch.json()["slug"] == "final-slug"

        unpublish_slug_changed = client.post(
            f"/api/projects/{project_id}/unpublish",
            headers=headers,
            json={"slug": "another-slug"},
        )
        assert unpublish_slug_changed.status_code == 409
        assert unpublish_slug_changed.json()["error"]["code"] == "slug_locked"


def test_publish_atomic_events_pointer_and_immutable_version_files(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        source_files = {"src/App.tsx": "export default function App() { return null; }"}
        version_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            pages=[{"path": "/"}],
            files=source_files,
        )
        artifact_id = insert_artifact(
            provider_configured, project_id, version_id, default_dist_files()
        )
        before_files = query(
            provider_configured,
            "SELECT files, pages FROM versions WHERE id = %s",
            (version_id,),
        )[0]
        before_artifact = query(
            provider_configured,
            "SELECT files, total_bytes, file_count FROM artifacts WHERE id = %s",
            (artifact_id,),
        )[0]

        response = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "shanye-coffee"},
        )
        assert response.status_code == 200, response.text
        status = response.json()
        assert status["project_id"] == project_id
        assert status["slug"] == "shanye-coffee"
        assert status["published_version_id"] == version_id
        assert status["published_url"] == f"https://shanye-coffee.{APP_DOMAIN}"
        assert status["published_entry_route"] == "/"
        assert status["published_at"] is not None
        assert status["latest_verified_version_id"] == version_id
        assert status["update_available"] is False

        project_row = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_entry_route, "
            "published_at IS NOT NULL FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert project_row == ("shanye-coffee", version_id, "/", True)

        after_files = query(
            provider_configured,
            "SELECT files, pages FROM versions WHERE id = %s",
            (version_id,),
        )[0]
        after_artifact = query(
            provider_configured,
            "SELECT files, total_bytes, file_count FROM artifacts WHERE id = %s",
            (artifact_id,),
        )[0]
        assert after_files == before_files
        assert after_artifact == before_artifact

        publish_events = events_of(provider_configured, project_id, "publish.updated")
        assert len(publish_events) == 1
        payload = publish_events[0]["payload"]
        assert payload == {
            "project_id": project_id,
            "published_version_id": version_id,
            "published_url": f"https://shanye-coffee.{APP_DOMAIN}",
            "published_entry_route": "/",
            "published_at": status["published_at"],
            "slug": "shanye-coffee",
        }
        project_events = events_of(provider_configured, project_id, "project.updated")
        assert project_events
        last_project = project_events[-1]["payload"]
        assert last_project["slug"] == "shanye-coffee"
        assert last_project["published_version_id"] == version_id
        assert last_project["head_version_id"] is None

        sequence = query(
            provider_configured,
            "SELECT type FROM project_events WHERE project_id = %s "
            "AND type IN ('publish.updated', 'project.updated') ORDER BY seq ASC",
            (project_id,),
        )
        assert [row[0] for row in sequence] == ["publish.updated", "project.updated"]


def test_unpublish_idempotent_preserves_published_at_slug_and_app_state(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        insert_artifact(provider_configured, project_id, v1)

        published = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "shanye-coffee"},
        )
        assert published.status_code == 200, published.text
        published_body = published.json()

        execute(
            provider_configured,
            "INSERT INTO app_state(namespace, client_id, key, value) "
            "VALUES ('shanye-coffee', 'client-1', 'todos', '[1,2]'::jsonb)",
        )

        unpublished = client.post(
            f"/api/projects/{project_id}/unpublish",
            headers=headers,
            json={},
        )
        assert unpublished.status_code == 200, unpublished.text
        body = unpublished.json()
        assert body["published_version_id"] is None
        assert body["published_url"] is None
        assert body["published_at"] == published_body["published_at"]
        assert body["published_entry_route"] == "/"
        assert body["slug"] == "shanye-coffee"
        assert body["latest_verified_version_id"] == v1
        assert body["update_available"] is True

        assert query(
            provider_configured,
            "SELECT namespace, value FROM app_state WHERE namespace = 'shanye-coffee'",
        ) == [("shanye-coffee", [1, 2])]

        publish_events = events_of(provider_configured, project_id, "publish.updated")
        assert len(publish_events) == 2
        assert publish_events[1]["payload"] == {
            "project_id": project_id,
            "published_version_id": None,
            "published_url": None,
            "published_entry_route": "/",
            "published_at": published_body["published_at"],
            "slug": "shanye-coffee",
        }
        project_events = events_of(provider_configured, project_id, "project.updated")
        assert project_events[-1]["payload"]["published_version_id"] is None

        # Idempotent: no duplicate events, same state.
        again = client.post(
            f"/api/projects/{project_id}/unpublish",
            headers=headers,
        )
        assert again.status_code == 200
        assert again.json() == body
        assert len(events_of(provider_configured, project_id, "publish.updated")) == 2
        assert len(events_of(provider_configured, project_id, "project.updated")) == 2

        # Never-published project: unpublish returns current state without events.
        fresh, fresh_headers, _ = bootstrap_project(client, name="未发布")
        fresh_unpublish = client.post(
            f"/api/projects/{fresh['id']}/unpublish",
            headers=fresh_headers,
            json={},
        )
        assert fresh_unpublish.status_code == 200
        assert fresh_unpublish.json()["published_version_id"] is None
        assert fresh_unpublish.json()["published_url"] is None
        assert events_of(provider_configured, fresh["id"], "publish.updated") == []

        # Republish same slug keeps app_state.
        republished = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1},
        )
        assert republished.status_code == 200, republished.text
        assert republished.json()["slug"] == "shanye-coffee"
        assert republished.json()["published_url"] == (
            f"https://shanye-coffee.{APP_DOMAIN}"
        )
        assert query(
            provider_configured,
            "SELECT namespace, value FROM app_state WHERE namespace = 'shanye-coffee'",
        ) == [("shanye-coffee", [1, 2])]

        # Unauthenticated / unknown project errors.
        assert client.post(
            f"/api/projects/{project_id}/unpublish",
            headers={"Origin": "http://testserver"},
        ).status_code == 401
        missing = client.post(
            "/api/projects/00000000-0000-0000-0000-000000000000/unpublish",
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "project_not_found"


def test_patch_project_slug_rules_and_no_regression(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        first, headers, _ = bootstrap_project(client, name="项目一")
        second_resp = client.post(
            "/api/projects", headers=headers, json={"name": "项目二"}
        )
        second = second_resp.json()
        project_id = first["id"]

        normal = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={
                "name": "改名项目",
                "description": "描述",
                "status": "awaiting_confirm",
                "priority": "P0",
                "tags": ["标签"],
            },
        )
        assert normal.status_code == 200, normal.text
        body = normal.json()
        assert body["name"] == "改名项目"
        assert body["description"] == "描述"
        assert body["status"] == "awaiting_confirm"
        assert body["priority"] == "P0"
        assert body["tags"] == ["标签"]
        assert body["slug"] is None

        assigned = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "shanye-coffee"},
        )
        assert assigned.status_code == 200
        assert assigned.json()["slug"] == "shanye-coffee"

        invalid = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "Bad_Slug"},
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_slug"

        for reserved in ("api", "www", "pv-demo", "super-atoms"):
            response = client.patch(
                f"/api/projects/{project_id}",
                headers=headers,
                json={"slug": reserved},
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "slug_reserved"

        taken = client.patch(
            f"/api/projects/{second['id']}",
            headers=headers,
            json={"slug": "shanye-coffee"},
        )
        assert taken.status_code == 409
        assert taken.json()["error"]["code"] == "slug_taken"

        # project.updated event carries the new slug.
        events = events_of(provider_configured, project_id, "project.updated")
        assert events[-1]["payload"]["slug"] == "shanye-coffee"
        assert events[-1]["payload"]["name"] == "改名项目"

        execute(
            provider_configured,
            "UPDATE projects SET published_at = now() WHERE id = %s",
            (project_id,),
        )
        locked = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "new-slug"},
        )
        assert locked.status_code == 409
        assert locked.json()["error"]["code"] == "slug_locked"

        same = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "shanye-coffee", "name": "仍可改名"},
        )
        assert same.status_code == 200
        assert same.json()["slug"] == "shanye-coffee"
        assert same.json()["name"] == "仍可改名"

        readonly = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"published_version_id": None},
        )
        assert readonly.status_code == 422
        assert readonly.json()["error"]["code"] == "readonly_field"


def test_concurrent_publish_keeps_pointer_and_events_consistent(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, _headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        v2 = insert_version(provider_configured, project_id, number=2)

    settings = get_settings()
    factory = get_session_factory()
    barrier = threading.Barrier(2)

    def _publish(version_id: str) -> str:
        barrier.wait(timeout=5)
        session = factory()
        try:
            project_row = session.get(Project, uuid.UUID(project_id))
            assert project_row is not None
            publish_project(
                session,
                project_row,
                version_id=version_id,
                entry_route="/",
                slug="race-app",
                settings=settings,
            )
            session.commit()
            return version_id
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_publish, v1), pool.submit(_publish, v2)]
        for future in futures:
            future.result(timeout=10)

    final_pointer = query(
        provider_configured,
        "SELECT published_version_id::text, slug FROM projects WHERE id = %s",
        (project_id,),
    )[0]
    assert final_pointer[0] in {v1, v2}
    assert final_pointer[1] == "race-app"

    events = events_of(provider_configured, project_id, "publish.updated")
    assert len(events) == 2
    assert events[-1]["payload"]["published_version_id"] == final_pointer[0]
    assert events[-1]["payload"]["slug"] == "race-app"


def test_publish_atomic_single_request_failure_leaves_no_pointer_or_events(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        draft = insert_version(provider_configured, project_id, number=1, status="draft")
        before = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_entry_route, "
            "published_at FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        failed = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": draft, "slug": "should-not-write"},
        )
        assert failed.status_code == 409
        assert failed.json()["error"]["code"] == "version_not_verified"
        after = query(
            provider_configured,
            "SELECT slug, published_version_id::text, published_entry_route, "
            "published_at FROM projects WHERE id = %s",
            (project_id,),
        )[0]
        assert after == before
        assert events_of(provider_configured, project_id, "publish.updated") == []
        assert events_of(provider_configured, project_id, "project.updated") == []


def test_published_at_updates_on_republish(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client)
        project_id = project["id"]
        v1 = insert_version(provider_configured, project_id, number=1)
        v2 = insert_version(provider_configured, project_id, number=2)
        first = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "time-app"},
        )
        assert first.status_code == 200
        execute(
            provider_configured,
            "UPDATE projects SET published_at = now() - interval '1 hour' WHERE id = %s",
            (project_id,),
        )
        old_published_at = query(
            provider_configured,
            "SELECT published_at FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
        time.sleep(0.01)
        second = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": v2},
        )
        assert second.status_code == 200
        new_published_at = query(
            provider_configured,
            "SELECT published_at FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
        assert new_published_at > old_published_at
        assert second.json()["published_at"] != first.json()["published_at"]

    # Cross-owner access is 404 for publish status/publish/unpublish/preview-link.
    with TestClient(create_app()) as other_client:
        _other_project, other_headers, _ = bootstrap_project(other_client, name="别人")
        assert client.get(
            f"/api/projects/{project_id}/publish", headers=other_headers
        ).status_code == 404
        assert client.post(
            f"/api/projects/{project_id}/publish",
            headers=other_headers,
            json={},
        ).status_code == 404
        assert client.post(
            f"/api/projects/{project_id}/unpublish", headers=other_headers
        ).status_code == 404
        assert client.post(
            f"/api/projects/{project_id}/versions/{v1}/preview-link",
            headers=other_headers,
            json={},
        ).status_code == 404
