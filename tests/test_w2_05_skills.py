from __future__ import annotations

import hashlib
import re
import uuid
from urllib.error import HTTPError, URLError

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import query

from app.api.skills import get_skill_fetcher
from app.core.errors import AppError
from app.domain.models import SkillCatalog
from app.domain.skills import (
    COMMUNITY_SKILL_SEEDS,
    OFFICIAL_CATALOG_SEEDS,
    PINNED_SEED_COMMIT,
    FetchedSkill,
    GitHubSkillFetcher,
    discover_builtin_skills,
)
from app.main import create_app

VALID_SKILL_MD = (
    "---\n"
    "name: frontend-design-review\n"
    "description: Fixture skill for tests\n"
    "---\n"
    "# Fixture\n\nBODY_MARKER\n"
)
VALID_FILES = {
    "SKILL.md": VALID_SKILL_MD,
    "references/guide.md": "guide text\n",
    "scripts/check.sh": "#!/bin/sh\necho check\n",
}
COMMIT = "a" * 40


class FakeFetcher:
    def __init__(
        self,
        files: dict[str, str] | None = None,
        *,
        commit: str = COMMIT,
        license_value: str | None = "Apache-2.0",
        error: Exception | None = None,
    ) -> None:
        self.files = dict(VALID_FILES if files is None else files)
        self.commit = commit
        self.license_value = license_value
        self.error = error
        self.calls: list[str] = []

    def __call__(self, catalog: SkillCatalog) -> FetchedSkill:
        self.calls.append(catalog.id)
        if self.error is not None:
            raise self.error
        return FetchedSkill(
            commit=self.commit,
            files=dict(self.files),
            license=self.license_value,
        )


def _bootstrap(client: TestClient):
    body, cookie = bootstrap_cookie(client)
    return body, cookie, owner_headers(cookie)


def _install(
    client: TestClient,
    headers: dict[str, str],
    fetcher: FakeFetcher,
    skill_id: str = "sk_community_frontend_design",
):
    client.app.dependency_overrides[get_skill_fetcher] = lambda: fetcher
    return client.post(f"/api/skills/catalog/{skill_id}/install", headers=headers)


def test_skill_catalog_lists_builtin_and_community_with_filters(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        listed = client.get("/api/skills/catalog", headers=headers)
        assert listed.status_code == 200, listed.text
        body = listed.json()
        items = body["items"]
        assert body["next_cursor"] is None
        by_id = {item["id"]: item for item in items}
        official = by_id["sk_official_webapp_testing"]
        assert official["slug"] == "webapp-testing"
        assert official["category"] == "ops"
        assert official["source_type"] == "official"
        assert official["ref"] == PINNED_SEED_COMMIT
        assert official["installed"] is False
        assert official["installed_skill_id"] is None
        assert official["verified"] is True
        community = by_id["sk_community_frontend_design"]
        assert community["source_type"] == "community"
        assert community["repo_url"].startswith("https://github.com/")
        assert community["ref"] == PINNED_SEED_COMMIT
        assert community["installed"] is False
        assert community["installed_skill_id"] is None
        builtin = by_id["sk_builtin_atomsdb_client"]
        assert builtin["slug"] == "atomsdb-client"
        assert builtin["ref"] == "builtin"
        assert builtin["installed"] is True
        assert builtin["installed_skill_id"]
        # Catalog items never carry skill body content.
        assert all("content" not in str(item) for item in items)
        # Official entries sort before community entries.
        source_types = [item["source_type"] for item in items]
        assert source_types == sorted(source_types, key=lambda value: value != "official")

        filtered = client.get("/api/skills/catalog?category=design", headers=headers)
        assert filtered.status_code == 200
        assert [item["slug"] for item in filtered.json()["items"]] == [
            "frontend-design-review"
        ]
        searched = client.get("/api/skills/catalog?q=Playwright", headers=headers)
        assert searched.status_code == 200
        assert [item["slug"] for item in searched.json()["items"]] == [
            "webapp-testing"
        ]

        page1 = client.get("/api/skills/catalog?limit=1", headers=headers)
        assert page1.status_code == 200
        assert len(page1.json()["items"]) == 1
        cursor = page1.json()["next_cursor"]
        assert cursor
        page2 = client.get(
            "/api/skills/catalog", headers=headers, params={"limit": 1, "cursor": cursor}
        )
        assert page2.status_code == 200
        assert page2.json()["items"][0]["id"] != page1.json()["items"][0]["id"]

        detail = client.get(
            "/api/skills/catalog/sk_official_webapp_testing", headers=headers
        )
        assert detail.status_code == 200, detail.text
        detail_body = detail.json()
        assert detail_body["installed"] is False
        assert detail_body["files_preview"] == []
        assert "BODY_MARKER" not in detail.text

        missing = client.get("/api/skills/catalog/sk_nope", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "skill_not_found"

        bad_cursor = client.get(
            "/api/skills/catalog", headers=headers, params={"cursor": "not-base64"}
        )
        assert bad_cursor.status_code == 422


def test_skill_install_snapshots_commit_sha_license_and_is_idempotent(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        fetcher = FakeFetcher()

        installed = _install(client, headers, fetcher)
        assert installed.status_code == 201, installed.text
        body = installed.json()
        assert body["already_installed"] is False
        assert body["catalog_id"] == "sk_community_frontend_design"
        assert body["slug"] == "frontend-design-review"
        assert body["name"] == "Frontend Design Review"
        assert body["description"] == "Fixture skill for tests"
        assert body["license"] == "Apache-2.0"
        assert body["content_sha256"] and len(body["content_sha256"]) == 64
        assert body["source"] == {
            "repo_url": "https://github.com/anthropics/skills",
            "path": "skills/frontend-design",
            "ref": PINNED_SEED_COMMIT,
            "commit": COMMIT,
        }
        assert body["file_count"] == 3
        expected_total = sum(len(text.encode("utf-8")) for text in VALID_FILES.values())
        assert body["total_bytes"] == expected_total
        assert [entry["path"] for entry in body["files"]] == [
            "SKILL.md",
            "references/guide.md",
            "scripts/check.sh",
        ]
        assert fetcher.calls == ["sk_community_frontend_design"]
        skill_id = body["id"]

        row = query(
            provider_configured,
            "SELECT catalog_id, slug, source_type, license, content_sha256, "
            "file_count, total_bytes, source->>'commit' FROM owner_skills WHERE id = %s",
            (skill_id,),
        )
        assert row == [
            (
                "sk_community_frontend_design",
                "frontend-design-review",
                "community",
                "Apache-2.0",
                body["content_sha256"],
                3,
                expected_total,
                COMMIT,
            )
        ]
        files = query(
            provider_configured,
            "SELECT path, sha256, bytes FROM skill_files "
            "WHERE owner_skill_id = %s ORDER BY path",
            (skill_id,),
        )
        assert [item[0] for item in files] == [
            "SKILL.md",
            "references/guide.md",
            "scripts/check.sh",
        ]
        for path, digest, size in files:
            content = VALID_FILES[path]
            assert digest == hashlib.sha256(content.encode("utf-8")).hexdigest()
            assert size == len(content.encode("utf-8"))

        # Idempotent re-install returns 200 and does not fetch again.
        again = _install(client, headers, fetcher)
        assert again.status_code == 200, again.text
        assert again.json()["id"] == skill_id
        assert again.json()["already_installed"] is True
        assert fetcher.calls == ["sk_community_frontend_design"]

        catalog_detail = client.get(
            "/api/skills/catalog/sk_community_frontend_design", headers=headers
        )
        assert catalog_detail.status_code == 200
        assert catalog_detail.json()["installed"] is True
        assert catalog_detail.json()["installed_skill_id"] == skill_id
        preview = catalog_detail.json()["files_preview"]
        assert [entry["path"] for entry in preview] == [
            "SKILL.md",
            "references/guide.md",
            "scripts/check.sh",
        ]
        assert all("content" not in entry for entry in preview)

        listed = client.get("/api/skills/installed", headers=headers)
        assert listed.status_code == 200
        slugs = [item["slug"] for item in listed.json()["items"]]
        expected_slugs = sorted(
            {skill.slug for skill in discover_builtin_skills()}
            | {"frontend-design-review"}
        )
        assert slugs == expected_slugs

        detail_meta = client.get(f"/api/skills/installed/{skill_id}", headers=headers)
        assert detail_meta.status_code == 200
        assert all("content" not in entry for entry in detail_meta.json()["files"])
        detail_content = client.get(
            f"/api/skills/installed/{skill_id}",
            headers=headers,
            params={"include_content": True},
        )
        assert detail_content.status_code == 200
        contents = {
            entry["path"]: entry["content"] for entry in detail_content.json()["files"]
        }
        assert contents == VALID_FILES

        encoded = client.get(
            f"/api/skills/installed/{skill_id}/files/references%2Fguide.md",
            headers=headers,
        )
        assert encoded.status_code == 200, encoded.text
        assert encoded.json() == {
            "path": "references/guide.md",
            "content": "guide text\n",
            "bytes": len(b"guide text\n"),
            "sha256": hashlib.sha256(b"guide text\n").hexdigest(),
        }
        plain = client.get(
            f"/api/skills/installed/{skill_id}/files/scripts/check.sh", headers=headers
        )
        assert plain.status_code == 200
        missing_file = client.get(
            f"/api/skills/installed/{skill_id}/files/references/nope.md", headers=headers
        )
        assert missing_file.status_code == 404
        assert missing_file.json()["error"]["code"] == "file_not_found"
        for bad_path in ("..%2F..%2Fetc%2Fpasswd", "%2e%2e%2fsecret", "references%5Cguide.md"):
            traversal = client.get(
                f"/api/skills/installed/{skill_id}/files/{bad_path}", headers=headers
            )
            assert traversal.status_code == 404, (bad_path, traversal.text)

        # Another owner cannot see or read this installed skill or file.
        with TestClient(create_app()) as other:
            _, _other_cookie, other_headers = _bootstrap(other)
            cross_detail = other.get(
                f"/api/skills/installed/{skill_id}", headers=other_headers
            )
            assert cross_detail.status_code == 404
            assert cross_detail.json()["error"]["code"] == "owner_skill_not_found"
            cross_file = other.get(
                f"/api/skills/installed/{skill_id}/files/SKILL.md",
                headers=other_headers,
            )
            assert cross_file.status_code == 404
            assert cross_file.json()["error"]["code"] == "owner_skill_not_found"
            cross_delete = other.delete(
                f"/api/skills/installed/{skill_id}", headers=other_headers
            )
            assert cross_delete.status_code == 404
            assert cross_delete.json()["error"]["code"] == "owner_skill_not_found"

        # Owner scoping: the other owner's catalog view shows it as not installed.
        with TestClient(create_app()) as other2:
            _, _cookie2, other_headers2 = _bootstrap(other2)
            other_catalog = other2.get(
                "/api/skills/catalog/sk_community_frontend_design",
                headers=other_headers2,
            )
            assert other_catalog.status_code == 200
            assert other_catalog.json()["installed"] is False


@pytest.mark.parametrize(
    ("label", "files", "expected_status", "expected_code"),
    [
        (
            "traversal",
            {"SKILL.md": VALID_SKILL_MD, "../escape.md": "x"},
            422,
            "invalid_skill",
        ),
        (
            "absolute",
            {"SKILL.md": VALID_SKILL_MD, "/etc/passwd": "x"},
            422,
            "invalid_skill",
        ),
        (
            "backslash",
            {"SKILL.md": VALID_SKILL_MD, "references\\x.md": "x"},
            422,
            "invalid_skill",
        ),
        (
            "hidden",
            {"SKILL.md": VALID_SKILL_MD, ".env": "SECRET=1"},
            422,
            "invalid_skill",
        ),
        (
            "root_file_not_allowed",
            {"SKILL.md": VALID_SKILL_MD, "README.md": "hello"},
            422,
            "invalid_skill",
        ),
        (
            "no_frontmatter",
            {"SKILL.md": "# no frontmatter\n"},
            422,
            "invalid_skill",
        ),
        (
            "missing_description",
            {"SKILL.md": "---\nname: frontend-design-review\n---\n# x\n"},
            422,
            "invalid_skill",
        ),
        (
            "bad_name",
            {
                "SKILL.md": (
                    "---\nname: Bad Name\ndescription: nope\n---\n# x\n"
                )
            },
            422,
            "invalid_skill",
        ),
        (
            "missing_skill_md",
            {"references/guide.md": "x"},
            422,
            "invalid_skill",
        ),
        (
            "binary_nul",
            {"SKILL.md": VALID_SKILL_MD + "\x00"},
            422,
            "invalid_skill",
        ),
        (
            "too_many_files",
            {
                "SKILL.md": VALID_SKILL_MD,
                **{f"references/f{i}.md": "x" for i in range(100)},
            },
            413,
            "skill_too_large",
        ),
        (
            "too_many_bytes",
            {
                "SKILL.md": VALID_SKILL_MD,
                "references/big.md": "x" * (2 * 1024 * 1024),
            },
            413,
            "skill_too_large",
        ),
        (
            "bad_commit",
            {"SKILL.md": VALID_SKILL_MD},
            502,
            "skill_fetch_failed",
        ),
    ],
)
def test_skill_install_validation_rejects_bad_snapshots(
    provider_configured: str,
    label: str,
    files: dict[str, str],
    expected_status: int,
    expected_code: str,
) -> None:
    commit = "not-a-sha" if label == "bad_commit" else COMMIT
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        before = query(provider_configured, "SELECT count(*) FROM owner_skills")[0][0]
        fetcher = FakeFetcher(files, commit=commit)
        response = _install(client, headers, fetcher)
        assert response.status_code == expected_status, (label, response.text)
        assert response.json()["error"]["code"] == expected_code
        after = query(provider_configured, "SELECT count(*) FROM owner_skills")[0][0]
        assert after == before
        assert query(
            provider_configured,
            "SELECT count(*) FROM owner_skills WHERE catalog_id = %s",
            ("sk_community_frontend_design",),
        ) == [(0,)]


def test_skill_install_fetch_failure_is_structured(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        error = AppError(
            "skill_fetch_failed",
            "GitHub fetch failed",
            status_code=502,
            details={"source": "github"},
        )
        response = _install(client, headers, FakeFetcher(error=error))
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "skill_fetch_failed"

        # The production fetcher maps transport errors to 502 without leaking details.
        def failing_json(_url: str):
            raise URLError("network down")

        catalog = SkillCatalog(
            id="sk_test",
            slug="test",
            name="Test",
            description="",
            category="general",
            source_type="community",
            repo_url="https://github.com/acme/skills",
            path="skills/test",
            ref="main",
        )
        with pytest.raises(AppError) as exc:
            GitHubSkillFetcher(get_json=failing_json).fetch(catalog)
        assert exc.value.code == "skill_fetch_failed"
        assert exc.value.status_code == 502
        assert "network down" not in exc.value.message


def test_github_fetcher_walks_only_skill_subdirectory() -> None:
    sha = "b" * 40
    calls: list[str] = []

    def fake_json(url: str):
        calls.append(url)
        if "/commits/main" in url:
            return {"sha": sha}
        if url == "https://api.github.com/repos/acme/skills":
            return {"license": {"spdx_id": "MIT"}}
        if url.endswith("/contents/skills/demo?ref=" + sha):
            return [
                {"name": "SKILL.md", "type": "file"},
                {"name": "README.md", "type": "file"},
                {"name": "assets", "type": "dir"},
                {"name": "references", "type": "dir"},
                {"name": "scripts", "type": "dir"},
                {"name": "link.md", "type": "symlink"},
            ]
        if url.endswith("/contents/skills/demo/references?ref=" + sha):
            return [
                {"name": "guide.md", "type": "file"},
                {"name": "sub", "type": "dir"},
            ]
        if url.endswith("/contents/skills/demo/references/sub?ref=" + sha):
            return [{"name": "nested.md", "type": "file"}]
        if url.endswith("/contents/skills/demo/scripts?ref=" + sha):
            return [{"name": "check.sh", "type": "file"}]
        raise AssertionError(f"unexpected URL {url}")

    def fake_text(url: str, max_bytes: int) -> str:
        calls.append(url)
        assert url.startswith(
            f"https://raw.githubusercontent.com/acme/skills/{sha}/skills/demo/"
        )
        if url.endswith("/SKILL.md"):
            return VALID_SKILL_MD
        if url.endswith("/references/guide.md"):
            return "guide\n"
        if url.endswith("/references/sub/nested.md"):
            return "nested\n"
        if url.endswith("/scripts/check.sh"):
            return "echo hi\n"
        raise AssertionError(f"unexpected raw URL {url}")

    catalog = SkillCatalog(
        id="sk_test",
        slug="frontend-design-review",
        name="Test",
        description="",
        category="general",
        source_type="community",
        repo_url="https://github.com/acme/skills",
        path="skills/demo",
        ref="main",
        license="MIT",
    )
    result = GitHubSkillFetcher(get_json=fake_json, get_text=fake_text).fetch(catalog)
    assert result.commit == sha
    assert result.license == "MIT"
    assert sorted(result.files) == [
        "SKILL.md",
        "references/guide.md",
        "references/sub/nested.md",
        "scripts/check.sh",
    ]
    assert not any("README" in url or "assets" in url for url in calls)

    # A malicious contents listing trying to escape the skill directory is rejected.
    def evil_json(url: str):
        if "/commits/" in url:
            return {"sha": sha}
        if url == "https://api.github.com/repos/acme/skills":
            return {}
        return [{"name": "..", "type": "dir"}]

    with pytest.raises(AppError) as exc:
        GitHubSkillFetcher(get_json=evil_json, get_text=fake_text).fetch(catalog)
    assert exc.value.code == "invalid_skill"

    with pytest.raises(AppError) as bad_catalog:
        GitHubSkillFetcher(get_json=evil_json, get_text=fake_text).fetch(
            SkillCatalog(
                id="sk_bad",
                slug="bad",
                name="Bad",
                description="",
                category="general",
                source_type="community",
                repo_url="https://evil.example/repo",
                path="skills/x",
                ref="main",
            )
        )
    assert bad_catalog.value.code == "invalid_skill"


def test_uninstall_skill_cascades_bindings_and_reports_affected_agents(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap, _cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        agents = client.get(f"/api/projects/{project_id}/agents", headers=headers).json()[
            "items"
        ]
        nova = next(item for item in agents if item["key"] == "nova")
        milo = next(item for item in agents if item["key"] == "milo")

        installed = _install(client, headers, FakeFetcher())
        assert installed.status_code == 201, installed.text
        skill_id = installed.json()["id"]
        assert (
            client.put(
                f"/api/agents/{nova['id']}/skills",
                headers=headers,
                json={"skill_ids": [skill_id]},
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/agents/{milo['id']}/skills",
                headers=headers,
                json={"skill_ids": [skill_id]},
            ).status_code
            == 200
        )

        removed = client.delete(f"/api/skills/installed/{skill_id}", headers=headers)
        assert removed.status_code == 200, removed.text
        body = removed.json()
        assert body == {
            "removed": True,
            "owner_skill_id": skill_id,
            "affected_agents": [milo["id"], nova["id"]],
        }
        assert query(
            provider_configured,
            "SELECT count(*) FROM owner_skills WHERE id = %s",
            (skill_id,),
        ) == [(0,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM skill_files WHERE owner_skill_id = %s",
            (skill_id,),
        ) == [(0,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM agent_skill_bindings WHERE owner_skill_id = %s",
            (skill_id,),
        ) == [(0,)]
        assert query(
            provider_configured,
            "SELECT key, revision FROM agent_definitions WHERE id IN (%s, %s) "
            "ORDER BY key",
            (milo["id"], nova["id"]),
        ) == [("milo", 3), ("nova", 3)]
        events = query(
            provider_configured,
            "SELECT payload->>'agent_id', payload->'changed' FROM project_events "
            "WHERE type = 'agent.updated' ORDER BY seq",
        )
        assert events == [
            (nova["id"], ["skills"]),
            (milo["id"], ["skills"]),
            (milo["id"], ["skills"]),
            (nova["id"], ["skills"]),
        ]
        nova_detail = client.get(f"/api/agents/{nova['id']}", headers=headers).json()
        assert nova_detail["skills"] == []

        again = client.delete(f"/api/skills/installed/{skill_id}", headers=headers)
        assert again.status_code == 404
        assert again.json()["error"]["code"] == "owner_skill_not_found"
        not_found = client.get(f"/api/skills/installed/{skill_id}", headers=headers)
        assert not_found.status_code == 404
        file_after = client.get(
            f"/api/skills/installed/{skill_id}/files/SKILL.md", headers=headers
        )
        assert file_after.status_code == 404

        unknown = client.delete(
            f"/api/skills/installed/{uuid.uuid4()}", headers=headers
        )
        assert unknown.status_code == 404


def test_uninstall_builtin_then_reinstall_from_market(
    provider_configured: str, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builtin_root = tmp_path / "builtin"
    skill_dir = builtin_root / "demo-skill"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: Demo Skill\ndescription: 演示技能\nlicense: MIT\n---\n# Demo\n",
        encoding="utf-8",
    )
    (skill_dir / "references" / "guide.md").write_text("guide\n", encoding="utf-8")
    monkeypatch.setattr("app.domain.skills.BUILTIN_SKILLS_ROOT", builtin_root)

    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        installed = client.get("/api/skills/installed", headers=headers).json()["items"]
        builtin = next(item for item in installed if item["slug"] == "demo-skill")
        removed = client.delete(
            f"/api/skills/installed/{builtin['id']}", headers=headers
        )
        assert removed.status_code == 200
        assert removed.json()["affected_agents"] == []

        catalog_item = client.get(
            "/api/skills/catalog/sk_builtin_demo_skill", headers=headers
        )
        assert catalog_item.status_code == 200
        assert catalog_item.json()["installed"] is False

        fetcher = FakeFetcher()
        reinstalled = _install(
            client,
            headers,
            fetcher,  # must not be called for builtin reinstall
            skill_id="sk_builtin_demo_skill",
        )
        assert reinstalled.status_code == 201, reinstalled.text
        body = reinstalled.json()
        assert body["slug"] == "demo-skill"
        assert body["source"]["ref"] == "builtin"
        assert body["source_type"] == "builtin"
        assert fetcher.calls == []
        files = client.get(
            f"/api/skills/installed/{body['id']}/files/references/guide.md",
            headers=headers,
        )
        assert files.status_code == 200
        assert files.json()["content"] == "guide\n"


def test_shipped_builtin_skill_is_installed_on_bootstrap(
    provider_configured: str,
) -> None:
    expected_count = len(discover_builtin_skills())
    assert expected_count >= 1

    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        assert query(provider_configured, "SELECT count(*) FROM owner_skills") == [
            (expected_count,)
        ]
        installed = client.get("/api/skills/installed", headers=headers)
        assert installed.status_code == 200
        by_slug = {item["slug"]: item for item in installed.json()["items"]}
        builtin = by_slug["atomsdb-client"]
        assert builtin["source_type"] == "builtin"
        assert builtin["source"]["ref"] == "builtin"
        paths = [entry["path"] for entry in builtin["files"]]
        assert paths == ["SKILL.md", "references/api-reference.md"]
        assert builtin["file_count"] == 2

        owner_row = query(
            provider_configured,
            "SELECT slug, source_type, catalog_id, file_count FROM owner_skills "
            "WHERE slug = 'atomsdb-client'",
        )
        assert owner_row == [
            ("atomsdb-client", "builtin", "sk_builtin_atomsdb_client", 2)
        ]
        file_rows = query(
            provider_configured,
            "SELECT path FROM skill_files WHERE owner_skill_id = %s ORDER BY path",
            (builtin["id"],),
        )
        assert [row[0] for row in file_rows] == paths

        catalog = client.get(
            "/api/skills/catalog/sk_builtin_atomsdb_client", headers=headers
        )
        assert catalog.status_code == 200
        assert catalog.json()["installed"] is True
        assert catalog.json()["installed_skill_id"] == builtin["id"]
        content = client.get(
            f"/api/skills/installed/{builtin['id']}/files/SKILL.md",
            headers=headers,
        )
        assert content.status_code == 200
        assert "window.atomsdb" in content.json()["content"]


def test_seed_catalog_sources_are_real_paths_pinned_to_commit() -> None:
    seeds = (*OFFICIAL_CATALOG_SEEDS, *COMMUNITY_SKILL_SEEDS)
    assert any(seed["source_type"] == "official" for seed in seeds)
    assert any(seed["source_type"] == "community" for seed in seeds)
    ids = [seed["id"] for seed in seeds]
    slugs = [seed["slug"] for seed in seeds]
    assert len(ids) == len(set(ids))
    assert len(slugs) == len(set(slugs))
    assert re.fullmatch(r"[0-9a-f]{40}", PINNED_SEED_COMMIT)

    for seed in seeds:
        assert seed["id"].startswith(f"sk_{seed['source_type']}_")
        assert seed["repo_url"] == "https://github.com/anthropics/skills"
        assert seed["path"].startswith("skills/")
        assert not any(part in ("", ".", "..") for part in seed["path"].split("/"))
        assert seed["ref"] == PINNED_SEED_COMMIT
        assert seed["ref"] not in {"main", "master"}
        assert "license" in seed and "verified" in seed
        assert seed["verified"] is True


def test_catalog_reseeding_realigns_previous_stale_seed_rows(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _bootstrap_view, _cookie, headers = _bootstrap(client)
        from support import execute

        execute(
            provider_configured,
            "UPDATE skill_catalog SET repo_url = %s, path = %s, ref = %s, "
            "verified = false WHERE id = 'sk_official_webapp_testing'",
            (
                "https://github.com/anthropics/skills",
                "skills/missing-path",
                "main",
            ),
        )
        detail = client.get(
            "/api/skills/catalog/sk_official_webapp_testing", headers=headers
        )
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["path"] == "skills/webapp-testing"
        assert body["ref"] == PINNED_SEED_COMMIT
        assert body["verified"] is True


def _github_catalog(*, ref: str = PINNED_SEED_COMMIT) -> SkillCatalog:
    return SkillCatalog(
        id="sk_test",
        slug="webapp-testing",
        name="Webapp Testing",
        description="",
        category="ops",
        source_type="community",
        repo_url="https://github.com/anthropics/skills",
        path="skills/webapp-testing",
        ref=ref,
        license="Apache-2.0",
    )


def test_github_fetcher_maps_not_found_and_rate_limit_to_readable_errors() -> None:
    catalog = _github_catalog()

    def json_404(_url: str):
        raise HTTPError("https://api.github.com/x", 404, "Not Found", {}, None)

    with pytest.raises(AppError) as not_found:
        GitHubSkillFetcher(get_json=json_404, get_text=lambda *_: "").fetch(catalog)
    assert not_found.value.code == "skill_fetch_failed"
    assert not_found.value.status_code == 502
    assert not_found.value.details == {"reason": "not_found", "http_status": 404}
    assert "404" in not_found.value.message
    assert "path" in not_found.value.message

    def json_403(_url: str):
        raise HTTPError(
            "https://api.github.com/x",
            403,
            "rate limit exceeded",
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1798431620"},
            None,
        )

    with pytest.raises(AppError) as limited:
        GitHubSkillFetcher(get_json=json_403, get_text=lambda *_: "").fetch(catalog)
    assert limited.value.code == "skill_fetch_failed"
    assert limited.value.status_code == 502
    assert limited.value.details == {
        "reason": "rate_limited",
        "http_status": 403,
        "reset_at": "1798431620",
    }
    assert "rate limit" in limited.value.message.lower()
    assert "GITHUB_TOKEN" in limited.value.message

    def json_429(_url: str):
        raise HTTPError(
            "https://api.github.com/x",
            429,
            "Too Many Requests",
            {"Retry-After": "60"},
            None,
        )

    with pytest.raises(AppError) as retry_later:
        GitHubSkillFetcher(get_json=json_429, get_text=lambda *_: "").fetch(catalog)
    assert retry_later.value.code == "skill_fetch_failed"
    assert retry_later.value.status_code == 502
    assert retry_later.value.details == {
        "reason": "rate_limited",
        "http_status": 429,
        "retry_after": "60",
    }
    assert "retry after 60s" in retry_later.value.message


def test_github_fetcher_uses_pinned_commit_without_commit_api_and_sends_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sha = "d" * 40
    urls: list[str] = []

    def fake_json(url: str):
        urls.append(url)
        if url == "https://api.github.com/repos/anthropics/skills":
            return {"license": {"spdx_id": "Apache-2.0"}}
        if url.endswith(f"/contents/skills/webapp-testing?ref={sha}"):
            return [{"name": "SKILL.md", "type": "file"}]
        raise AssertionError(f"unexpected URL {url}")

    def fake_text(url: str, _max_bytes: int) -> str:
        assert url == (
            "https://raw.githubusercontent.com/anthropics/skills/"
            f"{sha}/skills/webapp-testing/SKILL.md"
        )
        return "---\nname: webapp-testing\ndescription: x\n---\n# x\n"

    catalog = _github_catalog(ref=sha)
    fetched = GitHubSkillFetcher(get_json=fake_json, get_text=fake_text).fetch(catalog)
    assert fetched.commit == sha
    assert sorted(fetched.files) == ["SKILL.md"]
    assert fetched.license == "Apache-2.0"
    assert not any("/commits/" in url for url in urls)

    captured: dict[str, str | None] = {}

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit: int) -> bytes:
            return b'{"sha": "' + sha.encode() + b'"}'

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        return _Response()

    monkeypatch.setenv("GITHUB_TOKEN", "tok_test_123")
    monkeypatch.setattr("app.domain.skills.urlopen", fake_urlopen)
    fetcher = GitHubSkillFetcher()
    assert fetcher._resolve_commit("anthropics", "skills", "main") == sha
    assert captured["auth"] == "Bearer tok_test_123"
    assert captured["url"].endswith("/commits/main")

    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    captured.clear()
    GitHubSkillFetcher()._resolve_commit("anthropics", "skills", "main")
    assert captured["auth"] is None
