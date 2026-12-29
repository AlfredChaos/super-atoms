# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""W2-01 Issues API contract tests: CRUD, filters, DAG, dependencies, dispatch."""

from __future__ import annotations

import uuid as uuid_module
from concurrent.futures import ThreadPoolExecutor

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation, create_project
from support import execute, query

from app.main import create_app


def _issue_url(project: dict) -> str:
    return f"/api/projects/{project['id']}/issues"


def _create(
    client: TestClient, headers: dict[str, str], project: dict, **body
) -> dict:
    payload = {"title": "默认标题"}
    payload.update(body)
    response = client.post(_issue_url(project), headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _event_types(db_url: str, project_id: str) -> list[str]:
    return [
        row[0]
        for row in query(
            db_url,
            "SELECT type FROM project_events WHERE project_id = %s ORDER BY seq ASC",
            (project_id,),
        )
    ]


def test_issue_create_list_filters_detail_patch_and_overview(
    provider_configured: str,
) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url, name="Issues API")

        created = _create(
            client,
            headers,
            project,
            title=" 到店预约表单与校验 ",
            description="实现表单、校验和提交反馈",
            priority="high",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            labels=["前端", "表单", "前端"],
            estimate=3,
            branch="feat/booking-form",
            acceptance_checklist=[
                {"text": "必填项缺失时提示错误", "done": False},
                {"text": "提交成功显示提示", "done": True},
            ],
        )
        assert created["number"] == 1
        assert created["key"] == f"{project['key']}-1"
        assert created["title"] == "到店预约表单与校验"
        assert created["status"] == "todo"
        assert created["priority"] == "high"
        assert created["assignee_type"] == "agent"
        assert created["assignee_agent_id"] == agents["nova"]
        assert created["assignee_agent_key"] == "nova"
        assert created["labels"] == ["前端", "表单"]
        assert created["estimate"] == 3
        assert created["branch"] == "feat/booking-form"
        assert created["acceptance_checklist"] == [
            {"id": "c1", "text": "必填项缺失时提示错误", "done": False},
            {"id": "c2", "text": "提交成功显示提示", "done": True},
        ]
        assert created["depends_on"] == []
        assert created["dependents"] == []
        assert created["blocked"] is False
        assert created["blocked_by"] == []
        assert created["active_ticket_id"] is None
        assert created["source_ticket_id"] is None
        assert created["created_at"] and created["updated_at"]
        assert created["completed_at"] is None

        # Assigned + unblocked + unpaused queues a deterministic issue event.
        events = query(
            db_url,
            "SELECT source, source_id, dedupe_key FROM inbox_events WHERE project_id = %s",
            (project["id"],),
        )
        assert events == [
            ("issue", created["id"], f"issue:{created['id']}:created")
        ]

        second = _create(
            client,
            headers,
            project,
            title="移动端适配",
            priority="low",
            labels=["响应式"],
            acceptance_checklist=[{"text": "390x844 无横向溢出"}],
        )
        assert second["number"] == 2
        assert second["key"] == f"{project['key']}-2"
        assert second["assignee_type"] == "none"
        assert second["priority"] == "low"
        # Unassigned issue must not queue an issue event.
        assert (
            query(
                db_url,
                "SELECT count(*) FROM inbox_events WHERE source_id = %s",
                (second["id"],),
            )[0][0]
            == 0
        )

        # List board ordering and filters.
        listed = client.get(_issue_url(project), headers=headers)
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert [item["id"] for item in body["items"]] == [
            created["id"],
            second["id"],
        ]
        assert body["next_cursor"] is None

        paged = client.get(
            _issue_url(project), headers=headers, params={"limit": 1}
        ).json()
        assert len(paged["items"]) == 1
        assert paged["next_cursor"] is not None
        page2 = client.get(
            _issue_url(project),
            headers=headers,
            params={"limit": 1, "cursor": paged["next_cursor"]},
        ).json()
        assert [item["id"] for item in page2["items"]] == [second["id"]]
        assert page2["next_cursor"] is None

        for params, expected in (
            ({"status": "todo"}, 2),
            ({"priority": "high"}, 1),
            ({"label": "响应式"}, 1),
            ({"assignee_type": "agent"}, 1),
            ({"assignee_agent_id": agents["nova"]}, 1),
        ):
            response = client.get(_issue_url(project), headers=headers, params=params)
            assert response.status_code == 200, response.text
            assert len(response.json()["items"]) == expected

        for bad_params in (
            {"view": "grid"},
            {"status": "blocked"},
            {"priority": "urgent"},
            {"assignee_type": "bot"},
            {"assignee_agent_id": "not-a-uuid"},
            {"cursor": "broken"},
        ):
            response = client.get(
                _issue_url(project), headers=headers, params=bad_params
            )
            assert response.status_code == 422, (bad_params, response.text)
            assert response.json()["error"]["code"] == "validation_error"

        # Detail includes tickets/dependencies shallow summaries.
        detail = client.get(f"/api/issues/{created['id']}", headers=headers)
        assert detail.status_code == 200, detail.text
        detail_body = detail.json()
        assert detail_body["tickets"] == []
        assert detail_body["dependencies"] == []
        assert detail_body["depends_on"] == []

        # PATCH mutable fields and status transitions.
        patched = client.patch(
            f"/api/issues/{second['id']}",
            headers=headers,
            json={
                "title": "移动端适配（已更新）",
                "description": "补充说明",
                "priority": "medium",
                "status": "done",
                "assignee_type": "owner",
                "labels": ["响应式", "移动端"],
                "estimate": 2,
                "branch": "fix/mobile-layout",
                "acceptance_checklist": [
                    {"id": "a", "text": "390x844 无横向溢出", "done": True}
                ],
            },
        )
        assert patched.status_code == 200, patched.text
        patched_body = patched.json()
        assert patched_body["title"] == "移动端适配（已更新）"
        assert patched_body["status"] == "done"
        assert patched_body["completed_at"] is not None
        assert patched_body["assignee_type"] == "owner"
        assert patched_body["assignee_agent_id"] is None
        assert patched_body["labels"] == ["响应式", "移动端"]
        assert patched_body["estimate"] == 2
        assert patched_body["branch"] == "fix/mobile-layout"
        assert patched_body["acceptance_checklist"] == [
            {"id": "a", "text": "390x844 无横向溢出", "done": True}
        ]

        reopened = client.patch(
            f"/api/issues/{second['id']}",
            headers=headers,
            json={"status": "todo"},
        )
        assert reopened.status_code == 200
        assert reopened.json()["completed_at"] is None

        readonly = client.patch(
            f"/api/issues/{second['id']}",
            headers=headers,
            json={"project_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert readonly.status_code == 422
        assert readonly.json()["error"]["code"] == "readonly_field"
        bad_status = client.patch(
            f"/api/issues/{second['id']}", headers=headers, json={"status": "blocked"}
        )
        assert bad_status.status_code == 422
        assert bad_status.json()["error"]["code"] == "validation_error"

        # Validation errors.
        for bad in (
            {"title": "   "},
            {"title": "x" * 201},
            {"priority": "urgent"},
            {"assignee_type": "agent"},
            {"assignee_type": "agent", "assignee_agent_id": "00000000-0000-0000-0000-000000000000"},
            {"assignee_type": "agent", "assignee_agent_id": "bad"},
            {"branch": "Bad Branch!"},
            {"labels": ["x" * 33]},
            {"estimate": -1},
            {"acceptance_checklist": [{"text": "x" * 501}]},
        ):
            response = client.post(
                _issue_url(project),
                headers=headers,
                json={"title": "校验用例", **bad},
            )
            assert response.status_code == 422, (bad, response.text)
            assert response.json()["error"]["code"] in (
                "validation_error",
                "invalid_assignee",
            )

        # Assignee must belong to the same project agent set.
        other_project, other_agents = create_project(
            client, headers, db_url, name="另一个项目"
        )
        cross_agent = client.post(
            _issue_url(project),
            headers=headers,
            json={
                "title": "跨项目 agent",
                "assignee_type": "agent",
                "assignee_agent_id": other_agents["nova"],
            },
        )
        assert cross_agent.status_code == 422
        assert cross_agent.json()["error"]["code"] == "invalid_assignee"

        # Cross-owner isolation hides existence.
        _, other_cookie = bootstrap_cookie(client)
        other_headers = owner_headers(other_cookie)
        assert (
            client.get(
                f"/api/issues/{created['id']}", headers=other_headers
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/issues/{created['id']}", headers=other_headers
            ).json()["error"]["code"]
            == "issue_not_found"
        )
        assert (
            client.patch(
                f"/api/issues/{created['id']}",
                headers=other_headers,
                json={"title": "hijack"},
            ).status_code
            == 404
        )
        assert (
            client.get(_issue_url(project), headers=other_headers).status_code
            == 404
        )
        assert client.get("/api/issues/not-a-uuid", headers=headers).status_code == 404
        assert other_project["id"] != project["id"]

        # Overview exposes issue_progress + version_tree.
        overview = client.get(
            f"/api/projects/{project['id']}/overview", headers=headers
        )
        assert overview.status_code == 200, overview.text
        overview_body = overview.json()
        assert overview_body["issue_progress"] == {
            "total": 2,
            "done": 0,
            "todo": 2,
            "in_progress": 0,
            "in_review": 0,
        }
        assert overview_body["version_tree"] == {"nodes": [], "edges": []}


def test_issue_dependencies_cycle_and_dag_projection(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, _agents = create_project(client, headers, db_url)
        other_project, _ = create_project(client, headers, db_url, name="Other")

        a = _create(client, headers, project, title="A")
        b = _create(client, headers, project, title="B")
        c = _create(client, headers, project, title="C")
        foreign = _create(client, headers, other_project, title="Foreign")

        added = client.post(
            f"/api/issues/{b['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": a["id"]},
        )
        assert added.status_code == 201, added.text
        added_body = added.json()
        assert added_body["depends_on"] == [a["id"]]
        assert added_body["blocked"] is True
        assert added_body["blocked_by"] == [a["id"]]

        a_detail = client.get(f"/api/issues/{a['id']}", headers=headers).json()
        assert a_detail["dependents"] == [b["id"]]

        duplicate = client.post(
            f"/api/issues/{b['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": a["id"]},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "issue_dependency_exists"

        self_dep = client.post(
            f"/api/issues/{a['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": a["id"]},
        )
        assert self_dep.status_code == 422
        assert self_dep.json()["error"]["code"] == "issue_self_dependency"

        cross_dep = client.post(
            f"/api/issues/{b['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": foreign["id"]},
        )
        assert cross_dep.status_code == 422
        assert cross_dep.json()["error"]["code"] == "issue_not_in_project"

        unknown_dep = client.post(
            f"/api/issues/{b['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": "not-a-uuid"},
        )
        assert unknown_dep.status_code == 422
        assert unknown_dep.json()["error"]["code"] == "issue_not_in_project"

        # C depends on B, then A depends on C would create a cycle.
        assert client.post(
            f"/api/issues/{c['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": b["id"]},
        ).status_code == 201
        cycle = client.post(
            f"/api/issues/{a['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": c["id"]},
        )
        assert cycle.status_code == 422
        assert cycle.json()["error"]["code"] == "issue_dependency_cycle"

        dag = client.get(
            _issue_url(project), headers=headers, params={"view": "dag"}
        )
        assert dag.status_code == 200, dag.text
        dag_body = dag.json()
        assert dag_body["next_cursor"] is None
        assert [item["id"] for item in dag_body["items"]] == [
            a["id"],
            b["id"],
            c["id"],
        ]
        assert dag_body["layers"] == [[a["id"]], [b["id"]], [c["id"]]]
        assert dag_body["edges"] == [
            {"issue_id": b["id"], "depends_on_issue_id": a["id"]},
            {"issue_id": c["id"], "depends_on_issue_id": b["id"]},
        ]
        # Dependency metadata is present in the DAG items too.
        assert dag_body["items"][1]["blocked"] is True
        assert dag_body["items"][1]["blocked_by"] == [a["id"]]

        filtered_dag = client.get(
            _issue_url(project),
            headers=headers,
            params={"view": "dag", "priority": "high"},
        ).json()
        assert filtered_dag["items"] == []
        assert filtered_dag["layers"] == []

        missing = client.delete(
            f"/api/issues/{b['id']}/dependencies/{c['id']}", headers=headers
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "dependency_not_found"

        removed = client.delete(
            f"/api/issues/{b['id']}/dependencies/{a['id']}", headers=headers
        )
        assert removed.status_code == 200, removed.text
        removed_body = removed.json()
        assert removed_body["depends_on"] == []
        assert removed_body["blocked"] is False
        assert removed_body["blocked_by"] == []
        a_detail = client.get(f"/api/issues/{a['id']}", headers=headers).json()
        assert a_detail["dependents"] == []

        # Dependency events were recorded.
        types = _event_types(db_url, project["id"])
        assert "issue.dependencies.updated" in types
        assert types.count("issue.dependencies.updated") == 3
        dep_events = query(
            db_url,
            "SELECT payload FROM project_events WHERE project_id = %s "
            "AND type = 'issue.dependencies.updated' ORDER BY seq ASC",
            (project["id"],),
        )
        assert dep_events[0][0]["depends_on"] == [a["id"]]
        assert dep_events[0][0]["blocked"] is True
        assert dep_events[-1][0]["blocked"] is False


def test_issue_dispatch_validation_idempotency_and_active_ticket(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    queued_events: list[str] = []

    def _record(*, inbox_event_id: str) -> None:
        queued_events.append(inbox_event_id)

    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", _record)

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url)
        other_project, _ = create_project(client, headers, db_url, name="Other")
        conversation = create_conversation(client, headers, project["id"])
        other_conversation = create_conversation(
            client, headers, other_project["id"]
        )

        # Unassigned issue cannot dispatch.
        unassigned = _create(client, headers, project, title="未分配")
        response = client.post(
            f"/api/issues/{unassigned['id']}/dispatch", headers=headers
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "issue_not_assigned"

        # Blocked issue cannot dispatch and created no issue event.
        blocker = _create(client, headers, project, title="阻塞项")
        blocked = _create(
            client,
            headers,
            project,
            title="被阻塞",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            depends_on=[blocker["id"]],
        )
        assert blocked["blocked"] is True
        assert (
            query(
                db_url,
                "SELECT count(*) FROM inbox_events WHERE source_id = %s",
                (blocked["id"],),
            )[0][0]
            == 0
        )
        response = client.post(
            f"/api/issues/{blocked['id']}/dispatch", headers=headers
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "issue_blocked"

        # Paused project cannot dispatch.
        execute(
            db_url,
            "UPDATE policies SET paused = true WHERE project_id = %s",
            (project["id"],),
        )
        paused = _create(
            client,
            headers,
            project,
            title="暂停期间",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
        )
        assert (
            query(
                db_url,
                "SELECT count(*) FROM inbox_events WHERE source_id = %s",
                (paused["id"],),
            )[0][0]
            == 0
        )
        response = client.post(
            f"/api/issues/{paused['id']}/dispatch", headers=headers
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "project_paused"
        execute(
            db_url,
            "UPDATE policies SET paused = false WHERE project_id = %s",
            (project["id"],),
        )

        # Eligible manual dispatch: 202, manual inbox event, idempotency key.
        response = client.post(
            f"/api/issues/{paused['id']}/dispatch",
            headers={**headers, "Idempotency-Key": "dispatch-key-1"},
            json={
                "conversation_id": conversation["id"],
                "instruction": "优先修复移动端布局",
            },
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["queued"] is True
        assert body["issue_id"] == paused["id"]
        first_event_id = body["event_id"]
        manual_row = query(
            db_url,
            "SELECT source, source_id, dedupe_key, payload FROM inbox_events "
            "WHERE id = %s",
            (first_event_id,),
        )[0]
        assert manual_row[0] == "manual"
        assert manual_row[1] == paused["id"]
        assert manual_row[2] == f"manual:{paused['id']}:dispatch-key-1"
        assert manual_row[3]["issue_id"] == paused["id"]
        assert manual_row[3]["conversation_id"] == conversation["id"]
        assert manual_row[3]["instruction"] == "优先修复移动端布局"

        replay = client.post(
            f"/api/issues/{paused['id']}/dispatch",
            headers={**headers, "Idempotency-Key": "dispatch-key-1"},
            json={"conversation_id": conversation["id"]},
        )
        assert replay.status_code == 202
        assert replay.json()["event_id"] == first_event_id
        assert (
            query(
                db_url,
                "SELECT count(*) FROM inbox_events WHERE project_id = %s "
                "AND source = 'manual'",
                (project["id"],),
            )[0][0]
            == 1
        )
        dispatched_count = query(
            db_url,
            "SELECT count(*) FROM project_events WHERE project_id = %s "
            "AND type = 'issue.dispatched'",
            (project["id"],),
        )[0][0]
        assert dispatched_count >= 1

        # conversation_id must belong to the same project.
        wrong_conversation = client.post(
            f"/api/issues/{paused['id']}/dispatch",
            headers=headers,
            json={"conversation_id": other_conversation["id"]},
        )
        assert wrong_conversation.status_code == 404
        assert (
            wrong_conversation.json()["error"]["code"] == "conversation_not_found"
        )
        # instruction limit.
        too_long = client.post(
            f"/api/issues/{paused['id']}/dispatch",
            headers=headers,
            json={"instruction": "x" * 2001},
        )
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "validation_error"

        # Existing active ticket blocks dispatch with 409 (new key), but a
        # repeated Idempotency-Key still replays the original 202 event.
        execute(
            db_url,
            "INSERT INTO tickets(id, project_id, issue_id, source_type, stage) "
            "VALUES (gen_random_uuid(), %s, %s, 'issue', 'working')",
            (project["id"], paused["id"]),
        )
        replay_with_active_ticket = client.post(
            f"/api/issues/{paused['id']}/dispatch",
            headers={**headers, "Idempotency-Key": "dispatch-key-1"},
            json={"conversation_id": conversation["id"]},
        )
        assert replay_with_active_ticket.status_code == 202, (
            replay_with_active_ticket.text
        )
        assert replay_with_active_ticket.json()["event_id"] == first_event_id
        active = client.post(
            f"/api/issues/{paused['id']}/dispatch",
            headers={**headers, "Idempotency-Key": "dispatch-key-2"},
        )
        assert active.status_code == 409
        assert active.json()["error"]["code"] == "issue_has_active_ticket"

        # Create a fresh eligible issue and process its deterministic event.
        fresh = _create(
            client,
            headers,
            project,
            title="Manual dispatch target",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
        )
        assert fresh["status"] == "todo"
        event_id = query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (fresh["id"],),
        )[0][0]
        assert event_id in queued_events
        from app.worker import tasks as worker_tasks

        out = worker_tasks.process_inbox(None, event_id)
        assert str(out).endswith("processed:issue")
        ticket_rows = query(
            db_url,
            "SELECT id::text, issue_id::text, source_type, stage FROM tickets "
            "WHERE issue_id = %s",
            (fresh["id"],),
        )
        assert ticket_rows == [
            (ticket_rows[0][0], fresh["id"], "issue", "queued")
        ]
        ticket_id = ticket_rows[0][0]
        assignment_rows = query(
            db_url,
            "SELECT worker, status, agent_definition_id::text FROM assignments "
            "WHERE ticket_id = %s",
            (ticket_id,),
        )
        assert assignment_rows == [("nova", "queued", agents["nova"])]
        detail = client.get(f"/api/issues/{fresh['id']}", headers=headers).json()
        assert detail["status"] == "in_progress"
        assert detail["active_ticket_id"] == ticket_id
        assert detail["tickets"] == [
            {
                "id": ticket_id,
                "stage": "queued",
                "outcome": None,
                "source_type": "issue",
                "created_at": detail["tickets"][0]["created_at"],
            }
        ]

        # Manual dispatch event processed after ticket failure produces another
        # ticket with source_type=manual, instruction and conversation attached.
        execute(
            db_url,
            "UPDATE tickets SET stage = 'failed', outcome = 'failed' WHERE id = %s",
            (ticket_id,),
        )
        dispatched = client.post(
            f"/api/issues/{fresh['id']}/dispatch",
            headers=headers,
            json={
                "conversation_id": conversation["id"],
                "instruction": "补上验收说明",
            },
        )
        assert dispatched.status_code == 202, dispatched.text
        manual_event = dispatched.json()["event_id"]
        out_manual = worker_tasks.process_inbox(None, manual_event)
        assert str(out_manual).endswith("processed:issue")
        manual_tickets = query(
            db_url,
            "SELECT id::text, source_type, conversation_id::text, mandate "
            "FROM tickets WHERE issue_id = %s ORDER BY created_at ASC",
            (fresh["id"],),
        )
        assert len(manual_tickets) == 2
        assert manual_tickets[1][1] == "manual"
        assert manual_tickets[1][2] == conversation["id"]
        assert manual_tickets[1][3]["instruction"] == "补上验收说明"
        assert manual_tickets[1][3]["issue_id"] == fresh["id"]
        assert manual_tickets[1][3]["conversation_id"] == conversation["id"]
        detail = client.get(f"/api/issues/{fresh['id']}", headers=headers).json()
        assert detail["status"] == "in_progress"
        assert detail["active_ticket_id"] == manual_tickets[1][0]


def test_issue_create_auto_dispatch_and_dependency_ready(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    queued_events: list[str] = []

    def _record(*, inbox_event_id: str) -> None:
        queued_events.append(inbox_event_id)

    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", _record)

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url)

        a = _create(
            client,
            headers,
            project,
            title="A 依赖项",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
        )
        assert len(queued_events) == 1
        assert queued_events[0] == query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (a["id"],),
        )[0][0]
        dispatched_events = query(
            db_url,
            "SELECT payload FROM project_events WHERE project_id = %s "
            "AND type = 'issue.dispatched'",
            (project["id"],),
        )
        assert dispatched_events[0][0]["issue_id"] == a["id"]
        assert dispatched_events[0][0]["event_id"] == queued_events[0]

        b = _create(
            client,
            headers,
            project,
            title="B 依赖 A",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            depends_on=[a["id"]],
        )
        assert b["blocked"] is True
        # Blocked issue gets no auto dispatch event.
        assert len(queued_events) == 1
        assert (
            query(
                db_url,
                "SELECT count(*) FROM inbox_events WHERE source_id = %s",
                (b["id"],),
            )[0][0]
            == 0
        )

        # Editing fields on B does not dispatch while blocked.
        client.patch(
            f"/api/issues/{b['id']}",
            headers=headers,
            json={"title": "B 依赖 A（改）"},
        )
        assert len(queued_events) == 1

        # Completing A triggers dependency-ready dispatch for B.
        done = client.patch(
            f"/api/issues/{a['id']}", headers=headers, json={"status": "done"}
        )
        assert done.status_code == 200
        assert len(queued_events) == 2
        dep_event = query(
            db_url,
            "SELECT id::text, source, payload FROM inbox_events WHERE id = %s",
            (queued_events[1],),
        )[0]
        assert dep_event[1] == "dependency"
        assert dep_event[2]["issue_id"] == b["id"]
        assert dep_event[2]["dependency_issue_id"] == a["id"]
        b_after = client.get(f"/api/issues/{b['id']}", headers=headers).json()
        assert b_after["blocked"] is False
        assert b_after["blocked_by"] == []
        assert b_after["status"] == "todo"

        # Re-doing done via an unrelated PATCH does not emit another event.
        client.patch(
            f"/api/issues/{a['id']}", headers=headers, json={"title": "A 完成"}
        )
        assert len(queued_events) == 2

        # PATCH assign agent triggers dispatch only without an active ticket.
        c = _create(client, headers, project, title="C 待分配")
        assert len(queued_events) == 2
        assigned = client.patch(
            f"/api/issues/{c['id']}",
            headers=headers,
            json={"assignee_type": "agent", "assignee_agent_id": agents["nova"]},
        )
        assert assigned.status_code == 200, assigned.text
        assert assigned.json()["assignee_agent_key"] == "nova"
        assert len(queued_events) == 3
        assert query(
            db_url,
            "SELECT source FROM inbox_events WHERE id = %s",
            (queued_events[2],),
        )[0][0] == "issue"

        # Active ticket: reassigning updates fields but does not queue another event.
        execute(
            db_url,
            "INSERT INTO tickets(id, project_id, issue_id, source_type, stage) "
            "VALUES (gen_random_uuid(), %s, %s, 'issue', 'working')",
            (project["id"], c["id"]),
        )
        reassigned = client.patch(
            f"/api/issues/{c['id']}",
            headers=headers,
            json={"assignee_type": "agent", "assignee_agent_id": agents["scout"]},
        )
        assert reassigned.status_code == 200
        assert reassigned.json()["assignee_agent_key"] == "scout"
        assert len(queued_events) == 3

        # PATCH owner/none clears assignee and never dispatches.
        cleared = client.patch(
            f"/api/issues/{c['id']}",
            headers=headers,
            json={"assignee_type": "owner"},
        )
        assert cleared.status_code == 200
        assert cleared.json()["assignee_agent_id"] is None
        assert cleared.json()["assignee_agent_key"] is None


def test_issue_concurrent_numbering_is_unique(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, _agents = create_project(client, headers, db_url, name="并发编号")
        project_id = project["id"]
        project_key = project["key"]

    from app.core.db import get_session_factory
    from app.domain.issues import create_issue
    from app.domain.models import Project

    def _worker(index: int) -> tuple[int, str, str]:
        session = get_session_factory()()
        try:
            project_row = session.get(Project, uuid_module.UUID(project_id))
            issue, _event_id = create_issue(
                session,
                project_row,
                title=f"并发 Issue {index}",
                auto_dispatch=False,
            )
            session.commit()
            return int(issue.number), issue.key, issue.title
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(16)))
    numbers = sorted(number for number, _key, _title in results)
    assert numbers == list(range(1, 17))
    assert len({key for _number, key, _title in results}) == 16
    for number, key, title in results:
        assert key == f"{project_key}-{number}"
        assert title.startswith("并发 Issue ")
    assert len({title for _number, _key, title in results}) == 16
    db_numbers = query(
        db_url,
        "SELECT number FROM issues WHERE project_id = %s ORDER BY number ASC",
        (project_id,),
    )
    assert [row[0] for row in db_numbers] == list(range(1, 17))
