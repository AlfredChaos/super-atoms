from __future__ import annotations

import json

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation
from support import execute, query

from app.main import create_app


def test_create_project_clones_four_agents_and_default_policies(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        owner_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]

        response = client.post(
            "/api/projects",
            headers=headers,
            json={
                "name": " 春山烘焙 · 新品页 ",
                "description": "新品展示与预订",
                "priority": "P2",
                "tags": ["烘焙", "官网"],
            },
        )
        assert response.status_code == 201, response.text
        project = response.json()
        assert project["name"] == "春山烘焙 · 新品页"
        assert project["description"] == "新品展示与预订"
        assert project["priority"] == "P2"
        assert project["tags"] == ["烘焙", "官网"]
        assert project["status"] == "in_progress"
        assert project["is_default"] is False
        assert project["default_branch"] == "main"
        assert project["head_version_id"] is None
        assert project["published_version_id"] is None
        assert project["published_url"] is None
        assert project["slug"] is None
        assert project["issue_progress"] == {
            "total": 0,
            "done": 0,
            "todo": 0,
            "in_progress": 0,
            "in_review": 0,
        }
        assert project["key"] == "P01"
        assert project["id"] != bootstrap_body["default_project"]["id"]

        agents = query(
            provider_configured,
            "SELECT key, name, is_template, template_key, owner_token_hash, revision "
            "FROM agent_definitions WHERE project_id = %s ORDER BY key",
            (project["id"],),
        )
        assert len(agents) == 4
        assert {row[0]: row[1] for row in agents} == {
            "milo": "Milo",
            "nova": "Nova",
            "pip": "Pip",
            "scout": "Scout",
        }
        for key, _name, is_template, template_key, owner_token_hash, revision in agents:
            assert is_template is False
            assert template_key == key
            assert owner_token_hash == owner_hash
            assert revision == 1
        agent_full = query(
            provider_configured,
            "SELECT role, description, avatar, instructions, model_config, "
            "tools_whitelist, triggers FROM agent_definitions "
            "WHERE project_id = %s AND key = 'nova'",
            (project["id"],),
        )[0]
        assert agent_full[0] == "编码 · 页面与文件"
        assert agent_full[2] == "open-bot-avatar:nova"
        assert agent_full[3]
        assert agent_full[4] == {"provider_config_id": None, "model": None, "params": {}}
        assert set(agent_full[5]) == {
            "file.list",
            "file.read",
            "file.write",
            "file.delete",
            "asset.use",
        }
        assert agent_full[6] == ["ticket.assigned"]

        templates = query(
            provider_configured,
            "SELECT template_key FROM agent_definitions "
            "WHERE is_template = true ORDER BY template_key",
        )
        assert templates == [("milo",), ("nova",), ("pip",), ("scout",)]

        policy = query(
            provider_configured,
            "SELECT accept_mode, allowed_sources, paused, rules, quota_enforcement "
            "FROM policies WHERE project_id = %s",
            (project["id"],),
        )[0]
        assert policy[0] == "observe"
        assert policy[1] == [
            "chat",
            "home",
            "schedule",
            "webhook",
            "connector",
            "issue",
            "dependency",
            "manual",
            "watchdog",
        ]
        assert policy[2] is False
        assert policy[3] == []
        assert policy[4] == "placeholder"

        unnamed = client.post("/api/projects", headers=headers)
        assert unnamed.status_code == 201, unnamed.text
        assert unnamed.json()["name"].startswith("未命名项目 ")
        assert unnamed.json()["key"] == "P02"

        listed = client.get("/api/projects", headers=headers)
        assert listed.status_code == 200
        body = listed.json()
        assert body["next_cursor"] is None
        assert len(body["items"]) == 3
        assert {item["id"] for item in body["items"]} >= {project["id"]}


def test_project_patch_readonly_and_slug_rules(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        first = client.post(
            "/api/projects", headers=headers, json={"name": "项目一"}
        ).json()
        second = client.post(
            "/api/projects", headers=headers, json={"name": "项目二"}
        ).json()
        project_id = first["id"]

        patched = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={
                "name": "改名项目",
                "description": "新的描述",
                "status": "awaiting_confirm",
                "priority": "P0",
                "tags": ["标签"],
                "slug": "shanye-coffee",
            },
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["name"] == "改名项目"
        assert body["description"] == "新的描述"
        assert body["status"] == "awaiting_confirm"
        assert body["priority"] == "P0"
        assert body["tags"] == ["标签"]
        assert body["slug"] == "shanye-coffee"

        readonly = client.patch(
            f"/api/projects/{project_id}", headers=headers, json={"key": "ZZ"}
        )
        assert readonly.status_code == 422
        assert readonly.json()["error"]["code"] == "readonly_field"

        invalid = client.patch(
            f"/api/projects/{project_id}", headers=headers, json={"slug": "Bad_Slug"}
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_slug"

        for reserved in ("api", "pv-demo"):
            reserved_response = client.patch(
                f"/api/projects/{project_id}", headers=headers, json={"slug": reserved}
            )
            assert reserved_response.status_code == 422
            assert reserved_response.json()["error"]["code"] == "slug_reserved"

        taken = client.patch(
            f"/api/projects/{second['id']}",
            headers=headers,
            json={"slug": "shanye-coffee"},
        )
        assert taken.status_code == 409
        assert taken.json()["error"]["code"] == "slug_taken"

        execute(
            provider_configured,
            "UPDATE projects SET published_at = now() WHERE id = %s",
            (project_id,),
        )
        locked = client.patch(
            f"/api/projects/{project_id}", headers=headers, json={"slug": "new-slug"}
        )
        assert locked.status_code == 409
        assert locked.json()["error"]["code"] == "slug_locked"


def test_project_patch_description_allows_long_text_up_to_4000(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        created = client.post(
            "/api/projects", headers=headers, json={"name": "长描述项目"}
        ).json()
        project_id = created["id"]
        long_description = "长" * 4000

        patched = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"description": long_description},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["description"] == long_description

        fetched = client.get(f"/api/projects/{project_id}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["description"] == long_description

        too_long = client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"description": long_description + "超"},
        )
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "validation_error"
        assert (
            client.get(f"/api/projects/{project_id}", headers=headers).json()["description"]
            == long_description
        )


def test_set_default_project_switches_single_default_atomically(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        old_default_id = bootstrap_body["default_project"]["id"]
        created = client.post(
            "/api/projects", headers=headers, json={"name": "新默认"}
        ).json()
        new_id = created["id"]

        switched = client.post(f"/api/projects/{new_id}/set-default", headers=headers)
        assert switched.status_code == 200
        assert switched.json()["is_default"] is True
        assert switched.json()["id"] == new_id

        old = client.get(f"/api/projects/{old_default_id}", headers=headers).json()
        assert old["is_default"] is False
        defaults = query(
            provider_configured,
            "SELECT id::text FROM projects WHERE is_default = true",
        )
        assert defaults == [(new_id,)]

        again = client.post(f"/api/projects/{new_id}/set-default", headers=headers)
        assert again.status_code == 200
        assert query(
            provider_configured, "SELECT count(*) FROM projects WHERE is_default = true"
        ) == [(1,)]


def test_project_overview_fields_and_aggregates(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        created = client.post(
            "/api/projects",
            headers=headers,
            json={"name": "山野咖啡 · 品牌官网", "priority": "P1"},
        ).json()
        project_id = created["id"]

        client.patch(
            f"/api/projects/{project_id}",
            headers=headers,
            json={"slug": "shanye-coffee"},
        )
        version_id = query(
            provider_configured,
            "INSERT INTO versions(id, project_id, number, status, branch, summary, "
            "eval_score) VALUES (gen_random_uuid(), %s, 2, 'verified', 'main', "
            "'初始化', '4/4') RETURNING id",
            (project_id,),
        )[0][0]
        execute(
            provider_configured,
            "UPDATE projects SET head_version_id = %s WHERE id = %s",
            (version_id, project_id),
        )
        standalone_request_id = query(
            provider_configured,
            "INSERT INTO requests(id, project_id, kind, status, payload) "
            "VALUES (gen_random_uuid(), %s, 'approval', 'pending', "
            '\'{"title": "把预约表单接入项目数据"}\'::jsonb) RETURNING id::text',
            (project_id,),
        )[0][0]

        response = client.get(f"/api/projects/{project_id}/overview", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["project"] == {
            "id": project_id,
            "name": "山野咖啡 · 品牌官网",
            "status": "in_progress",
            "priority": "P1",
            "slug": "shanye-coffee",
        }
        assert body["head_version"] == {
            "id": str(version_id),
            "number": 2,
            "status": "verified",
            "branch": "main",
            "summary": "初始化",
            "eval_score": "4/4",
        }
        assert body["published"] == {"version_id": None, "url": None, "published_at": None}
        assert body["current"] == {
            "branch": "main",
            "version_id": str(version_id),
            "conversation_id": None,
        }
        assert [member["key"] for member in body["team"]] == [
            "milo",
            "nova",
            "pip",
            "scout",
        ]
        assert body["team"][0]["name"] == "Milo"
        assert body["team"][0]["schedulable"] is True
        assert body["team"][0]["status"] == "idle"
        assert body["version_tree"]["nodes"] == [
            {
                "id": str(version_id),
                "number": 2,
                "status": "verified",
                "branch": "main",
                "summary": "初始化",
                "parent_version_id": None,
            }
        ]
        assert body["version_tree"]["edges"] == []
        assert len(body["needs_you"]) == 1
        assert body["needs_you"][0]["request_id"] == standalone_request_id
        assert body["needs_you"][0]["kind"] == "approval"
        assert body["needs_you"][0]["title"] == "把预约表单接入项目数据"
        assert body["needs_you"][0]["conversation_id"] is None
        assert any(item["type"] == "project.updated" for item in body["recent_activity"])

        conversation = create_conversation(client, headers, project_id)
        conversation_request_id = query(
            provider_configured,
            "INSERT INTO requests(id, project_id, conversation_id, kind, status, payload) "
            "VALUES (gen_random_uuid(), %s, %s, 'approval', 'pending', "
            '\'{"title": "会话内审批"}\'::jsonb) RETURNING id::text',
            (project_id, conversation["id"]),
        )[0][0]
        refreshed = client.get(
            f"/api/projects/{project_id}/overview", headers=headers
        )
        assert refreshed.status_code == 200, refreshed.text
        by_request = {
            item["request_id"]: item for item in refreshed.json()["needs_you"]
        }
        assert len(by_request) == 2
        assert by_request[standalone_request_id]["conversation_id"] is None
        assert by_request[conversation_request_id]["conversation_id"] == conversation["id"]
        assert by_request[conversation_request_id]["title"] == "会话内审批"


def test_project_overview_run_steps_snapshot_and_isolation(
    provider_configured: str,
) -> None:
    from app.api.schemas import ProjectOverviewResponse

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project_a = client.post(
            "/api/projects", headers=headers, json={"name": "Run Steps A"}
        ).json()
        project_b = client.post(
            "/api/projects", headers=headers, json={"name": "Run Steps B"}
        ).json()
        conv_a1 = create_conversation(client, headers, project_a["id"])
        conv_a2 = create_conversation(client, headers, project_a["id"])
        conv_empty = create_conversation(client, headers, project_a["id"])
        conv_b1 = create_conversation(client, headers, project_b["id"])

        def insert_step(
            project_id: str, conversation_id: str, payload: dict[str, object]
        ) -> None:
            execute(
                provider_configured,
                "INSERT INTO project_events(project_id, type, conversation_id, payload) "
                "VALUES (%s, 'run.step', %s, %s::jsonb)",
                (project_id, conversation_id, json.dumps(payload)),
            )

        ticket_a = "11111111-1111-1111-1111-111111111111"
        assignment_a = "22222222-2222-2222-2222-222222222222"
        insert_step(
            project_a["id"],
            conv_a1["id"],
            {
                "ticket_id": ticket_a,
                "assignment_id": assignment_a,
                "agent_key": "nova",
                "step_index": 1,
                "title": "读取项目",
                "status": "working",
                "detail": "读取中",
            },
        )
        insert_step(
            project_a["id"],
            conv_a1["id"],
            {
                "ticket_id": ticket_a,
                "assignment_id": assignment_a,
                "agent_key": "nova",
                "step_index": 1,
                "title": "读取项目",
                "status": "done",
                "detail": "完成",
            },
        )
        insert_step(
            project_a["id"],
            conv_a1["id"],
            {
                "ticket_id": ticket_a,
                "assignment_id": assignment_a,
                "agent_key": "pip",
                "step_index": 2,
                "title": "构建版本",
                "status": "working",
                "detail": "d" * 500,
            },
        )
        ticket_a2 = "33333333-3333-3333-3333-333333333333"
        insert_step(
            project_a["id"],
            conv_a2["id"],
            {
                "ticket_id": ticket_a2,
                "assignment_id": "44444444-4444-4444-4444-444444444444",
                "agent_key": "nova",
                "step_index": 1,
                "title": "另一个会话",
                "status": "working",
            },
        )
        ticket_b = "55555555-5555-5555-5555-555555555555"
        insert_step(
            project_b["id"],
            conv_b1["id"],
            {
                "ticket_id": ticket_b,
                "assignment_id": "66666666-6666-6666-6666-666666666666",
                "agent_key": "nova",
                "step_index": 1,
                "title": "另一个项目",
                "status": "working",
            },
        )

        response = client.get(
            f"/api/projects/{project_a['id']}/overview",
            headers=headers,
            params={"conversation_id": conv_a1["id"]},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        steps = body["run_steps"]
        assert len(steps) == 2
        assert steps[0]["ticket_id"] == ticket_a
        assert steps[0]["assignment_id"] == assignment_a
        assert steps[0]["agent_key"] == "nova"
        assert steps[0]["step_index"] == 1
        assert steps[0]["title"] == "读取项目"
        assert steps[0]["status"] == "done"
        assert steps[0]["detail"] == "完成"
        assert steps[0]["created_at"]
        assert steps[1]["step_index"] == 2
        assert steps[1]["status"] == "working"
        assert steps[1]["detail"] == "d" * 300
        ProjectOverviewResponse.model_validate(body)

        other_conversation = client.get(
            f"/api/projects/{project_a['id']}/overview",
            headers=headers,
            params={"conversation_id": conv_a2["id"]},
        ).json()
        assert [
            (step["ticket_id"], step["step_index"])
            for step in other_conversation["run_steps"]
        ] == [(ticket_a2, 1)]

        other_project = client.get(
            f"/api/projects/{project_b['id']}/overview",
            headers=headers,
            params={"conversation_id": conv_b1["id"]},
        ).json()
        assert [
            (step["ticket_id"], step["step_index"])
            for step in other_project["run_steps"]
        ] == [(ticket_b, 1)]

        empty = client.get(
            f"/api/projects/{project_a['id']}/overview",
            headers=headers,
            params={"conversation_id": conv_empty["id"]},
        ).json()
        assert empty["run_steps"] == []

        no_conversation = client.get(
            f"/api/projects/{project_a['id']}/overview", headers=headers
        ).json()
        assert no_conversation["run_steps"] == []


def test_project_overview_run_steps_identity_across_nova_rounds_and_pip(
    provider_configured: str,
) -> None:
    from app.api.schemas import ProjectOverviewResponse

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project = client.post(
            "/api/projects", headers=headers, json={"name": "Run Step Identity"}
        ).json()
        conversation = create_conversation(client, headers, project["id"])
        ticket_id = "77777777-7777-7777-7777-777777777777"
        assignment_id = "88888888-8888-8888-8888-888888888888"

        def insert_step(payload: dict[str, object]) -> None:
            execute(
                provider_configured,
                "INSERT INTO project_events(project_id, type, conversation_id, payload) "
                "VALUES (%s, 'run.step', %s, %s::jsonb)",
                (project["id"], conversation["id"], json.dumps(payload)),
            )

        base = {
            "ticket_id": ticket_id,
            "assignment_id": assignment_id,
        }
        insert_step(
            {
                **base,
                "agent_key": "nova",
                "run_id": "nova_r1",
                "round_index": 0,
                "step_index": 1,
                "title": "读文件",
                "status": "working",
            }
        )
        insert_step(
            {
                **base,
                "agent_key": "pip",
                "run_id": "pip_r1",
                "round_index": 0,
                "step_index": 1,
                "title": "构建版本",
                "status": "working",
            }
        )
        insert_step(
            {
                **base,
                "agent_key": "nova",
                "run_id": "nova_r2",
                "round_index": 1,
                "step_index": 1,
                "title": "读文件",
                "status": "working",
            }
        )
        insert_step(
            {
                **base,
                "agent_key": "nova",
                "run_id": "nova_r1",
                "round_index": 0,
                "step_index": 1,
                "title": "读文件",
                "status": "done",
                "detail": "完成",
            }
        )
        insert_step(
            {
                **base,
                "agent_key": "pip",
                "run_id": "pip_r1",
                "round_index": 0,
                "step_index": 1,
                "title": "构建版本",
                "status": "done",
            }
        )
        insert_step(
            {
                **base,
                "agent_key": "pip",
                "run_id": "pip_r2",
                "round_index": 1,
                "step_index": 1,
                "title": "构建版本",
                "status": "working",
            }
        )

        response = client.get(
            f"/api/projects/{project['id']}/overview",
            headers=headers,
            params={"conversation_id": conversation["id"]},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        ProjectOverviewResponse.model_validate(body)
        steps = body["run_steps"]
        assert len(steps) == 4
        assert [
            (
                step["agent_key"],
                step["run_id"],
                step["round_index"],
                step["step_index"],
                step["status"],
            )
            for step in steps
        ] == [
            ("nova", "nova_r1", 0, 1, "done"),
            ("pip", "pip_r1", 0, 1, "done"),
            ("nova", "nova_r2", 1, 1, "working"),
            ("pip", "pip_r2", 1, 1, "working"),
        ]
        assert steps[0]["detail"] == "完成"


def test_project_overview_resolves_orphan_working_steps_for_terminal_ticket(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project = client.post(
            "/api/projects", headers=headers, json={"name": "Terminal Run Steps"}
        ).json()
        conversation = create_conversation(client, headers, project["id"])
        project_id = project["id"]

        tickets = {
            "fail": "aaaaaaaa-0000-0000-0000-000000000001",
            "done": "aaaaaaaa-0000-0000-0000-000000000002",
            "working": "aaaaaaaa-0000-0000-0000-000000000003",
            "assign_fail": "aaaaaaaa-0000-0000-0000-000000000004",
        }
        for key, (stage, outcome) in {
            "fail": ("failed", "failed"),
            "done": ("done", "delivered"),
            "working": ("working", None),
            "assign_fail": ("working", None),
        }.items():
            execute(
                provider_configured,
                "INSERT INTO tickets(id, project_id, source_type, conversation_id, stage, outcome) "
                "VALUES (%s, %s, 'chat', %s, %s, %s)",
                (tickets[key], project_id, conversation["id"], stage, outcome),
            )

        assignments = {
            "fail_nova": "bbbbbbbb-0000-0000-0000-000000000001",
            "done_pip": "bbbbbbbb-0000-0000-0000-000000000002",
            "working_nova": "bbbbbbbb-0000-0000-0000-000000000003",
            "assign_pip": "bbbbbbbb-0000-0000-0000-000000000004",
        }
        for assignment_id, ticket_key, worker, status in [
            (assignments["fail_nova"], "fail", "nova", "running"),
            (assignments["done_pip"], "done", "pip", "running"),
            (assignments["working_nova"], "working", "nova", "running"),
            (assignments["assign_pip"], "assign_fail", "pip", "failed"),
        ]:
            execute(
                provider_configured,
                "INSERT INTO assignments(id, project_id, ticket_id, worker, status, attempt) "
                "VALUES (%s, %s, %s, %s, %s, 1)",
                (assignment_id, project_id, tickets[ticket_key], worker, status),
            )

        def insert_step(ticket_id: str, assignment_id: str, agent_key: str, title: str) -> None:
            execute(
                provider_configured,
                "INSERT INTO project_events(project_id, type, conversation_id, payload) "
                "VALUES (%s, 'run.step', %s, %s::jsonb)",
                (
                    project_id,
                    conversation["id"],
                    json.dumps(
                        {
                            "ticket_id": ticket_id,
                            "assignment_id": assignment_id,
                            "agent_key": agent_key,
                            "run_id": f"{agent_key}_run",
                            "step_index": 1,
                            "title": title,
                            "status": "working",
                        }
                    ),
                ),
            )

        insert_step(tickets["fail"], assignments["fail_nova"], "nova", "Pip 清单判断")
        insert_step(tickets["done"], assignments["done_pip"], "pip", "构建版本")
        insert_step(tickets["working"], assignments["working_nova"], "nova", "构建版本")
        insert_step(tickets["assign_fail"], assignments["assign_pip"], "pip", "构建版本")

        response = client.get(
            f"/api/projects/{project_id}/overview",
            headers=headers,
            params={"conversation_id": conversation["id"]},
        )
        assert response.status_code == 200, response.text
        steps = response.json()["run_steps"]
        by_ticket = {step["ticket_id"]: step for step in steps}
        assert by_ticket[tickets["fail"]]["status"] == "failed"
        assert by_ticket[tickets["done"]]["status"] == "done"
        assert by_ticket[tickets["working"]]["status"] == "working"
        assert by_ticket[tickets["assign_fail"]]["status"] == "failed"
