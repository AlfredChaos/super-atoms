# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""W2-01 Issue event loop tests: Fast Path Ticket creation, aggregation, Milo Issue, SSE."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation, create_project
from support import execute, query
from test_events_sse import _timeout, running_server

from app.agent_runtime.prompts import MiloDecision
from app.agent_runtime.types import RunResult
from app.main import create_app


def _out(value: object) -> str:
    text = str(value)
    parts = text.split(":", 2)
    return parts[2] if len(parts) == 3 else text


def _issue_url(project_id: str) -> str:
    return f"/api/projects/{project_id}/issues"


def _create_issue(
    client: TestClient, headers: dict[str, str], project_id: str, **body
) -> dict:
    payload = {"title": "默认标题"}
    payload.update(body)
    response = client.post(_issue_url(project_id), headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


class _MiloRuntime:
    """Deterministic Milo double; records invocations and returns a structured decision."""

    def __init__(self, decision: MiloDecision) -> None:
        self.decision = decision
        self.calls: list[dict] = []
        self.chat_calls: list[dict] = []

    def start_run(
        self, agent_ref: object, prompt: object, **kwargs: object
    ) -> RunResult:
        if kwargs.get("output_schema") is not None or kwargs.get("use_json_mode"):
            self.calls.append({"agent_ref": agent_ref, "prompt": prompt, **kwargs})
            return RunResult(
                run_id=f"milo_run_{len(self.calls)}",
                session_id="milo_sess",
                user_id=None,
                agent_key="milo",
                agent_definition_id=None,
                status="completed",
                content=None,
                structured_output=self.decision,
                usage={"tokens_in": 5, "tokens_out": 3},
                model={"model": "fake-milo"},
            )
        from app.domain.inbox import DEFAULT_ACCEPT_REPLY, DEFAULT_SMALL_TALK_REPLY

        self.chat_calls.append({"agent_ref": agent_ref, "prompt": prompt, **kwargs})
        reply = getattr(self.decision, "reply", None)
        content = reply if isinstance(reply, str) and reply.strip() else None
        if content is None:
            content = (
                DEFAULT_ACCEPT_REPLY
                if getattr(self.decision, "outcome", None) in ("accept", "would_accept")
                else DEFAULT_SMALL_TALK_REPLY
            )
        return RunResult(
            run_id=f"milo_chat_run_{len(self.chat_calls)}",
            session_id="milo_sess",
            user_id=None,
            agent_key="milo",
            agent_definition_id=None,
            status="completed",
            content=content,
            structured_output=None,
            usage={"tokens_in": 5, "tokens_out": 3},
            model={"model": "fake-milo"},
        )


def test_issue_fast_path_ticket_aggregation_and_ignored_reasons(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks as worker_tasks

    db_url = provider_configured
    queued: list[tuple[str, dict]] = []

    def _record_process(*, inbox_event_id: str) -> int:
        queued.append(("process_inbox", {"inbox_event_id": inbox_event_id}))
        return len(queued)

    def _record_attempt(ticket_id: str, assignment_id: str | None = None) -> int:
        queued.append(
            (
                "run_ticket_attempt",
                {"ticket_id": ticket_id, "assignment_id": assignment_id},
            )
        )
        return len(queued)

    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", _record_process)
    monkeypatch.setattr(worker_tasks, "enqueue_run_ticket_attempt", _record_attempt)

    def _forbid_runtime(**_: object) -> object:
        raise AssertionError("issue Fast Path must not invoke the LLM runtime")

    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", _forbid_runtime
    )

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url)
        project_id = project["id"]

        issue = _create_issue(
            client,
            headers,
            project_id,
            title="自动派发",
            description="生成预约页面",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            acceptance_checklist=[{"text": "页面可提交"}],
        )
        assert issue["status"] == "todo"
        event_row = query(
            db_url,
            "SELECT id::text, source, source_id FROM inbox_events "
            "WHERE project_id = %s",
            (project_id,),
        )
        assert event_row == [
            (event_row[0][0], "issue", issue["id"])
        ]
        event_id = event_row[0][0]

        out = worker_tasks.process_inbox(None, event_id)
        assert _out(out) == "processed:issue"

        tickets = query(
            db_url,
            "SELECT id::text, issue_id::text, source_type, stage, thread_key, mandate "
            "FROM tickets WHERE project_id = %s",
            (project_id,),
        )
        assert len(tickets) == 1
        ticket_id, ticket_issue_id, source_type, stage, thread_key, mandate = tickets[0]
        assert ticket_issue_id == issue["id"]
        assert source_type == "issue"
        assert stage == "queued"
        assert thread_key == f"issue:{issue['id']}"
        assert mandate["issue_id"] == issue["id"]
        assert mandate["inbox_event_id"] == event_id
        assert mandate["acceptance"] == ["页面可提交"]
        assignments = query(
            db_url,
            "SELECT worker, status, agent_definition_id::text FROM assignments "
            "WHERE ticket_id = %s",
            (ticket_id,),
        )
        assert assignments == [("nova", "queued", agents["nova"])]
        assert any(
            name == "run_ticket_attempt"
            and data["ticket_id"] == ticket_id
            and data["assignment_id"] is not None
            for name, data in queued
        )

        detail = client.get(f"/api/issues/{issue['id']}", headers=headers).json()
        assert detail["status"] == "in_progress"
        assert detail["active_ticket_id"] == ticket_id
        assert detail["tickets"][0]["id"] == ticket_id

        # Replaying the same inbox event is idempotent.
        assert _out(worker_tasks.process_inbox(None, event_id)) == "idempotent"
        assert (
            query(
                db_url,
                "SELECT count(*) FROM tickets WHERE issue_id = %s",
                (issue["id"],),
            )[0][0]
            == 1
        )

        # Duplicate event while a ticket is active is ignored deterministically.
        duplicate_event = query(
            db_url,
            "INSERT INTO inbox_events(project_id, source, source_id, dedupe_key, "
            "payload, thread_key, status) VALUES (%s, 'issue', %s, %s, "
            "%s::jsonb, %s, 'received') RETURNING id::text",
            (
                project_id,
                issue["id"],
                f"issue:{issue['id']}:dup",
                json.dumps({"issue_id": issue["id"]}),
                f"issue:{issue['id']}",
            ),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, duplicate_event)) == "ignored"
        assert query(
            db_url,
            "SELECT payload->>'ignore_reason' FROM inbox_events WHERE id = %s",
            (duplicate_event,),
        )[0][0] == "issue_has_active_ticket"

        # Ticket delivery → issue moves to in_review; event records the change.
        from app.core.db import get_session_factory
        from app.domain.models import Assignment, Ticket
        from app.domain.tickets import mark_attempt_done, start_attempt

        session = get_session_factory()()
        try:
            ticket = session.get(Ticket, uuid.UUID(ticket_id))
            assignment = session.query(Assignment).filter_by(ticket_id=ticket.id).one()
            start_attempt(session, ticket=ticket, assignment=assignment, message=None)
            mark_attempt_done(session, ticket=ticket, assignment=assignment)
            session.commit()
        finally:
            session.close()
        detail = client.get(f"/api/issues/{issue['id']}", headers=headers).json()
        assert detail["status"] == "in_review"
        assert detail["active_ticket_id"] is None
        sync_events = query(
            db_url,
            "SELECT payload->'changed_fields' FROM project_events "
            "WHERE project_id = %s AND type = 'issue.updated' ORDER BY seq ASC",
            (project_id,),
        )
        assert ["status"] in [row[0] for row in sync_events]

        # Failed ticket keeps the issue in_progress (never auto-done).
        failed_issue = _create_issue(
            client,
            headers,
            project_id,
            title="失败任务",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
        )
        fail_event = query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (failed_issue["id"],),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, fail_event)) == "processed:issue"
        fail_ticket_id = query(
            db_url,
            "SELECT id::text FROM tickets WHERE issue_id = %s",
            (failed_issue["id"],),
        )[0][0]
        from app.domain.tickets import fail_attempt

        session = get_session_factory()()
        try:
            ticket = session.get(Ticket, uuid.UUID(fail_ticket_id))
            assignment = session.query(Assignment).filter_by(ticket_id=ticket.id).one()
            fail_attempt(
                session,
                ticket=ticket,
                assignment=assignment,
                message=None,
                error_code="nova_failed",
                error_message="boom",
            )
            session.commit()
        finally:
            session.close()
        failed_detail = client.get(
            f"/api/issues/{failed_issue['id']}", headers=headers
        ).json()
        assert failed_detail["status"] == "todo"
        assert failed_detail["completed_at"] is None
        assert failed_detail["tickets"][0]["stage"] == "failed"

        # Stopped ticket also never auto-marks done.
        stopped_issue = _create_issue(
            client,
            headers,
            project_id,
            title="停止任务",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
        )
        stop_event = query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (stopped_issue["id"],),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, stop_event)) == "processed:issue"
        stop_ticket_id = query(
            db_url,
            "SELECT id::text FROM tickets WHERE issue_id = %s",
            (stopped_issue["id"],),
        )[0][0]
        from app.domain.tickets import stop_ticket

        session = get_session_factory()()
        try:
            ticket = session.get(Ticket, uuid.UUID(stop_ticket_id))
            stop_ticket(session, ticket, conversation_id=None)
            session.commit()
        finally:
            session.close()
        stopped_detail = client.get(
            f"/api/issues/{stopped_issue['id']}", headers=headers
        ).json()
        assert stopped_detail["status"] == "todo"
        assert stopped_detail["completed_at"] is None
        assert stopped_detail["tickets"][0]["stage"] == "done"
        assert stopped_detail["tickets"][0]["outcome"] == "stopped"

        # Blocked / paused / unassigned events are ignored with audit reasons.
        blocker = _create_issue(
            client, headers, project_id, title="阻塞源"
        )
        blocked = _create_issue(
            client,
            headers,
            project_id,
            title="依赖未完成",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            depends_on=[blocker["id"]],
        )
        blocked_event = query(
            db_url,
            "INSERT INTO inbox_events(project_id, source, source_id, dedupe_key, "
            "payload, status) VALUES (%s, 'issue', %s, %s, %s::jsonb, 'received') "
            "RETURNING id::text",
            (
                project_id,
                blocked["id"],
                f"issue:{blocked['id']}:forced",
                json.dumps({"issue_id": blocked["id"]}),
            ),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, blocked_event)) == "ignored"
        assert query(
            db_url,
            "SELECT payload->>'ignore_reason' FROM inbox_events WHERE id = %s",
            (blocked_event,),
        )[0][0] == "issue_blocked"
        assert (
            query(
                db_url,
                "SELECT count(*) FROM tickets WHERE issue_id = %s",
                (blocked["id"],),
            )[0][0]
            == 0
        )

        unassigned = _create_issue(client, headers, project_id, title="无人负责")
        unassigned_event = query(
            db_url,
            "INSERT INTO inbox_events(project_id, source, source_id, dedupe_key, "
            "payload, status) VALUES (%s, 'issue', %s, %s, %s::jsonb, 'received') "
            "RETURNING id::text",
            (
                project_id,
                unassigned["id"],
                f"issue:{unassigned['id']}:forced",
                json.dumps({"issue_id": unassigned["id"]}),
            ),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, unassigned_event)) == "ignored"
        assert query(
            db_url,
            "SELECT payload->>'ignore_reason' FROM inbox_events WHERE id = %s",
            (unassigned_event,),
        )[0][0] == "issue_not_assigned"

        execute(
            db_url,
            "UPDATE policies SET paused = true WHERE project_id = %s",
            (project_id,),
        )
        paused_event = query(
            db_url,
            "INSERT INTO inbox_events(project_id, source, source_id, dedupe_key, "
            "payload, status) VALUES (%s, 'issue', %s, %s, %s::jsonb, 'received') "
            "RETURNING id::text",
            (
                project_id,
                issue["id"],
                f"issue:{issue['id']}:paused",
                json.dumps({"issue_id": issue["id"]}),
            ),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, paused_event)) == "ignored"
        assert query(
            db_url,
            "SELECT payload->>'ignore_reason' FROM inbox_events WHERE id = %s",
            (paused_event,),
        )[0][0] == "policy_paused"


def test_dependency_ready_and_manual_dispatch_flow(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks as worker_tasks

    db_url = provider_configured
    processed: list[str] = []

    def _record(*, inbox_event_id: str) -> None:
        processed.append(inbox_event_id)

    def _record_attempt(ticket_id: str, assignment_id: str | None = None) -> int:
        return 1

    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", _record)
    monkeypatch.setattr(worker_tasks, "enqueue_run_ticket_attempt", _record_attempt)

    def _forbid_runtime(**_: object) -> object:
        raise AssertionError("issue Fast Path must not invoke the LLM runtime")

    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", _forbid_runtime
    )

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url)
        project_id = project["id"]
        conversation = create_conversation(client, headers, project_id)

        a = _create_issue(client, headers, project_id, title="前置任务")
        b = _create_issue(
            client,
            headers,
            project_id,
            title="依赖任务",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            depends_on=[a["id"]],
        )
        assert b["blocked"] is True
        assert processed == []

        done = client.patch(
            f"/api/issues/{a['id']}", headers=headers, json={"status": "done"}
        )
        assert done.status_code == 200
        assert len(processed) == 1
        dep_event_id = processed[0]
        assert query(
            db_url,
            "SELECT source, source_id FROM inbox_events WHERE id = %s",
            (dep_event_id,),
        )[0] == ("dependency", b["id"])
        assert _out(worker_tasks.process_inbox(None, dep_event_id)) == "processed:issue"
        ticket_id = query(
            db_url,
            "SELECT id::text, source_type, issue_id::text FROM tickets "
            "WHERE issue_id = %s",
            (b["id"],),
        )[0]
        assert ticket_id[1] == "dependency"
        assert ticket_id[2] == b["id"]
        b_detail = client.get(f"/api/issues/{b['id']}", headers=headers).json()
        assert b_detail["status"] == "in_progress"
        assert b_detail["active_ticket_id"] == ticket_id[0]

        # Delete the last unfinished dependency triggers source=dependency too.
        later = _create_issue(client, headers, project_id, title="未完成前置")
        c = _create_issue(
            client,
            headers,
            project_id,
            title="A 依赖可移除",
            assignee_type="agent",
            assignee_agent_id=agents["nova"],
            depends_on=[later["id"]],
        )
        assert c["blocked"] is True
        assert processed == [dep_event_id]
        removed = client.delete(
            f"/api/issues/{c['id']}/dependencies/{later['id']}", headers=headers
        )
        assert removed.status_code == 200, removed.text
        assert removed.json()["blocked"] is False
        assert len(processed) == 2
        ready_event = processed[-1]
        assert query(
            db_url,
            "SELECT source, payload->>'issue_id' FROM inbox_events WHERE id = %s",
            (ready_event,),
        )[0] == ("dependency", c["id"])
        assert _out(worker_tasks.process_inbox(None, ready_event)) == "processed:issue"

        # Manual dispatch carries conversation + instruction into the new ticket.
        manual = client.post(
            f"/api/issues/{b['id']}/dispatch",
            headers=headers,
            json={
                "conversation_id": conversation["id"],
                "instruction": "补充移动端验收",
            },
        )
        # b already has an active ticket → 409; fail it first to allow dispatch.
        assert manual.status_code == 409
        assert manual.json()["error"]["code"] == "issue_has_active_ticket"
        execute(
            db_url,
            "UPDATE tickets SET stage = 'failed', outcome = 'failed' WHERE id = %s",
            (ticket_id[0],),
        )
        manual = client.post(
            f"/api/issues/{b['id']}/dispatch",
            headers=headers,
            json={
                "conversation_id": conversation["id"],
                "instruction": "补充移动端验收",
            },
        )
        assert manual.status_code == 202, manual.text
        manual_event = manual.json()["event_id"]
        assert _out(worker_tasks.process_inbox(None, manual_event)) == "processed:issue"
        latest_ticket = query(
            db_url,
            "SELECT id::text, source_type, conversation_id::text, mandate "
            "FROM tickets WHERE issue_id = %s ORDER BY created_at DESC LIMIT 1",
            (b["id"],),
        )[0]
        assert latest_ticket[1] == "manual"
        assert latest_ticket[2] == conversation["id"]
        assert latest_ticket[3]["instruction"] == "补充移动端验收"
        assert latest_ticket[3]["issue_id"] == b["id"]
        b_detail = client.get(f"/api/issues/{b['id']}", headers=headers).json()
        assert b_detail["status"] == "in_progress"
        assert b_detail["active_ticket_id"] == latest_ticket[0]


def test_milo_chat_and_home_accept_creates_issue(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks as worker_tasks

    db_url = provider_configured
    runtime = _MiloRuntime(
        MiloDecision(outcome="accept", reason="delivery request", confidence=0.95)
    )
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime
    )
    monkeypatch.setattr(
        worker_tasks, "enqueue_run_ticket_attempt", lambda *args, **kwargs: 1
    )
    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", lambda **_: None)
    monkeypatch.setattr("app.api.messages._enqueue_process_inbox", lambda **_: None)
    monkeypatch.setattr("app.api.home._enqueue_process_inbox", lambda **_: None)
    from app.domain.home_router import HomeRouteDecision

    def _route_to_default(_session, *, default_project, **_kwargs):
        return HomeRouteDecision(
            target="existing_project",
            project_id=str(default_project.id),
            reason="测试：路由到默认项目",
        )

    monkeypatch.setattr("app.api.home._route_home_message", _route_to_default)

    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url)
        project_id = project["id"]
        conversation = create_conversation(client, headers, project_id)

        message = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "做一个待办清单网页\n支持添加与勾选"},
        )
        assert message.status_code == 202, message.text
        chat_message_id = message.json()["id"]
        chat_event_id = query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (chat_message_id,),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, chat_event_id)) == "processed:accept"
        assert len(runtime.calls) == 1

        issue_rows = query(
            db_url,
            "SELECT id::text, key, title, status, source, source_ticket_id::text, "
            "assignee_type, assignee_agent_id::text, description "
            "FROM issues WHERE project_id = %s",
            (project_id,),
        )
        assert len(issue_rows) == 1
        (
            issue_id,
            issue_key,
            title,
            status,
            source,
            source_ticket_id,
            assignee_type,
            assignee_agent_id,
            description,
        ) = issue_rows[0]
        assert issue_key == f"{project['key']}-1"
        assert title == "做一个待办清单网页"
        assert status == "in_progress"
        assert source == "chat"
        assert source_ticket_id is not None
        assert assignee_type == "agent"
        assert assignee_agent_id == agents["nova"]
        assert "支持添加与勾选" in description
        ticket_rows = query(
            db_url,
            "SELECT id::text, issue_id::text, source_type, stage FROM tickets "
            "WHERE project_id = %s",
            (project_id,),
        )
        assert len(ticket_rows) == 1
        ticket_id, ticket_issue_id, ticket_source, ticket_stage = ticket_rows[0]
        assert ticket_issue_id == issue_id
        assert source_ticket_id == ticket_id
        assert ticket_source == "chat"
        assert ticket_stage == "queued"
        issue_events = query(
            db_url,
            "SELECT payload FROM project_events WHERE project_id = %s "
            "AND type = 'issue.created'",
            (project_id,),
        )
        assert issue_events and issue_events[0][0]["issue"]["key"] == issue_key
        created_event = query(
            db_url,
            "SELECT issue_id::text, conversation_id::text FROM project_events "
            "WHERE project_id = %s AND type = 'issue.created'",
            (project_id,),
        )[0]
        assert created_event == (issue_id, conversation["id"])

        # Home message accept also creates an Issue with source=home.
        home = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "做一个品牌首页"},
        )
        assert home.status_code == 202, home.text
        home_message_id = home.json()["message"]["id"]
        home_event_id = query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (home_message_id,),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, home_event_id)) == "processed:accept"
        assert len(runtime.calls) == 2
        default_project_id = bootstrap_body["default_project"]["id"]
        home_issue = query(
            db_url,
            "SELECT id::text, source, source_ticket_id::text, status, assignee_type "
            "FROM issues WHERE project_id = %s AND source = 'home'",
            (default_project_id,),
        )
        assert len(home_issue) == 1
        assert home_issue[0][1] == "home"
        assert home_issue[0][2] is not None
        assert home_issue[0][3] == "in_progress"
        assert home_issue[0][4] == "agent"
        home_ticket = query(
            db_url,
            "SELECT issue_id::text FROM tickets WHERE id = %s",
            (home_issue[0][2],),
        )[0][0]
        assert home_ticket == home_issue[0][0]

        # Milo ignore never creates an Issue.
        runtime.decision = MiloDecision(
            outcome="ignore", reason="纯聊天", confidence=0.9
        )
        conversation2 = create_conversation(client, headers, project_id)
        ignored_message = client.post(
            f"/api/conversations/{conversation2['id']}/messages",
            headers=headers,
            json={"content": "随便聊聊"},
        )
        ignored_event_id = query(
            db_url,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (ignored_message.json()["id"],),
        )[0][0]
        before_issues = query(
            db_url,
            "SELECT count(*) FROM issues WHERE project_id = %s",
            (project_id,),
        )[0][0]
        assert _out(worker_tasks.process_inbox(None, ignored_event_id)) == "processed:ignore"
        assert (
            query(
                db_url,
                "SELECT count(*) FROM issues WHERE project_id = %s",
                (project_id,),
            )[0][0]
            == before_issues
        )


def test_issue_sse_events_replay_and_overview_progress(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    processed: list[str] = []

    def _record(*, inbox_event_id: str) -> None:
        processed.append(inbox_event_id)

    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", _record)
    monkeypatch.setenv("SSE_POLL_INTERVAL", "0.02")
    monkeypatch.setenv("SSE_HEARTBEAT_INTERVAL", "5")

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project(client, headers, db_url)
        project_id = project["id"]

        a = _create_issue(client, headers, project_id, title="SSE 源")
        b = _create_issue(client, headers, project_id, title="SSE 依赖")
        client.patch(
            f"/api/issues/{a['id']}", headers=headers, json={"title": "SSE 源改"}
        )
        client.post(
            f"/api/issues/{b['id']}/dependencies",
            headers=headers,
            json={"depends_on_issue_id": a["id"]},
        )
        # Assigning while blocked must not dispatch yet.
        assert processed == []
        client.patch(
            f"/api/issues/{b['id']}",
            headers=headers,
            json={"assignee_type": "agent", "assignee_agent_id": agents["nova"]},
        )
        assert processed == []
        client.patch(
            f"/api/issues/{a['id']}", headers=headers, json={"status": "done"}
        )
        assert len(processed) == 1

        overview = client.get(
            f"/api/projects/{project_id}/overview", headers=headers
        )
        assert overview.status_code == 200, overview.text
        progress = overview.json()["issue_progress"]
        assert progress == {
            "total": 2,
            "done": 1,
            "todo": 1,
            "in_progress": 0,
            "in_review": 0,
        }
        assert overview.json()["version_tree"]["nodes"] == []

    events: list[tuple[str, dict]] = []
    with (
        running_server() as base_url,
        httpx.Client(timeout=_timeout()) as http_client,
        http_client.stream(
            "GET",
            f"{base_url}/api/projects/{project_id}/events?after_seq=0",
            headers={"Cookie": cookie_pair},
        ) as response,
    ):
        assert response.status_code == 200
        current_type: str | None = None
        data_lines: list[str] = []
        for line in response.iter_lines():
            if line == "":
                if current_type is not None:
                    events.append((current_type, json.loads("\n".join(data_lines))))
                current_type = None
                data_lines = []
                if any(typ == "issue.dispatched" for typ, _ in events):
                    break
                continue
            if line.startswith(":"):
                continue
            if line.startswith("event:"):
                current_type = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())

    types = [typ for typ, _ in events]
    assert "hello" in types  # replayed control frame exists on event stream
    assert "issue.created" in types
    assert "issue.updated" in types
    assert "issue.dependencies.updated" in types
    assert "issue.dispatched" in types
    for typ, envelope in events:
        if not typ.startswith("issue."):
            continue
        assert envelope["type"] == typ
        assert envelope["project_id"] == project_id
        assert isinstance(envelope["seq"], int)
        assert envelope["issue_id"] is not None
    dispatched = next(env for typ, env in events if typ == "issue.dispatched")
    assert dispatched["data"]["issue_id"] == b["id"]
    assert dispatched["issue_id"] == b["id"]
    assert dispatched["data"]["event_id"] == processed[-1]
    dependency_event = next(
        env for typ, env in events if typ == "issue.dependencies.updated"
    )
    assert dependency_event["data"]["depends_on"] == [a["id"]]
    assert dependency_event["data"]["blocked"] is True
