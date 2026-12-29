"""W10-FIX-B reliability regressions (F-15/F-02/F-03/F-04/F-16/F-17/F-18/F-22/P1-2).

Each test exercises a crash/race/timeout path against real Postgres:
- watchdog must not kill HITL tickets waiting for the owner and must time runs
  from the latest resume (F-15), and must finalize STOP instead of blocking (F-22);
- idempotent Procrastinate tasks carry bounded retry + periodic stalled recovery (F-02);
- crashed Milo streaming rows/events converge (F-03) and stale asset jobs are
  reclaimed (F-04);
- a running ticket has a DB run claim / per-ticket queue lock (F-16), all run
  paths pass admission (F-17), and inbox retry cannot revive a stopped ticket (F-18);
- project memory ``notes`` reach Milo prompts with a length cap (P1-2).
"""

from __future__ import annotations

import io
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from s1_02_helpers import (
    bootstrap_owner,
    create_project,
    insert_message,
    insert_request,
)
from support import execute, query

from app.agent_runtime.prompts import MiloDecision
from app.agent_runtime.types import RequirementInfo, RunResult
from app.core.db import get_session_factory
from app.domain.models import Conversation, InboxEvent
from app.main import create_app


def _owner_project(
    db_url: str, *, owner_hash: str = "owner_hash_w10_reliability"
) -> tuple[str, str]:
    """Create owner + project + conversation; return (project_id, conversation_id)."""
    from app.domain.conversations import create_conversation as domain_create_conversation
    from app.domain.workspace import create_project as domain_create_project
    from app.domain.workspace import ensure_owner

    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        project = domain_create_project(
            session,
            owner_hash,
            name="W10 reliability",
            description="",
            priority="P1",
            tags=[],
        )
        conversation = domain_create_conversation(session, project)
        session.commit()
        return str(project.id), str(conversation.id)
    finally:
        session.close()


def _insert_assignment(
    db_url: str,
    project_id: str,
    ticket_id: str,
    *,
    status: str = "running",
    started_minutes_ago: int | None = 60,
    attempt: int = 1,
) -> str:
    if started_minutes_ago is None:
        sql = (
            "INSERT INTO assignments(id, project_id, ticket_id, worker, status, attempt, "
            "started_at) VALUES (gen_random_uuid(), %s, %s, 'nova', %s, %s, NULL) "
            "RETURNING id::text"
        )
        params: tuple[object, ...] = (project_id, ticket_id, status, attempt)
    else:
        sql = (
            "INSERT INTO assignments(id, project_id, ticket_id, worker, status, attempt, "
            "started_at) VALUES (gen_random_uuid(), %s, %s, 'nova', %s, %s, "
            "now() - make_interval(mins => %s)) RETURNING id::text"
        )
        params = (project_id, ticket_id, status, attempt, started_minutes_ago)
    return query(db_url, sql, params)[0][0]


def _insert_ticket_full(
    db_url: str,
    project_id: str,
    *,
    conversation_id: str | None = None,
    stage: str = "queued",
    source_type: str = "chat",
    source_id: str | None = None,
    mandate: dict[str, Any] | None = None,
) -> str:
    return query(
        db_url,
        "INSERT INTO tickets(id, project_id, conversation_id, source_type, source_id, "
        "stage, mandate) VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s::jsonb) "
        "RETURNING id::text",
        (
            project_id,
            conversation_id,
            source_type,
            source_id,
            stage,
            json.dumps(mandate or {}),
        ),
    )[0][0]


def _insert_inbox_event(
    db_url: str,
    project_id: str,
    *,
    source: str = "chat",
    source_id: str | None = None,
    message_id: str | None = None,
    status: str = "failed",
    text: str = "测试事件",
    received_minutes_ago: int | None = None,
) -> str:
    payload = {"message_id": message_id} if message_id else {}
    received_expr = (
        f"now() - interval '{received_minutes_ago} minutes'"
        if received_minutes_ago is not None
        else "now()"
    )
    return query(
        db_url,
        "INSERT INTO inbox_events(id, project_id, source, source_id, dedupe_key, text, "
        "payload, thread_key, status, received_at) VALUES (gen_random_uuid(), %s, %s, %s, "
        f"%s, %s, %s::jsonb, %s, %s, {received_expr}) RETURNING id::text",
        (
            project_id,
            source,
            source_id,
            f"{source}:{uuid.uuid4()}",
            text,
            json.dumps(payload),
            f"thread-{uuid.uuid4()}",
            status,
        ),
    )[0][0]


class _MiloCaptureRuntime:
    """Records prompts; returns a MiloDecision and a chat reply."""

    def __init__(self, chat_reply: str = "新的回复") -> None:
        self.prompts: list[str] = []
        self.chat_reply = chat_reply

    def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
        self.prompts.append(str(prompt))
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        if kwargs.get("output_schema") is not None or kwargs.get("use_json_mode"):
            return RunResult(
                run_id=run_id,
                session_id="milo_decision_sess",
                user_id=None,
                agent_key="milo",
                agent_definition_id=None,
                status="completed",
                structured_output=MiloDecision(
                    outcome="ignore", reason="small talk", confidence=0.9
                ),
                usage={"tokens_in": 5, "tokens_out": 3},
                model={"model": "fake-milo"},
            )
        return RunResult(
            run_id=run_id,
            session_id="milo_chat_sess",
            user_id=None,
            agent_key="milo",
            agent_definition_id=None,
            status="completed",
            content=self.chat_reply,
            usage={"tokens_in": 5, "tokens_out": 3},
            model={"model": "fake-milo"},
        )


class _PausedNovaRuntime:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
        self.calls.append({"agent_ref": agent_ref, "prompt": str(prompt), **kwargs})
        time.sleep(0.2)
        return RunResult(
            run_id=f"nova_run_{len(self.calls)}",
            session_id="nova_sess",
            user_id=kwargs.get("user_id"),
            agent_key="nova",
            agent_definition_id=None,
            status="paused",
            requirements=[
                RequirementInfo(
                    requirement_id="req-concurrency-1",
                    kind="approval",
                    pause_type="confirmation",
                    tool_name="deploy_release",
                    needs_confirmation=True,
                )
            ],
            usage={"tokens_in": 10, "tokens_out": 5},
            model={"model": "fake-nova"},
            root=kwargs.get("root"),
        )


class _ResumePausedRuntime:
    """``continue_run`` pauses again with a second requirement."""

    def __init__(self) -> None:
        self.continue_calls: list[dict[str, Any]] = []

    def continue_run(self, agent_ref: Any, **kwargs: Any) -> RunResult:
        self.continue_calls.append({"agent_ref": agent_ref, **kwargs})
        return RunResult(
            run_id=kwargs.get("run_id") or "nova_run_1",
            session_id=kwargs.get("session_id") or "nova_sess",
            user_id=kwargs.get("user_id"),
            agent_key="nova",
            agent_definition_id=None,
            status="paused",
            requirements=[
                RequirementInfo(
                    requirement_id="req-after-resume",
                    kind="question",
                    pause_type="user_input",
                    tool_name="ask_color",
                    needs_user_input=True,
                )
            ],
            usage={"tokens_in": 10, "tokens_out": 5},
            model={"model": "fake-nova"},
            root=kwargs.get("root"),
        )

    def start_run(self, agent_ref: Any, prompt: Any, **kwargs: Any) -> RunResult:
        raise AssertionError("unexpected start_run during resume test")


# ---------------------------------------------------------------------------
# F-15 watchdog must not kill HITL tickets; run timeout counts from resume
# ---------------------------------------------------------------------------


def test_watchdog_survives_old_awaiting_answer_with_pending_request(
    migrated_db: str,
) -> None:
    project_id, conversation_id = _owner_project(migrated_db)
    message_id = insert_message(
        migrated_db, project_id, conversation_id, role="user", status="processing"
    )
    ticket_id = _insert_ticket_full(
        migrated_db,
        project_id,
        conversation_id=conversation_id,
        stage="awaiting_answer",
        mandate={"message_id": message_id},
    )
    assignment_id = _insert_assignment(
        migrated_db, project_id, ticket_id, status="running", started_minutes_ago=60
    )
    request_id = insert_request(
        migrated_db, project_id, ticket_id=ticket_id, status="pending", kind="approval"
    )
    execute(
        migrated_db,
        "UPDATE tickets SET created_at = now() - interval '60 minutes', "
        "updated_at = now() - interval '60 minutes' WHERE id = %s",
        (ticket_id,),
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=project_id)
    assert result["failed_tickets"] == []
    assert query(
        migrated_db, "SELECT stage, outcome FROM tickets WHERE id = %s", (ticket_id,)
    ) == [("awaiting_answer", None)]
    assert query(
        migrated_db, "SELECT status FROM assignments WHERE id = %s", (assignment_id,)
    ) == [("running",)]
    assert query(
        migrated_db, "SELECT status FROM requests WHERE id = %s", (request_id,)
    ) == [("pending",)]


def test_hitl_resume_after_long_pause_works_and_refreshes_run_anchor(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.domain.requests import respond_to_request
    from app.worker import always_on, tasks

    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_resume"
    )
    message_id = insert_message(
        migrated_db, project_id, conversation_id, role="user", status="processing"
    )
    ticket_id = _insert_ticket_full(
        migrated_db,
        project_id,
        conversation_id=conversation_id,
        stage="awaiting_answer",
        mandate={
            "message_id": message_id,
            "runtime": {
                "run_id": "nova_old_run",
                "session_id": "nova_old_sess",
                "state": "paused",
            },
        },
    )
    assignment_id = _insert_assignment(
        migrated_db, project_id, ticket_id, status="running", started_minutes_ago=60
    )
    request_id = insert_request(
        migrated_db,
        project_id,
        ticket_id=ticket_id,
        kind="approval",
        status="pending",
        payload={
            "title": "等待审批",
            "_runtime": {
                "session_id": "nova_old_sess",
                "agent_key": "nova",
                "user_id": "owner_hash_w10_resume",
                "root": None,
            },
        },
    )
    execute(
        migrated_db,
        "UPDATE tickets SET created_at = now() - interval '60 minutes', "
        "updated_at = now() - interval '60 minutes' WHERE id = %s",
        (ticket_id,),
    )

    # 60 minutes after start, while waiting on the owner: watchdog leaves it alone.
    assert always_on.watchdog_tick_once(project_id=project_id)["failed_tickets"] == []

    # The owner answers after the long pause; resume must not be swallowed.
    session = get_session_factory()()
    try:
        respond_to_request(session, uuid.UUID(request_id), action="approve", value=None)
        session.commit()
    finally:
        session.close()
    runtime = _ResumePausedRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)
    assert tasks.resume_requirement(None, request_id).endswith(":paused")
    assert len(runtime.continue_calls) == 1
    state = query(
        migrated_db,
        "SELECT stage, mandate->'runtime'->>'resumed_at' FROM tickets WHERE id = %s",
        (ticket_id,),
    )[0]
    assert state[0] == "awaiting_answer"
    assert state[1] is not None
    assert query(
        migrated_db,
        "SELECT count(*) FROM requests WHERE ticket_id = %s",
        (ticket_id,),
    ) == [(2,)]

    # Resume returned a fresh pause; even if the ticket is moved to working with
    # the old 60-minute started_at, the fresh resumed_at anchor keeps it alive.
    execute(migrated_db, "UPDATE tickets SET stage = 'working' WHERE id = %s", (ticket_id,))
    result = always_on.watchdog_tick_once(project_id=project_id)
    assert result["failed_tickets"] == []
    assert query(
        migrated_db, "SELECT stage FROM tickets WHERE id = %s", (ticket_id,)
    ) == [("working",)]

    # Once the resumed run itself exceeds the timeout, the watchdog does fail it.
    execute(
        migrated_db,
        "UPDATE tickets SET mandate = jsonb_set(mandate, '{runtime,resumed_at}', "
        "to_jsonb((now() - interval '40 minutes')::text)) WHERE id = %s",
        (ticket_id,),
    )
    result = always_on.watchdog_tick_once(project_id=project_id)
    assert result["failed_tickets"] == [ticket_id]
    assert query(
        migrated_db,
        "SELECT stage, outcome, mandate->'error'->>'code' FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("failed", "failed", "watchdog_timeout")]
    assert query(
        migrated_db, "SELECT status FROM assignments WHERE id = %s", (assignment_id,)
    ) == [("failed",)]


# ---------------------------------------------------------------------------
# F-02 bounded retry + stalled job recovery
# ---------------------------------------------------------------------------


def test_idempotent_tasks_have_bounded_retry_strategy(migrated_db: str) -> None:
    del migrated_db
    from procrastinate import exceptions

    from app.worker import tasks

    for name in (
        "process_inbox",
        "run_ticket_attempt",
        "resume_requirement",
        "cancel_ticket",
        "build_version",
        "retry_card_action",
        "run_eval",
        "asset_job",
    ):
        retry_strategy = getattr(tasks, name).retry_strategy
        assert retry_strategy is not None, f"{name} must be retried on exceptions"
        decision = retry_strategy.get_retry_decision(
            exception=RuntimeError("boom"), job=SimpleNamespace(attempts=0)
        )
        assert decision is not None and decision.retry_at is not None
        exhausted = retry_strategy.get_retry_decision(
            exception=RuntimeError("boom"),
            job=SimpleNamespace(attempts=tasks.TASK_RETRY_MAX_ATTEMPTS),
        )
        assert exhausted is None
        retry_exc = retry_strategy.get_retry_exception(
            RuntimeError("boom"), SimpleNamespace(attempts=0)
        )
        assert isinstance(retry_exc, exceptions.JobRetry)
    assert tasks.auto_name.retry_strategy is None
    assert tasks.ping.retry_strategy is None


def test_recover_stalled_jobs_requeues_orphans_and_fails_exhausted(
    migrated_db: str,
) -> None:
    from app.db import ensure_procrastinate_schema
    from app.worker import always_on

    ensure_procrastinate_schema()
    old_worker = query(
        migrated_db,
        "INSERT INTO procrastinate_workers(last_heartbeat) "
        "VALUES (now() - interval '10 minutes') RETURNING id",
    )[0][0]
    fresh_worker = query(
        migrated_db,
        "INSERT INTO procrastinate_workers(last_heartbeat) VALUES (now()) RETURNING id",
    )[0][0]

    def _job(worker_id: int | None, attempts: int = 0) -> int:
        return query(
            migrated_db,
            "INSERT INTO procrastinate_jobs(queue_name, task_name, args, status, "
            "worker_id, attempts) VALUES ('default', 'ping', '{}'::jsonb, 'doing', %s, %s) "
            "RETURNING id",
            (worker_id, attempts),
        )[0][0]

    stalled = _job(old_worker)
    orphan = _job(None)
    exhausted = _job(old_worker, attempts=always_on.DEFAULT_STALLED_JOB_MAX_ATTEMPTS)
    healthy = _job(fresh_worker)

    outcome = always_on.recover_stalled_jobs_once(timeout_seconds=30, max_attempts=3)
    assert sorted(outcome["requeued"]) == sorted([stalled, orphan])
    assert outcome["failed_exhausted"] == [exhausted]
    rows = {
        row[0]: (row[1], row[2], row[3])
        for row in query(
            migrated_db,
            "SELECT id, status, attempts, worker_id FROM procrastinate_jobs "
            "WHERE id = ANY(%s::bigint[])",
            ([stalled, orphan, exhausted, healthy],),
        )
    }
    assert rows[stalled] == ("todo", 1, None)
    assert rows[orphan] == ("todo", 1, None)
    assert rows[exhausted][0] == "failed"
    assert rows[exhausted][2] is None
    assert rows[healthy] == ("doing", 0, fresh_worker)

    second = always_on.recover_stalled_jobs_once(timeout_seconds=30, max_attempts=3)
    assert second["requeued"] == []
    assert second["failed_exhausted"] == []

    from app.worker import always_on as always_on_module

    assert "recover_stalled_jobs" in always_on_module.app.tasks
    assert "recover_stalled_jobs_periodic" in always_on_module.app.tasks
    assert ("recover_stalled_jobs_periodic", "recover_stalled_jobs") in set(
        always_on_module.app.periodic_registry.periodic_tasks
    )


# ---------------------------------------------------------------------------
# F-03 Milo streaming crash recovery + watchdog convergence
# ---------------------------------------------------------------------------


def test_milo_stream_crash_processing_row_and_event_converge(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks

    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_stream"
    )
    user_message_id = insert_message(
        migrated_db,
        project_id,
        conversation_id,
        role="user",
        status="queued",
        queue_order=1,
        content="你好",
    )
    event_id = _insert_inbox_event(
        migrated_db,
        project_id,
        source="chat",
        source_id=user_message_id,
        message_id=user_message_id,
        status="processing",
        text="你好",
        received_minutes_ago=40,
    )
    bot_id = query(
        migrated_db,
        "INSERT INTO messages(id, project_id, conversation_id, role, agent_key, status, "
        "queue_order, reply_to_message_id, content, updated_at) VALUES (gen_random_uuid(), "
        "%s, %s, 'bot', 'milo', 'processing', 0, %s, '旧的半截', "
        "now() - interval '40 minutes') RETURNING id::text",
        (project_id, conversation_id, user_message_id),
    )[0][0]
    runtime = _MiloCaptureRuntime(chat_reply="新的完整回复")
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime
    )
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **k: 1)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **k: 1)

    assert str(tasks.process_inbox(None, event_id)).endswith(":ignore")
    bots = query(
        migrated_db,
        "SELECT id::text, content, status, error FROM messages "
        "WHERE conversation_id = %s AND role = 'bot'",
        (conversation_id,),
    )
    assert len(bots) == 1
    assert bots[0][0] == bot_id
    assert bots[0][1] == "新的完整回复"
    assert bots[0][2] == "completed"
    assert bots[0][3] is None
    assert query(
        migrated_db, "SELECT status FROM inbox_events WHERE id = %s", (event_id,)
    ) == [("processed",)]
    assert query(
        migrated_db, "SELECT status FROM messages WHERE id = %s", (user_message_id,)
    ) == [("completed",)]


def test_start_milo_reply_reclaims_only_stale_processing(
    migrated_db: str,
) -> None:
    from app.core.db import get_session_factory
    from app.domain.inbox import append_milo_reply_delta, start_milo_reply

    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_reset"
    )
    user_message_id = insert_message(
        migrated_db, project_id, conversation_id, role="user", status="processing"
    )
    event_id = _insert_inbox_event(
        migrated_db,
        project_id,
        source="chat",
        source_id=user_message_id,
        message_id=user_message_id,
        status="processing",
    )

    session = get_session_factory()()
    try:
        from app.domain.models import Message

        event = session.get(InboxEvent, uuid.UUID(event_id))
        message = session.get(Message, uuid.UUID(user_message_id))
        conversation = session.get(Conversation, uuid.UUID(conversation_id))
        assert event is not None and message is not None and conversation is not None
        reply, action = start_milo_reply(
            session, event=event, message=message, conversation=conversation
        )
        session.commit()
        assert action == "created"
        append_milo_reply_delta(session, reply_id=reply.id, delta="旧 delta")
        session.commit()
        reply_id = reply.id

        # Fresh processing row: duplicate delivery skips (other worker owns it).
        fresh_reply, fresh_action = start_milo_reply(
            session, event=event, message=message, conversation=conversation
        )
        session.commit()
        assert fresh_action == "skip"
        assert fresh_reply.content == "旧 delta"

        # Stale processing row (updated_at older than threshold): reset + clear.
        execute(
            migrated_db,
            "UPDATE messages SET updated_at = now() - interval '40 minutes' WHERE id = %s",
            (str(reply_id),),
        )
        session.expire_all()
        event = session.get(InboxEvent, uuid.UUID(event_id))
        message = session.get(Message, uuid.UUID(user_message_id))
        conversation = session.get(Conversation, uuid.UUID(conversation_id))
        reset_reply, reset_action = start_milo_reply(
            session, event=event, message=message, conversation=conversation
        )
        session.commit()
        assert reset_action == "reset"
        assert reset_reply.id == reply_id
        assert reset_reply.status == "processing"
        assert reset_reply.content == ""
    finally:
        session.close()


def test_watchdog_fails_stale_bot_processing_and_inbox_event(
    migrated_db: str,
) -> None:
    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_wd_proc"
    )
    user_message_id = insert_message(
        migrated_db, project_id, conversation_id, role="user", status="queued"
    )
    bot_id = query(
        migrated_db,
        "INSERT INTO messages(id, project_id, conversation_id, role, agent_key, status, "
        "queue_order, reply_to_message_id, content, updated_at) VALUES (gen_random_uuid(), "
        "%s, %s, 'bot', 'milo', 'processing', 0, %s, '半截', "
        "now() - interval '40 minutes') RETURNING id::text",
        (project_id, conversation_id, user_message_id),
    )[0][0]
    event_id = _insert_inbox_event(
        migrated_db,
        project_id,
        source="chat",
        source_id=user_message_id,
        message_id=user_message_id,
        status="processing",
        received_minutes_ago=40,
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=project_id)
    assert result["failed_messages"] == [bot_id]
    assert result["failed_events"] == [event_id]
    bot = query(
        migrated_db,
        "SELECT status, error->>'code' FROM messages WHERE id = %s",
        (bot_id,),
    )[0]
    assert bot == ("failed", "watchdog_timeout")
    assert query(
        migrated_db,
        "SELECT status FROM inbox_events WHERE id = %s",
        (event_id,),
    ) == [("failed",)]
    assert query(
        migrated_db,
        "SELECT status, error->>'code' FROM messages WHERE id = %s",
        (user_message_id,),
    ) == [("failed", "watchdog_timeout")]
    card = query(
        migrated_db,
        "SELECT payload->>'retry_target', payload->>'retryable' FROM cards "
        "WHERE project_id = %s AND kind = 'system_problem'",
        (project_id,),
    )
    assert card and card[0][0] == f"inbox:{event_id}" and card[0][1] == "true"

    # Idempotent: second tick does not fail more rows.
    again = always_on.watchdog_tick_once(project_id=project_id)
    assert again["failed_messages"] == []
    assert again["failed_events"] == []


# ---------------------------------------------------------------------------
# F-04 asset_job crash reclaim
# ---------------------------------------------------------------------------


def test_asset_job_reclaims_stale_running_after_phase2_crash(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrated_db = provider_configured
    from app.worker import asset_jobs as asset_jobs_module

    buff = io.BytesIO()
    Image.new("RGB", (32, 24), (180, 40, 20)).save(buff, format="PNG")
    raw_png = buff.getvalue()

    with TestClient(create_app()) as client:
        monkeypatch.setattr("app.api.assets._enqueue_asset_job", lambda **_: None)
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, migrated_db)
        response = client.post(
            f"/api/projects/{project['id']}/assets",
            headers=headers,
            files={"file": ("photo.png", raw_png, "image/png")},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        asset_id = body["asset"]["id"]
        job_id = body["job_id"]

    real_generate = asset_jobs_module._generate
    crash = {"on": True}

    def _crashing_generate(snapshot: dict[str, Any]):
        if crash["on"]:
            raise SystemExit(137)  # simulate SIGKILL between phase 1 and phase 3
        return real_generate(snapshot)

    monkeypatch.setattr(asset_jobs_module, "_generate", _crashing_generate)
    with pytest.raises(SystemExit):
        asset_jobs_module.process_asset_job(job_id)
    assert query(
        migrated_db,
        "SELECT status, attempts FROM asset_jobs WHERE id = %s",
        (job_id,),
    ) == [("running", 1)]

    # Fresh lease: a duplicate delivery must not double-process.
    crash["on"] = False
    assert asset_jobs_module.process_asset_job(job_id) == "idempotent"
    assert query(
        migrated_db, "SELECT status FROM asset_jobs WHERE id = %s", (job_id,)
    ) == [("running",)]

    # Lease expired: redelivery reclaims and completes the job.
    execute(
        migrated_db,
        "UPDATE asset_jobs SET started_at = now() - interval '40 minutes' WHERE id = %s",
        (job_id,),
    )
    assert asset_jobs_module.process_asset_job(job_id) == "succeeded"
    assert query(
        migrated_db,
        "SELECT status, attempts FROM asset_jobs WHERE id = %s",
        (job_id,),
    ) == [("succeeded", 2)]
    assert query(
        migrated_db,
        "SELECT status FROM assets WHERE id = %s",
        (asset_id,),
    ) == [("ready",)]


# ---------------------------------------------------------------------------
# F-16 run claim + queueing lock + requirement dedupe
# ---------------------------------------------------------------------------


def test_concurrent_ticket_attempts_start_only_one_nova_run(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent_runtime import dispatch
    from app.worker import tasks

    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_claim"
    )
    message_id = insert_message(
        migrated_db, project_id, conversation_id, role="user", status="queued"
    )
    ticket_id = _insert_ticket_full(
        migrated_db,
        project_id,
        conversation_id=conversation_id,
        stage="queued",
        mandate={"message_id": message_id},
    )
    assignment_id = _insert_assignment(
        migrated_db, project_id, ticket_id, status="queued", started_minutes_ago=None
    )
    runtime = _PausedNovaRuntime()
    monkeypatch.setattr(dispatch, "get_default_runtime", lambda **_: runtime)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **_: 1)
    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)

    barrier = threading.Barrier(2)

    def _run(_: int) -> str:
        barrier.wait(timeout=10)
        return str(tasks.run_ticket_attempt(None, ticket_id, assignment_id))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(str(value).rsplit(":", 1)[-1] for value in pool.map(_run, [0, 1]))
    assert results == ["already_running", "paused"]
    assert len(runtime.calls) == 1
    assert query(
        migrated_db,
        "SELECT count(*) FROM requests WHERE ticket_id = %s",
        (ticket_id,),
    ) == [(1,)]
    assert query(
        migrated_db,
        "SELECT count(*) FROM cards WHERE ticket_id = %s AND kind = 'approval'",
        (ticket_id,),
    ) == [(1,)]
    assert query(
        migrated_db,
        "SELECT status FROM assignments WHERE id = %s",
        (assignment_id,),
    ) == [("running",)]


def test_run_ticket_attempt_enqueue_uses_per_ticket_queueing_lock(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del migrated_db
    from app.worker import tasks

    calls: list[dict[str, Any]] = []

    def _fake_defer(task: Any, task_name: str, **kwargs: Any) -> int:
        calls.append({"task_name": task_name, **kwargs})
        return 1

    monkeypatch.setattr(tasks, "_defer", _fake_defer)
    tasks.enqueue_run_ticket_attempt("ticket-1", "assignment-1")
    tasks.enqueue_run_ticket_attempt("ticket-1", "assignment-1", delay_seconds=5)
    assert calls[0]["queueing_lock"] == "run_ticket_attempt:ticket-1"
    assert calls[1]["queueing_lock"] == "run_ticket_attempt:ticket-1:assignment-1"
    assert calls[1]["delay_seconds"] == 5
    tasks.enqueue_asset_job("job-1")
    assert calls[2]["queueing_lock"] == "asset_job:job-1"


def test_create_requests_from_requirements_is_idempotent_per_requirement(
    migrated_db: str,
) -> None:
    from app.agent_runtime.hitl import create_requests_from_requirements

    project_id, _conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_req"
    )
    ticket_id = _insert_ticket_full(
        migrated_db, project_id, stage="awaiting_answer"
    )
    requirement = RequirementInfo(
        requirement_id="req-dedupe-1",
        kind="approval",
        pause_type="confirmation",
        tool_name="deploy_release",
        needs_confirmation=True,
    )
    session = get_session_factory()()
    try:
        first = create_requests_from_requirements(
            session,
            project_id=project_id,
            requirements=[requirement],
            run_id="nova_run_dedupe",
            session_id="nova_sess",
            agent_key="nova",
            ticket_id=ticket_id,
        )
        session.commit()
        second = create_requests_from_requirements(
            session,
            project_id=project_id,
            requirements=[requirement],
            run_id="nova_run_dedupe",
            session_id="nova_sess",
            agent_key="nova",
            ticket_id=ticket_id,
        )
        session.commit()
        assert len(first) == 1 and len(second) == 1
        assert second[0].request_id == first[0].request_id
        assert second[0].card_id == first[0].card_id
    finally:
        session.close()
    assert query(
        migrated_db,
        "SELECT count(*) FROM requests WHERE ticket_id = %s",
        (ticket_id,),
    ) == [(1,)]
    assert query(
        migrated_db,
        "SELECT count(*) FROM cards WHERE ticket_id = %s",
        (ticket_id,),
    ) == [(1,)]


# ---------------------------------------------------------------------------
# F-17 working-ticket path must still pass admission
# ---------------------------------------------------------------------------


def test_working_ticket_recovery_passes_run_admission(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import attempt, tasks

    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_admit"
    )
    message_id = insert_message(
        migrated_db, project_id, conversation_id, role="user", status="processing"
    )
    ticket_id = _insert_ticket_full(
        migrated_db,
        project_id,
        conversation_id=conversation_id,
        stage="working",
        mandate={"message_id": message_id},
    )
    assignment_id = _insert_assignment(
        migrated_db, project_id, ticket_id, status="running", started_minutes_ago=1
    )

    acquired: list[list[tuple[str, int]]] = []

    def _grant(requests: list[tuple[str, int]]):
        acquired.append(requests)
        return None, None

    monkeypatch.setattr(attempt._WORKER_RUN_LIMITER, "acquire_many", _grant)
    monkeypatch.setattr(
        attempt, "_run_ticket_attempt", lambda ticket_id_str, assignment_id_str=None: "started"
    )
    outcome = tasks.run_ticket_attempt(None, ticket_id, assignment_id)
    assert outcome.endswith(":started")
    assert len(acquired) == 1
    keys = {key for key, _limit in acquired[0]}
    assert "run:global" in keys
    assert any(key.startswith("run:owner:") for key in keys)

    deferred: list[dict[str, Any]] = []
    monkeypatch.setattr(
        attempt._WORKER_RUN_LIMITER,
        "acquire_many",
        lambda requests: ("run:global", None),
    )
    monkeypatch.setattr(
        tasks,
        "enqueue_run_ticket_attempt",
        lambda **kwargs: deferred.append(kwargs) or 1,
    )
    ran: list[str] = []
    monkeypatch.setattr(
        attempt,
        "_run_ticket_attempt",
        lambda ticket_id_str, assignment_id_str=None: ran.append(ticket_id_str) or "started",
    )
    outcome = tasks.run_ticket_attempt(None, ticket_id, assignment_id)
    assert outcome.endswith("deferred:runs_global")
    assert ran == []
    assert deferred and deferred[0]["ticket_id"] == ticket_id
    assert deferred[0]["delay_seconds"] >= 1


# ---------------------------------------------------------------------------
# F-18 inbox retry honors conversation lock + STOP state
# ---------------------------------------------------------------------------


def _failed_inbox_ticket(
    db_url: str,
    project_id: str,
    conversation_id: str,
    *,
    cancel_requested: bool = False,
) -> tuple[str, str]:
    message_id = insert_message(
        db_url, project_id, conversation_id, role="user", status="failed"
    )
    event_id = _insert_inbox_event(
        db_url,
        project_id,
        source="chat",
        source_id=message_id,
        message_id=message_id,
        status="failed",
    )
    cancel_sql = "now()" if cancel_requested else "NULL"
    ticket_id = query(
        db_url,
        "INSERT INTO tickets(id, project_id, conversation_id, source_type, source_id, "
        f"stage, outcome, mandate, cancel_requested_at) VALUES (gen_random_uuid(), %s, %s, "
        f"'chat', %s, 'failed', 'failed', %s::jsonb, {cancel_sql}) RETURNING id::text",
        (
            project_id,
            conversation_id,
            event_id,
            json.dumps({"inbox_event_id": event_id, "message_id": message_id}),
        ),
    )[0][0]
    return event_id, ticket_id


def test_retry_card_action_inbox_requires_lock_and_respects_stop(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import tasks

    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_retry"
    )
    event_id, ticket_id = _failed_inbox_ticket(
        migrated_db, project_id, conversation_id, cancel_requested=True
    )
    enqueued: list[str] = []
    monkeypatch.setattr(
        tasks, "enqueue_process_inbox", lambda **kwargs: enqueued.append("x") or 1
    )

    outcome = tasks.retry_card_action(
        None, str(uuid.uuid4()), f"inbox:{event_id}", project_id
    )
    assert str(outcome).endswith(":cancelled")
    assert enqueued == []
    assert query(
        migrated_db,
        "SELECT stage, outcome, cancel_requested_at IS NOT NULL FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("failed", "failed", True)]
    assert query(
        migrated_db, "SELECT status FROM inbox_events WHERE id = %s", (event_id,)
    ) == [("failed",)]

    # Concurrent cancel vs retry: STOP state wins, the ticket never goes queued.
    barrier = threading.Barrier(2)

    def _retry() -> str:
        barrier.wait(timeout=10)
        return str(
            tasks.retry_card_action(None, str(uuid.uuid4()), f"inbox:{event_id}", project_id)
        )

    def _cancel() -> str:
        barrier.wait(timeout=10)
        return str(tasks.cancel_ticket(None, ticket_id, project_id, conversation_id))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_retry), pool.submit(_cancel)]
        values = [future.result(timeout=15) for future in futures]
    assert all(isinstance(value, str) for value in values)
    assert query(
        migrated_db,
        "SELECT stage, outcome, cancel_requested_at IS NOT NULL FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("failed", "failed", True)]
    assert query(
        migrated_db, "SELECT status FROM inbox_events WHERE id = %s", (event_id,)
    ) == [("failed",)]
    assert enqueued == []


# ---------------------------------------------------------------------------
# F-22 watchdog executes STOP instead of blocking/failing and keeps the flag
# ---------------------------------------------------------------------------


def test_watchdog_routes_stop_requested_stale_tickets_to_stopped(
    migrated_db: str,
) -> None:
    project_id, conversation_id = _owner_project(
        migrated_db, owner_hash="owner_hash_w10_wd_stop"
    )
    queued_ticket = _insert_ticket_full(
        migrated_db, project_id, conversation_id=conversation_id, stage="queued"
    )
    queued_assignment = _insert_assignment(
        migrated_db, project_id, queued_ticket, status="queued", started_minutes_ago=None
    )
    execute(
        migrated_db,
        "UPDATE tickets SET created_at = now() - interval '30 minutes', "
        "updated_at = now() - interval '30 minutes', cancel_requested_at = now() "
        "WHERE id = %s",
        (queued_ticket,),
    )
    working_ticket = _insert_ticket_full(
        migrated_db, project_id, conversation_id=conversation_id, stage="working"
    )
    working_assignment = _insert_assignment(
        migrated_db, project_id, working_ticket, status="queued", started_minutes_ago=None
    )
    execute(
        migrated_db,
        "UPDATE tickets SET created_at = now() - interval '30 minutes', "
        "updated_at = now() - interval '30 minutes', cancel_requested_at = now() "
        "WHERE id = %s",
        (working_ticket,),
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=project_id)
    assert sorted(result["stopped_tickets"]) == sorted([queued_ticket, working_ticket])
    assert result["failed_tickets"] == []
    assert result["blocked_tickets"] == []
    rows = {
        row[0]: (row[1], row[2], row[3])
        for row in query(
            migrated_db,
            "SELECT id::text, stage, outcome, cancel_requested_at IS NOT NULL "
            "FROM tickets WHERE project_id = %s",
            (project_id,),
        )
    }
    assert rows[queued_ticket] == ("done", "stopped", True)
    assert rows[working_ticket] == ("done", "stopped", True)
    assert query(
        migrated_db,
        "SELECT status FROM assignments WHERE id = ANY(%s::uuid[])",
        ([queued_assignment, working_assignment],),
    ) == [("cancelled",), ("cancelled",)]
    assert query(
        migrated_db,
        "SELECT count(*) FROM cards WHERE project_id = %s AND kind = 'system_problem'",
        (project_id,),
    ) == [(0,)]


# ---------------------------------------------------------------------------
# P1-2 project memory notes injected into Milo prompts (cap + empty)
# ---------------------------------------------------------------------------


def test_milo_prompts_include_capped_memory_notes(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.domain.conversations import ensure_main_conversation
    from app.domain.memory import put_memory_file
    from app.domain.messages import enqueue_message
    from app.domain.workspace import create_project as domain_create_project
    from app.domain.workspace import ensure_owner
    from app.worker import tasks

    owner_hash = "owner_hash_w10_memory_cap"
    sentinel = "W10-MEMORY-OVER-CAP"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        project = domain_create_project(
            session,
            owner_hash,
            name="W10 memory cap",
            description="",
            priority="P1",
            tags=[],
        )
        put_memory_file(session, project, "notes", content="A" * 9000 + sentinel)
        conversation, _ = ensure_main_conversation(session, project)
        session.commit()
        conversation_id = str(conversation.id)
        project_id = str(project.id)
    finally:
        session.close()

    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **k: 1)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **k: 1)
    runtime = _MiloCaptureRuntime()
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime
    )
    session = get_session_factory()()
    try:
        conversation_row = session.get(Conversation, uuid.UUID(conversation_id))
        outcome = enqueue_message(
            session,
            conversation_row,
            content_raw="记住这个偏好",
            attachment_ids=[],
            source="chat",
            response_builder=lambda _message, payload: payload,
        )
        session.commit()
        event_id = outcome.inbox_event_id
        assert event_id is not None
    finally:
        session.close()

    tasks.process_inbox(None, event_id)
    notes_prompts = [p for p in runtime.prompts if "Project memory notes:" in p]
    assert notes_prompts, runtime.prompts
    for prompt in notes_prompts:
        notes_section = prompt.split("Project memory notes:\n", 1)[1]
        assert notes_section.startswith("A" * 100)
        assert "A" * 8000 in notes_section
        assert "A" * 8001 not in notes_section
        assert sentinel not in prompt
    assert query(
        migrated_db,
        "SELECT count(*) FROM memory_files WHERE project_id = %s",
        (project_id,),
    ) == [(1,)]


def test_milo_prompts_omit_empty_memory_notes(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.domain.conversations import ensure_main_conversation
    from app.domain.memory import put_memory_file
    from app.domain.messages import enqueue_message
    from app.domain.workspace import create_project as domain_create_project
    from app.domain.workspace import ensure_owner
    from app.worker import tasks

    owner_hash = "owner_hash_w10_memory_empty"
    session = get_session_factory()()
    try:
        ensure_owner(session, owner_hash)
        project = domain_create_project(
            session,
            owner_hash,
            name="W10 memory empty",
            description="",
            priority="P1",
            tags=[],
        )
        put_memory_file(session, project, "notes", content="   \n  ")
        conversation, _ = ensure_main_conversation(session, project)
        session.commit()
        conversation_id = str(conversation.id)
    finally:
        session.close()

    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **k: 1)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **k: 1)
    runtime = _MiloCaptureRuntime()
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime
    )
    session = get_session_factory()()
    try:
        conversation_row = session.get(Conversation, uuid.UUID(conversation_id))
        outcome = enqueue_message(
            session,
            conversation_row,
            content_raw="普通打招呼",
            attachment_ids=[],
            source="chat",
            response_builder=lambda _message, payload: payload,
        )
        session.commit()
        event_id = outcome.inbox_event_id
        assert event_id is not None
    finally:
        session.close()

    tasks.process_inbox(None, event_id)
    assert runtime.prompts
    assert all("Project memory notes:" not in prompt for prompt in runtime.prompts)
