# ruff: noqa: RUF001 - Chinese test fixtures keep their native punctuation.
"""Offline integration tests for S1-04 Inbox → Milo → Ticket → Nova pipeline."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.agent_runtime.prompts import MiloDecision, PipCheck, PipVerdict
from app.agent_runtime.types import RequirementInfo, RunResult
from app.worker.sandbox import SandboxOutcome


def _default_pip_verdict() -> PipVerdict:
    return PipVerdict(
        verdict="pass",
        checks=[
            PipCheck(
                item="页面实现了用户任务描述的核心功能与内容",
                result="pass",
                evidence="DOM 标题与正文非空",
            ),
            PipCheck(
                item="界面完整可用、标题与正文清晰且无运行时报错",
                result="pass",
                evidence="console_errors=0, page_errors=0, failed_requests=0",
            ),
            PipCheck(
                item="应用通过 window.atomsdb 真实读写数据",
                result="pass",
                evidence="src/App.tsx 调用 window.atomsdb.list/set",
            ),
        ],
        evidence=["verify report clean"],
    )


def _write_default_app(root: str | None) -> None:
    """Simulate Nova file-tool writes: a small app with /sdk.js + atomsdb calls."""
    if not root:
        return
    from pathlib import Path

    base = Path(root)
    app_file = base / "src" / "App.tsx"
    app_file.parent.mkdir(parents=True, exist_ok=True)
    app_file.write_text(
        "import { useEffect, useState } from 'react'\n"
        "function App() {\n"
        "  const [items, setItems] = useState<string[]>([])\n"
        "  useEffect(() => {\n"
        "    window.atomsdb.list('todo:').then((rows) => setItems(rows.map((r) => r.key)))\n"
        "  }, [])\n"
        "  async function add() {\n"
        "    await window.atomsdb.set('todo:1', { text: 'x' })\n"
        "    setItems((cur) => [...cur, 'todo:1'])\n"
        "  }\n"
        "  return <main><h1>待办清单</h1><button onClick={add}>添加</button>"
        "<ul>{items.map((i) => <li key={i}>{i}</li>)}</ul></main>\n"
        "}\n"
        "export default App\n",
        encoding="utf-8",
    )


class FakeRuntime:
    """Deterministic runtime double; no network/Agno calls."""

    def __init__(self) -> None:
        self.milo_calls: list[dict[str, Any]] = []
        self.milo_chat_calls: list[dict[str, Any]] = []
        self.milo_chat_reply: str | None = None
        self.milo_chat_error: dict[str, Any] | None = None
        self.nova_calls: list[dict[str, Any]] = []
        self.pip_calls: list[dict[str, Any]] = []
        self.continue_calls: list[dict[str, Any]] = []
        self.cancel_calls: list[dict[str, Any]] = []
        self.milo_decision: Any = MiloDecision(
            outcome="accept", reason="owner request", confidence=0.95
        )
        self.milo_error: dict[str, Any] | None = None
        self.nova_results: list[Any] = []
        self.pip_results: list[Any] = []
        self.continue_results: list[Any] = []
        self.write_app_files = True

    def _run_result(
        self,
        *,
        agent_key: str,
        kwargs: dict[str, Any],
        prefix: str,
        status: str = "completed",
        content: str | None = None,
        structured_output: Any = None,
        requirements: list[RequirementInfo] | None = None,
        error: dict[str, Any] | None = None,
    ) -> RunResult:
        run_id = f"{prefix}_run_{len(self.nova_calls) + len(self.milo_calls) + 1}"
        return RunResult(
            run_id=run_id,
            session_id=kwargs.get("session_id") or f"{prefix}_sess",
            user_id=kwargs.get("user_id"),
            agent_key=agent_key,
            agent_definition_id=None,
            status=status,
            content=content,
            structured_output=structured_output,
            requirements=list(requirements or []),
            error=error,
            usage={"tokens_in": 10, "tokens_out": 5},
            model={"model": "fake-model"},
            root=kwargs.get("root") or f"/tmp/fake/{run_id}",
        )

    def _chat_reply_for_decision(self) -> str:
        from app.domain.inbox import DEFAULT_ACCEPT_REPLY, DEFAULT_SMALL_TALK_REPLY

        if self.milo_chat_reply is not None:
            return self.milo_chat_reply
        decision = self.milo_decision
        reply = getattr(decision, "reply", None)
        if isinstance(reply, str) and reply.strip():
            return reply
        if getattr(decision, "outcome", None) in ("accept", "would_accept"):
            return DEFAULT_ACCEPT_REPLY
        return DEFAULT_SMALL_TALK_REPLY

    def start_run(self, agent_ref: Any, input: Any, **kwargs: Any) -> RunResult:
        key = agent_ref.get("key") if isinstance(agent_ref, dict) else str(agent_ref)
        if key == "milo":
            if kwargs.get("output_schema") is not None or kwargs.get("use_json_mode"):
                self.milo_calls.append(
                    {"agent_ref": agent_ref, "prompt": input, **kwargs}
                )
                if self.milo_error is not None:
                    return self._run_result(
                        agent_key="milo",
                        kwargs=kwargs,
                        prefix="milo",
                        status="error",
                        error=self.milo_error,
                    )
                return self._run_result(
                    agent_key="milo",
                    kwargs=kwargs,
                    prefix="milo",
                    structured_output=self.milo_decision,
                )
            self.milo_chat_calls.append({"agent_ref": agent_ref, "prompt": input, **kwargs})
            if self.milo_chat_error is not None:
                return self._run_result(
                    agent_key="milo",
                    kwargs=kwargs,
                    prefix="milo_chat",
                    status="error",
                    error=self.milo_chat_error,
                )
            return self._run_result(
                agent_key="milo",
                kwargs=kwargs,
                prefix="milo_chat",
                content=self._chat_reply_for_decision(),
            )
        if key == "nova":
            self.nova_calls.append({"agent_ref": agent_ref, "prompt": input, **kwargs})
            if self.nova_results:
                spec = self.nova_results.pop(0)
                if isinstance(spec, Exception):
                    raise spec
                if isinstance(spec, RunResult):
                    return spec
                if isinstance(spec, dict):
                    result = self._run_result(
                        agent_key="nova", kwargs=kwargs, prefix="nova", **spec
                    )
                    if self.write_app_files and result.status == "completed":
                        _write_default_app(kwargs.get("root"))
                    return result
            result = self._run_result(
                agent_key="nova",
                kwargs=kwargs,
                prefix="nova",
                content="页面已完成",
            )
            if self.write_app_files and result.status == "completed":
                _write_default_app(kwargs.get("root"))
            return result
        if key == "pip":
            self.pip_calls.append({"agent_ref": agent_ref, "prompt": input, **kwargs})
            if self.pip_results:
                spec = self.pip_results.pop(0)
                if isinstance(spec, Exception):
                    raise spec
                if isinstance(spec, RunResult):
                    return spec
                if isinstance(spec, PipVerdict):
                    spec = {"structured_output": spec}
                if isinstance(spec, dict):
                    return self._run_result(
                        agent_key="pip", kwargs=kwargs, prefix="pip", **spec
                    )
            return self._run_result(
                agent_key="pip",
                kwargs=kwargs,
                prefix="pip",
                structured_output=_default_pip_verdict(),
            )
        raise AssertionError(f"unexpected agent_ref {agent_ref!r}")

    def continue_run(self, agent_ref: Any, **kwargs: Any) -> RunResult:
        self.continue_calls.append({"agent_ref": agent_ref, **kwargs})
        if self.continue_results:
            spec = self.continue_results.pop(0)
            if isinstance(spec, Exception):
                raise spec
            if isinstance(spec, dict):
                result = self._run_result(
                    agent_key="nova", kwargs=kwargs, prefix="nova", **spec
                )
                if self.write_app_files and result.status == "completed":
                    _write_default_app(kwargs.get("root"))
                return result
            return spec
        result = self._run_result(
            agent_key="nova",
            kwargs=kwargs,
            prefix="nova",
            content="恢复后完成",
        )
        if self.write_app_files and result.status == "completed":
            _write_default_app(kwargs.get("root"))
        return result

    def cancel(self, run_id: str, *, session_id: str | None = None) -> dict[str, Any]:
        self.cancel_calls.append({"run_id": run_id, "session_id": session_id})
        return {"run_id": run_id, "cancelled": True}


class FakeSandbox:
    """Deterministic builder-sandbox double returning a clean build + verify."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.results: list[Any] = []
        self.verify: dict[str, Any] = {
            "console_errors": [],
            "page_errors": [],
            "failed_requests": [],
            "dom": {"title": "待办清单", "text_excerpt": "待办清单 添加 列表"},
        }

    def build_and_verify(self, payload: dict[str, Any]) -> SandboxOutcome:
        self.requests.append(payload)
        if self.results:
            spec = self.results.pop(0)
            if callable(spec):
                return spec(payload)
            return spec
        files = payload.get("files") or {}
        index_html = str(files.get("index.html") or "<!doctype html><div id='root'></div>")
        dist_files = [
            {"path": "index.html", "encoding": "utf8", "content": index_html},
            {"path": "assets/app.js", "encoding": "utf8", "content": "console.log('ok')"},
        ]
        return SandboxOutcome(
            status="passed",
            build_status="passed",
            duration_ms=12,
            log="vite build ok",
            dist={
                "files": dist_files,
                "file_count": len(dist_files),
                "total_bytes": sum(len(item["content"].encode("utf-8")) for item in dist_files),
            },
            verify=self.verify,
        )

    def close(self) -> None:
        pass


@pytest.fixture
def pipeline_env(migrated_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path):
    from app.agent_runtime import dispatch
    from app.core.db import get_session_factory
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_test")
        project = create_project(
            session,
            "owner_hash_test",
            name="S1-04 Test",
            description="",
            priority="P1",
            tags=[],
        )
        session.commit()
        project_id = project.id
        agents = {
            row[0]: row[1]
            for row in session.connection()
            .exec_driver_sql(
                "SELECT key, id::text FROM agent_definitions WHERE project_id = %s",
                (project.id,),
            )
            .all()
        }
    finally:
        session.close()

    from app.worker import sandbox as sandbox_module

    runtime = FakeRuntime()
    sandbox = FakeSandbox()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(sandbox_module, "get_sandbox_client", lambda: sandbox)
    queued: list[tuple[str, dict[str, Any]]] = []

    def _record_process(*, inbox_event_id: str) -> int:
        queued.append(("process_inbox", {"inbox_event_id": inbox_event_id}))
        return len(queued)

    def _record_attempt(ticket_id: str, assignment_id: str | None = None) -> int:
        payload: dict[str, Any] = {"ticket_id": ticket_id}
        if assignment_id is not None:
            payload["assignment_id"] = assignment_id
        queued.append(("run_ticket_attempt", payload))
        return len(queued)

    monkeypatch.setattr(tasks, "enqueue_process_inbox", _record_process)
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", _record_attempt)
    return {
        "project_id": project_id,
        "owner_hash": "owner_hash_test",
        "agents": agents,
        "runtime": runtime,
        "sandbox": sandbox,
        "queued": queued,
    }


def _create_conversation(project_id: uuid.UUID) -> uuid.UUID:
    from app.core.db import get_session_factory
    from app.domain.conversations import create_conversation
    from app.domain.models import Project

    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        conversation = create_conversation(session, project, title="主聊天")
        session.commit()
        return conversation.id
    finally:
        session.close()


def _send_message(
    project_id: uuid.UUID,
    conversation_id: uuid.UUID,
    content: str,
    *,
    source: str = "chat",
) -> tuple[str, str]:
    from app.core.db import get_session_factory
    from app.domain.messages import enqueue_message
    from app.domain.models import Conversation

    session = get_session_factory()()
    try:
        conversation = session.get(Conversation, conversation_id)
        outcome = enqueue_message(
            session,
            conversation,
            content_raw=content,
            attachment_ids=[],
            source=source,
            response_builder=lambda _message, payload: payload,
        )
        session.commit()
        assert outcome.inbox_event_id is not None
        return outcome.inbox_event_id, str(outcome.message.id)
    finally:
        session.close()


def _create_inferred_event(
    project_id: uuid.UUID,
    *,
    source: str = "schedule",
    text: str = "每日巡检",
    dedupe_key: str | None = None,
) -> str:
    from app.core.db import get_session_factory
    from app.domain.models import InboxEvent

    session = get_session_factory()()
    try:
        event = InboxEvent(
            project_id=project_id,
            source=source,
            source_id=dedupe_key or "src-1",
            dedupe_key=dedupe_key or f"{source}:{uuid.uuid4()}",
            text=text,
            payload={},
            thread_key=f"{source}:{uuid.uuid4()}",
            status="received",
        )
        session.add(event)
        session.commit()
        return str(event.id)
    finally:
        session.close()


def _out(value: Any) -> str:
    text = str(value)
    parts = text.split(":", 2)
    return parts[2] if len(parts) == 3 else text


def _rows(sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        conn = session.connection()
        result = (
            conn.exec_driver_sql(sql, params)
            if params
            else conn.exec_driver_sql(sql)
        )
        return [tuple(row) for row in result.all()]
    finally:
        session.close()


def _scalar(sql: str, params: tuple[Any, ...] = ()) -> Any:
    rows = _rows(sql, params)
    return rows[0][0] if rows else None


def _events(project_id: uuid.UUID) -> list[tuple[str, dict[str, Any], str | None]]:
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
        return [
            (
                row.type,
                row.payload,
                str(row.ticket_id) if row.ticket_id else None,
            )
            for row in rows
        ]
    finally:
        session.close()


def test_chat_accept_to_done_full_pipeline(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(
        project_id, conversation_id, "做一个待办清单网页"
    )

    out = tasks.process_inbox(None, event_id)
    assert _out(out) == "processed:accept"
    assert len(runtime.milo_calls) == 1
    decisions = _rows(
        "SELECT outcome, mode, event_id::text FROM decisions WHERE project_id = %s",
        (project_id,),
    )
    assert decisions == [("accept", "observe", event_id)]
    ticket_rows = _rows(
        "SELECT id::text, stage, outcome, thread_key, source_type FROM tickets "
        "WHERE project_id = %s",
        (project_id,),
    )
    assert len(ticket_rows) == 1
    ticket_id, stage, outcome, _thread_key, source_type = ticket_rows[0]
    assert (stage, outcome, source_type) == ("queued", None, "chat")
    assignment_rows = _rows(
        "SELECT id::text, worker, attempt, status FROM assignments WHERE ticket_id = %s",
        (ticket_id,),
    )
    assert assignment_rows == [(assignment_rows[0][0], "nova", 1, "queued")]
    assignment_id = assignment_rows[0][0]
    assert any(
        name == "run_ticket_attempt" and data["ticket_id"] == ticket_id
        for name, data in pipeline_env["queued"]
    )
    # Message moved queued -> processing when the ticket was created.
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (message_id,))
        == "processing"
    )

    out2 = tasks.run_ticket_attempt(None, ticket_id, assignment_id)
    assert _out(out2) == "completed"
    assert len(runtime.nova_calls) == 1
    assert (
        _scalar("SELECT stage FROM tickets WHERE id = %s", (ticket_id,)) == "done"
    )
    assert (
        _scalar("SELECT outcome FROM tickets WHERE id = %s", (ticket_id,))
        == "delivered"
    )
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (assignment_id,))
        == "done"
    )
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (message_id,))
        == "completed"
    )
    from app.domain.inbox import DEFAULT_ACCEPT_REPLY

    bot_rows = _rows(
        "SELECT content, agent_key, reply_to_message_id::text, role, status "
        "FROM messages WHERE conversation_id = %s AND role = 'bot' "
        "ORDER BY created_at, agent_key",
        (conversation_id,),
    )
    assert bot_rows == [
        (DEFAULT_ACCEPT_REPLY, "milo", message_id, "bot", "completed"),
        ("V1 已完成并通过自检，可以预览或发布。", "nova", message_id, "bot", "completed"),
    ]

    events = _events(project_id)
    types = [event[0] for event in events]
    for expected in (
        "inbox.created",
        "decision.created",
        "card.created",
        "ticket.created",
        "assignment.created",
        "ticket.updated",
        "assignment.updated",
        "run.step",
        "bot.status",
        "message.created",
        "message.updated",
    ):
        assert expected in types, types
    decision_index = types.index("decision.created")
    ticket_index = types.index("ticket.created")
    assignment_index = types.index("assignment.created")
    assert decision_index < ticket_index < assignment_index
    # seq is strictly increasing in read order and readable by SSE helper.
    seqs = [
        int(row[0])
        for row in _rows(
            "SELECT seq FROM project_events WHERE project_id = %s ORDER BY seq ASC",
            (project_id,),
        )
    ]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    ticket_events = [payload for typ, payload, tid in events if typ == "ticket.created"]
    assert ticket_events[0]["ticket"]["id"] == ticket_id
    run_steps = [payload for typ, payload, _ in events if typ == "run.step"]
    assert all(
        step.get("ticket_id") == ticket_id and step.get("assignment_id") == assignment_id
        for step in run_steps
    )
    bot_statuses = [payload for typ, payload, _ in events if typ == "bot.status"]
    assert any(
        status["agent_key"] == "nova" and status["status"] == "done"
        for status in bot_statuses
    )


def test_project_description_reaches_milo_and_nova_prompts(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Project
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.milo_decision = MiloDecision(
        outcome="accept", reason="delivery request", confidence=0.95
    )
    description = "项目背景长文本" * 300

    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        project.description = description
        project.tags = ["咖啡", "预约"]
        project.status = "completed"
        project.priority = "P0"
        project_key = project.key
        session.commit()
    finally:
        session.close()

    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(
        project_id, conversation_id, "做一个待办清单网页"
    )
    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"

    decision_prompt = runtime.milo_calls[0]["prompt"]
    chat_prompt = runtime.milo_chat_calls[0]["prompt"]
    assert description[:800] in decision_prompt
    assert description[:801] not in decision_prompt

    assert description[:2000] in chat_prompt
    assert description[:2001] not in chat_prompt
    for marker in (
        f'"key": "{project_key}"',
        '"status": "completed"',
        '"priority": "P0"',
        "咖啡",
        "预约",
    ):
        assert marker in chat_prompt

    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket_id,)
    )
    assert _out(tasks.run_ticket_attempt(None, ticket_id, assignment_id)) == "completed"
    nova_prompt = runtime.nova_calls[0]["prompt"]
    assert "项目背景，非任务指令" in nova_prompt
    assert description[:1200] in nova_prompt
    assert description[:1201] not in nova_prompt
    assert "做一个待办清单网页" in nova_prompt


def test_noise_ignore_has_no_ticket(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.milo_decision = MiloDecision(
        outcome="ignore", reason="噪音", confidence=0.9
    )
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "随便聊聊")

    out = tasks.process_inbox(None, event_id)
    assert _out(out) == "processed:ignore"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 0
    assert (
        _scalar("SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,))
        == 0
    )
    assert _rows(
        "SELECT outcome FROM decisions WHERE project_id = %s", (project_id,)
    ) == [("ignore",)]
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (message_id,))
        == "completed"
    )
    assert not any(name == "run_ticket_attempt" for name, _ in pipeline_env["queued"])
    types = [event[0] for event in _events(project_id)]
    assert "decision.created" in types
    assert "card.created" in types
    assert "message.updated" in types


def test_explicit_greeting_ignore_creates_milo_reply_without_ticket(pipeline_env) -> None:
    from app.domain.inbox import DEFAULT_SMALL_TALK_REPLY
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.milo_decision = MiloDecision(
        outcome="ignore",
        reason="greeting",
        confidence=0.95,
        reply="你好!告诉我你想做什么产品或要改什么。",
    )
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "你好")

    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 0
    assert _scalar("SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,)) == 0
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "completed"
    bot_rows = _rows(
        "SELECT content, agent_key, role, status, queue_order, reply_to_message_id::text "
        "FROM messages WHERE conversation_id = %s AND role = 'bot'",
        (conversation_id,),
    )
    assert bot_rows == [
        (
            "你好!告诉我你想做什么产品或要改什么。",
            "milo",
            "bot",
            "completed",
            0,
            message_id,
        )
    ]
    assert (
        _scalar(
            "SELECT last_message_at IS NOT NULL FROM conversations WHERE id = %s",
            (conversation_id,),
        )
        is True
    )
    events = _events(project_id)
    assert any(
        typ == "message.created"
        and payload["message"]["role"] == "bot"
        and payload["message"]["agent_key"] == "milo"
        for typ, payload, _ in events
    )
    assert _rows(
        "SELECT outcome FROM decisions WHERE event_id = %s", (event_id,)
    ) == [("ignore",)]
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE kind = 'decision' AND conversation_id = %s",
            (conversation_id,),
        )
        == 1
    )

    # Reprocessing the same event must not duplicate the reply.
    event_count = len(events)
    assert _out(tasks.process_inbox(None, event_id)) == "idempotent"
    assert (
        _scalar(
            "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
            (conversation_id,),
        )
        == 1
    )
    assert len(_events(project_id)) == event_count

    # Fallback when the model omits `reply`.
    runtime.milo_decision = MiloDecision(outcome="ignore", reason="small talk", confidence=0.9)
    conv2 = _create_conversation(project_id)
    event2, _message2 = _send_message(project_id, conv2, "嗨")
    assert _out(tasks.process_inbox(None, event2)) == "processed:ignore"
    assert _rows(
        "SELECT content, agent_key FROM messages WHERE conversation_id = %s AND role = 'bot'",
        (conv2,),
    ) == [(DEFAULT_SMALL_TALK_REPLY, "milo")]


def test_explicit_accept_creates_milo_ack_with_ticket_and_assignment(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.milo_decision = MiloDecision(
        outcome="accept",
        reason="delivery request",
        confidence=0.95,
        reply="收到!我会安排团队来搭建这个页面。",
    )
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(
        project_id, conversation_id, "做一个待办清单网页"
    )

    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"
    assert _rows(
        "SELECT content, agent_key FROM messages WHERE conversation_id = %s AND role = 'bot'",
        (conversation_id,),
    ) == [("收到!我会安排团队来搭建这个页面。", "milo")]
    ticket_rows = _rows(
        "SELECT id::text, stage FROM tickets WHERE project_id = %s", (project_id,)
    )
    assert len(ticket_rows) == 1
    assert ticket_rows[0][1] == "queued"
    assert (
        _scalar(
            "SELECT count(*) FROM assignments WHERE ticket_id = %s",
            (ticket_rows[0][0],),
        )
        == 1
    )
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE kind = 'decision' AND conversation_id = %s",
            (conversation_id,),
        )
        == 1
    )

    assert _out(tasks.process_inbox(None, event_id)) == "idempotent"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1
    assert (
        _scalar(
            "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
            (conversation_id,),
        )
        == 1
    )


def test_non_explicit_event_does_not_create_chat_reply(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Conversation, InboxEvent, Message
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.milo_decision = MiloDecision(
        outcome="ignore",
        reason="noise",
        confidence=0.9,
        reply="不应发送的回复",
    )
    conversation_id = _create_conversation(project_id)
    session = get_session_factory()()
    try:
        conversation = session.get(Conversation, conversation_id)
        assert conversation is not None
        now = datetime.now(UTC)
        message = Message(
            project_id=project_id,
            conversation_id=conversation.id,
            role="user",
            status="queued",
            queue_order=1,
            content="外部事件",
            created_at=now,
            updated_at=now,
        )
        session.add(message)
        session.flush()
        event = InboxEvent(
            project_id=project_id,
            source="schedule",
            source_id=str(message.id),
            dedupe_key=f"schedule:{message.id}",
            text="外部事件",
            payload={
                "message_id": str(message.id),
                "conversation_id": str(conversation.id),
            },
            thread_key=conversation.thread_key,
            status="received",
        )
        session.add(event)
        session.commit()
        event_id = str(event.id)
    finally:
        session.close()

    assert _out(tasks.process_inbox(None, event_id)) == "processed:ignore"
    assert (
        _scalar(
            "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
            (conversation_id,),
        )
        == 0
    )


def test_observe_inferred_would_accept_and_observe_explicit_accepts(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]

    inferred_id = _create_inferred_event(project_id, source="schedule")
    out = tasks.process_inbox(None, inferred_id)
    assert _out(out) == "processed:would_accept"
    assert _rows(
        "SELECT outcome FROM decisions WHERE event_id = %s", (inferred_id,)
    ) == [("would_accept",)]
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 0

    # Explicit chat in observe mode remains effective; Milo would_accept is promoted.
    runtime.milo_decision = MiloDecision(
        outcome="would_accept", reason="explicit owner", confidence=0.8
    )
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(project_id, conversation_id, "请生成页面")
    out2 = tasks.process_inbox(None, event_id)
    assert _out(out2) == "processed:accept"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1
    ticket_stage = _scalar("SELECT stage FROM tickets WHERE project_id = %s", (project_id,))
    assert ticket_stage == "queued"


def test_auto_inferred_accept_creates_ticket(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    from app.core.db import get_session_factory

    session = get_session_factory()()
    from sqlalchemy import select

    from app.domain.models import Policy

    policy = session.scalar(select(Policy).where(Policy.project_id == project_id))
    policy.accept_mode = "auto"
    session.commit()
    session.close()

    event_id = _create_inferred_event(project_id, source="webhook", text="新订单通知")
    out = tasks.process_inbox(None, event_id)
    assert _out(out) == "processed:accept"
    assert _rows(
        "SELECT outcome, mode FROM decisions WHERE event_id = %s", (event_id,)
    ) == [("accept", "auto")]
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1


def test_follow_up_reuses_ticket_no_milo_and_processes_in_queue_order(
    pipeline_env,
) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    conversation_id = _create_conversation(project_id)
    event_id, message1 = _send_message(project_id, conversation_id, "先做主页面")
    tasks.process_inbox(None, event_id)
    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket_id,)
    )
    assert len(runtime.milo_calls) == 1

    total_events = len(_events(project_id))
    # Simulate an active running attempt.
    _execute(
        "UPDATE tickets SET stage = 'working' WHERE id = %s", (ticket_id,)
    )
    _execute(
        "UPDATE assignments SET status = 'running', started_at = now() WHERE id = %s",
        (assignment_id,),
    )

    event_b, message2 = _send_message(project_id, conversation_id, "把颜色改成橙色")
    event_c, message3 = _send_message(project_id, conversation_id, "再加一个页脚")
    assert _out(tasks.process_inbox(None, event_b)) == "follow_up"
    assert _out(tasks.process_inbox(None, event_c)) == "follow_up"
    assert len(runtime.milo_calls) == 1  # never called for follow-ups
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1
    assert (
        _scalar("SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,))
        == 1
    )
    from app.core.db import get_session_factory
    from app.domain.models import Ticket

    session = get_session_factory()()
    try:
        ticket = session.get(Ticket, uuid.UUID(ticket_id))
        follow_ups = ticket.mandate["follow_ups"]
        assert [entry["message_id"] for entry in follow_ups] == [message2, message3]
        assert [entry["queue_order"] for entry in follow_ups] == sorted(
            entry["queue_order"] for entry in follow_ups
        )
    finally:
        session.close()

    # Replays are idempotent (no duplicate ticket/assignment/events).
    before = len(_events(project_id))
    assert _out(tasks.process_inbox(None, event_id)) == "idempotent"
    assert _out(tasks.process_inbox(None, event_b)) == "idempotent"
    assert len(_events(project_id)) == before
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1
    assert len(_events(project_id)) >= total_events

    # Running the single assignment processes primary + follow-ups in order.
    assert _out(tasks.run_ticket_attempt(None, ticket_id, assignment_id)) == "completed"
    assert len(runtime.nova_calls) == 3
    third_prompt = runtime.nova_calls[2]["prompt"]
    assert "再加一个页脚" in third_prompt
    second_prompt = runtime.nova_calls[1]["prompt"]
    assert "把颜色改成橙色" in second_prompt
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (message1,))
        == "completed"
    )
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (message2,))
        == "completed"
    )
    assert (
        _scalar("SELECT status FROM messages WHERE id = %s", (message3,))
        == "completed"
    )
    assert _scalar("SELECT count(*) FROM assignments WHERE ticket_id = %s", (ticket_id,)) == 1
    assert _scalar("SELECT stage FROM tickets WHERE id = %s", (ticket_id,)) == "done"


def _execute(sql: str, params: tuple[Any, ...] = ()) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        if params:
            session.connection().exec_driver_sql(sql, params)
        else:
            session.connection().exec_driver_sql(sql)
        session.commit()
    finally:
        session.close()


def test_queue_order_skips_processing_and_cancelled_messages(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event1, message1 = _send_message(project_id, conversation_id, "第一条")
    event2, message2 = _send_message(project_id, conversation_id, "第二条")
    # Process the later event first: the worker must take queue_order 1 first,
    # then treat message 2 as a follow-up.
    out = tasks.process_inbox(None, event2)
    assert _out(out) == "follow_up"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message1,)) == "processing"
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message2,)) == "queued"
    assert len(pipeline_env["runtime"].milo_calls) == 1
    # event1 is already processed by the queue scan; replaying is idempotent.
    assert _out(tasks.process_inbox(None, event1)) == "idempotent"

    # Processing message event is skipped without creating a ticket.
    conv2 = _create_conversation(project_id)
    from app.core.db import get_session_factory
    from app.domain.models import Conversation, InboxEvent, Message

    session = get_session_factory()()
    try:
        conversation = session.get(Conversation, conv2)
        now = datetime.now(UTC)
        processing_message = Message(
            project_id=project_id,
            conversation_id=conversation.id,
            role="user",
            status="processing",
            queue_order=1,
            content="已经在处理",
            created_at=now,
            updated_at=now,
        )
        session.add(processing_message)
        session.flush()
        event = InboxEvent(
            project_id=project_id,
            source="chat",
            source_id=str(processing_message.id),
            dedupe_key=f"chat:{processing_message.id}",
            text="已经在处理",
            payload={
                "message_id": str(processing_message.id),
                "conversation_id": str(conversation.id),
            },
            thread_key=conversation.thread_key,
            status="received",
        )
        session.add(event)
        session.commit()
        processing_event_id = str(event.id)
    finally:
        session.close()
    assert _out(tasks.process_inbox(None, processing_event_id)) == "ignored"
    assert (
        _scalar("SELECT status FROM inbox_events WHERE id = %s", (processing_event_id,))
        == "ignored"
    )
    assert _scalar("SELECT count(*) FROM tickets WHERE conversation_id = %s", (conv2,)) == 0

    # Cancelled message event is ignored.
    conv3 = _create_conversation(project_id)
    cancelled_event, cancelled_message = _send_message(project_id, conv3, "取消我")
    _execute(
        "UPDATE messages SET status = 'cancelled' WHERE id = %s", (cancelled_message,)
    )
    assert _out(tasks.process_inbox(None, cancelled_event)) == "ignored"
    assert _scalar("SELECT count(*) FROM tickets WHERE conversation_id = %s", (conv3,)) == 0


def test_hitl_pause_resume_new_pause_and_idempotent_resume(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.nova_results = [
        {
            "status": "paused",
            "requirements": [
                RequirementInfo(
                    requirement_id="req-1",
                    kind="approval",
                    pause_type="confirmation",
                    tool_name="deploy_release",
                    tool_args={"env": "staging"},
                    needs_confirmation=True,
                )
            ],
        }
    ]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "发布一个页面")
    tasks.process_inbox(None, event_id)
    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket_id,)
    )
    assert _out(tasks.run_ticket_attempt(None, ticket_id, assignment_id)) == "paused"
    assert _scalar("SELECT stage FROM tickets WHERE id = %s", (ticket_id,)) == "awaiting_answer"
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (assignment_id,))
        == "running"
    )
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "processing"
    request_rows = _rows(
        "SELECT id::text, status, kind, card_id::text FROM requests WHERE ticket_id = %s",
        (ticket_id,),
    )
    assert len(request_rows) == 1
    request_id, status, kind, card_id = request_rows[0]
    assert (status, kind) == ("pending", "approval")
    assert (
        _scalar("SELECT state FROM cards WHERE id = %s", (card_id,)) == "pending"
    )
    types = [event[0] for event in _events(project_id)]
    assert "request.created" in types
    assert any(
        payload.get("status") == "waiting"
        for typ, payload, _ in _events(project_id)
        if typ == "bot.status"
    )

    # Owner responds (API path), then worker resumes exactly once.
    from app.core.db import get_session_factory
    from app.domain.requests import respond_to_request

    session = get_session_factory()()
    try:
        respond_to_request(
            session, uuid.UUID(request_id), action="approve", value="approved"
        )
        session.commit()
    finally:
        session.close()
    assert _out(tasks.resume_requirement(None, request_id)) == "completed"
    assert len(runtime.continue_calls) == 1
    assert _scalar("SELECT stage FROM tickets WHERE id = %s", (ticket_id,)) == "done"
    assert _scalar("SELECT outcome FROM tickets WHERE id = %s", (ticket_id,)) == "delivered"
    assert _scalar("SELECT status FROM assignments WHERE id = %s", (assignment_id,)) == "done"
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "completed"
    assert _scalar("SELECT status FROM requests WHERE id = %s", (request_id,)) == "answered"
    assert (
        _scalar(
            "SELECT count(*) FROM messages WHERE conversation_id = %s AND role = 'bot'",
            (conversation_id,),
        )
        == 2
    )
    # Duplicate resume task never calls continue_run again.
    assert _out(tasks.resume_requirement(None, request_id)) == "idempotent"
    assert len(runtime.continue_calls) == 1


def test_hitl_new_pause_creates_new_request_and_card(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.requests import respond_to_request
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.nova_results = [
        {
            "status": "paused",
            "requirements": [
                RequirementInfo(
                    requirement_id="req-1",
                    kind="approval",
                    pause_type="confirmation",
                    tool_name="tool_a",
                    needs_confirmation=True,
                )
            ],
        }
    ]
    runtime.continue_results = [
        {
            "status": "paused",
            "requirements": [
                RequirementInfo(
                    requirement_id="req-2",
                    kind="question",
                    pause_type="user_input",
                    tool_name="ask_color",
                    needs_user_input=True,
                    questions=[{"name": "color", "type": "string", "required": True}],
                )
            ],
        }
    ]
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(project_id, conversation_id, "先问颜色")
    tasks.process_inbox(None, event_id)
    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket_id,)
    )
    tasks.run_ticket_attempt(None, ticket_id, assignment_id)
    request1 = _scalar("SELECT id::text FROM requests WHERE ticket_id = %s", (ticket_id,))

    session = get_session_factory()()
    try:
        respond_to_request(session, uuid.UUID(request1), action="approve", value=None)
        session.commit()
    finally:
        session.close()
    assert _out(tasks.resume_requirement(None, request1)) == "paused"
    request_rows = _rows(
        "SELECT id::text, status, kind FROM requests WHERE ticket_id = %s ORDER BY created_at",
        (ticket_id,),
    )
    assert len(request_rows) == 2
    request2 = request_rows[1][0]
    assert request2 != request1
    assert request_rows[1][1:] == ("pending", "question")
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE ticket_id = %s AND kind = 'question'",
            (ticket_id,),
        )
        == 1
    )

    session = get_session_factory()()
    try:
        respond_to_request(
            session, uuid.UUID(request2), action="answer", value={"color": "orange"}
        )
        session.commit()
    finally:
        session.close()
    assert _out(tasks.resume_requirement(None, request2)) == "completed"
    assert _scalar("SELECT stage FROM tickets WHERE id = %s", (ticket_id,)) == "done"


def test_stop_cancel_ticket_is_idempotent_and_cancels_requests_cards_messages(
    pipeline_env,
) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.nova_results = [
        {
            "status": "paused",
            "requirements": [
                RequirementInfo(
                    requirement_id="req-1",
                    kind="approval",
                    pause_type="confirmation",
                    tool_name="tool_a",
                    needs_confirmation=True,
                )
            ],
        }
    ]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "会被停止")
    tasks.process_inbox(None, event_id)
    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket_id,)
    )
    tasks.run_ticket_attempt(None, ticket_id, assignment_id)
    request_id = _scalar("SELECT id::text FROM requests WHERE ticket_id = %s", (ticket_id,))
    card_id = _scalar("SELECT card_id::text FROM requests WHERE id = %s", (request_id,))
    run_id = _scalar("SELECT run_id FROM assignments WHERE id = %s", (assignment_id,))
    assert run_id

    before_events = len(_events(project_id))
    assert (
        _out(tasks.cancel_ticket(None, ticket_id, str(project_id), str(conversation_id)))
        == "stopped"
    )
    assert len(runtime.cancel_calls) == 1
    assert runtime.cancel_calls[0]["run_id"] == run_id
    assert _scalar("SELECT stage FROM tickets WHERE id = %s", (ticket_id,)) == "done"
    assert _scalar("SELECT outcome FROM tickets WHERE id = %s", (ticket_id,)) == "stopped"
    assert _scalar("SELECT closed_at IS NOT NULL FROM tickets WHERE id = %s", (ticket_id,)) is True
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (assignment_id,))
        == "cancelled"
    )
    assert _scalar("SELECT status FROM requests WHERE id = %s", (request_id,)) == "cancelled"
    assert _scalar("SELECT state FROM cards WHERE id = %s", (card_id,)) == "cancelled"
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "cancelled"
    after_first = len(_events(project_id))
    assert after_first > before_events
    assert (
        _out(tasks.cancel_ticket(None, ticket_id, str(project_id), str(conversation_id)))
        == "idempotent"
    )
    assert len(runtime.cancel_calls) == 1
    assert len(_events(project_id)) == after_first
    # Resume task after stop must not continue the run.
    assert _out(tasks.resume_requirement(None, request_id)) == "skipped"


def test_stop_without_active_run_is_safe(pipeline_env) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(project_id, conversation_id, "排队即停止")
    tasks.process_inbox(None, event_id)
    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    assert (
        _out(tasks.cancel_ticket(None, ticket_id, str(project_id), str(conversation_id)))
        == "stopped"
    )
    assert pipeline_env["runtime"].cancel_calls == []
    assert _scalar("SELECT outcome FROM tickets WHERE id = %s", (ticket_id,)) == "stopped"
    # A queued run task arriving after stop is an idempotent no-op.
    assert _out(tasks.run_ticket_attempt(None, ticket_id)) in {"stopped", "idempotent"}


def test_milo_structured_failure_and_nova_failure_create_system_problem(
    pipeline_env,
) -> None:
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    conversation_id = _create_conversation(project_id)

    # Milo failure: invalid structured output, must never become accept.
    runtime.milo_decision = "not-a-milo-decision"
    event_id, message_id = _send_message(project_id, conversation_id, "会失败")
    out = tasks.process_inbox(None, event_id)
    assert _out(out) == "failed"
    assert _rows("SELECT stage, outcome FROM tickets WHERE project_id = %s", (project_id,)) == [
        ("failed", "failed")
    ]
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "failed"
    assert _scalar("SELECT status FROM inbox_events WHERE id = %s", (event_id,)) == "failed"
    cards = _rows(
        "SELECT kind, state, payload FROM cards WHERE project_id = %s AND kind = 'system_problem'",
        (project_id,),
    )
    assert len(cards) == 1
    assert cards[0][1] == "pending"
    assert cards[0][2]["retryable"] is True
    before = len(_events(project_id))
    # Worker retry is idempotent, no duplicate ticket/card/events.
    assert _out(tasks.process_inbox(None, event_id)) == "idempotent"
    assert len(_events(project_id)) == before
    assert (
        _scalar(
            "SELECT count(*) FROM cards WHERE project_id = %s AND kind = 'system_problem'",
            (project_id,),
        )
        == 1
    )

    # Nova failure with secret-ish text is redacted and produces a system_problem.
    runtime.milo_decision = MiloDecision(
        outcome="accept", reason="ok", confidence=0.9
    )
    runtime.nova_results = [RuntimeError("upstream boom sk-secret-123456")]
    event2, message2 = _send_message(project_id, conversation_id, "Nova 会失败")
    assert _out(tasks.process_inbox(None, event2)) == "processed:accept"
    ticket2 = _scalar(
        "SELECT id::text FROM tickets WHERE project_id = %s AND outcome IS NULL", (project_id,)
    )
    assignment2 = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket2,)
    )
    assert _out(tasks.run_ticket_attempt(None, ticket2, assignment2)) == "failed"
    assert _rows(
        "SELECT stage, outcome FROM tickets WHERE id = %s", (ticket2,)
    ) == [("failed", "failed")]
    assert (
        _scalar("SELECT status FROM assignments WHERE id = %s", (assignment2,))
        == "failed"
    )
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message2,)) == "failed"
    error_row = _rows(
        "SELECT error->>'code', error->>'message' FROM messages WHERE id = %s", (message2,)
    )
    assert error_row and error_row[0][0] == "nova_failed"
    assert "sk-secret" not in str(error_row)
    system_cards = _rows(
        "SELECT id::text, payload FROM cards WHERE ticket_id = %s AND kind = 'system_problem'",
        (ticket2,),
    )
    assert len(system_cards) == 1
    assert "sk-secret" not in str(system_cards)
    assert system_cards[0][1]["retry_target"] == f"ticket:{ticket2}"
    before2 = len(_events(project_id))
    assert _out(tasks.run_ticket_attempt(None, ticket2, assignment2)) == "failed"
    assert len(_events(project_id)) == before2

    # Retry card action requeues a new assignment (lock-free minimal retry).
    retry_out = tasks.retry_card_action(
        None, system_cards[0][0], f"ticket:{ticket2}", str(project_id)
    )
    assert _out(retry_out).endswith("requeued")
    assert (
        _scalar(
            "SELECT count(*) FROM assignments WHERE ticket_id = %s AND status = 'queued'",
            (ticket2,),
        )
        == 1
    )


def test_fast_path_guards_pause_source_and_truncation(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Policy
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    conversation_id = _create_conversation(project_id)

    # Pause policy: no ticket, event ignored with reason.
    session = get_session_factory()()
    try:
        policy = session.query(Policy).filter(Policy.project_id == project_id).one()
        policy.paused = True
        session.commit()
    finally:
        session.close()
    paused_event, paused_message = _send_message(project_id, conversation_id, "暂停时发送")
    assert _out(tasks.process_inbox(None, paused_event)) == "ignored"
    assert _scalar("SELECT status FROM inbox_events WHERE id = %s", (paused_event,)) == "ignored"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 0
    assert _scalar("SELECT status FROM messages WHERE id = %s", (paused_message,)) == "cancelled"
    assert (
        _rows("SELECT payload->>'ignore_reason' FROM inbox_events WHERE id = %s", (paused_event,))
        == [("policy_paused",)]
    )

    # Source not in allowed_sources is dropped with audit reason.
    session = get_session_factory()()
    try:
        policy = session.query(Policy).filter(Policy.project_id == project_id).one()
        policy.paused = False
        policy.allowed_sources = ["chat", "home"]
        session.commit()
    finally:
        session.close()
    denied_event = _create_inferred_event(project_id, source="webhook", text="外部事件")
    assert _out(tasks.process_inbox(None, denied_event)) == "ignored"
    assert (
        _rows("SELECT payload->>'ignore_reason' FROM inbox_events WHERE id = %s", (denied_event,))
        == [("source_not_allowed",)]
    )
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 0

    # Restore allowed sources, test long text truncation marker.
    session = get_session_factory()()
    try:
        policy = session.query(Policy).filter(Policy.project_id == project_id).one()
        policy.allowed_sources = [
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
        session.commit()
    finally:
        session.close()
    long_text = "长" * 5000
    long_event, _long_message = _send_message(project_id, conversation_id, long_text)
    assert _out(tasks.process_inbox(None, long_event)) == "processed:accept"
    payload = _rows("SELECT payload FROM inbox_events WHERE id = %s", (long_event,))[0][0]
    assert payload["truncated"] is True
    assert payload["original_chars"] == 5000
    triage_prompt = runtime.milo_calls[-1]["prompt"]
    assert "长" * 4000 in triage_prompt
    assert "长" * 4001 not in triage_prompt


def test_concurrent_process_inbox_same_conversation_is_serialized(pipeline_env) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event1, message1 = _send_message(project_id, conversation_id, "并发第一条")
    event2, message2 = _send_message(project_id, conversation_id, "并发第二条")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda eid: tasks.process_inbox(None, eid), [event2, event1])
        )
    assert all(result.startswith("process_inbox:") for result in results)
    assert len(pipeline_env["runtime"].milo_calls) == 1
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1
    assert (
        _scalar("SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,))
        == 1
    )
    ticket_id = _scalar("SELECT id::text FROM tickets WHERE project_id = %s", (project_id,))
    from app.core.db import get_session_factory
    from app.domain.models import Ticket

    session = get_session_factory()()
    try:
        ticket = session.get(Ticket, uuid.UUID(ticket_id))
        message_ids = [entry["message_id"] for entry in ticket.mandate.get("follow_ups", [])]
        assert message2 in message_ids
    finally:
        session.close()
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message1,)) == "processing"


def test_explicit_auto_would_accept_is_promoted_and_inbox_retry(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Policy
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    session = get_session_factory()()
    try:
        policy = session.query(Policy).filter(Policy.project_id == project_id).one()
        policy.accept_mode = "auto"
        session.commit()
    finally:
        session.close()
    runtime.milo_decision = MiloDecision(
        outcome="would_accept", reason="explicit override", confidence=0.7
    )
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "自动模式显式请求")
    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"
    assert _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,)) == 1

    # Milo failure on another event can be retried via inbox card action.
    runtime.milo_decision = "broken-json"
    conv2 = _create_conversation(project_id)
    fail_event, fail_message = _send_message(project_id, conv2, "会失败后重试")
    assert _out(tasks.process_inbox(None, fail_event)) == "failed"
    card_id = _scalar(
        "SELECT id::text FROM cards WHERE project_id = %s AND kind = 'system_problem'",
        (project_id,),
    )
    assert card_id is not None
    runtime.milo_decision = MiloDecision(
        outcome="accept", reason="retry accepted", confidence=0.9
    )
    retry_out = tasks.retry_card_action(
        None, card_id, f"inbox:{fail_event}", str(project_id)
    )
    assert _out(retry_out).endswith("requeued")
    assert _out(tasks.process_inbox(None, fail_event)) == "processed:accept"
    assert _scalar("SELECT status FROM messages WHERE id = %s", (fail_message,)) == "processing"
    assert _scalar("SELECT status FROM messages WHERE id = %s", (message_id,)) == "processing"


def test_dedupe_same_event_replay_and_concurrent_ticket_guard(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(project_id, conversation_id, "只建一个工单")
    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"
    ticket_count = _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,))
    assignment_count = _scalar(
        "SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,)
    )
    decision_count = _scalar(
        "SELECT count(*) FROM decisions WHERE project_id = %s", (project_id,)
    )
    before_events = len(_events(project_id))
    assert _out(tasks.process_inbox(None, event_id)) == "idempotent"
    assert (
        _scalar("SELECT count(*) FROM tickets WHERE project_id = %s", (project_id,))
        == ticket_count
    )
    assert (
        _scalar("SELECT count(*) FROM assignments WHERE project_id = %s", (project_id,))
        == assignment_count
    )
    assert (
        _scalar("SELECT count(*) FROM decisions WHERE project_id = %s", (project_id,))
        == decision_count
    )
    assert len(_events(project_id)) == before_events
    # Ticket mandate links the inbox event and message for query/dedupe.
    from app.domain.models import Ticket

    session = get_session_factory()()
    try:
        ticket = session.scalar(
            __import__("sqlalchemy").select(Ticket).where(Ticket.project_id == project_id)
        )
        assert ticket.mandate["inbox_event_id"] == event_id
        assert _message_id == ticket.mandate["message_id"]
        assert ticket.source_id == event_id
    finally:
        session.close()

    # Expired-like / unrelated response: resume skipped when request not answered.
    assert _out(tasks.resume_requirement(None, str(uuid.uuid4()))) == "not_found"


def test_edit_queued_message_updates_inbox_text_for_milo(pipeline_env) -> None:
    from app.core.db import get_session_factory
    from app.domain.messages import update_message
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    conversation_id = _create_conversation(project_id)
    event_id, message_id = _send_message(project_id, conversation_id, "旧的错误目标")
    assert (
        _scalar("SELECT text FROM inbox_events WHERE id = %s", (event_id,))
        == "旧的错误目标"
    )

    session = get_session_factory()()
    try:
        update_message(
            session,
            uuid.UUID(message_id),
            content_set=True,
            content_raw="  改成新的正确目标  ",
            attachments_set=False,
            attachment_ids=None,
        )
        session.commit()
    finally:
        session.close()

    assert (
        _scalar("SELECT content FROM messages WHERE id = %s", (message_id,))
        == "改成新的正确目标"
    )
    assert (
        _scalar("SELECT text FROM inbox_events WHERE id = %s", (event_id,))
        == "改成新的正确目标"
    )

    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"
    prompts = [str(call["prompt"]) for call in runtime.milo_calls]
    assert prompts
    assert "改成新的正确目标" in prompts[-1]
    assert "旧的错误目标" not in prompts[-1]


def test_retry_failure_rebuilds_pending_system_problem_card_and_success_clears_it(
    pipeline_env,
) -> None:
    from app.core.db import get_session_factory
    from app.domain.cards import act_on_card
    from app.domain.tickets import create_system_problem_card
    from app.worker import tasks

    project_id = pipeline_env["project_id"]
    runtime: FakeRuntime = pipeline_env["runtime"]
    runtime.nova_results = [RuntimeError("第一次失败")]
    conversation_id = _create_conversation(project_id)
    event_id, _message_id = _send_message(project_id, conversation_id, "生成页面")
    assert _out(tasks.process_inbox(None, event_id)) == "processed:accept"
    ticket_id = _scalar(
        "SELECT id::text FROM tickets WHERE project_id = %s", (project_id,)
    )
    assignment_id = _scalar(
        "SELECT id::text FROM assignments WHERE ticket_id = %s", (ticket_id,)
    )
    assert _out(tasks.run_ticket_attempt(None, ticket_id, assignment_id)) == "failed"

    def system_cards() -> list[tuple[str, str, dict[str, Any]]]:
        return _rows(
            "SELECT id::text, state, payload FROM cards WHERE ticket_id = %s "
            "AND kind = 'system_problem' ORDER BY created_at ASC, id ASC",
            (ticket_id,),
        )

    cards = system_cards()
    assert len(cards) == 1
    first_card_id, first_state, first_payload = cards[0]
    assert first_state == "pending"
    assert first_payload["retryable"] is True
    assert first_payload["retry_target"] == f"ticket:{ticket_id}"

    # Re-failing while a pending card already exists updates it in place.
    session = get_session_factory()()
    try:
        same_card, created = create_system_problem_card(
            session,
            project_id=project_id,
            conversation_id=conversation_id,
            ticket_id=uuid.UUID(ticket_id),
            title="运行失败",
            detail="更新后的失败详情",
            retryable=True,
            retry_target=f"ticket:{ticket_id}",
        )
        session.commit()
        assert created is False
        assert str(same_card.id) == first_card_id
    finally:
        session.close()
    cards = system_cards()
    assert len(cards) == 1
    assert cards[0][2]["detail"] == "更新后的失败详情"
    assert any(
        event_type == "card.updated"
        and payload.get("card", {}).get("id") == first_card_id
        for event_type, payload, _ticket in _events(project_id)
    )

    def retry_card(card_id: str, retry_target: str) -> str:
        session = get_session_factory()()
        try:
            outcome = act_on_card(
                session, uuid.UUID(card_id), action="retry", payload={}
            )
            session.commit()
            assert outcome.retry == (card_id, retry_target, str(project_id))
        finally:
            session.close()
        assert _out(
            tasks.retry_card_action(None, card_id, retry_target, str(project_id))
        ).endswith("requeued")
        return _scalar(
            "SELECT id::text FROM assignments WHERE ticket_id = %s "
            "AND status = 'queued' ORDER BY attempt DESC LIMIT 1",
            (ticket_id,),
        )

    retry_assignment_id = retry_card(first_card_id, f"ticket:{ticket_id}")
    runtime.nova_results = [RuntimeError("第二次失败")]
    assert (
        _out(tasks.run_ticket_attempt(None, ticket_id, retry_assignment_id))
        == "failed"
    )

    cards = system_cards()
    assert len(cards) == 2
    pending = [row for row in cards if row[1] == "pending"]
    assert len(pending) == 1
    second_card_id, _, second_payload = pending[0]
    assert cards[0][0] == first_card_id and cards[0][1] == "completed"
    assert second_card_id != first_card_id
    assert second_payload["retryable"] is True
    assert second_payload["retry_target"] == f"ticket:{ticket_id}"
    problem_created = [
        payload
        for event_type, payload, _ticket in _events(project_id)
        if event_type == "card.created"
        and payload.get("card", {}).get("kind") == "system_problem"
    ]
    assert [item["card"]["id"] for item in problem_created] == [
        first_card_id,
        second_card_id,
    ]

    success_assignment_id = retry_card(second_card_id, f"ticket:{ticket_id}")
    assert (
        _out(tasks.run_ticket_attempt(None, ticket_id, success_assignment_id))
        == "completed"
    )
    assert _rows(
        "SELECT stage, outcome FROM tickets WHERE id = %s", (ticket_id,)
    ) == [("done", "delivered")]
    final_cards = system_cards()
    assert [row[0] for row in final_cards] == [first_card_id, second_card_id]
    assert all(row[1] == "completed" for row in final_cards)
    assert not any(row[1] == "pending" for row in final_cards)
