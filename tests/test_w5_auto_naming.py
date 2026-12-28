# ruff: noqa: RUF001 - Chinese test fixtures keep their native punctuation.
"""W5-D tests: async project/conversation auto-naming (issue #59).

All LLM calls go through a deterministic in-process runtime double; no real
provider is ever contacted.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import pytest
from support import query

from app.agent_runtime.prompts import ProjectNaming
from app.agent_runtime.types import RunResult

OWNER_HASH = "owner_hash_w5"
USER_REQUEST = "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单"


def _naming_result(
    *,
    name: str = "山野咖啡官网",
    summary: str | None = "山野咖啡品牌官网，含菜单和到店预约。",
    title: str | None = "山野咖啡官网",
    status: str = "completed",
    content: Any = None,
    error: dict[str, Any] | None = None,
) -> RunResult:
    structured = None
    if status == "completed" and content is None:
        structured = ProjectNaming(
            project_name=name,
            project_summary=summary,
            conversation_title=title,
        )
    return RunResult(
        run_id="naming_run_1",
        session_id="naming_sess_1",
        user_id=OWNER_HASH,
        agent_key="milo",
        agent_definition_id=None,
        status=status,
        content=content,
        structured_output=structured,
        error=error,
    )


class NamingFakeRuntime:
    """Deterministic runtime double recording the naming call."""

    def __init__(
        self,
        result: RunResult | None = None,
        *,
        error: Exception | None = None,
        on_call: Any = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.result = result or _naming_result()
        self.error = error
        self.on_call = on_call

    def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
        self.calls.append({"agent_ref": agent_ref, "prompt": prompt, **kwargs})
        if self.on_call is not None:
            self.on_call()
        if self.error is not None:
            raise self.error
        return self.result


def _make_project(
    *,
    default: bool = False,
    project_name: str | None = None,
    description: str = "",
    title: str | None = None,
    with_conversation: bool = True,
    user_message: str | None = USER_REQUEST,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Message
    from app.domain.workspace import (
        create_project,
        ensure_default_project,
        ensure_owner,
    )

    session = get_session_factory()()
    try:
        ensure_owner(session, OWNER_HASH)
        if default:
            project = ensure_default_project(session, OWNER_HASH)
            if project_name is not None:
                project.name = project_name
            project.description = description
        else:
            project = create_project(
                session,
                OWNER_HASH,
                name=project_name,
                description=description,
                priority="P1",
                tags=[],
            )
        session.flush()
        conversation_id: uuid.UUID | None = None
        if with_conversation:
            conversation = create_conversation(session, project, title=title)
            conversation_id = conversation.id
            if user_message:
                session.add(
                    Message(
                        project_id=project.id,
                        conversation_id=conversation.id,
                        role="user",
                        status="completed",
                        queue_order=1,
                        content=user_message,
                    )
                )
        session.commit()
        return project.id, conversation_id
    finally:
        session.close()


def _project_row(db_url: str, project_id: uuid.UUID) -> tuple[Any, ...]:
    rows = query(
        db_url,
        "SELECT name, description, key, slug FROM projects WHERE id = %s",
        (str(project_id),),
    )
    return rows[0]


def _conversation_row(db_url: str, conversation_id: uuid.UUID) -> tuple[Any, ...]:
    rows = query(
        db_url,
        "SELECT title, thread_key FROM conversations WHERE id = %s",
        (str(conversation_id),),
    )
    return rows[0]


def _events(
    db_url: str, project_id: uuid.UUID, event_type: str | None = None
) -> list[tuple[str, dict]]:
    sql = "SELECT type, payload FROM project_events WHERE project_id = %s"
    params: list[Any] = [str(project_id)]
    if event_type is not None:
        sql += " AND type = %s"
        params.append(event_type)
    sql += " ORDER BY seq ASC"
    rows = query(db_url, sql, tuple(params))
    return [(row[0], row[1]) for row in rows]


def test_auto_name_replaces_default_placeholders_and_emits_events(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(default=True, title=None)
    assert conversation_id is not None
    assert _project_row(migrated_db, project_id)[0] == "未命名项目"
    assert _conversation_row(migrated_db, conversation_id)[0] == "新会话"
    events_before = {
        kind: len(_events(migrated_db, project_id, kind))
        for kind in ("project.updated", "conversation.updated")
    }

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    outcome = auto_name_project(str(project_id), str(conversation_id))
    assert outcome == "renamed"
    assert len(runtime.calls) == 1
    call = runtime.calls[0]
    assert call["agent_ref"] == {"project_id": str(project_id), "key": "milo"}
    assert call["output_schema"] is ProjectNaming
    assert call["use_json_mode"] is True
    assert USER_REQUEST in call["prompt"]

    name, description, key, slug = _project_row(migrated_db, project_id)
    assert name == "山野咖啡官网"
    assert description == "山野咖啡品牌官网，含菜单和到店预约。"
    assert key == "SA"
    assert slug is None

    title, thread_key = _conversation_row(migrated_db, conversation_id)
    assert title == "山野咖啡官网"
    assert thread_key == str(conversation_id)

    project_events = _events(migrated_db, project_id, "project.updated")
    conversation_events = _events(migrated_db, project_id, "conversation.updated")
    assert len(project_events) == events_before["project.updated"] + 1
    assert len(conversation_events) == events_before["conversation.updated"] + 1
    project_event = project_events[-1][1]
    assert project_event["name"] == "山野咖啡官网"
    assert project_event["description"] == "山野咖啡品牌官网，含菜单和到店预约。"
    conversation_event = conversation_events[-1][1]
    assert conversation_event["conversation"]["id"] == str(conversation_id)
    assert conversation_event["conversation"]["title"] == "山野咖啡官网"


def test_auto_name_replaces_numbered_placeholder_project_name(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(
        project_name=None, description="", title="新会话 2"
    )
    assert conversation_id is not None
    assert _project_row(migrated_db, project_id)[0] == "未命名项目 1"

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "renamed"
    assert _project_row(migrated_db, project_id)[0] == "山野咖啡官网"
    assert _conversation_row(migrated_db, conversation_id)[0] == "山野咖啡官网"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("", True),
        ("新会话", True),
        ("新会话 3", True),
        ("主聊天", True),
        ("菜单改版", False),
        ("主聊天改版", False),
    ],
)
def test_is_default_conversation_title(title: str, expected: bool) -> None:
    from app.worker.naming import is_default_conversation_title

    assert is_default_conversation_title(title) is expected


def test_auto_name_replaces_main_chat_default_title_and_reuses_it(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.conversations import ensure_main_conversation
    from app.domain.models import Project
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(
        default=True, title="主聊天", user_message=USER_REQUEST
    )
    assert conversation_id is not None
    assert _conversation_row(migrated_db, conversation_id)[0] == "主聊天"

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "renamed"
    assert _conversation_row(migrated_db, conversation_id)[0] == "山野咖啡官网"

    # Home messages still reuse the renamed main conversation (no duplicate 主聊天).
    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        reused, created = ensure_main_conversation(session, project)
        session.commit()
        assert created is False
        assert reused.id == conversation_id
    finally:
        session.close()
    rows = query(
        migrated_db,
        "SELECT COUNT(*) FROM conversations WHERE project_id = %s",
        (str(project_id),),
    )
    assert rows[0][0] == 1


def test_auto_name_never_overwrites_manual_names(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(
        project_name="春山烘焙",
        description="手工填写的项目简介",
        title="菜单改版",
    )
    assert conversation_id is not None

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "skipped"
    assert runtime.calls == []
    assert _project_row(migrated_db, project_id)[:2] == ("春山烘焙", "手工填写的项目简介")
    assert _conversation_row(migrated_db, conversation_id)[0] == "菜单改版"
    assert _events(migrated_db, project_id, "project.updated") == []
    assert _events(migrated_db, project_id, "conversation.updated") == []


def test_auto_name_preserves_long_manual_description(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    long_description = "用户手写的项目长描述。" * 400
    assert len(long_description) >= 4000
    long_description = long_description[:4000]
    project_id, conversation_id = _make_project(
        project_name=None,
        description=long_description,
        title="新会话",
    )
    assert conversation_id is not None

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "renamed"
    name, description, _key, _slug = _project_row(migrated_db, project_id)
    assert name == "山野咖啡官网"
    assert description == long_description
    assert _conversation_row(migrated_db, conversation_id)[0] == "山野咖啡官网"
    project_events = _events(migrated_db, project_id, "project.updated")
    assert project_events[-1][1]["description"] == long_description


def test_auto_name_only_touches_placeholder_fields(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(
        project_name="春山烘焙",
        description="手工填写的项目简介",
        title="新会话 2",
    )
    assert conversation_id is not None

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "renamed"
    assert _project_row(migrated_db, project_id)[:2] == ("春山烘焙", "手工填写的项目简介")
    assert _conversation_row(migrated_db, conversation_id)[0] == "山野咖啡官网"
    assert _events(migrated_db, project_id, "project.updated") == []
    assert len(_events(migrated_db, project_id, "conversation.updated")) == 1


@pytest.mark.parametrize("failure_mode", ["exception", "provider_error", "bad_json"])
def test_auto_name_failure_keeps_placeholders_and_logs_redacted(
    migrated_db: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure_mode: str,
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(default=True, title=None)
    assert conversation_id is not None

    secret = "sk-test-secret-1234567890"
    if failure_mode == "exception":
        runtime = NamingFakeRuntime(error=RuntimeError(f"upstream failed Bearer {secret}"))
    elif failure_mode == "provider_error":
        runtime = NamingFakeRuntime(
            _naming_result(
                status="error",
                error={
                    "code": "provider_missing",
                    "message": f"no provider token={secret}",
                },
            )
        )
    else:
        runtime = NamingFakeRuntime(_naming_result(content="not valid json"))
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    with caplog.at_level(logging.WARNING, logger="super_atoms.worker.naming"):
        outcome = auto_name_project(str(project_id), str(conversation_id))
    assert outcome == "failed"
    assert _project_row(migrated_db, project_id)[0] == "未命名项目"
    assert _project_row(migrated_db, project_id)[1] == ""
    assert _conversation_row(migrated_db, conversation_id)[0] == "新会话"
    assert _events(migrated_db, project_id, "project.updated") == []
    assert _events(migrated_db, project_id, "conversation.updated") == []
    records = [r for r in caplog.records if r.name == "super_atoms.worker.naming"]
    assert records
    assert all(r.levelno == logging.WARNING for r in records)
    assert secret not in caplog.text
    if failure_mode != "bad_json":
        assert "[redacted]" in caplog.text


def test_auto_name_is_idempotent_on_repeat_trigger(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(default=True, title=None)
    assert conversation_id is not None

    runtime = NamingFakeRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "renamed"
    assert auto_name_project(str(project_id), str(conversation_id)) == "skipped"
    assert len(runtime.calls) == 1
    assert len(_events(migrated_db, project_id, "project.updated")) == 1
    assert len(_events(migrated_db, project_id, "conversation.updated")) == 1


def test_auto_name_rechecks_placeholders_after_llm_call(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.models import Conversation, Project
    from app.worker.naming import auto_name_project

    project_id, conversation_id = _make_project(default=True, title="主聊天")
    assert conversation_id is not None

    def _manual_rename_during_llm() -> None:
        session = get_session_factory()()
        try:
            project = session.get(Project, project_id)
            conversation = session.get(Conversation, conversation_id)
            assert project is not None and conversation is not None
            project.name = "用户手动命名"
            project.description = "用户手写简介"
            conversation.title = "用户手动会话"
            session.commit()
        finally:
            session.close()

    runtime = NamingFakeRuntime(on_call=_manual_rename_during_llm)
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "unchanged"
    assert len(runtime.calls) == 1
    assert _project_row(migrated_db, project_id)[:2] == ("用户手动命名", "用户手写简介")
    assert _conversation_row(migrated_db, conversation_id)[0] == "用户手动会话"
    assert _events(migrated_db, project_id, "project.updated") == []
    assert _events(migrated_db, project_id, "conversation.updated") == []


def test_auto_name_clamps_generated_lengths(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker.naming import (
        MAX_CONVERSATION_TITLE_CHARS,
        MAX_PROJECT_NAME_CHARS,
        MAX_PROJECT_SUMMARY_CHARS,
        auto_name_project,
    )

    project_id, conversation_id = _make_project(default=True, title=None)
    assert conversation_id is not None

    runtime = NamingFakeRuntime(
        _naming_result(
            name="这是一个非常非常长的项目名称超过了三十个字符的限制需要被裁剪掉多余的部分",
            summary="这是一段非常长的项目简介" * 20,
            title="这是一个非常非常长的会话标题超过了二十个字符的限制",
        )
    )
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)

    assert auto_name_project(str(project_id), str(conversation_id)) == "renamed"
    name, description, _key, _slug = _project_row(migrated_db, project_id)
    title, _thread_key = _conversation_row(migrated_db, conversation_id)
    assert 0 < len(name) <= MAX_PROJECT_NAME_CHARS
    assert 0 < len(description) <= MAX_PROJECT_SUMMARY_CHARS
    assert 0 < len(title) <= MAX_CONVERSATION_TITLE_CHARS


def test_enqueue_auto_name_uses_per_target_queueing_lock(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks

    assert "auto_name" in tasks.app.tasks
    calls: list[tuple[str, str | None, dict[str, Any]]] = []

    def _fake_defer(
        task: Any,
        task_name: str,
        *,
        queueing_lock: str | None = None,
        **kwargs: Any,
    ) -> int:
        calls.append((task_name, queueing_lock, kwargs))
        return 7

    monkeypatch.setattr(tasks, "_defer", _fake_defer)
    assert tasks.enqueue_auto_name("p1", "c1") == 7
    assert tasks.enqueue_auto_name("p1", "c1") == 7
    assert tasks.enqueue_auto_name("p1") == 7
    assert calls == [
        ("auto_name", "auto_name:p1:c1", {"project_id": "p1", "conversation_id": "c1"}),
        ("auto_name", "auto_name:p1:c1", {"project_id": "p1", "conversation_id": "c1"}),
        ("auto_name", "auto_name:p1:project", {"project_id": "p1"}),
    ]


def test_first_draft_version_enqueues_auto_name(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import AgentDefinition, Assignment, Message, Ticket
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks
    from app.worker.attempt import run_ticket_attempt

    session = get_session_factory()()
    try:
        ensure_owner(session, OWNER_HASH)
        project = create_project(
            session,
            OWNER_HASH,
            name="未命名项目 1",
            description="",
            priority="P1",
            tags=[],
        )
        session.flush()
        conversation = create_conversation(session, project, title=None)
        message = Message(
            project_id=project.id,
            conversation_id=conversation.id,
            role="user",
            status="processing",
            queue_order=1,
            content=USER_REQUEST,
        )
        session.add(message)
        session.flush()
        nova = session.query(AgentDefinition).filter_by(project_id=project.id, key="nova").one()
        ticket = Ticket(
            project_id=project.id,
            source_type="chat",
            conversation_id=conversation.id,
            stage="queued",
            mandate={"message_id": str(message.id), "goal": USER_REQUEST},
        )
        session.add(ticket)
        session.flush()
        assignment = Assignment(
            project_id=project.id,
            ticket_id=ticket.id,
            agent_definition_id=nova.id,
            worker="nova",
            status="queued",
            attempt=1,
        )
        session.add(assignment)
        session.commit()
        project_id = project.id
        conversation_id = conversation.id
        ticket_id = ticket.id
        assignment_id = assignment.id
    finally:
        session.close()

    enqueued: list[dict[str, Any]] = []
    monkeypatch.setattr(
        tasks,
        "enqueue_auto_name",
        lambda **kwargs: enqueued.append(kwargs) or 1,
    )
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **_: None)
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **kw: None)

    # Nova fails immediately; naming must already have been enqueued when the
    # first draft version was created, before any Nova LLM call.
    class _FailingNovaRuntime:
        def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
            return RunResult(
                run_id="nova_run_1",
                session_id="nova_sess_1",
                user_id=OWNER_HASH,
                agent_key="nova",
                agent_definition_id=None,
                status="error",
                error={"code": "provider_missing", "message": "no provider"},
            )

    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: _FailingNovaRuntime())
    outcome = run_ticket_attempt(str(ticket_id), str(assignment_id))
    assert outcome == "failed"
    assert enqueued == [
        {"project_id": str(project_id), "conversation_id": str(conversation_id)}
    ]
    version_rows = query(
        migrated_db,
        "SELECT number, status FROM versions WHERE project_id = %s",
        (str(project_id),),
    )
    # The draft version existed before Nova failed (it may be marked failed).
    assert len(version_rows) == 1
    assert version_rows[0][0] == 1
    assert version_rows[0][1] in ("draft", "failed")


def test_prompt_schema_roundtrip() -> None:
    """ProjectNaming is registered in _SCHEMAS and accepts the documented JSON."""
    from app.agent_runtime import prompts

    assert prompts._SCHEMAS["ProjectNaming"] is ProjectNaming
    payload = json.dumps(
        {
            "project_name": "山野咖啡官网",
            "project_summary": "含菜单与预约表单",
            "conversation_title": "山野咖啡",
        },
        ensure_ascii=False,
    )
    parsed = prompts.parse_structured_output(payload, ProjectNaming)
    assert parsed.project_name == "山野咖啡官网"
    assert parsed.conversation_title == "山野咖啡"
