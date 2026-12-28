from __future__ import annotations

import uuid

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import query

from app.main import create_app


def _bootstrap(client: TestClient):
    body, cookie = bootstrap_cookie(client)
    return body, cookie, owner_headers(cookie)


def _system_provider_id(db_url: str) -> str:
    rows = query(
        db_url,
        "SELECT id::text FROM provider_configs WHERE scope = 'system' AND is_default",
    )
    assert len(rows) == 1
    return rows[0][0]


def _create_provider(client: TestClient, headers: dict[str, str], **overrides) -> dict:
    payload = {
        "kind": "llm",
        "label": "Owner OpenAI-compatible",
        "adapter": "openai_like",
        "base_url": "https://api.example.com/v1",
        "api_key_ref": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
        "capabilities": {"tool_calling": True, "structured_output": True},
        "params": {},
        "enabled": True,
    }
    payload.update(overrides)
    response = client.post("/api/providers", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_agent_list_detail_and_cross_owner_isolation(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        bootstrap, cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        system_id = _system_provider_id(provider_configured)

        listed = client.get(f"/api/projects/{project_id}/agents", headers=headers)
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [item["key"] for item in items] == ["milo", "nova", "pip", "scout"]
        assert all("tool_grants" not in item for item in items)
        for item in items:
            assert item["revision"] == 1
            assert item["model_config"] == {
                "provider_config_id": None,
                "model": None,
                "params": {},
            }
            assert item["effective_model"] == {
                "provider_id": system_id,
                "adapter": "deepseek",
                "model": "deepseek-chat",
                "source": "system_default",
            }
            assert item["skills"] == []

        nova = next(item for item in items if item["key"] == "nova")
        assert set(nova["tools_whitelist"]) == {
            "asset.use",
            "file.list",
            "file.read",
            "file.write",
            "file.delete",
        }

        detail = client.get(f"/api/agents/{nova['id']}", headers=headers)
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["id"] == nova["id"]
        assert body["tool_grants"] == []
        assert body["instructions"] == nova["instructions"]
        assert body["effective_model"]["source"] == "system_default"

        with TestClient(create_app()) as other:
            _, other_cookie, other_headers = _bootstrap(other)
            assert other_cookie != cookie
            cross_detail = other.get(f"/api/agents/{nova['id']}", headers=other_headers)
            assert cross_detail.status_code == 404
            assert cross_detail.json()["error"]["code"] == "agent_not_found"
            cross_list = other.get(
                f"/api/projects/{project_id}/agents", headers=other_headers
            )
            assert cross_list.status_code == 404
            assert cross_list.json()["error"]["code"] == "project_not_found"
            # The other owner cannot patch this agent either.
            cross_patch = other.patch(
                f"/api/agents/{nova['id']}",
                headers=other_headers,
                json={"instructions": "hijack"},
            )
            assert cross_patch.status_code == 404

        missing = client.get(f"/api/agents/{uuid.uuid4()}", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "agent_not_found"


def test_agent_patch_updates_revision_writes_event_and_rejects_readonly(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap, _cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        agents = client.get(f"/api/projects/{project_id}/agents", headers=headers).json()[
            "items"
        ]
        nova = next(item for item in agents if item["key"] == "nova")
        provider = _create_provider(client, headers)

        patched = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={
                "instructions": "你是 Nova - 负责交付高质量页面。",
                "model_config": {
                    "provider_config_id": provider["id"],
                    "model": "gpt-4o-mini",
                    "params": {"temperature": 0.2},
                },
            },
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["revision"] == 2
        assert body["instructions"] == "你是 Nova - 负责交付高质量页面。"
        assert body["model_config"] == {
            "provider_config_id": provider["id"],
            "model": "gpt-4o-mini",
            "params": {"temperature": 0.2},
        }
        assert body["effective_model"] == {
            "provider_id": provider["id"],
            "adapter": "openai_like",
            "model": "gpt-4o-mini",
            "source": "agent_config",
        }
        events = query(
            provider_configured,
            "SELECT payload->>'agent_id', payload->>'revision', payload->'changed' "
            "FROM project_events WHERE type = 'agent.updated' ORDER BY seq",
        )
        assert events == [(nova["id"], "2", ["instructions", "model_config"])]

        # Model empty falls back to the provider default_model in effective_model.
        cleared_model = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={
                "model_config": {
                    "provider_config_id": provider["id"],
                    "model": None,
                    "params": {},
                }
            },
        )
        assert cleared_model.status_code == 200, cleared_model.text
        assert cleared_model.json()["revision"] == 3
        assert cleared_model.json()["model_config"]["model"] is None
        assert cleared_model.json()["effective_model"]["model"] == "gpt-4o-mini"

        # Read-only fields are rejected with 422 readonly_field and no revision bump.
        for field, value in (
            ("name", "Hacked"),
            ("role", "Hacked"),
            ("key", "hacked"),
            ("tools_whitelist", ["shell.exec"]),
            ("revision", 99),
            ("skills", []),
            ("tool_grants", []),
        ):
            rejected = client.patch(
                f"/api/agents/{nova['id']}", headers=headers, json={field: value}
            )
            assert rejected.status_code == 422, (field, rejected.text)
            assert rejected.json()["error"]["code"] == "readonly_field"
            assert field in rejected.json()["error"]["details"]["fields"]
        current = client.get(f"/api/agents/{nova['id']}", headers=headers).json()
        assert current["revision"] == 3
        assert current["name"] == "Nova"

        empty = client.patch(f"/api/agents/{nova['id']}", headers=headers, json={})
        assert empty.status_code == 422
        assert empty.json()["error"]["code"] == "invalid_agent"

        too_long = client.patch(
            f"/api/agents/{nova['id']}", headers=headers, json={"instructions": "x" * 32001}
        )
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "invalid_agent"
        blank = client.patch(
            f"/api/agents/{nova['id']}", headers=headers, json={"instructions": "   "}
        )
        assert blank.status_code == 422
        assert blank.json()["error"]["code"] == "invalid_agent"

        # Plaintext key attempts are rejected and never echoed.
        secret = "sk-plaintext-should-never-leak-123456"
        nested_key = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={
                "model_config": {
                    "provider_config_id": provider["id"],
                    "model": "gpt-4o-mini",
                    "api_key": secret,
                }
            },
        )
        assert nested_key.status_code == 422
        assert nested_key.json()["error"]["code"] == "invalid_agent"
        assert secret not in nested_key.text
        top_level_key = client.patch(
            f"/api/agents/{nova['id']}", headers=headers, json={"api_key": secret}
        )
        assert top_level_key.status_code == 422
        assert top_level_key.json()["error"]["code"] == "invalid_api_key_ref"
        assert secret not in top_level_key.text

        # Params over 4KB and secret-looking params are rejected.
        big_params = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={
                "model_config": {
                    "provider_config_id": provider["id"],
                    "model": "gpt-4o-mini",
                    "params": {"blob": "x" * 5000},
                }
            },
        )
        assert big_params.status_code == 422
        assert big_params.json()["error"]["code"] == "invalid_agent"
        key_params = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={
                "model_config": {
                    "provider_config_id": provider["id"],
                    "model": "gpt-4o-mini",
                    "params": {"api_key": secret},
                }
            },
        )
        assert key_params.status_code == 422

        # Cross-owner provider reference is rejected as provider_not_found (no leak).
        with TestClient(create_app()) as other:
            _, _other_cookie, other_headers = _bootstrap(other)
            foreign = _create_provider(other, other_headers, label="Foreign")
            foreign_ref = client.patch(
                f"/api/agents/{nova['id']}",
                headers=headers,
                json={"model_config": {"provider_config_id": foreign["id"], "model": "x"}},
            )
            assert foreign_ref.status_code == 422
            assert foreign_ref.json()["error"]["code"] == "invalid_agent"
            assert foreign_ref.json()["error"]["details"]["reason"] == "provider_not_found"

        # A disabled provider cannot be selected.
        disabled = client.patch(
            f"/api/providers/{provider['id']}",
            headers=headers,
            json={"enabled": False},
        )
        assert disabled.status_code == 200
        disabled_ref = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={"model_config": {"provider_config_id": provider["id"], "model": "x"}},
        )
        assert disabled_ref.status_code == 422
        assert disabled_ref.json()["error"]["details"]["reason"] == "provider_disabled"

        # Instructions-only patch keeps model_config untouched.
        enable = client.patch(
            f"/api/providers/{provider['id']}", headers=headers, json={"enabled": True}
        )
        assert enable.status_code == 200
        instr_only = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={"instructions": "只改指令"},
        )
        assert instr_only.status_code == 200
        assert instr_only.json()["revision"] == 4
        assert instr_only.json()["model_config"]["provider_config_id"] == provider["id"]


def test_agent_skill_binding_replaces_dedupes_and_validates(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        bootstrap, _cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        agents = client.get(f"/api/projects/{project_id}/agents", headers=headers).json()[
            "items"
        ]
        nova = next(item for item in agents if item["key"] == "nova")
        milo = next(item for item in agents if item["key"] == "milo")
        owner_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]

        from app.core.db import get_session_factory
        from app.domain.models import Owner, OwnerSkill

        session = get_session_factory()()
        try:
            session.add(Owner(token_hash="foreign_owner_hash"))
            session.flush()
            builtin_skill = OwnerSkill(
                owner_token_hash=owner_hash,
                slug="react-vite-starter",
                name="React Vite Starter",
                description="builtin",
                source_type="builtin",
                source={},
                content_sha256="hash",
                file_count=0,
                total_bytes=0,
            )
            extra = OwnerSkill(
                owner_token_hash=owner_hash,
                slug="extra-skill",
                name="Extra Skill",
                description="extra",
                source_type="builtin",
                source={},
                content_sha256="hash",
                file_count=0,
                total_bytes=0,
            )
            foreign = OwnerSkill(
                owner_token_hash="foreign_owner_hash",
                slug="foreign-skill",
                name="Foreign Skill",
                description="foreign",
                source_type="builtin",
                source={},
                content_sha256="hash",
                file_count=0,
                total_bytes=0,
            )
            session.add_all([builtin_skill, extra, foreign])
            session.commit()
            builtin = {"id": str(builtin_skill.id)}
            extra_id = str(extra.id)
            foreign_id = str(foreign.id)
        finally:
            session.close()

        bound = client.put(
            f"/api/agents/{nova['id']}/skills",
            headers=headers,
            json={"skill_ids": [builtin["id"], extra_id, builtin["id"]]},
        )
        assert bound.status_code == 200, bound.text
        body = bound.json()
        assert body["revision"] == 2
        assert [item["slug"] for item in body["items"]] == [
            "extra-skill",
            "react-vite-starter",
        ]
        assert {item["owner_skill_id"] for item in body["items"]} == {
            builtin["id"],
            extra_id,
        }
        assert query(
            provider_configured,
            "SELECT count(*) FROM agent_skill_bindings WHERE agent_definition_id = %s",
            (nova["id"],),
        ) == [(2,)]
        event = query(
            provider_configured,
            "SELECT payload->>'revision', payload->'changed' FROM project_events "
            "WHERE type = 'agent.updated' ORDER BY seq DESC LIMIT 1",
        )
        assert event == [("2", ["skills"])]

        replaced = client.put(
            f"/api/agents/{nova['id']}/skills",
            headers=headers,
            json={"skill_ids": [extra_id]},
        )
        assert replaced.status_code == 200
        assert replaced.json()["revision"] == 3
        assert [item["owner_skill_id"] for item in replaced.json()["items"]] == [extra_id]
        detail = client.get(f"/api/agents/{nova['id']}", headers=headers).json()
        assert detail["skills"] == [
            {
                "owner_skill_id": extra_id,
                "slug": "extra-skill",
                "name": "Extra Skill",
            }
        ]

        # Milo can bind skills too.
        milo_bound = client.put(
            f"/api/agents/{milo['id']}/skills",
            headers=headers,
            json={"skill_ids": [builtin["id"]]},
        )
        assert milo_bound.status_code == 200
        assert milo_bound.json()["revision"] == 2

        # Cross-owner / unknown skill -> 422 skill_not_installed, bindings unchanged.
        bad = client.put(
            f"/api/agents/{nova['id']}/skills",
            headers=headers,
            json={"skill_ids": [extra_id, foreign_id]},
        )
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "skill_not_installed"
        still = client.get(f"/api/agents/{nova['id']}", headers=headers).json()
        assert still["revision"] == 3
        assert [item["owner_skill_id"] for item in still["skills"]] == [extra_id]

        too_many = client.put(
            f"/api/agents/{nova['id']}/skills",
            headers=headers,
            json={"skill_ids": [str(uuid.uuid4()) for _ in range(21)]},
        )
        assert too_many.status_code == 422
        assert too_many.json()["error"]["code"] == "validation_error"
        assert too_many.json()["error"]["details"]["max"] == 20

        with TestClient(create_app()) as other:
            _, _other_cookie, other_headers = _bootstrap(other)
            cross = other.put(
                f"/api/agents/{nova['id']}/skills",
                headers=other_headers,
                json={"skill_ids": []},
            )
            assert cross.status_code == 404
            assert cross.json()["error"]["code"] == "agent_not_found"
