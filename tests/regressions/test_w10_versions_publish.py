"""W10-5 regression tests: manual-edit tree preservation + publish slug rules.

Covers two historical pits:

* editing one nested file must copy the whole version file dict (directories
  and sibling files stay intact; diff shows only the edited path);
* publish validates slugs (reserved / invalid) and permanently locks the slug
  after the first publish (even after unpublish).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation
from s1_06_helpers import bootstrap_project, insert_artifact, insert_version

from app.main import create_app

NESTED_FILES = {
    "index.html": "<!doctype html><html><body><div id='root'></div></body></html>",
    "src/App.tsx": "export default function App() { return null }",
    "src/components/Header.tsx": "export function Header() { return 'v1' }",
    "src/components/ui/Button.tsx": "export function Button() { return null }",
    "src/data/menu.ts": "export const menu = ['latte', 'mocha']",
    "README.md": "# demo",
}


def test_manual_edit_preserves_nested_directory_tree(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks

    queued: list[str] = []
    monkeypatch.setattr(
        tasks,
        "enqueue_build_version",
        lambda version_id, **kwargs: queued.append(version_id) or 1,
    )

    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client, name="W10 手动编辑")
        project_id = project["id"]
        create_conversation(client, headers, project_id, title="主聊天")
        source_id = insert_version(
            provider_configured,
            project_id,
            number=1,
            status="verified",
            files=NESTED_FILES,
        )

        edited_path = "src/components/Header.tsx"
        new_content = "export function Header() { return 'v2' }"
        response = client.put(
            f"/api/versions/{source_id}/files/{edited_path}",
            headers=headers,
            json={"content": new_content},
        )
        assert response.status_code == 201, response.text
        new_id = response.json()["version"]["id"]
        assert queued == [new_id]

        # The new version keeps every original path (directories intact).
        new_files = client.get(f"/api/versions/{new_id}/files", headers=headers)
        assert new_files.status_code == 200, new_files.text
        items = {item["path"]: item for item in new_files.json()["items"]}
        assert set(items) == set(NESTED_FILES)
        assert new_files.json()["file_count"] == len(NESTED_FILES)

        # Edited file differs in the new version only; source stays untouched.
        edited = client.get(
            f"/api/versions/{new_id}/files/{edited_path}", headers=headers
        ).json()
        assert edited["content"] == new_content
        original = client.get(
            f"/api/versions/{source_id}/files/{edited_path}", headers=headers
        ).json()
        assert original["content"] == NESTED_FILES[edited_path]

        # Every sibling (including nested directories) is byte-identical.
        for path, content in NESTED_FILES.items():
            if path == edited_path:
                continue
            fetched = client.get(
                f"/api/versions/{new_id}/files/{path}", headers=headers
            )
            assert fetched.status_code == 200, (path, fetched.text)
            assert fetched.json()["content"] == content, path

        # Diff only reports the single edited path (no phantom add/delete).
        diff = client.get(f"/api/versions/{new_id}/diff", headers=headers)
        assert diff.status_code == 200, diff.text
        diff_body = diff.json()
        assert diff_body["against_version_id"] == source_id
        assert [(f["path"], f["status"]) for f in diff_body["files"]] == [
            (edited_path, "modified")
        ]
        assert diff_body["additions"] == 1
        assert diff_body["deletions"] == 1
        assert diff_body["truncated"] is False


def test_publish_validates_slugs_and_locks_after_first_publish(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client, name="W10 发布 slug")
        project_id = project["id"]
        version_id = insert_version(
            provider_configured, project_id, number=1, status="verified"
        )
        insert_artifact(provider_configured, project_id, version_id)
        publish_url = f"/api/projects/{project_id}/publish"

        # Reserved and malformed slugs are rejected before any pointer moves.
        for slug, code in (
            ("www", "slug_reserved"),
            ("api", "slug_reserved"),
            ("pv-demo", "slug_reserved"),
            ("Bad_Slug", "invalid_slug"),
            ("a", "invalid_slug"),
            ("-leading", "invalid_slug"),
        ):
            response = client.post(
                publish_url,
                headers=headers,
                json={"version_id": version_id, "slug": slug},
            )
            assert response.status_code == 422, (slug, response.text)
            assert response.json()["error"]["code"] == code, slug

        status_after_rejections = client.get(publish_url, headers=headers).json()
        assert status_after_rejections["published_version_id"] is None
        assert status_after_rejections["slug"] is None

        # First valid publish assigns the slug.
        published = client.post(
            publish_url,
            headers=headers,
            json={"version_id": version_id, "slug": "coffee-site"},
        )
        assert published.status_code == 200, published.text
        assert published.json()["slug"] == "coffee-site"
        assert published.json()["published_version_id"] == version_id

        # Changing the slug on a later publish is rejected (409 slug_locked).
        changed = client.post(
            publish_url,
            headers=headers,
            json={"version_id": version_id, "slug": "other-site"},
        )
        assert changed.status_code == 409
        assert changed.json()["error"]["code"] == "slug_locked"

        # Unpublish keeps the lock: published_at is intentionally never cleared.
        unpublished = client.post(
            f"/api/projects/{project_id}/unpublish", headers=headers, json={}
        )
        assert unpublished.status_code == 200, unpublished.text
        assert unpublished.json()["published_version_id"] is None
        assert unpublished.json()["slug"] == "coffee-site"

        relock = client.post(
            publish_url,
            headers=headers,
            json={"version_id": version_id, "slug": "third-site"},
        )
        assert relock.status_code == 409
        assert relock.json()["error"]["code"] == "slug_locked"

        # Re-publishing with the original slug still works and keeps it.
        republished = client.post(
            publish_url,
            headers=headers,
            json={"version_id": version_id, "slug": "coffee-site"},
        )
        assert republished.status_code == 200, republished.text
        assert republished.json()["slug"] == "coffee-site"
        assert republished.json()["published_version_id"] == version_id
