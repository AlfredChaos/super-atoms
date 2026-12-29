from __future__ import annotations

import hashlib
from pathlib import Path

from api_helpers import ORIGIN, bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import execute, query

from app.main import create_app


def test_bootstrap_cookie_attributes_and_hash_only(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        response = client.post("/api/session/bootstrap")
        assert response.status_code == 200
        body = response.json()
        set_cookie = response.headers["set-cookie"]
        cookie_pair = set_cookie.split(";", 1)[0]
        assert body["owner_created"] is True
        assert body["authenticated"] is True
        assert body["system_provider_ok"] is True
        assert body["default_project"]["key"] == "SA"
        assert body["default_project"]["is_default"] is True
        assert body["default_project"]["default_branch"] == "main"
        assert body["default_project"]["name"] == "未命名项目"
        assert body["features"] == {
            "demo_tools": False,
            "demo_shared_owner": False,
            "aigc": "mock",
            "custom_agents": False,
        }
        assert body["limits"]["message_chars"] == 32000
        assert body["limits"]["conversation_queue"] == 20
        assert body["limits"]["message_attachments"] == 4

        lowered = set_cookie.lower()
        assert lowered.startswith("sa_owner=")
        assert "httponly" in lowered
        assert "secure" in lowered
        assert "samesite=lax" in lowered
        assert "path=/" in lowered
        assert "domain=" not in lowered

        token = cookie_pair.split("=", 1)[1]
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        owners = query(provider_configured, "SELECT token_hash FROM owners")
        assert owners == [(token_hash,)]
        assert token != token_hash
        project_rows = query(
            provider_configured,
            "SELECT owner_token_hash, key, name, is_default FROM projects",
        )
        assert project_rows == [(token_hash, "SA", "未命名项目", True)]
        assert query(provider_configured, "SELECT count(*) FROM policies") == [(1,)]
        installed_skills = query(
            provider_configured, "SELECT slug, source_type FROM owner_skills"
        )
        assert ("atomsdb-client", "builtin") in installed_skills

        second = client.post("/api/session/bootstrap", headers={"Cookie": cookie_pair})
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["owner_created"] is False
        assert second_body["default_project"]["id"] == body["default_project"]["id"]
        assert "set-cookie" not in second.headers
        assert query(provider_configured, "SELECT count(*) FROM owners") == [(1,)]
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(1,)]

        session_response = client.get("/api/session", headers={"Cookie": cookie_pair})
        assert session_response.status_code == 200
        session = session_response.json()
        assert session == {
            "authenticated": True,
            "default_project_id": body["default_project"]["id"],
            "project_count": 1,
            "system_provider_ok": True,
            "features": body["features"],
            "limits": body["limits"],
        }

        unauth = client.get("/api/session")
        assert unauth.status_code == 401
        assert unauth.json()["error"]["code"] == "unauthenticated"


def test_bootstrap_503_provider_not_configured_sets_no_cookie_or_owner(
    migrated_db: str,
) -> None:
    with TestClient(create_app()) as client:
        response = client.post("/api/session/bootstrap")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "provider_not_configured"
        assert "set-cookie" not in response.headers
        assert query(migrated_db, "SELECT count(*) FROM owners") == [(0,)]
        assert query(migrated_db, "SELECT count(*) FROM projects") == [(0,)]

        session_response = client.get("/api/session")
        assert session_response.status_code == 401
        assert session_response.json()["error"]["code"] == "unauthenticated"


def test_bootstrap_installs_builtin_skills_idempotently(
    provider_configured: str, tmp_path: Path, monkeypatch
) -> None:
    builtin = tmp_path / "builtin"
    skill_dir = builtin / "demo-skill"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: Demo Skill\ndescription: 演示技能\nlicense: MIT\n---\n\n# Demo\n",
        encoding="utf-8",
    )
    (skill_dir / "references" / "guide.md").write_text("guide body\n", encoding="utf-8")
    monkeypatch.setattr("app.domain.skills.BUILTIN_SKILLS_ROOT", builtin)

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        token_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]

        skills = query(
            provider_configured,
            "SELECT slug, name, description, source_type, file_count, total_bytes "
            "FROM owner_skills",
        )
        assert len(skills) == 1
        slug, name, description, source_type, file_count, total_bytes = skills[0]
        assert slug == "demo-skill"
        assert name == "Demo Skill"
        assert description == "演示技能"
        assert source_type == "builtin"
        assert file_count == 2
        assert total_bytes > 0
        files = query(
            provider_configured,
            "SELECT path, sha256, bytes FROM skill_files ORDER BY path",
        )
        assert [row[0] for row in files] == ["SKILL.md", "references/guide.md"]
        catalog = query(
            provider_configured,
            "SELECT id, slug, source_type, verified FROM skill_catalog",
        )
        assert catalog == [("sk_builtin_demo_skill", "demo-skill", "official", True)]

        again = client.post("/api/session/bootstrap", headers={"Cookie": cookie_pair})
        assert again.status_code == 200
        assert again.json()["owner_created"] is False
        assert query(provider_configured, "SELECT count(*) FROM owner_skills") == [(1,)]
        assert query(provider_configured, "SELECT count(*) FROM skill_files") == [(2,)]

        # A new owner with an empty builtin directory still bootstraps cleanly.
        empty = tmp_path / "empty-builtin"
        empty.mkdir()
        monkeypatch.setattr("app.domain.skills.BUILTIN_SKILLS_ROOT", empty)
        new_owner = client.post("/api/session/bootstrap")
        assert new_owner.status_code == 200
        assert new_owner.json()["owner_created"] is True
        assert query(provider_configured, "SELECT count(*) FROM owner_skills") == [(1,)]
        new_hash = hashlib.sha256(
            new_owner.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1].encode("utf-8")
        ).hexdigest()
        assert new_hash != token_hash
        assert query(
            provider_configured,
            "SELECT count(*) FROM owner_skills WHERE owner_token_hash = %s",
            (new_hash,),
        ) == [(0,)]


def test_origin_validation_for_write_requests(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        bad_bootstrap = client.post(
            "/api/session/bootstrap", headers={"Origin": "https://evil.example"}
        )
        assert bad_bootstrap.status_code == 403
        assert bad_bootstrap.json()["error"]["code"] == "invalid_origin"

        _, cookie_pair = bootstrap_cookie(client)
        base = owner_headers(cookie_pair)

        created = client.post("/api/projects", headers=base, json={"name": "Origin OK"})
        assert created.status_code == 201

        referer_only = client.post(
            "/api/projects",
            headers={"Cookie": cookie_pair, "Referer": f"{ORIGIN}/projects"},
            json={"name": "Referer OK"},
        )
        assert referer_only.status_code == 201

        bad_origin = client.post(
            "/api/projects",
            headers={"Cookie": cookie_pair, "Origin": "https://evil.example"},
            json={"name": "Bad"},
        )
        assert bad_origin.status_code == 403
        body = bad_origin.json()
        assert body["error"]["code"] == "invalid_origin"
        assert body["request_id"] == bad_origin.headers["X-Request-Id"]

        missing = client.post(
            "/api/projects",
            headers={"Cookie": cookie_pair},
            json={"name": "Missing"},
        )
        assert missing.status_code == 403
        assert missing.json()["error"]["code"] == "invalid_origin"

        # GET is unaffected by Origin rules.
        listed = client.get(
            "/api/projects",
            headers={"Cookie": cookie_pair, "Origin": "https://evil.example"},
        )
        assert listed.status_code == 200


def test_home_and_home_messages(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_project_id = bootstrap_body["default_project"]["id"]

        home = client.get("/api/home", headers=headers)
        assert home.status_code == 200
        home_body = home.json()
        assert home_body["default_project"]["id"] == default_project_id
        assert len(home_body["projects"]) == 1
        assert home_body["projects"][0]["issue_progress"] == {"done": 0, "total": 0}
        assert home_body["needs_you_count"] == 0
        assert home_body["recent_conversations"] == []
        assert [item["id"] for item in home_body["suggestions"]] == [
            "todo-app",
            "booking-site",
            "landing-page",
        ]

        first = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "  帮我做一个待办清单网页  "},
        )
        assert first.status_code == 202
        first_body = first.json()
        assert first_body["project_id"] == default_project_id
        message = first_body["message"]
        assert message["role"] == "user"
        assert message["status"] == "queued"
        assert message["queue_order"] == 1
        assert message["content"] == "帮我做一个待办清单网页"
        assert message["attachments"] == []
        conversation_id = first_body["conversation_id"]

        asset_id = query(
            provider_configured,
            "INSERT INTO assets(id, project_id, kind, source, status, storage_key, "
            "original_filename, mime, bytes) "
            "VALUES (gen_random_uuid(), %s, 'image', 'upload', 'ready', 'k', "
            "'pic.png', 'image/png', 10) RETURNING id",
            (default_project_id,),
        )[0][0]
        second = client.post(
            "/api/home/messages",
            headers=headers,
            json={
                "content": "第二个消息",
                "attachment_ids": [str(asset_id)],
                "conversation_id": conversation_id,
            },
        )
        assert second.status_code == 202
        second_message = second.json()["message"]
        assert second_message["queue_order"] == 2
        assert len(second_message["attachments"]) == 1
        assert second_message["attachments"][0]["asset_id"] == str(asset_id)
        assert second_message["attachments"][0]["position"] == 0

        inbox_rows = query(
            provider_configured,
            "SELECT source, source_id, dedupe_key, status FROM inbox_events "
            "ORDER BY received_at",
        )
        assert len(inbox_rows) == 2
        assert inbox_rows[0][0] == "home"
        assert inbox_rows[0][1] == message["id"]
        assert inbox_rows[0][2] == f"chat:{message['id']}"
        assert query(provider_configured, "SELECT count(*) FROM conversations") == [(1,)]

        refreshed_home = client.get("/api/home", headers=headers).json()
        assert len(refreshed_home["recent_conversations"]) == 1
        assert refreshed_home["recent_conversations"][0]["id"] == conversation_id

        empty = client.post("/api/home/messages", headers=headers, json={"content": "   "})
        assert empty.status_code == 422
        assert empty.json()["error"]["code"] == "empty_message"

        too_long = client.post(
            "/api/home/messages", headers=headers, json={"content": "x" * 32001}
        )
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "message_too_long"

        pending_asset = query(
            provider_configured,
            "INSERT INTO assets(id, project_id, kind, source, status, storage_key) "
            "VALUES (gen_random_uuid(), %s, 'image', 'upload', 'pending', 'k2') RETURNING id",
            (default_project_id,),
        )[0][0]
        invalid_attachment = client.post(
            "/api/home/messages",
            headers=headers,
            json={
                "content": "附件未就绪",
                "attachment_ids": [str(pending_asset)],
                "conversation_id": conversation_id,
            },
        )
        assert invalid_attachment.status_code == 422
        assert invalid_attachment.json()["error"]["code"] == "invalid_attachment"

        # Fill the queue to 20 user messages; the next send is rejected with 409.
        for index in range(18):
            execute(
                provider_configured,
                "INSERT INTO messages(id, project_id, conversation_id, role, status, "
                "queue_order, content) VALUES (gen_random_uuid(), %s, %s, 'user', "
                "'queued', %s, 'queued')",
                (default_project_id, conversation_id, 100 + index),
            )
        full = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "第21条", "conversation_id": conversation_id},
        )
        assert full.status_code == 409
        assert full.json()["error"]["code"] == "message_queue_full"


def test_cross_owner_project_access_returns_404(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        _, cookie_a = bootstrap_cookie(client)
        _, cookie_b = bootstrap_cookie(client)
        headers_a = owner_headers(cookie_a)
        headers_b = owner_headers(cookie_b)

        created = client.post("/api/projects", headers=headers_a, json={"name": "A 项目"})
        assert created.status_code == 201
        project_id = created.json()["id"]

        assert client.get(f"/api/projects/{project_id}", headers=headers_b).status_code == 404
        other = client.get(f"/api/projects/{project_id}", headers=headers_b)
        assert other.json()["error"]["code"] == "project_not_found"
        assert (
            client.patch(
                f"/api/projects/{project_id}",
                headers=headers_b,
                json={"name": "Hijack"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/projects/{project_id}/set-default", headers=headers_b
            ).status_code
            == 404
        )
        assert (
            client.get(f"/api/projects/{project_id}/overview", headers=headers_b).status_code
            == 404
        )

        listed_b = client.get("/api/projects", headers=headers_b).json()
        assert [item["id"] for item in listed_b["items"]] != [project_id]
        assert len(listed_b["items"]) == 1
        assert listed_b["items"][0]["key"] == "SA"

        assert (
            client.get(
                "/api/projects/00000000-0000-0000-0000-000000000000", headers=headers_a
            ).status_code
            == 404
        )
        assert client.get("/api/projects/not-a-uuid", headers=headers_a).status_code == 404
