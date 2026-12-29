"""W10-5 characterization tests for known open gaps (docs/retrospective.md §5.1).

Each test states the *desired* guard and is marked ``xfail(strict=True)`` while
the product code still allows the gap: when the gap is fixed the test XPASSes
and fails loudly so the marker gets removed. Product code is intentionally not
modified by W10-5.

Covered findings:
* §5.1 #3 — Milo's ``update_issue`` tool can move an Issue straight to done
  without an explicit owner acceptance.
* §5.1 #1 — project memory notes (``notes`` file) are never passed into Milo's
  decision/chat prompts, so ``remember`` facts are invisible to the model.
* §5.1 #7 — ``POST /api/issues/{id}/dispatch`` checks preconditions before the
  Idempotency-Key lookup, so a retry after a ticket exists returns 409 instead
  of replaying the original 202 event.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from s1_02_helpers import (
    bootstrap_owner,
    create_conversation,
    create_project,
)
from support import execute, query

from app.agent_runtime.prompts import MiloDecision
from app.agent_runtime.types import RunResult
from app.main import create_app

OWNER_HASH = "owner_hash_w10_gaps"


class _PromptCaptureRuntime:
    """Deterministic runtime double that records every prompt it receives."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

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
                    outcome="ignore",
                    reason="small talk",
                    confidence=0.9,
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
            content="好的。",
            structured_output=None,
            usage={"tokens_in": 5, "tokens_out": 3},
            model={"model": "fake-milo"},
        )


@pytest.mark.xfail(
    strict=True,
    reason="retrospective §5.1 #3: Milo update_issue lacks a done-approval guard",
)
def test_milo_update_issue_cannot_mark_issue_done(migrated_db: str) -> None:
    from app.agent_runtime.milo_tools import (
        MiloToolContext,
        reset_milo_context,
        set_milo_context,
        update_issue,
    )
    from app.core.db import get_session_factory
    from app.domain.issues import create_issue
    from app.domain.workspace import create_project, ensure_owner

    session = get_session_factory()()
    try:
        ensure_owner(session, OWNER_HASH)
        project = create_project(
            session,
            OWNER_HASH,
            name="W10 gap project",
            description="",
            priority="P1",
            tags=[],
        )
        issue, _event_id = create_issue(
            session, project, title="待验收任务", auto_dispatch=False
        )
        session.commit()
        project_id = str(project.id)
        issue_id = str(issue.id)
    finally:
        session.close()

    token = set_milo_context(
        MiloToolContext(
            owner_token_hash=OWNER_HASH,
            project_id=project_id,
            conversation_id=None,
        )
    )
    try:
        result = update_issue(issue_id, status="done")
    finally:
        reset_milo_context(token)

    assert result.get("ok") is False, result
    assert query(
        migrated_db, "SELECT status FROM issues WHERE id = %s", (issue_id,)
    ) == [("todo",)]


@pytest.mark.xfail(
    strict=True,
    reason="retrospective §5.1 #1: project memory notes are not injected into Milo prompts",
)
def test_milo_prompts_include_project_memory_notes(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.db import get_session_factory
    from app.domain.conversations import ensure_main_conversation
    from app.domain.memory import put_memory_file
    from app.domain.messages import enqueue_message
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import tasks

    sentinel = "W10-MEMORY-SENTINEL-深色主题偏好"
    session = get_session_factory()()
    try:
        ensure_owner(session, OWNER_HASH)
        project = create_project(
            session,
            OWNER_HASH,
            name="W10 memory project",
            description="",
            priority="P1",
            tags=[],
        )
        put_memory_file(
            session,
            project,
            "notes",
            content=f"- 用户偏好深色主题\n- {sentinel}\n",
        )
        conversation, _ = ensure_main_conversation(session, project)
        session.commit()
        conversation_id = str(conversation.id)
        project_id = str(project.id)
    finally:
        session.close()

    monkeypatch.setattr(tasks, "enqueue_run_ticket_attempt", lambda *a, **k: 1)
    monkeypatch.setattr(tasks, "enqueue_process_inbox", lambda **k: 1)
    monkeypatch.setattr(tasks, "enqueue_auto_name", lambda **k: 1)
    runtime = _PromptCaptureRuntime()
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime", lambda **_: runtime
    )

    from app.domain.models import Conversation

    session = get_session_factory()()
    try:
        conversation_row = session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation_row is not None
        outcome = enqueue_message(
            session,
            conversation_row,
            content_raw="请做一个深色主题的页面",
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
    assert runtime.prompts, "Milo decision call must have happened"
    assert query(
        migrated_db, "SELECT count(*) FROM memory_files WHERE project_id = %s", (project_id,)
    )[0][0] == 1
    assert any(sentinel in prompt for prompt in runtime.prompts), (
        "project memory notes must be injected into Milo's prompt"
    )


@pytest.mark.xfail(
    strict=True,
    reason="retrospective §5.1 #7: dispatch replay after a ticket exists returns 409",
)
def test_issue_dispatch_idempotent_replay_after_ticket_created(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.issues._enqueue_process_inbox", lambda **_: 1)

    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        issue_response = client.post(
            f"/api/projects/{project['id']}/issues",
            headers=headers,
            json={
                "title": "幂等派发重放",
                "assignee_type": "agent",
                "assignee_agent_id": agents["nova"],
            },
        )
        assert issue_response.status_code == 201, issue_response.text
        issue_id = issue_response.json()["id"]
        payload = {
            "conversation_id": conversation["id"],
            "instruction": "优先修复移动端布局",
        }
        dispatch_url = f"/api/issues/{issue_id}/dispatch"
        idem_headers = {**headers, "Idempotency-Key": "w10-dispatch-key"}

        first = client.post(dispatch_url, headers=idem_headers, json=payload)
        assert first.status_code == 202, first.text
        first_event_id = first.json()["event_id"]

        # Simulate the Inbox event having created its ticket before the client
        # retries the same request (network timeout / client retry).
        execute(
            provider_configured,
            "INSERT INTO tickets(id, project_id, issue_id, source_type, stage) "
            "VALUES (gen_random_uuid(), %s, %s, 'issue', 'working')",
            (project["id"], issue_id),
        )

        replay = client.post(dispatch_url, headers=idem_headers, json=payload)
        assert replay.status_code == 202, replay.text
        assert replay.json()["event_id"] == first_event_id
