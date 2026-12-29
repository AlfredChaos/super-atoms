# ruff: noqa: RUF001
"""W8 Agent Soul field: API contract + prompt assembly tests."""

from __future__ import annotations

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import query

from app.agent_runtime.factory import cache_key, compose_instructions
from app.agent_runtime.prompts import (
    SOUL_SECTION_HEADER,
    build_milo_chat_instructions,
    soul_section,
)
from app.main import create_app


def test_soul_section_rendering() -> None:
    assert soul_section("") == ""
    assert soul_section("   \n\t") == ""
    assert soul_section(None) == ""
    assert soul_section(123) == ""
    assert soul_section("  温柔而严谨  ") == f"{SOUL_SECTION_HEADER}\n温柔而严谨"


def test_compose_instructions_injects_soul_for_all_four_agents() -> None:
    for key in ("milo", "nova", "pip", "scout"):
        definition = {
            "id": f"agent-{key}",
            "key": key,
            "instructions": "基础指令",
            "role": "测试角色",
            "tools_whitelist": ["file.read"],
            "soul": "先给结论，再给依据。",
        }
        composed = compose_instructions(definition)
        assert composed.index("基础指令") < composed.index(SOUL_SECTION_HEADER)
        assert composed.index(SOUL_SECTION_HEADER) < composed.index("角色：测试角色")
        assert composed.index(SOUL_SECTION_HEADER) < composed.index("运行环境")
        assert f"{SOUL_SECTION_HEADER}\n先给结论，再给依据。" in composed

        definition["soul"] = "   "
        without_soul = compose_instructions(definition)
        assert SOUL_SECTION_HEADER not in without_soul
        definition.pop("soul")
        assert SOUL_SECTION_HEADER not in compose_instructions(definition)


def test_milo_chat_instructions_include_soul_after_stored_instructions() -> None:
    with_soul = build_milo_chat_instructions("项目补充指令", soul="你是话痨但有分寸。")
    assert with_soul.index("项目补充指令") < with_soul.index(SOUL_SECTION_HEADER)
    assert f"{SOUL_SECTION_HEADER}\n你是话痨但有分寸。" in with_soul
    assert SOUL_SECTION_HEADER not in build_milo_chat_instructions(
        "项目补充指令", soul="  "
    )


def test_cache_key_includes_soul() -> None:
    base = {
        "id": "agent-nova",
        "key": "nova",
        "revision": 2,
        "instructions": "base",
        "model_config": {},
        "tools_whitelist": [],
        "soul": "",
    }
    changed = dict(base, soul="新的人设")
    assert cache_key(base) != cache_key(changed)


def test_agent_api_soul_get_patch_validation_event_and_isolation(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        project_id = bootstrap["default_project"]["id"]

        listed = client.get(f"/api/projects/{project_id}/agents", headers=headers)
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [item["key"] for item in items] == ["milo", "nova", "pip", "scout"]
        assert all(item["soul"] == "" for item in items)

        nova = next(item for item in items if item["key"] == "nova")
        detail = client.get(f"/api/agents/{nova['id']}", headers=headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()["soul"] == ""

        patched = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={"soul": "说话简洁直接，先结论后依据。"},
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["soul"] == "说话简洁直接，先结论后依据。"
        assert body["revision"] == 2
        events = query(
            provider_configured,
            "SELECT payload->>'agent_id', payload->>'revision', payload->'changed' "
            "FROM project_events WHERE type = 'agent.updated' ORDER BY seq",
        )
        assert events == [(nova["id"], "2", ["soul"])]
        assert (
            client.get(f"/api/agents/{nova['id']}", headers=headers).json()["soul"]
            == "说话简洁直接，先结论后依据。"
        )

        # Soul can be combined with instructions; changed lists both in payload order.
        combined = client.patch(
            f"/api/agents/{nova['id']}",
            headers=headers,
            json={"instructions": "新的指令", "soul": "新的人设"},
        )
        assert combined.status_code == 200, combined.text
        assert combined.json()["revision"] == 3
        assert combined.json()["soul"] == "新的人设"
        events = query(
            provider_configured,
            "SELECT payload->>'revision', payload->'changed' FROM project_events "
            "WHERE type = 'agent.updated' ORDER BY seq",
        )
        assert events[-1] == ("3", ["instructions", "soul"])

        # Empty string clears soul; exactly 4000 chars is accepted.
        cleared = client.patch(
            f"/api/agents/{nova['id']}", headers=headers, json={"soul": ""}
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["soul"] == ""
        assert cleared.json()["revision"] == 4

        max_soul = "x" * 4000
        accepted = client.patch(
            f"/api/agents/{nova['id']}", headers=headers, json={"soul": max_soul}
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["soul"] == max_soul
        assert accepted.json()["revision"] == 5

        for bad in (123, None, ["x"], {"a": 1}, "x" * 4001):
            rejected = client.patch(
                f"/api/agents/{nova['id']}", headers=headers, json={"soul": bad}
            )
            assert rejected.status_code == 422, (bad, rejected.text)
            assert rejected.json()["error"]["code"] == "invalid_agent"
            assert rejected.json()["error"]["details"]["field"] == "soul"
        current = client.get(f"/api/agents/{nova['id']}", headers=headers).json()
        assert current["revision"] == 5
        assert current["soul"] == max_soul

        # Cross-owner PATCH is hidden as 404 agent_not_found.
        with TestClient(create_app()) as other:
            _, other_cookie = bootstrap_cookie(other)
            cross = other.patch(
                f"/api/agents/{nova['id']}",
                headers=owner_headers(other_cookie),
                json={"soul": "hijack"},
            )
            assert cross.status_code == 404
            assert cross.json()["error"]["code"] == "agent_not_found"
