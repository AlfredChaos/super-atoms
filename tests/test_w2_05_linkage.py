from __future__ import annotations

import uuid
from pathlib import Path

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import query

from app.api.skills import get_skill_fetcher
from app.core.db import get_session_factory
from app.domain.models import AgentDefinition
from app.domain.skills import FetchedSkill
from app.main import create_app

VALID_FILES = {
    "SKILL.md": (
        "---\n"
        "name: frontend-design-review\n"
        "description: Fixture skill for linkage\n"
        "---\n"
        "# Linkage\n"
    ),
    "references/guide.md": "guide link\n",
    "scripts/probe.sh": "#!/bin/sh\necho probe\n",
}


class FakeFetcher:
    def __call__(self, _catalog) -> FetchedSkill:
        return FetchedSkill(commit="c" * 40, files=dict(VALID_FILES), license="MIT")


def _bootstrap(client: TestClient):
    body, cookie = bootstrap_cookie(client)
    return body, cookie, owner_headers(cookie)


def _create_provider(client: TestClient, headers: dict[str, str]) -> dict:
    response = client.post(
        "/api/providers",
        headers=headers,
        json={
            "kind": "llm",
            "label": "Linkage Provider",
            "adapter": "openai_like",
            "base_url": "https://api.example.com/v1",
            "api_key_ref": "OPENAI_API_KEY",
            "default_model": "owner-default-model",
            "capabilities": {"tool_calling": True, "structured_output": True},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_skill_binding_and_uninstall_flow_to_materializer_snapshots(
    provider_configured: str, tmp_path: Path
) -> None:
    from app.agent_runtime.materialize import materialize_skills
    from app.agent_runtime.skills import load_agent_skill_snapshots

    with TestClient(create_app()) as client:
        bootstrap, _cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        owner_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]
        agents = client.get(f"/api/projects/{project_id}/agents", headers=headers).json()[
            "items"
        ]
        nova = next(item for item in agents if item["key"] == "nova")

        client.app.dependency_overrides[get_skill_fetcher] = lambda: FakeFetcher()
        installed = client.post(
            "/api/skills/catalog/sk_community_frontend_design/install",
            headers=headers,
        )
        assert installed.status_code == 201, installed.text
        skill_id = installed.json()["id"]

        session = get_session_factory()()
        try:
            before, hash_before = load_agent_skill_snapshots(
                session, agent_definition_id=nova["id"], owner_token_hash=owner_hash
            )
            assert before == []

            bound = client.put(
                f"/api/agents/{nova['id']}/skills",
                headers=headers,
                json={"skill_ids": [skill_id]},
            )
            assert bound.status_code == 200, bound.text

            snapshots, hash_after = load_agent_skill_snapshots(
                session, agent_definition_id=nova["id"], owner_token_hash=owner_hash
            )
            assert [snap["slug"] for snap in snapshots] == ["frontend-design-review"]
            assert set(snapshots[0]["files"]) == set(VALID_FILES)
            assert hash_after != hash_before

            materialized = materialize_skills(snapshots, target_dir=tmp_path / "run1")
            written = sorted(
                path.relative_to(materialized).as_posix()
                for path in materialized.rglob("*")
                if path.is_file()
            )
            assert written == [
                "frontend-design-review/SKILL.md",
                "frontend-design-review/references/guide.md",
            ]
            assert (
                materialized / "frontend-design-review" / "SKILL.md"
            ).read_text(encoding="utf-8") == VALID_FILES["SKILL.md"]
            assert not (materialized / "frontend-design-review" / "scripts").exists()

            removed = client.delete(
                f"/api/skills/installed/{skill_id}", headers=headers
            )
            assert removed.status_code == 200

            after, hash_removed = load_agent_skill_snapshots(
                session, agent_definition_id=nova["id"], owner_token_hash=owner_hash
            )
            assert after == []
            assert hash_removed == hash_before
        finally:
            session.close()


def test_agent_model_config_and_provider_settings_apply_to_next_run_resolution(
    provider_configured: str,
) -> None:
    from app.agent_runtime.factory import cache_key
    from app.agent_runtime.models import resolve_provider

    with TestClient(create_app()) as client:
        bootstrap, _cookie, headers = _bootstrap(client)
        project_id = bootstrap["default_project"]["id"]
        owner_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]
        agents = client.get(f"/api/projects/{project_id}/agents", headers=headers).json()[
            "items"
        ]
        nova = next(item for item in agents if item["key"] == "nova")
        provider = _create_provider(client, headers)

        settings = client.put(
            "/api/settings/llm",
            headers=headers,
            json={"default_provider_id": provider["id"], "default_model": None},
        )
        assert settings.status_code == 200, settings.text
        assert settings.json()["effective_provider_id"] == provider["id"]
        assert settings.json()["effective_model"] == "owner-default-model"

        session = get_session_factory()()
        try:
            agent = session.get(AgentDefinition, uuid.UUID(nova["id"]))
            assert agent is not None
            resolved_owner = resolve_provider(
                session,
                owner_token_hash=owner_hash,
                model_config=agent.model_config,
            )
            assert resolved_owner.source == "owner_default"
            assert resolved_owner.provider_id == provider["id"]
            assert resolved_owner.model == "owner-default-model"
            key_before = cache_key(
                agent,
                owner_token_hash=owner_hash,
                project_id=project_id,
                resolved=resolved_owner,
            )

            patched = client.patch(
                f"/api/agents/{nova['id']}",
                headers=headers,
                json={
                    "model_config": {
                        "provider_config_id": provider["id"],
                        "model": "next-run-model",
                        "params": {"temperature": 0.3},
                    }
                },
            )
            assert patched.status_code == 200, patched.text
            assert patched.json()["effective_model"]["model"] == "next-run-model"

            session.expire_all()
            agent = session.get(AgentDefinition, uuid.UUID(nova["id"]))
            assert agent is not None
            resolved_agent = resolve_provider(
                session,
                owner_token_hash=owner_hash,
                model_config=agent.model_config,
            )
            assert resolved_agent.source == "agent_config"
            assert resolved_agent.provider_id == provider["id"]
            assert resolved_agent.model == "next-run-model"
            assert resolved_agent.params["temperature"] == 0.3
            key_after = cache_key(
                agent,
                owner_token_hash=owner_hash,
                project_id=project_id,
                resolved=resolved_agent,
            )
            assert key_after != key_before

            # Clearing the owner default makes the next run resolve the system default.
            cleared = client.put(
                "/api/settings/llm",
                headers=headers,
                json={"default_provider_id": None},
            )
            assert cleared.status_code == 200
            session.expire_all()
            resolved_system = resolve_provider(
                session, owner_token_hash=owner_hash, model_config=None
            )
            assert resolved_system.source == "system_default"
            assert resolved_system.model == "deepseek-chat"
            assert resolved_system.provider_id == cleared.json()["system_default_provider_id"]
        finally:
            session.close()
