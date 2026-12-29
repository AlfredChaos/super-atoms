# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""W9-A/B/C Milo clarify outcome and Issue lifecycle closure tests (issue #90).

No real LLM calls: Milo is replaced by deterministic RunResult doubles.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_project as create_project_api
from support import query

from app.agent_runtime.prompts import MiloDecision
from app.agent_runtime.types import RunResult
from app.main import create_app


def _decision_json(outcome: str = "clarify", reply: str | None = None) -> str:
    return MiloDecision(
        outcome=outcome,
        reason="test",
        confidence=0.9,
        reply=reply,
    ).model_dump_json()


class _ClarifyRuntime:
    def __init__(self, decision: MiloDecision, chat_content: str = "") -> None:
        self.decision = decision
        self.chat_content = chat_content
        self.milo_calls: list[dict[str, Any]] = []
        self.chat_calls: list[dict[str, Any]] = []

    def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        if kwargs.get("output_schema") is not None or kwargs.get("use_json_mode"):
            self.milo_calls.append({"prompt": prompt, **kwargs})
            return RunResult(
                run_id=run_id,
                session_id="milo_sess",
                user_id=None,
                agent_key="milo",
                agent_definition_id=None,
                status="completed",
                structured_output=self.decision,
                usage={"tokens_in": 5, "tokens_out": 3},
                model={"model": "fake-milo"},
            )
        self.chat_calls.append({"agent_ref": agent_ref, "prompt": prompt, **kwargs})
        return RunResult(
            run_id=run_id,
            session_id="milo_chat_sess",
            user_id=None,
            agent_key="milo",
            agent_definition_id=None,
            status="completed",
            content=self.chat_content,
            structured_output=None,
            usage={"tokens_in": 5, "tokens_out": 3},
            model={"model": "fake-milo"},
        )


@pytest.fixture
def clarify_env(migrated_db: str, monkeypatch: pytest.MonkeyPatch):
    from app.core.db import get_session_factory
    from app.domain.conversations import ensure_main_conversation
    from app.domain.messages import enqueue_message
    from app.domain.models import Conversation
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks

    owner_hash = "owner_hash_w9_clarify"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        project = create_project(
            session,
            owner_hash,
            name="澄清项目",
            description="",
            priority="P1",
            tags=[],
        )
        conversation, _ = ensure_main_conversation(session, project)
        session.commit()
        project_id = str(project.id)
        conversation_id = str(conversation.id)
    finally:
        session.close()

    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **k: 1)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **k: 1)
    runtime = _ClarifyRuntime(
        MiloDecision(outcome="clarify", reason="请求太含糊", confidence=0.9)
    )
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime
    )

    def send(content: str) -> tuple[str, str]:
        session = get_session_factory()()
        try:
            conversation = session.get(Conversation, uuid.UUID(conversation_id))
            assert conversation is not None
            outcome = enqueue_message(
                session,
                conversation,
                content_raw=content,
                attachment_ids=[],
                source="chat",
                response_builder=lambda _message, payload: payload,
            )
            session.commit()
            assert outcome.inbox_event_id is not None
            return outcome.inbox_event_id, str(outcome.message.id)
        finally:
            session.close()

    yield {
        "db_url": migrated_db,
        "owner_hash": owner_hash,
        "project_id": project_id,
        "conversation_id": conversation_id,
        "runtime": runtime,
        "send": send,
    }


def test_clarify_creates_no_ticket_and_replies(clarify_env: dict[str, Any]) -> None:
    from app.worker import tasks

    runtime: _ClarifyRuntime = clarify_env["runtime"]
    reply = "为了做对，我想先确认一下：你希望它主要解决什么问题？需要哪些核心功能？"
    runtime.chat_content = reply
    event_id, message_id = clarify_env["send"]("帮我做个东西")
    out = tasks.process_inbox(None, event_id)
    assert str(out).endswith("processed:clarify")

    assert query(
        clarify_env["db_url"],
        "SELECT count(*) FROM tickets WHERE project_id = %s",
        (clarify_env["project_id"],),
    ) == [(0,)]
    assert query(
        clarify_env["db_url"],
        "SELECT count(*) FROM assignments WHERE project_id = %s",
        (clarify_env["project_id"],),
    ) == [(0,)]
    assert query(
        clarify_env["db_url"],
        "SELECT outcome FROM decisions WHERE event_id = %s",
        (event_id,),
    ) == [("clarify",)]
    assert query(
        clarify_env["db_url"],
        "SELECT status FROM messages WHERE id = %s",
        (message_id,),
    ) == [("completed",)]
    bots = query(
        clarify_env["db_url"],
        "SELECT content, status, agent_key, reply_to_message_id::text FROM messages "
        "WHERE conversation_id = %s AND role = 'bot'",
        (clarify_env["conversation_id"],),
    )
    assert len(bots) == 1
    assert bots[0] == (reply, "completed", "milo", message_id)
    cards = query(
        clarify_env["db_url"],
        "SELECT payload->>'outcome' FROM cards WHERE project_id = %s "
        "AND kind = 'decision'",
        (clarify_env["project_id"],),
    )
    assert cards == [("clarify",)]

    assert runtime.chat_calls, "clarify must stream a conversational reply"
    chat_prompt = runtime.chat_calls[0]["prompt"]
    assert "向用户提出 1–3 个具体澄清问题" in chat_prompt
    assert "Clarify exception" in chat_prompt
    instructions = runtime.chat_calls[0]["agent_ref"]["instructions"]
    assert "澄清规则" in instructions
    assert "assignee 设为目标执行 Agent" in instructions
    assert "验收规则" in instructions


def test_clarify_streaming_uses_default_reply_when_runtime_is_empty(
    clarify_env: dict[str, Any],
) -> None:
    from app.domain.inbox import DEFAULT_CLARIFY_REPLY
    from app.worker import tasks

    runtime: _ClarifyRuntime = clarify_env["runtime"]
    runtime.decision = MiloDecision(
        outcome="clarify", reason="太含糊", confidence=0.85, reply=None
    )
    runtime.chat_content = ""
    event_id, message_id = clarify_env["send"]("做点东西")
    assert str(tasks.process_inbox(None, event_id)).endswith("processed:clarify")
    bots = query(
        clarify_env["db_url"],
        "SELECT content, status FROM messages WHERE conversation_id = %s "
        "AND role = 'bot'",
        (clarify_env["conversation_id"],),
    )
    assert bots == [(DEFAULT_CLARIFY_REPLY, "completed")]
    assert query(
        clarify_env["db_url"],
        "SELECT status FROM messages WHERE id = %s",
        (message_id,),
    ) == [("completed",)]


def test_resolve_chat_reply_clarify_fallback_and_precedence() -> None:
    from app.domain.inbox import DEFAULT_CLARIFY_REPLY, _resolve_chat_reply

    assert _resolve_chat_reply(explicit=True, outcome="clarify", reply=None) == (
        DEFAULT_CLARIFY_REPLY
    )
    assert _resolve_chat_reply(explicit=True, outcome="clarify", reply=" 请说明范围 ") == (
        "请说明范围"
    )
    assert _resolve_chat_reply(explicit=False, outcome="clarify", reply=None) is None


def test_clarify_decision_feedback_override_is_allowed(
    clarify_env: dict[str, Any],
) -> None:
    from app.core.db import get_session_factory
    from app.domain.feedback import create_decision_feedback
    from app.domain.models import Project
    from app.worker import tasks

    runtime: _ClarifyRuntime = clarify_env["runtime"]
    runtime.chat_content = "请先说明目标和功能范围。"
    event_id, _message_id = clarify_env["send"]("帮我做点东西")
    assert str(tasks.process_inbox(None, event_id)).endswith("processed:clarify")
    decision_id = query(
        clarify_env["db_url"],
        "SELECT id::text FROM decisions WHERE event_id = %s",
        (event_id,),
    )[0][0]

    session = get_session_factory()()
    try:
        project = session.get(Project, uuid.UUID(clarify_env["project_id"]))
        assert project is not None
        feedback = create_decision_feedback(
            session,
            project,
            decision_id,
            verdict="override",
            correction={"outcome": "clarify"},
            note="人工纠偏为 clarify",
        )
        assert feedback.target_type == "decision"
        assert feedback.correction == {"outcome": "clarify"}
        session.commit()
    finally:
        session.close()
    assert query(
        clarify_env["db_url"],
        "SELECT correction->>'outcome' FROM feedback WHERE target_id = %s",
        (decision_id,),
    ) == [("clarify",)]


def test_milo_create_issue_with_agent_assignee_dispatches_and_runs(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime.milo_tools import (
        MiloToolContext,
        reset_milo_context,
        set_milo_context,
    )
    from app.agent_runtime.milo_tools import create_issue as milo_create_issue
    from app.core.db import get_session_factory
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks

    owner_hash = "owner_hash_w9_issue"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        project = create_project(
            session,
            owner_hash,
            name="Issue 项目",
            description="",
            priority="P1",
            tags=[],
        )
        session.commit()
        project_id = project.id
    finally:
        session.close()

    queued_inbox: list[str] = []
    queued_attempts: list[dict[str, Any]] = []

    def _enqueue_inbox(*, inbox_event_id: str) -> int:
        queued_inbox.append(inbox_event_id)
        return len(queued_inbox)

    def _enqueue_attempt(
        ticket_id: str, assignment_id: str | None = None, **_kwargs: Any
    ) -> int:
        queued_attempts.append(
            {"ticket_id": ticket_id, "assignment_id": assignment_id}
        )
        return len(queued_attempts)

    monkeypatch.setattr(tasks, "enqueue_process_inbox", _enqueue_inbox)
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", _enqueue_attempt)
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("issue Fast Path must not invoke LLM")
        ),
    )

    token = set_milo_context(
        MiloToolContext(owner_token_hash=owner_hash, project_id=str(project_id))
    )
    try:
        created = milo_create_issue(
            project_id=str(project_id), title="实现首页", assignee="nova"
        )
        assert created["ok"] is True
        assert created["dispatched"] is True
        issue_id = created["issue_id"]
        assert len(queued_inbox) == 1

        unassigned = milo_create_issue(
            project_id=str(project_id), title="暂不派发"
        )
        assert unassigned["ok"] is True
        assert unassigned["dispatched"] is False
        assert len(queued_inbox) == 1
        assert query(
            migrated_db,
            "SELECT count(*) FROM inbox_events WHERE source_id = %s",
            (unassigned["issue_id"],),
        ) == [(0,)]
    finally:
        reset_milo_context(token)

    event_id = queued_inbox[0]
    assert query(
        migrated_db,
        "SELECT source, source_id FROM inbox_events WHERE id = %s",
        (event_id,),
    ) == [("issue", issue_id)]
    out = tasks.process_inbox(None, event_id)
    assert str(out).endswith("processed:issue")
    assert len(queued_attempts) == 1
    assert query(
        migrated_db,
        "SELECT status, assignee_type FROM issues WHERE id = %s",
        (issue_id,),
    ) == [("in_progress", "agent")]
    ticket_rows = query(
        migrated_db,
        "SELECT id::text, issue_id::text, stage FROM tickets WHERE issue_id = %s",
        (issue_id,),
    )
    assert len(ticket_rows) == 1
    assert ticket_rows[0][1] == issue_id
    assert ticket_rows[0][2] == "queued"
    assert query(
        migrated_db,
        "SELECT worker, status FROM assignments WHERE ticket_id = %s",
        (ticket_rows[0][0],),
    ) == [("nova", "queued")]


def test_issue_status_falls_back_to_todo_after_failed_ticket_and_patch_done(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.db import get_session_factory
    from app.domain.issues import sync_issue_status_for_ticket
    from app.domain.models import Assignment, Issue, Project, Ticket
    from app.domain.tickets import fail_attempt, mark_attempt_done
    from app.worker import tasks as worker_tasks

    db_url = provider_configured
    queued: list[str] = []

    def _record(*, inbox_event_id: str) -> int:
        queued.append(inbox_event_id)
        return len(queued)

    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", _record)
    monkeypatch.setattr(
        worker_tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1
    )

    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project_api(
            client, headers, db_url, name="生命周期项目"
        )
        project_id = project["id"]

        failed_issue = client.post(
            f"/api/projects/{project_id}/issues",
            headers=headers,
            json={
                "title": "会失败的工单",
                "assignee_type": "agent",
                "assignee_agent_id": agents["nova"],
            },
        )
        assert failed_issue.status_code == 201, failed_issue.text
        failed_issue_id = failed_issue.json()["id"]
        assert queued
        failed_event_id = queued[-1]
        assert str(worker_tasks.process_inbox(None, failed_event_id)).endswith(
            "processed:issue"
        )
        detail = client.get(f"/api/issues/{failed_issue_id}", headers=headers).json()
        assert detail["status"] == "in_progress"
        ticket_id = detail["active_ticket_id"]
        assert ticket_id is not None

        session = get_session_factory()()
        try:
            ticket = session.get(Ticket, uuid.UUID(ticket_id))
            assert ticket is not None
            assignment = (
                session.query(Assignment).filter_by(ticket_id=ticket.id).one()
            )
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
        detail = client.get(f"/api/issues/{failed_issue_id}", headers=headers).json()
        assert detail["status"] == "todo"
        assert detail["completed_at"] is None
        assert detail["tickets"][0]["stage"] == "failed"
        events = query(
            db_url,
            "SELECT payload->'changed_fields' FROM project_events "
            "WHERE project_id = %s AND type = 'issue.updated' AND issue_id = %s "
            "ORDER BY seq ASC",
            (project_id, failed_issue_id),
        )
        assert ["status"] in [row[0] for row in events]

        # Delivered ticket moves the Issue to in_review; failed tickets do not
        # downgrade in_review or done.
        review_issue = client.post(
            f"/api/projects/{project_id}/issues",
            headers=headers,
            json={
                "title": "会交付的工单",
                "assignee_type": "agent",
                "assignee_agent_id": agents["nova"],
            },
        ).json()
        review_event_id = queued[-1]
        assert str(worker_tasks.process_inbox(None, review_event_id)).endswith(
            "processed:issue"
        )
        review_detail = client.get(
            f"/api/issues/{review_issue['id']}", headers=headers
        ).json()
        review_ticket_id = review_detail["active_ticket_id"]
        assert review_ticket_id is not None
        session = get_session_factory()()
        try:
            ticket = session.get(Ticket, uuid.UUID(review_ticket_id))
            assert ticket is not None
            assignment = (
                session.query(Assignment).filter_by(ticket_id=ticket.id).one()
            )
            mark_attempt_done(session, ticket=ticket, assignment=assignment)
            session.commit()
        finally:
            session.close()
        in_review = client.get(
            f"/api/issues/{review_issue['id']}", headers=headers
        ).json()
        assert in_review["status"] == "in_review"

        session = get_session_factory()()
        try:
            issue = session.get(Issue, uuid.UUID(review_issue["id"]))
            project_row = session.get(Project, uuid.UUID(project_id))
            assert issue is not None and project_row is not None
            failed_ticket = Ticket(
                project_id=project_row.id,
                issue_id=issue.id,
                source_type="issue",
                stage="failed",
                outcome="failed",
            )
            session.add(failed_ticket)
            session.flush()
            sync_issue_status_for_ticket(session, failed_ticket)
            assert issue.status == "in_review"
            session.rollback()
        finally:
            session.close()

        # Owner explicit acceptance is the only path to done.
        done = client.patch(
            f"/api/issues/{review_issue['id']}",
            headers=headers,
            json={"status": "done"},
        )
        assert done.status_code == 200, done.text
        assert done.json()["status"] == "done"
        assert done.json()["completed_at"] is not None
        done_events = query(
            db_url,
            "SELECT payload->>'summary', payload->'changed_fields' FROM project_events "
            "WHERE project_id = %s AND type = 'issue.updated' AND issue_id = %s "
            "ORDER BY seq ASC",
            (project_id, review_issue["id"]),
        )
        assert any(row[1] == ["status"] for row in done_events)

        session = get_session_factory()()
        try:
            issue = session.get(Issue, uuid.UUID(review_issue["id"]))
            assert issue is not None
            late_failed = Ticket(
                project_id=uuid.UUID(project_id),
                issue_id=issue.id,
                source_type="issue",
                stage="failed",
                outcome="failed",
            )
            session.add(late_failed)
            session.flush()
            sync_issue_status_for_ticket(session, late_failed)
            assert issue.status == "done"
            session.rollback()
        finally:
            session.close()


def test_issue_list_dag_fields_and_blocked_refresh(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", lambda **_: 1)
    with TestClient(create_app()) as client:
        _, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        project, agents = create_project_api(
            client, headers, db_url, name="DAG 项目"
        )
        project_id = project["id"]
        first = client.post(
            f"/api/projects/{project_id}/issues",
            headers=headers,
            json={"title": "前置任务"},
        ).json()
        second = client.post(
            f"/api/projects/{project_id}/issues",
            headers=headers,
            json={
                "title": "依赖任务",
                "assignee_type": "agent",
                "assignee_agent_id": agents["nova"],
                "depends_on": [first["id"]],
            },
        ).json()
        assert second["blocked"] is True

        dag = client.get(
            f"/api/projects/{project_id}/issues",
            headers=headers,
            params={"view": "dag"},
        )
        assert dag.status_code == 200, dag.text
        body = dag.json()
        assert body["layers"] == [[first["id"]], [second["id"]]]
        assert body["edges"] == [
            {"issue_id": second["id"], "depends_on_issue_id": first["id"]}
        ]
        by_id = {item["id"]: item for item in body["items"]}
        for issue_id in (first["id"], second["id"]):
            item = by_id[issue_id]
            assert {
                "status",
                "blocked",
                "assignee_type",
                "assignee_agent_id",
            } <= set(item)
        assert by_id[second["id"]]["blocked"] is True
        assert by_id[second["id"]]["assignee_type"] == "agent"
        assert by_id[second["id"]]["assignee_agent_id"] == agents["nova"]

        board = client.get(
            f"/api/projects/{project_id}/issues", headers=headers
        ).json()
        assert {
            "status",
            "blocked",
            "assignee_type",
            "assignee_agent_id",
        } <= set(board["items"][0])

        # Completing the dependency refreshes the derived blocked flag.
        assert (
            client.patch(
                f"/api/issues/{first['id']}",
                headers=headers,
                json={"status": "done"},
            ).status_code
            == 200
        )
        refreshed = client.get(
            f"/api/projects/{project_id}/issues",
            headers=headers,
            params={"view": "dag"},
        ).json()
        refreshed_by_id = {item["id"]: item for item in refreshed["items"]}
        assert refreshed_by_id[second["id"]]["blocked"] is False
        assert refreshed_by_id[second["id"]]["blocked_by"] == []
