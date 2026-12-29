"""W7 formal/quality edge tests: real Postgres races and boundary conditions.

Covers the gaps left by the existing S1/W2 suites:
- queue capacity counts only active user messages; concurrent enqueue order
- concurrent Idempotency-Key enqueue and conflicting HITL answers
- watchdog recovery of stale committed resume claims (awaiting_answer)
- watchdog stuck/working/scope/request-expiry boundaries
- publish slug lock after unpublish and restore never moving published
- concurrent restore replay on one Idempotency-Key
"""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from s1_02_helpers import (
    QueueRecorder,
    bootstrap_owner,
    create_conversation,
    create_project,
    event_count,
    insert_card,
    insert_message,
    insert_request,
    insert_ticket,
    install_recorder,
)
from s1_06_helpers import bootstrap_project, insert_artifact, insert_version
from support import execute, query

from app.core.db import get_session_factory, session_scope
from app.core.errors import AppError
from app.domain.idempotency import IdempotencyRequest
from app.domain.messages import enqueue_message
from app.domain.models import Conversation
from app.domain.requests import respond_to_request
from app.main import create_app


def _insert_assignment(
    db_url: str,
    project_id: str,
    ticket_id: str,
    *,
    status: str = "running",
    started_minutes_ago: int | None = 30,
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


def _age_ticket(db_url: str, ticket_id: str, minutes: int = 30) -> None:
    execute(
        db_url,
        "UPDATE tickets SET created_at = now() - make_interval(mins => %s), "
        "updated_at = now() - make_interval(mins => %s) WHERE id = %s",
        (minutes, minutes, ticket_id),
    )


def _create_request_with_card(
    db_url: str,
    project_id: str,
    *,
    kind: str = "approval",
    ticket_id: str | None = None,
    conversation_id: str | None = None,
) -> tuple[str, str]:
    payload = {"title": "W7 请求"}
    request_id = insert_request(
        db_url,
        project_id,
        kind=kind,
        payload=payload,
        ticket_id=ticket_id,
        conversation_id=conversation_id,
    )
    card_id = insert_card(
        db_url,
        project_id,
        kind=kind,
        state="pending",
        payload=payload,
        request_id=request_id,
        ticket_id=ticket_id,
        conversation_id=conversation_id,
    )
    execute(
        db_url,
        "UPDATE requests SET card_id = %s WHERE id = %s",
        (card_id, request_id),
    )
    return request_id, card_id


def test_enqueue_capacity_counts_only_active_user_messages(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        pid = project["id"]
        cid = conversation["id"]
        for order in range(1, 19):
            insert_message(
                provider_configured,
                pid,
                cid,
                status="queued",
                queue_order=order,
                content=f"queued-{order}",
            )
        processing_id = insert_message(
            provider_configured,
            pid,
            cid,
            status="processing",
            queue_order=19,
            content="processing",
        )
        for order, status in ((20, "cancelled"), (21, "failed"), (22, "completed")):
            insert_message(
                provider_configured,
                pid,
                cid,
                status=status,
                queue_order=order,
                content=f"{status}-{order}",
            )
        bot_id = insert_message(
            provider_configured,
            pid,
            cid,
            role="bot",
            status="queued",
            queue_order=23,
            content="bot-reply",
        )

        url = f"/api/conversations/{cid}/messages"
        # 18 queued + 1 processing = 19 active user messages; terminal, cancelled
        # and bot rows must not count, so the 20th active slot is still allowed.
        boundary = client.post(url, headers=headers, json={"content": " 边界第 20 条 "})
        assert boundary.status_code == 202, boundary.text
        assert boundary.json()["queue_order"] == 23
        assert boundary.json()["content"] == "边界第 20 条"

        overflow = client.post(url, headers=headers, json={"content": "第 21 条"})
        assert overflow.status_code == 409
        assert overflow.json()["error"]["code"] == "message_queue_full"
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (cid,),
        ) == [(24,)]
        assert event_count(provider_configured, pid, "message.created") == 1

        # Cancelling one queued message frees exactly one slot; processing still holds one.
        cancellable = query(
            provider_configured,
            "SELECT id::text FROM messages WHERE conversation_id = %s "
            "AND role = 'user' AND status = 'queued' ORDER BY queue_order LIMIT 1",
            (cid,),
        )[0][0]
        assert cancellable != processing_id and cancellable != bot_id
        cancelled = client.delete(f"/api/messages/{cancellable}", headers=headers)
        assert cancelled.status_code == 200, cancelled.text

        replacement = client.post(url, headers=headers, json={"content": "补位"})
        assert replacement.status_code == 202, replacement.text
        assert replacement.json()["queue_order"] == 24
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (cid,),
        ) == [(25,)]
        assert event_count(provider_configured, pid, "message.created") == 2
        assert len(recorder.for_task("process_inbox")) == 2


def test_concurrent_enqueue_same_idempotency_key_creates_one_message(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
    pid = project["id"]
    cid = conversation["id"]
    owner_hash = query(
        provider_configured, "SELECT token_hash FROM owners ORDER BY created_at LIMIT 1"
    )[0][0]
    route = f"POST /api/conversations/{cid}/messages"
    barrier = threading.Barrier(2)

    def send(_: int) -> tuple[bool | None, str]:
        session = get_session_factory()()
        try:
            conv = session.get(Conversation, uuid.UUID(cid))
            assert conv is not None
            barrier.wait(timeout=10)
            outcome = enqueue_message(
                session,
                conv,
                content_raw="幂等并发消息",
                attachment_ids=[],
                source="chat",
                response_builder=lambda _message, payload: payload,
                idempotency=IdempotencyRequest(
                    owner_token_hash=owner_hash,
                    route=route,
                    key="race-key",
                    request_hash="fingerprint-1",
                ),
            )
            session.commit()
            return outcome.replayed, str(outcome.response_body["id"])
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, range(2)))

    assert sorted(bool(replayed) for replayed, _ in results) == [False, True]
    assert len({message_id for _, message_id in results}) == 1
    message_id = results[0][1]
    assert query(
        provider_configured,
        "SELECT count(*) FROM messages WHERE conversation_id = %s",
        (cid,),
    ) == [(1,)]
    assert query(
        provider_configured,
        "SELECT count(*) FROM inbox_events WHERE source_id = %s",
        (message_id,),
    ) == [(1,)]
    assert event_count(provider_configured, pid, "message.created") == 1
    assert query(
        provider_configured,
        "SELECT count(*) FROM idempotency_keys WHERE key = 'race-key'",
    ) == [(1,)]


def test_concurrent_reverse_dependencies_do_not_create_cycle(
    provider_configured: str,
) -> None:
    from app.domain.issues import add_dependency
    from app.domain.models import Issue

    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(
            client, headers, provider_configured, name="W10 并发依赖"
        )
        created: list[str] = []
        for title in ("依赖 A", "依赖 B"):
            response = client.post(
                f"/api/projects/{project['id']}/issues",
                headers=headers,
                json={
                    "title": title,
                    "assignee_type": "agent",
                    "assignee_agent_id": agents["nova"],
                },
            )
            assert response.status_code == 201, response.text
            created.append(response.json()["id"])
    issue_a, issue_b = created
    barrier = threading.Barrier(2)

    def add_edge(issue_id: str, depends_on_id: str) -> object:
        session = get_session_factory()()
        try:
            issue = session.get(Issue, uuid.UUID(issue_id))
            assert issue is not None
            barrier.wait(timeout=10)
            add_dependency(session, issue, depends_on_id)
            session.commit()
            return True
        except AppError as exc:
            session.rollback()
            return exc.code
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(add_edge, issue_a, issue_b)
        second = pool.submit(add_edge, issue_b, issue_a)
        results = [first.result(), second.result()]

    assert results.count(True) == 1, results
    assert results.count("issue_dependency_cycle") == 1, results
    assert query(
        provider_configured,
        "SELECT count(*) FROM issue_dependencies WHERE issue_id IN (%s, %s)",
        (issue_a, issue_b),
    ) == [(1,)]


def test_concurrent_ensure_main_conversation_creates_one(
    provider_configured: str,
) -> None:
    from app.domain.conversations import ensure_main_conversation
    from app.domain.models import Project

    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(
            client, headers, provider_configured, name="W10 主会话并发"
        )
    pid = project["id"]
    barrier = threading.Barrier(2)

    def ensure(_: int) -> tuple[str, bool]:
        session = get_session_factory()()
        try:
            proj = session.get(Project, uuid.UUID(pid))
            assert proj is not None
            barrier.wait(timeout=10)
            conversation, created = ensure_main_conversation(session, proj)
            session.commit()
            return str(conversation.id), created
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(ensure, range(2)))

    assert len({conversation_id for conversation_id, _ in results}) == 1
    assert sorted(created for _, created in results) == [False, True]
    assert query(
        provider_configured,
        "SELECT count(*) FROM conversations WHERE project_id = %s",
        (pid,),
    ) == [(1,)]
    assert event_count(provider_configured, pid, "conversation.created") == 1


def test_concurrent_enqueue_without_key_assigns_unique_queue_orders(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
    pid = project["id"]
    cid = conversation["id"]
    barrier = threading.Barrier(4)

    def send(index: int) -> int:
        session = get_session_factory()()
        try:
            conv = session.get(Conversation, uuid.UUID(cid))
            assert conv is not None
            barrier.wait(timeout=10)
            outcome = enqueue_message(
                session,
                conv,
                content_raw=f"并发消息 {index}",
                attachment_ids=[],
                source="chat",
                response_builder=lambda _message, payload: payload,
            )
            session.commit()
            assert outcome.message is not None
            return int(outcome.message.queue_order)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        orders = list(pool.map(send, range(4)))

    assert sorted(orders) == [1, 2, 3, 4]
    rows = query(
        provider_configured,
        "SELECT queue_order, status, role FROM messages WHERE conversation_id = %s "
        "ORDER BY queue_order",
        (cid,),
    )
    assert rows == [(1, "queued", "user"), (2, "queued", "user"),
                    (3, "queued", "user"), (4, "queued", "user")]
    assert query(
        provider_configured,
        "SELECT count(*) FROM inbox_events WHERE project_id = %s AND source = 'chat'",
        (pid,),
    ) == [(4,)]
    assert event_count(provider_configured, pid, "message.created") == 4


def test_empty_conversation_message_list_and_invalid_cursor(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        pid = project["id"]
        cid = conversation["id"]
        base = f"/api/conversations/{cid}/messages"

        empty = client.get(base, headers=headers)
        assert empty.status_code == 200
        assert empty.json() == {"items": [], "next_cursor": None}

        for status in ("queued", "processing", "completed"):
            filtered = client.get(f"{base}?status={status}", headers=headers)
            assert filtered.status_code == 200
            assert filtered.json() == {"items": [], "next_cursor": None}

        bad_cursor = client.get(f"{base}?cursor=not-a-cursor", headers=headers)
        assert bad_cursor.status_code == 422
        assert bad_cursor.json()["error"]["code"] == "validation_error"

        bot_id = insert_message(
            provider_configured,
            pid,
            cid,
            role="bot",
            status="completed",
            queue_order=0,
            content="only bot",
        )
        listed = client.get(base, headers=headers)
        assert listed.status_code == 200
        assert listed.json()["next_cursor"] is None
        assert [item["id"] for item in listed.json()["items"]] == [bot_id]
        assert listed.json()["items"][0]["role"] == "bot"


def test_concurrent_conflicting_request_answers_only_first_wins(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        ticket_id = insert_ticket(
            provider_configured,
            project["id"],
            conversation_id=conversation["id"],
            stage="awaiting_answer",
        )
        request_id, card_id = _create_request_with_card(
            provider_configured,
            project["id"],
            ticket_id=ticket_id,
            conversation_id=conversation["id"],
        )
    barrier = threading.Barrier(2)

    def respond(action: str) -> tuple[str, object]:
        session = get_session_factory()()
        try:
            barrier.wait(timeout=10)
            outcome = respond_to_request(
                session,
                uuid.UUID(request_id),
                action=action,
                value="锁定",
            )
            session.commit()
            return (
                "ok",
                (outcome.idempotent, outcome.enqueue_resume, outcome.request.action),
            )
        except AppError as exc:
            session.rollback()
            return ("error", exc.code)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(respond, ("approve", "deny")))

    accepted = [value for kind, value in results if kind == "ok"]
    rejected = [value for kind, value in results if kind == "error"]
    assert len(accepted) == 1
    assert rejected == ["request_already_answered"]
    assert accepted[0][0] is False
    assert accepted[0][1] is True
    assert query(
        provider_configured,
        "SELECT status, action, value FROM requests WHERE id = %s",
        (request_id,),
    ) == [("answered", accepted[0][2], "锁定")]
    assert query(
        provider_configured,
        "SELECT state FROM cards WHERE id = %s",
        (card_id,),
    ) == [("answered",)]
    assert event_count(provider_configured, project["id"], "request.updated") == 1
    assert event_count(provider_configured, project["id"], "card.updated") == 1


def test_resume_after_committed_claim_stale_is_recovered_by_watchdog(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple, dict]] = []
    retried: list[dict] = []

    class DummyRuntime:
        def continue_run(self, *args: object, **kwargs: object) -> object:
            calls.append((args, kwargs))
            raise AssertionError("resume must not run after a committed claim")

    monkeypatch.setattr("app.worker.attempt.get_runtime", lambda: DummyRuntime())
    monkeypatch.setattr(
        "app.api.console._enqueue_run_ticket_attempt",
        lambda **kwargs: retried.append(kwargs),
    )
    claimed_at = datetime.now(UTC) - timedelta(minutes=20)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        pid = project["id"]
        cid = conversation["id"]
        ticket_id = insert_ticket(
            provider_configured,
            pid,
            conversation_id=cid,
            stage="awaiting_answer",
        )
        _insert_assignment(
            provider_configured,
            pid,
            ticket_id,
            status="running",
            started_minutes_ago=21,
        )
        request_id = insert_request(
            provider_configured,
            pid,
            kind="approval",
            status="answered",
            action="approve",
            value="ok",
            conversation_id=cid,
            ticket_id=ticket_id,
            payload={
                "title": "已认领但未完成",
                "_runtime": {
                    "worker_resume_claimed": {
                        "at": claimed_at.isoformat(),
                        "request_id": "placeholder",
                    }
                },
            },
        )

    from app.worker import always_on
    from app.worker.attempt import resume_requirement

    # Duplicate resume tasks still no-op on the committed claim.
    assert resume_requirement(request_id) == "idempotent"
    assert calls == []
    assert query(
        provider_configured,
        "SELECT status, action FROM requests WHERE id = %s",
        (request_id,),
    ) == [("answered", "approve")]
    assert query(
        provider_configured,
        "SELECT stage FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("awaiting_answer",)]

    # Watchdog recovers the stale claimed resume: fail the ticket with a
    # retryable system_problem card instead of leaving it stuck forever.
    result = always_on.watchdog_tick_once(project_id=pid)
    assert result["failed_tickets"] == [ticket_id]
    assert result["blocked_tickets"] == []
    assert result["expired_requests"] == []
    assert query(
        provider_configured,
        "SELECT stage, outcome, mandate->'error'->>'code' FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("failed", "failed", "watchdog_resume_stuck")]
    assert query(
        provider_configured,
        "SELECT status, finished_at IS NOT NULL FROM assignments WHERE ticket_id = %s",
        (ticket_id,),
    ) == [("failed", True)]
    cards = query(
        provider_configured,
        "SELECT id::text, state, payload FROM cards WHERE ticket_id = %s "
        "AND kind = 'system_problem'",
        (ticket_id,),
    )
    assert len(cards) == 1
    card_id, card_state, payload = cards[0]
    assert card_state == "pending"
    assert payload["title"] == "恢复超时"
    assert payload["retryable"] is True
    assert payload["retry_target"] == f"ticket:{ticket_id}"

    # Recovery is idempotent; a late duplicate resume task stays a no-op.
    second = always_on.watchdog_tick_once(project_id=pid)
    assert second["failed_tickets"] == []
    assert second["blocked_tickets"] == []
    assert resume_requirement(request_id) == "idempotent"
    assert calls == []

    # The retryable card/ticket path lets the owner recover with a fresh attempt.
    with TestClient(create_app()) as client:
        retry = client.post(f"/api/tickets/{ticket_id}/retry", headers=headers)
    assert retry.status_code == 202, retry.text
    retry_body = retry.json()
    assert retry_body["stage"] == "queued"
    assert retry_body["latest_assignment"]["attempt"] == 2
    assert len(retried) == 1
    assert query(
        provider_configured,
        "SELECT state FROM cards WHERE id = %s",
        (card_id,),
    ) == [("completed",)]


def test_watchdog_awaiting_answer_pending_or_fresh_resume_survives(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured, name="W7 等待中")
    pid = project["id"]

    pending_ticket = insert_ticket(provider_configured, pid, stage="awaiting_answer")
    _age_ticket(provider_configured, pending_ticket, minutes=60)
    _insert_assignment(
        provider_configured, pid, pending_ticket, status="running", started_minutes_ago=5
    )
    pending_request = insert_request(
        provider_configured, pid, ticket_id=pending_ticket, expires_at_sql=None
    )
    pending_card = insert_card(
        provider_configured,
        pid,
        kind="approval",
        state="pending",
        request_id=pending_request,
        ticket_id=pending_ticket,
    )

    fresh_answered_ticket = insert_ticket(provider_configured, pid, stage="awaiting_answer")
    _age_ticket(provider_configured, fresh_answered_ticket, minutes=60)
    _insert_assignment(
        provider_configured,
        pid,
        fresh_answered_ticket,
        status="running",
        started_minutes_ago=5,
    )
    fresh_answered = insert_request(
        provider_configured,
        pid,
        ticket_id=fresh_answered_ticket,
        status="answered",
        action="approve",
        value="ok",
    )
    execute(
        provider_configured,
        "UPDATE requests SET answered_at = now() WHERE id = %s",
        (fresh_answered,),
    )

    fresh_claimed_ticket = insert_ticket(provider_configured, pid, stage="awaiting_answer")
    _age_ticket(provider_configured, fresh_claimed_ticket, minutes=60)
    _insert_assignment(
        provider_configured,
        pid,
        fresh_claimed_ticket,
        status="running",
        started_minutes_ago=5,
    )
    insert_request(
        provider_configured,
        pid,
        ticket_id=fresh_claimed_ticket,
        status="answered",
        action="approve",
        value="ok",
        payload={
            "title": "恢复进行中",
            "_runtime": {
                "worker_resume_claimed": {
                    "at": datetime.now(UTC).isoformat(),
                    "request_id": "running",
                }
            },
        },
    )

    stopping_ticket = insert_ticket(provider_configured, pid, stage="awaiting_answer")
    execute(
        provider_configured,
        "UPDATE tickets SET cancel_requested_at = now(), "
        "updated_at = now() - interval '60 minutes' WHERE id = %s",
        (stopping_ticket,),
    )
    _insert_assignment(
        provider_configured, pid, stopping_ticket, status="running", started_minutes_ago=5
    )
    insert_request(
        provider_configured,
        pid,
        ticket_id=stopping_ticket,
        status="answered",
        action="approve",
        value="ok",
        payload={
            "title": "停止中的恢复",
            "_runtime": {
                "worker_resume_claimed": {
                    "at": (datetime.now(UTC) - timedelta(minutes=20)).isoformat(),
                    "request_id": "stopping",
                }
            },
        },
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=pid)
    assert result["failed_tickets"] == []
    assert result["blocked_tickets"] == []
    assert result["expired_requests"] == []
    assert query(
        provider_configured,
        "SELECT id::text, stage FROM tickets WHERE project_id = %s ORDER BY created_at",
        (pid,),
    ) == [
        (pending_ticket, "awaiting_answer"),
        (fresh_answered_ticket, "awaiting_answer"),
        (fresh_claimed_ticket, "awaiting_answer"),
        (stopping_ticket, "awaiting_answer"),
    ]
    assert query(
        provider_configured,
        "SELECT status FROM requests WHERE id = %s",
        (pending_request,),
    ) == [("pending",)]
    assert query(
        provider_configured,
        "SELECT state FROM cards WHERE id = %s",
        (pending_card,),
    ) == [("pending",)]


def test_watchdog_recovers_stale_unclaimed_answered_request(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured, name="W7 恢复丢失")
    pid = project["id"]
    ticket_id = insert_ticket(provider_configured, pid, stage="awaiting_answer")
    _age_ticket(provider_configured, ticket_id, minutes=21)
    _insert_assignment(
        provider_configured, pid, ticket_id, status="running", started_minutes_ago=21
    )
    request_id = insert_request(
        provider_configured,
        pid,
        ticket_id=ticket_id,
        status="answered",
        action="approve",
        value="ok",
    )
    execute(
        provider_configured,
        "UPDATE requests SET answered_at = now() - interval '20 minutes' WHERE id = %s",
        (request_id,),
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=pid)
    assert result["failed_tickets"] == [ticket_id]
    assert query(
        provider_configured,
        "SELECT stage, mandate->'error'->>'code' FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("failed", "watchdog_resume_stuck")]
    assert query(
        provider_configured,
        "SELECT count(*) FROM cards WHERE ticket_id = %s AND kind = 'system_problem' "
        "AND state = 'pending'",
        (ticket_id,),
    ) == [(1,)]


def test_watchdog_working_ticket_without_running_assignment_fails_stuck(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _headers = bootstrap_owner(client)
        project, _agents = create_project(client, _headers, provider_configured, name="W7 卡住")
    pid = project["id"]
    ticket_id = insert_ticket(provider_configured, pid, stage="working")
    _age_ticket(provider_configured, ticket_id, minutes=30)
    assignment_id = _insert_assignment(
        provider_configured,
        pid,
        ticket_id,
        status="queued",
        started_minutes_ago=None,
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=pid)
    assert result["failed_tickets"] == [ticket_id]
    assert result["blocked_tickets"] == []
    assert query(
        provider_configured,
        "SELECT stage, outcome, mandate->'error'->>'code' FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("failed", "failed", "watchdog_stuck")]
    assert query(
        provider_configured,
        "SELECT status, finished_at IS NOT NULL FROM assignments WHERE id = %s",
        (assignment_id,),
    ) == [("failed", True)]
    cards = query(
        provider_configured,
        "SELECT state, payload FROM cards WHERE ticket_id = %s "
        "AND kind = 'system_problem'",
        (ticket_id,),
    )
    assert len(cards) == 1
    assert cards[0][0] == "pending"
    assert cards[0][1]["title"] == "工单卡住"
    assert cards[0][1]["retryable"] is True
    assert cards[0][1]["retry_target"] == f"ticket:{ticket_id}"

    events_before = event_count(provider_configured, pid)
    cards_before = query(provider_configured, "SELECT count(*) FROM cards")[0][0]
    second = always_on.watchdog_tick_once(project_id=pid)
    assert second["failed_tickets"] == []
    assert second["blocked_tickets"] == []
    assert event_count(provider_configured, pid) == events_before
    assert query(provider_configured, "SELECT count(*) FROM cards")[0][0] == cards_before


def test_watchdog_stale_ticket_with_fresh_running_assignment_survives(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured, name="W7 活跃")
    pid = project["id"]
    ticket_id = insert_ticket(provider_configured, pid, stage="working")
    _age_ticket(provider_configured, ticket_id, minutes=45)
    assignment_id = _insert_assignment(
        provider_configured,
        pid,
        ticket_id,
        status="running",
        started_minutes_ago=5,
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=pid)
    assert result["failed_tickets"] == []
    assert result["blocked_tickets"] == []
    assert query(
        provider_configured,
        "SELECT stage, outcome FROM tickets WHERE id = %s",
        (ticket_id,),
    ) == [("working", None)]
    assert query(
        provider_configured,
        "SELECT status, finished_at FROM assignments WHERE id = %s",
        (assignment_id,),
    ) == [("running", None)]


def test_watchdog_multiple_running_assignments_fail_all_once(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured, name="W7 多执行")
    pid = project["id"]
    ticket_id = insert_ticket(provider_configured, pid, stage="working")
    old_assignment = _insert_assignment(
        provider_configured,
        pid,
        ticket_id,
        status="running",
        started_minutes_ago=40,
        attempt=1,
    )
    fresh_assignment = _insert_assignment(
        provider_configured,
        pid,
        ticket_id,
        status="running",
        started_minutes_ago=1,
        attempt=2,
    )

    from app.worker import always_on

    result = always_on.watchdog_tick_once(project_id=pid)
    assert result["failed_tickets"] == [ticket_id]
    rows = query(
        provider_configured,
        "SELECT id::text, status, finished_at IS NOT NULL FROM assignments "
        "WHERE ticket_id = %s ORDER BY attempt",
        (ticket_id,),
    )
    assert rows == [(old_assignment, "failed", True), (fresh_assignment, "failed", True)]
    assert query(
        provider_configured,
        "SELECT count(*) FROM cards WHERE ticket_id = %s AND kind = 'system_problem'",
        (ticket_id,),
    ) == [(1,)]
    assert event_count(provider_configured, pid, "card.created") == 1
    assert event_count(provider_configured, pid, "ticket.updated") == 1
    assert event_count(provider_configured, pid, "assignment.updated") == 1

    second = always_on.watchdog_tick_once(project_id=pid)
    assert second["failed_tickets"] == []
    assert event_count(provider_configured, pid, "card.created") == 1


def test_watchdog_scope_and_request_expiry_boundaries(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project_a, _agents = create_project(client, headers, provider_configured, name="W7 A")
        project_b, _agents = create_project(client, headers, provider_configured, name="W7 B")
    pid_a = project_a["id"]
    pid_b = project_b["id"]
    ticket_a = insert_ticket(provider_configured, pid_a, stage="queued")
    ticket_b = insert_ticket(provider_configured, pid_b, stage="queued")
    _age_ticket(provider_configured, ticket_a, minutes=30)
    _age_ticket(provider_configured, ticket_b, minutes=30)
    assignment_b = _insert_assignment(
        provider_configured,
        pid_b,
        ticket_b,
        status="queued",
        started_minutes_ago=None,
    )

    future_request = insert_request(
        provider_configured,
        pid_a,
        expires_at_sql="now() + interval '1 hour'",
    )
    null_request = insert_request(provider_configured, pid_a)
    expired_request = insert_request(
        provider_configured,
        pid_a,
        expires_at_sql="now() - interval '1 second'",
    )
    future_card = insert_card(
        provider_configured,
        pid_a,
        kind="approval",
        state="pending",
        request_id=future_request,
    )
    null_card = insert_card(
        provider_configured,
        pid_a,
        kind="approval",
        state="pending",
        request_id=null_request,
    )
    expired_card = insert_card(
        provider_configured,
        pid_a,
        kind="approval",
        state="pending",
        request_id=expired_request,
    )

    from app.worker import always_on

    result_a = always_on.watchdog_tick_once(project_id=pid_a)
    assert result_a["blocked_tickets"] == [ticket_a]
    assert result_a["expired_requests"] == [expired_request]
    assert result_a["failed_tickets"] == []
    assert query(
        provider_configured,
        "SELECT stage FROM tickets WHERE id = %s",
        (ticket_b,),
    ) == [("queued",)]
    assert query(
        provider_configured,
        "SELECT status FROM assignments WHERE id = %s",
        (assignment_b,),
    ) == [("queued",)]
    assert query(
        provider_configured,
        "SELECT id::text, status FROM requests WHERE project_id = %s ORDER BY created_at",
        (pid_a,),
    ) == [
        (future_request, "pending"),
        (null_request, "pending"),
        (expired_request, "expired"),
    ]
    assert query(
        provider_configured,
        "SELECT id::text, state FROM cards WHERE id = ANY(%s::uuid[]) ORDER BY id",
        ([future_card, null_card, expired_card],),
    ) == sorted([(future_card, "pending"), (null_card, "pending"), (expired_card, "expired")])

    result_b = always_on.watchdog_tick_once(project_id=pid_b)
    assert result_b["blocked_tickets"] == [ticket_b]
    assert result_b["expired_requests"] == []


def test_watchdog_request_expiry_exact_boundary(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured, name="W7 过期边界")
    pid = project["id"]
    exact = insert_request(
        provider_configured,
        pid,
        expires_at_sql="TIMESTAMPTZ '2026-01-01 00:00:00+00'",
    )
    later = insert_request(
        provider_configured,
        pid,
        expires_at_sql="TIMESTAMPTZ '2026-01-01 00:00:01+00'",
    )
    never = insert_request(provider_configured, pid)

    from app.domain.watchdog import run_watchdog_tick

    with session_scope() as session:
        result = run_watchdog_tick(
            session,
            now=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
            project_id=uuid.UUID(pid),
        )
    assert result.expired_requests == [exact]
    assert query(
        provider_configured,
        "SELECT id::text, status FROM requests WHERE project_id = %s ORDER BY created_at",
        (pid,),
    ) == [(exact, "expired"), (later, "pending"), (never, "pending")]


def test_unpublish_keeps_slug_lock_and_restore_preserves_published(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        pid = project["id"]
        v1 = insert_version(provider_configured, pid, number=1)
        insert_artifact(provider_configured, pid, v1)
        v2 = insert_version(provider_configured, pid, number=2)
        conversation = create_conversation(client, headers, pid, title="恢复会话")

        published = client.post(
            f"/api/projects/{pid}/publish",
            headers=headers,
            json={"version_id": v1, "slug": "locked-app"},
        )
        assert published.status_code == 200, published.text
        unpublished = client.post(
            f"/api/projects/{pid}/unpublish",
            headers=headers,
            json={},
        )
        assert unpublished.status_code == 200, unpublished.text
        assert unpublished.json()["published_version_id"] is None

        # published_at is kept after unpublish, so the slug stays locked.
        locked = client.post(
            f"/api/projects/{pid}/publish",
            headers=headers,
            json={"version_id": v2, "slug": "changed-app"},
        )
        assert locked.status_code == 409, locked.text
        assert locked.json()["error"]["code"] == "slug_locked"

        republished = client.post(
            f"/api/projects/{pid}/publish",
            headers=headers,
            json={"version_id": v2},
        )
        assert republished.status_code == 200, republished.text
        assert republished.json()["slug"] == "locked-app"
        assert republished.json()["published_version_id"] == v2

        restored = client.post(
            f"/api/projects/{pid}/versions/{v1}/restore",
            headers=headers,
            json={"conversation_id": conversation["id"]},
        )
        assert restored.status_code == 201, restored.text
        restored_id = restored.json()["id"]
        assert restored.json()["restored_from_version_id"] == v1

        row = query(
            provider_configured,
            "SELECT head_version_id::text, published_version_id::text, slug, "
            "published_entry_route FROM projects WHERE id = %s",
            (pid,),
        )[0]
        assert row == (restored_id, v2, "locked-app", "/")
        status = client.get(f"/api/projects/{pid}/publish", headers=headers)
        assert status.status_code == 200
        assert status.json()["published_version_id"] == v2
        assert status.json()["latest_verified_version_id"] == restored_id
        assert status.json()["update_available"] is True
        assert status.json()["slug"] == "locked-app"


def test_concurrent_restore_same_idempotency_key_creates_one_version(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client)
        pid = project["id"]
        source_id = insert_version(provider_configured, pid, number=1)
        insert_artifact(provider_configured, pid, source_id)
        conversation = create_conversation(client, headers, pid, title="并发恢复")
        conversation_id = conversation["id"]
    url = f"/api/projects/{pid}/versions/{source_id}/restore"
    request_headers = {**headers, "Idempotency-Key": "restore-race-key"}
    barrier = threading.Barrier(2)

    def restore_once(_: int) -> tuple[int, dict]:
        with TestClient(create_app()) as local_client:
            barrier.wait(timeout=10)
            response = local_client.post(
                url,
                headers=request_headers,
                json={"conversation_id": conversation_id},
            )
            return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(restore_once, range(2)))

    assert [status for status, _ in results] == [201, 201]
    ids = {body["id"] for _, body in results}
    assert len(ids) == 1
    assert {body["number"] for _, body in results} == {2}
    assert query(
        provider_configured,
        "SELECT count(*) FROM versions WHERE project_id = %s",
        (pid,),
    ) == [(2,)]
    assert event_count(provider_configured, pid, "version.restored") == 1
    assert query(
        provider_configured,
        "SELECT count(*) FROM idempotency_keys WHERE key = 'restore-race-key'",
    ) == [(1,)]


def test_schedule_scan_dst_fall_back_triggers_once(provider_configured: str) -> None:
    from app.domain.models import Schedule
    from app.domain.schedules import scan_due_schedules

    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured, name="W7 DST 扫描")
        created = client.post(
            f"/api/projects/{project['id']}/schedules",
            headers=headers,
            json={
                "name": "DST 每日 01:30",
                "cron": "30 1 * * *",
                "timezone": "America/New_York",
                "instruction": "每天巡检",
                "enabled": True,
            },
        )
        assert created.status_code == 201, created.text
        schedule_id = created.json()["id"]

    first_fold = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    second_fold = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    next_day = datetime(2026, 11, 2, 6, 30, tzinfo=UTC)
    with session_scope() as session:
        schedule = session.get(Schedule, uuid.UUID(schedule_id))
        assert schedule is not None
        schedule.next_run_at = first_fold

    # Delayed scan inside the repeated hour: the first fold is dispatched and
    # the second fold of the same local wall clock is not scheduled.
    with session_scope() as session:
        events = scan_due_schedules(
            session, now=datetime(2026, 11, 1, 6, 0, tzinfo=UTC)
        )
        assert len(events) == 1
        event_id = str(events[0].id)
    assert query(
        provider_configured,
        "SELECT next_run_at FROM schedules WHERE id = %s",
        (schedule_id,),
    )[0][0] == next_day
    assert query(
        provider_configured,
        "SELECT source, dedupe_key, payload->>'scheduled_for' FROM inbox_events "
        "WHERE id = %s",
        (event_id,),
    ) == [
        (
            "schedule",
            f"schedule:tick:{schedule_id}:{first_fold.isoformat()}",
            "2026-11-01T05:30:00Z",
        )
    ]

    # Legacy pre-fix rows may still point at the repeated fold; wall-clock
    # dedupe must suppress a second event for the same local 01:30.
    with session_scope() as session:
        schedule = session.get(Schedule, uuid.UUID(schedule_id))
        assert schedule is not None
        schedule.next_run_at = second_fold
    with session_scope() as session:
        events = scan_due_schedules(
            session, now=datetime(2026, 11, 1, 6, 30, 30, tzinfo=UTC)
        )
        assert events == []
    assert query(
        provider_configured,
        "SELECT next_run_at FROM schedules WHERE id = %s",
        (schedule_id,),
    )[0][0] == next_day
    assert query(
        provider_configured,
        "SELECT count(*) FROM inbox_events WHERE project_id = %s AND source = 'schedule'",
        (project["id"],),
    ) == [(1,)]
