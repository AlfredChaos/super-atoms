# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
"""W5-C Milo real LLM conversation, system tools, streaming and fallbacks.

All LLM traffic goes to the loopback MockLLMServer; no real provider calls.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from app.agent_runtime.prompts import MiloDecision


def _runtime_support_module() -> Any:
    import sys
    from pathlib import Path

    support = Path(__file__).resolve().parent / "agent_runtime"
    if str(support) not in sys.path:
        sys.path.insert(0, str(support))
    import runtime_support

    return runtime_support


def _decision_json(
    outcome: str = "ignore", reason: str = "test", confidence: float = 0.95
) -> str:
    return MiloDecision(outcome=outcome, reason=reason, confidence=confidence).model_dump_json()


def _out(value: Any) -> str:
    text = str(value)
    parts = text.split(":", 2)
    return parts[2] if len(parts) == 3 else text


@pytest.fixture
def w5_env(migrated_db: str, monkeypatch: pytest.MonkeyPatch):
    support = _runtime_support_module()
    server = support.MockLLMServer().start()
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", "sk-test-w5-provider-secret-1234567890")
    monkeypatch.setenv("SYSTEM_LLM_API_KEY_REF", "SYSTEM_LLM_API_KEY")
    from app.agent_runtime import dispatch
    from app.agent_runtime.agno_db import reset_agno_db
    from app.core.config import reset_settings_cache
    from app.core.db import get_session_factory
    from app.domain.workspace import create_project, ensure_owner

    reset_settings_cache()
    reset_agno_db()
    dispatch.reset_default_runtime()
    owner_hash = "owner_hash_w5"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        support.configure_system_provider(session, base_url=server.base_url)
        project = create_project(
            session,
            owner_hash,
            name="W5 项目",
            description="",
            priority="P1",
            tags=[],
        )
        session.commit()
        project_id = project.id
    finally:
        session.close()

    from app.worker import tasks

    queued: list[dict[str, Any]] = []
    auto_names: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tasks, "enqueue_run_ticket_attempt", lambda **kwargs: queued.append(kwargs) or 1
    )
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **kwargs: 1)
    monkeypatch.setattr(
        tasks, "enqueue_auto_name", lambda **kwargs: auto_names.append(kwargs) or 1
    )
    try:
        yield {
            "server": server,
            "state": server.state,
            "project_id": project_id,
            "owner_hash": owner_hash,
            "queued": queued,
            "auto_names": auto_names,
        }
    finally:
        server.stop()
        dispatch.reset_default_runtime()
        reset_agno_db()
        reset_settings_cache()


def _create_conversation(project_id: uuid.UUID) -> uuid.UUID:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Project

    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        conversation = create_conversation(session, project, title="主聊天")
        session.commit()
        return conversation.id
    finally:
        session.close()


def _send_message(
    project_id: uuid.UUID, conversation_id: uuid.UUID, content: str
) -> tuple[str, str]:
    from app.core.db import get_session_factory
    from app.domain.messages import enqueue_message
    from app.domain.models import Conversation

    session = get_session_factory()()
    try:
        conversation = session.get(Conversation, conversation_id)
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


def _rows(sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        conn = session.connection()
        result = conn.exec_driver_sql(sql, params) if params else conn.exec_driver_sql(sql)
        return [tuple(row) for row in result.all()]
    finally:
        session.close()


def _scalar(sql: str, params: tuple[Any, ...] = ()) -> Any:
    rows = _rows(sql, params)
    return rows[0][0] if rows else None


def _events(project_id: uuid.UUID) -> list[tuple[int, str, dict[str, Any]]]:
    from sqlalchemy import select

    from app.core.db import get_session_factory
    from app.domain.models import ProjectEvent

    session = get_session_factory()()
    try:
        rows = session.scalars(
            select(ProjectEvent)
            .where(ProjectEvent.project_id == project_id)
            .order_by(ProjectEvent.seq.asc())
        ).all()
        return [(int(row.seq), row.type, row.payload or {}) for row in rows]
    finally:
        session.close()


def _bot_rows(conversation_id: uuid.UUID) -> list[tuple[Any, ...]]:
    return _rows(
        "SELECT id::text, content, status, error, reply_to_message_id::text "
        "FROM messages WHERE conversation_id = %s AND role = 'bot' ORDER BY created_at, id",
        (conversation_id,),
    )


def test_chitchat_streams_llm_reply_with_created_delta_updated(w5_env) -> None:
    from app.domain.inbox import DEFAULT_SMALL_TALK_REPLY
    from app.worker import tasks

    state = w5_env["state"]
    state.reply_text = _decision_json("ignore", "greeting", 0.95)
    chat_reply = (
        "你好呀！我是 Milo，你的项目管家。可以陪你聊项目，也能帮你创建项目、"
        "拆 Issue、建立依赖 DAG，或者把做页面的请求交给 Nova 团队。"
    )
    state.chat_reply_text = chat_reply
    project_id = w5_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "你好，你能做什么？")

    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"

    bots = _bot_rows(conversation_id)
    assert len(bots) == 1
    bot_id, content, status, error, reply_to = bots[0]
    assert content == chat_reply != DEFAULT_SMALL_TALK_REPLY
    assert status == "completed" and error is None and reply_to == message_id
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "completed"

    # Triage had no tools; the conversational run exposed Milo's system tools.
    assert state.requests
    assert any(not request["tool_names"] for request in state.requests)
    assert any(
        {"create_project", "create_issue", "add_issue_dependency", "list_projects", "list_issues"}
        <= set(request["tool_names"])
        for request in state.requests
    )

    events = _events(project_id)
    message_events = [
        (seq, typ, payload)
        for seq, typ, payload in events
        if typ in {"message.created", "message.delta", "message.updated"}
        and (payload.get("message", {}).get("id") == bot_id or payload.get("message_id") == bot_id)
    ]
    assert message_events, events
    created_seq, created_type, created_payload = message_events[0]
    assert created_type == "message.created"
    assert created_payload["message"]["status"] == "processing"
    assert created_payload["message"]["content"] == ""
    delta_events = [item for item in message_events if item[1] == "message.delta"]
    assert len(delta_events) >= 2
    accumulated = ""
    for seq, _typ, payload in delta_events:
        assert created_seq < seq
        assert set(payload) == {"message_id", "conversation_id", "delta"}
        assert payload["message_id"] == bot_id
        assert payload["conversation_id"] == str(conversation_id)
        accumulated += payload["delta"]
    assert accumulated == chat_reply
    updated_events = [item for item in message_events if item[1] == "message.updated"]
    assert updated_events
    updated_seq, _ut, updated_payload = updated_events[-1]
    assert updated_seq > delta_events[-1][0]
    assert updated_payload["message"]["status"] == "completed"
    assert updated_payload["message"]["content"] == accumulated
    assert updated_payload["message"]["error"] is None

    status_events = [
        (seq, payload.get("status"))
        for seq, typ, payload in events
        if typ == "bot.status" and payload.get("agent_key") == "milo"
    ]
    statuses = [status for _seq, status in status_events]
    assert statuses[:2] == ["thinking", "working"]
    assert "done" in statuses
    done_seq = max(seq for seq, status in status_events if status == "done")
    assert done_seq > updated_seq
    assert all(
        seq < done_seq for seq, _status in status_events if _status in {"thinking", "working"}
    ) or statuses[-1] == "done"

    # Duplicate processing must not duplicate the streaming message or deltas.
    before_events = len(_events(project_id))
    delta_count = len(delta_events)
    assert _out(tasks.process_inbox(None, event_id)) == "idempotent"
    assert len(_events(project_id)) == before_events
    assert len(_bot_rows(conversation_id)) == 1
    assert (
        _scalar(
            "SELECT count(*) FROM project_events WHERE project_id = %s AND type = 'message.delta'",
            (project_id,),
        )
        == delta_count
    )


def test_accept_path_regression_with_streaming_reply(w5_env) -> None:
    from app.worker import tasks

    state = w5_env["state"]
    state.reply_text = _decision_json("accept", "delivery request", 0.95)
    chat_reply = "收到！我这就让 Nova 开始搭建这个页面，完成后会把预览放在这里。"
    state.chat_reply_text = chat_reply
    project_id = w5_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "做一个待办清单网页")

    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"
    tickets = _rows("SELECT id::text, stage FROM tickets WHERE project_id = %s", (project_id,))
    assert len(tickets) == 1 and tickets[0][1] == "queued"
    assert (
        _scalar(
            "SELECT count(*) FROM assignments WHERE ticket_id = %s AND status = 'queued'",
            (tickets[0][0],),
        )
        == 1
    )
    assert w5_env["queued"], "run_ticket_attempt should be enqueued for accept"
    issues = _rows("SELECT key, title, status FROM issues WHERE project_id = %s", (project_id,))
    assert len(issues) == 1 and issues[0][1] == "做一个待办清单网页"
    bots = _bot_rows(conversation_id)
    assert len(bots) == 1
    assert bots[0][1] == chat_reply and bots[0][2] == "completed"
    assert bots[0][4] == message_id
    types = [typ for _seq, typ, _payload in _events(project_id)]
    for expected in (
        "decision.created",
        "ticket.created",
        "assignment.created",
        "message.created",
        "message.delta",
        "message.updated",
        "issue.created",
    ):
        assert expected in types


def test_milo_chat_llm_failure_is_honest_and_retryable(w5_env) -> None:
    from app.domain.inbox import MILO_UNAVAILABLE_REPLY
    from app.worker import tasks

    state = w5_env["state"]
    state.reply_text = _decision_json("ignore", "chitchat", 0.9)
    state.chat_fail_status = 500
    state.chat_fail_message = "upstream exploded sk-secret-1234567890"
    project_id = w5_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "随便聊聊")

    assert _out(tasks.process_inbox(None, event_id)) == "failed"
    bots = _bot_rows(conversation_id)
    assert len(bots) == 1
    bot_id, content, status, error, _reply = bots[0]
    assert content == MILO_UNAVAILABLE_REPLY
    assert status == "failed"
    assert isinstance(error, dict) and error.get("code")
    assert "sk-secret" not in json.dumps(error)
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "failed"
    assert _scalar("SELECT status FROM inbox_events WHERE id = %s", (event_id,)) == "failed"
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE project_id = %s AND kind = 'system_problem'",
            (project_id,),
        )
        == 1
    )

    events = _events(project_id)
    assert "sk-secret" not in json.dumps(events, default=str)
    bot_events = [
        (seq, typ, payload)
        for seq, typ, payload in events
        if typ in {"message.created", "message.delta", "message.updated"}
        and (payload.get("message", {}).get("id") == bot_id or payload.get("message_id") == bot_id)
    ]
    assert bot_events[0][1] == "message.created"
    assert bot_events[0][2]["message"]["status"] == "processing"
    assert bot_events[-1][1] == "message.updated"
    assert bot_events[-1][2]["message"]["status"] == "failed"
    assert bot_events[-1][2]["message"]["error"]["code"]
    blocked = [
        seq
        for seq, typ, payload in events
        if typ == "bot.status" and payload.get("agent_key") == "milo"
        and payload.get("status") == "blocked"
    ]
    assert blocked and max(blocked) > bot_events[-1][0]


def test_milo_triage_failure_records_failed_reply_without_leaking(w5_env) -> None:
    from app.domain.inbox import MILO_UNAVAILABLE_REPLY
    from app.worker import tasks

    state = w5_env["state"]
    state.reply_text = "this is not valid JSON"
    project_id = w5_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(project_id, conversation_id, "会失败")

    assert _out(tasks.process_inbox(None, event_id)) == "failed"
    bots = _bot_rows(conversation_id)
    assert len(bots) == 1
    _bot_id, content, status, error, _reply = bots[0]
    assert content == MILO_UNAVAILABLE_REPLY and status == "failed"
    assert isinstance(error, dict)
    assert error.get("code") in {"invalid_decision", "structured_output_invalid"}
    events = _events(project_id)
    assert any(
        typ == "bot.status" and payload.get("agent_key") == "milo"
        and payload.get("status") == "blocked"
        for _seq, typ, payload in events
    )


def test_pure_tool_conversation_enqueues_auto_name_after_milo_reply(w5_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Project
    from app.worker import tasks

    state = w5_env["state"]
    project_id = w5_env["project_id"]
    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        conversation = create_conversation(session, project)
        session.commit()
        conversation_id = conversation.id
    finally:
        session.close()
    assert (
        _scalar("SELECT title FROM conversations WHERE id = %s", (conversation_id,))
        == "新会话"
    )
    state.reply_text = _decision_json("ignore", "project management", 0.95)
    state.tool_calls = [{"name": "list_projects", "arguments": {}}]
    state.chat_reply_text = "你现在有 1 个项目。"
    event_id, _msg = _send_message(project_id, conversation_id, "看看现在有哪些项目")

    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"
    assert w5_env["auto_names"] == [
        {"project_id": str(project_id), "conversation_id": str(conversation_id)}
    ]
    assert (
        _scalar(
            "SELECT count(*) FROM versions WHERE conversation_id = %s",
            (conversation_id,),
        )
        == 0
    )


def test_manually_titled_conversation_is_not_enqueued_for_auto_name(w5_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Project
    from app.worker import tasks

    state = w5_env["state"]
    project_id = w5_env["project_id"]
    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        conversation = create_conversation(session, project, title="我手动改的标题")
        session.commit()
        conversation_id = conversation.id
    finally:
        session.close()
    state.reply_text = _decision_json("ignore", "project management", 0.95)
    state.tool_calls = [{"name": "list_projects", "arguments": {}}]
    state.chat_reply_text = "你现在有 1 个项目。"
    event_id, _msg = _send_message(project_id, conversation_id, "看看现在有哪些项目")

    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"
    assert w5_env["auto_names"] == []
    assert (
        _scalar("SELECT title FROM conversations WHERE id = %s", (conversation_id,))
        == "我手动改的标题"
    )


def test_milo_tool_calls_persist_as_run_steps_for_chat_refresh(w5_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Project
    from app.domain.overview import run_steps_snapshot
    from app.worker import tasks

    state = w5_env["state"]
    project_id = w5_env["project_id"]
    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        conversation = create_conversation(session, project, title="主聊天")
        session.commit()
        conversation_id = conversation.id
    finally:
        session.close()
    state.reply_text = _decision_json("ignore", "project management", 0.95)
    state.tool_calls = [
        {"name": "create_project", "arguments": {"name": "咖啡预约", "description": "预约页"}}
    ]
    state.chat_reply_text = "已经为你创建项目「咖啡预约」。"
    event_id, _msg = _send_message(project_id, conversation_id, "帮我创建项目咖啡预约")

    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"
    step_events = _rows(
        "SELECT payload FROM project_events WHERE project_id = %s AND type = 'run.step' "
        "AND conversation_id = %s ORDER BY seq",
        (project_id, conversation_id),
    )
    payloads = [row[0] for row in step_events]
    assert ("调用工具 create_project", "working") in [
        (item.get("title"), item.get("status")) for item in payloads
    ]
    assert ("完成工具 create_project", "done") in [
        (item.get("title"), item.get("status")) for item in payloads
    ]
    assert all(item.get("agent_key") == "milo" for item in payloads)
    assert all(item.get("ticket_id") is None for item in payloads)

    session = get_session_factory()()
    try:
        steps = run_steps_snapshot(
            session, project_id=project_id, conversation_id=conversation_id
        )
    finally:
        session.close()
    matched = [step for step in steps if step["title"] == "完成工具 create_project"]
    assert matched, steps
    assert matched[0]["status"] == "done"
    assert matched[0]["agent_key"] == "milo"
    assert matched[0]["ticket_id"] is None


def test_milo_system_tools_create_project_issues_and_dependency_dag(w5_env) -> None:
    from app.worker import tasks

    state = w5_env["state"]
    project_id = w5_env["project_id"]
    owner_hash = w5_env["owner_hash"]
    state.reply_text = _decision_json("ignore", "project management", 0.95)
    conversation_id = _create_conversation(project_id)

    # Turn 1: create_project via the model tool call.
    state.chat_reply_text = "已经为你创建项目「咖啡预约」（key P01），默认分支 main。"
    state.tool_calls = [
        {
            "name": "create_project",
            "arguments": {"name": "咖啡预约", "description": "门店预约落地页"},
        }
    ]
    event_id, _msg = _send_message(project_id, conversation_id, "帮我创建一个项目叫咖啡预约")
    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"
    projects = _rows(
        "SELECT id::text, key, name, description, default_branch, is_default "
        "FROM projects WHERE owner_token_hash = %s ORDER BY created_at",
        (owner_hash,),
    )
    created = next(row for row in projects if row[2] == "咖啡预约")
    new_project_id, new_key, _name, new_desc, branch, is_default = created
    assert new_key.startswith("P")
    assert new_desc == "门店预约落地页"
    assert branch == "main" and is_default is False
    assert any(
        typ == "project.updated" and payload.get("project_id") == new_project_id
        for _seq, typ, payload in _events(uuid.UUID(new_project_id))
    )
    assert any(
        row[0] == "create_project" and row[1] is True and "咖啡预约" in (row[2] or "")
        for row in _rows(
            "SELECT tool_name, ok, arguments_summary FROM tool_calls WHERE project_id = %s",
            (project_id,),
        )
    )

    # Turn 2: create two Issues in the current project.
    state.tool_calls = [
        {
            "name": "create_issue",
            "arguments": {
                "project_id": str(project_id),
                "title": "设计页面结构",
                "description": "菜单与预约表单布局",
                "priority": "high",
            },
        },
        {
            "name": "create_issue",
            "arguments": {
                "project_id": str(project_id),
                "title": "实现表单交互",
                "description": "提交与校验",
                "priority": "low",
                "stage": "in_progress",
            },
        },
    ]
    state.chat_reply_text = "已经拆成两个 Issue：设计页面结构、实现表单交互。"
    event2, _msg2 = _send_message(project_id, conversation_id, "把需求拆成两个 Issue")
    assert _out(tasks.process_inbox(None, event2)) == "processed:ignore"
    issues = _rows(
        "SELECT id::text, key, title, status, priority FROM issues "
        "WHERE project_id = %s ORDER BY number",
        (project_id,),
    )
    assert len(issues) == 2
    issue1_id, key1, title1, status1, priority1 = issues[0]
    issue2_id, key2, title2, status2, priority2 = issues[1]
    assert title1 == "设计页面结构" and priority1 == "high" and status1 == "todo"
    assert title2 == "实现表单交互" and priority2 == "low" and status2 == "in_progress"
    assert key1.endswith("-1") and key2.endswith("-2")
    issue_events = [
        payload for _seq, typ, payload in _events(project_id) if typ == "issue.created"
    ]
    assert {payload["issue"]["id"] for payload in issue_events} >= {issue1_id, issue2_id}

    # Turn 3: add a valid dependency edge.
    state.tool_calls = [
        {
            "name": "add_issue_dependency",
            "arguments": {"issue_id": issue2_id, "depends_on_issue_id": issue1_id},
        }
    ]
    state.chat_reply_text = "已添加依赖：实现表单交互 依赖 设计页面结构。"
    event3, _msg3 = _send_message(project_id, conversation_id, "第二个 Issue 依赖第一个")
    assert _out(tasks.process_inbox(None, event3)) == "processed:ignore"
    deps = _rows(
        "SELECT issue_id::text, depends_on_issue_id::text FROM issue_dependencies "
        "WHERE issue_id = %s",
        (issue2_id,),
    )
    assert deps == [(issue2_id, issue1_id)]
    dep_events = [
        payload
        for _seq, typ, payload in _events(project_id)
        if typ == "issue.dependencies.updated" and payload.get("issue_id") == issue2_id
    ]
    assert dep_events and issue1_id in dep_events[-1]["depends_on"]

    # Turn 4: cyclic dependency is rejected by the existing DFS validation.
    state.tool_calls = [
        {
            "name": "add_issue_dependency",
            "arguments": {"issue_id": issue1_id, "depends_on_issue_id": issue2_id},
        }
    ]
    state.chat_reply_text = "抱歉，这个依赖会形成循环，所以我没有添加。"
    event4, _msg4 = _send_message(project_id, conversation_id, "让第一个依赖第二个")
    assert _out(tasks.process_inbox(None, event4)) == "processed:ignore"
    assert (
        _scalar("SELECT count(*) FROM issue_dependencies WHERE issue_id = %s", (issue1_id,))
        == 0
    )
    assert (
        _scalar("SELECT count(*) FROM issue_dependencies WHERE issue_id = %s", (issue2_id,))
        == 1
    )
    tool_rows = _rows(
        "SELECT tool_name, ok, error_summary, result_summary FROM tool_calls "
        "WHERE project_id = %s AND tool_name = 'add_issue_dependency' ORDER BY created_at",
        (project_id,),
    )
    assert len(tool_rows) == 2
    assert tool_rows[0][1] is True
    assert tool_rows[1][1] is False
    assert "issue_dependency_cycle" in json.dumps(tool_rows[1][2] or tool_rows[1][3])
    bots = _bot_rows(conversation_id)
    assert bots[-1][1] == state.chat_reply_text and bots[-1][2] == "completed"

    # Turn 5: read tools ground the answer.
    state.tool_calls = [
        {"name": "list_projects", "arguments": {}},
        {"name": "list_issues", "arguments": {"project_id": str(project_id)}},
    ]
    state.chat_reply_text = "你现在有 2 个项目，当前项目有 2 个 Issue。"
    event5, _msg5 = _send_message(project_id, conversation_id, "看看现在有哪些项目和 Issue")
    assert _out(tasks.process_inbox(None, event5)) == "processed:ignore"
    read_tools = _rows(
        "SELECT tool_name FROM tool_calls WHERE project_id = %s AND ok = true",
        (project_id,),
    )
    names = [row[0] for row in read_tools]
    assert "list_projects" in names and "list_issues" in names


def test_milo_tools_respect_owner_scope(migrated_db: str) -> None:
    from app.agent_runtime.milo_tools import (
        MiloToolContext,
        add_issue_dependency,
        create_issue,
        list_projects,
        reset_milo_context,
        set_milo_context,
    )
    from app.core.db import get_session_factory
    from app.domain.issues import create_issue as domain_create_issue
    from app.domain.workspace import create_project, ensure_owner

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_a")
        ensure_owner(session, "owner_hash_b")
        project_a = create_project(
            session, "owner_hash_a", name="A 项目", description="", priority="P1", tags=[]
        )
        project_b = create_project(
            session, "owner_hash_b", name="B 项目", description="", priority="P1", tags=[]
        )
        issue_b, _ = domain_create_issue(
            session, project_b, title="别人的任务", auto_dispatch=False
        )
        project_a_id = project_a.id
        project_b_id = project_b.id
        issue_b_id = issue_b.id
        session.commit()
    finally:
        session.close()

    token = set_milo_context(
        MiloToolContext(owner_token_hash="owner_hash_a", project_id=str(project_a_id))
    )
    try:
        listed = list_projects()
        assert listed["ok"] is True
        ids = {item["id"] for item in listed["projects"]}
        assert str(project_a_id) in ids
        assert str(project_b_id) not in ids

        cross_issue = create_issue(project_id=str(project_b_id), title="越权创建")
        assert cross_issue["ok"] is False
        assert cross_issue["error"]["code"] == "project_not_found"

        created = create_issue(project_id=str(project_a_id), title="A 的任务")
        assert created["ok"] is True
        issue_a_id = created["issue_id"]

        cross_dep = add_issue_dependency(issue_a_id, str(issue_b_id))
        assert cross_dep["ok"] is False
        assert cross_dep["error"]["code"] == "issue_not_in_project"

        self_dep = add_issue_dependency(issue_a_id, issue_a_id)
        assert self_dep["ok"] is False
        assert self_dep["error"]["code"] == "issue_self_dependency"

        # Created edges must stay scoped to owner A / project A.
        assert (
            _scalar("SELECT count(*) FROM issue_dependencies WHERE issue_id = %s", (issue_a_id,))
            == 0
        )
    finally:
        reset_milo_context(token)
