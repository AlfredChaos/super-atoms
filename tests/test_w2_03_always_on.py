"""W2-03 always-on worker tests: watchdog, observe/auto policy effect, task registry."""

from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient
from s1_02_helpers import (
    bootstrap_owner,
    create_project,
    insert_card,
    insert_request,
    insert_ticket,
)
from support import execute, query

from app.agent_runtime.prompts import MiloDecision
from app.domain.webhooks import sign_payload
from app.main import create_app


def _setup(client: TestClient, db_url: str) -> tuple[dict, dict]:
    headers = bootstrap_owner(client)
    project, _agents = create_project(client, headers, db_url, name="W2-03 Always-on 测试")
    return headers, project


def _insert_assignment(
    db_url: str,
    project_id: str,
    ticket_id: str,
    *,
    status: str = "running",
    started_minutes_ago: int | None = 30,
) -> str:
    started_expr = (
        f"now() - interval '{started_minutes_ago} minutes'"
        if started_minutes_ago is not None
        else "NULL"
    )
    return query(
        db_url,
        "INSERT INTO assignments(id, project_id, ticket_id, worker, status, attempt, started_at) "
        f"VALUES (gen_random_uuid(), %s, %s, 'nova', %s, 1, {started_expr}) RETURNING id::text",
        (project_id, ticket_id, status),
    )[0][0]


def test_watchdog_running_timeout_marks_failed_creates_system_problem_and_retryable(
    provider_configured: str, monkeypatch
) -> None:
    db_url = provider_configured
    retry_calls: list[dict] = []
    monkeypatch.setattr(
        "app.api.console._enqueue_run_ticket_attempt",
        lambda **kwargs: retry_calls.append(kwargs),
    )
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        pid = project["id"]
        ticket_id = insert_ticket(db_url, pid, stage="working", source_type="chat")
        assignment_id = _insert_assignment(
            db_url, pid, ticket_id, status="running", started_minutes_ago=40
        )

        from app.worker import always_on

        result = always_on.watchdog_tick_once(project_id=pid)
        assert result["failed_count"] == 1
        assert result["failed_tickets"] == [ticket_id]
        assert result["blocked_count"] == 0

        ticket_row = query(
            db_url,
            "SELECT stage, outcome, closed_at IS NOT NULL FROM tickets WHERE id = %s",
            (ticket_id,),
        )[0]
        assert ticket_row == ("failed", "failed", True)
        assert (
            query(
                db_url,
                "SELECT status, finished_at IS NOT NULL FROM assignments WHERE id = %s",
                (assignment_id,),
            )[0]
            == ("failed", True)
        )
        cards = query(
            db_url,
            "SELECT id::text, payload, state FROM cards WHERE ticket_id = %s "
            "AND kind = 'system_problem'",
            (ticket_id,),
        )
        assert len(cards) == 1
        card_id, payload, state = cards[0]
        assert state == "pending"
        assert payload["retryable"] is True
        assert payload["retry_target"] == f"ticket:{ticket_id}"
        assert payload["title"] == "执行超时"
        types = {
            row[0]
            for row in query(
                db_url,
                "SELECT type FROM project_events WHERE project_id = %s",
                (pid,),
            )
        }
        assert {"ticket.updated", "card.created", "assignment.updated"} <= types

        # Idempotent: second tick adds nothing.
        cards_before = query(db_url, "SELECT count(*) FROM cards")[0][0]
        events_before = query(db_url, "SELECT count(*) FROM project_events")[0][0]
        second = always_on.watchdog_tick_once(project_id=pid)
        assert second["failed_tickets"] == []
        assert second["blocked_tickets"] == []
        assert query(db_url, "SELECT count(*) FROM cards")[0][0] == cards_before
        assert query(db_url, "SELECT count(*) FROM project_events")[0][0] == events_before

        # System_problem card can be retried via the ticket retry API.
        retried = client.post(f"/api/tickets/{ticket_id}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        body = retried.json()
        assert body["stage"] == "queued"
        assert body["outcome"] is None
        assert body["latest_assignment"]["attempt"] == 2
        assert len(retry_calls) == 1
        assert (
            query(db_url, "SELECT state FROM cards WHERE id = %s", (card_id,))[0][0]
            == "completed"
        )


def test_watchdog_run_timeout_default_1800_and_env_override(
    provider_configured: str, monkeypatch
) -> None:
    from app.domain.watchdog import DEFAULT_RUN_TIMEOUT_SECONDS

    assert DEFAULT_RUN_TIMEOUT_SECONDS == 1800
    monkeypatch.delenv("WATCHDOG_RUN_TIMEOUT_SECONDS", raising=False)
    db_url = provider_configured
    with TestClient(create_app()) as client:
        _headers, project = _setup(client, db_url)
        pid = project["id"]
        ticket_id = insert_ticket(db_url, pid, stage="working", source_type="chat")
        assignment_id = _insert_assignment(
            db_url, pid, ticket_id, status="running", started_minutes_ago=20
        )

        from app.worker import always_on

        # 20 minutes is inside the new 30-minute default: the run must survive.
        result = always_on.watchdog_tick_once(project_id=pid)
        assert result["failed_tickets"] == []
        assert (
            query(db_url, "SELECT status FROM assignments WHERE id = %s", (assignment_id,))[0][0]
            == "running"
        )
        assert (
            query(db_url, "SELECT stage FROM tickets WHERE id = %s", (ticket_id,))[0][0]
            == "working"
        )

        # An invalid env value falls back to the 1800s default as well.
        monkeypatch.setenv("WATCHDOG_RUN_TIMEOUT_SECONDS", "not-a-number")
        assert always_on.watchdog_tick_once(project_id=pid)["failed_tickets"] == []

        # A valid env override tightens the cutoff and expires the 20-minute run.
        monkeypatch.setenv("WATCHDOG_RUN_TIMEOUT_SECONDS", "600")
        assert always_on.watchdog_tick_once(project_id=pid)["failed_tickets"] == [ticket_id]
        assert (
            query(db_url, "SELECT stage, outcome FROM tickets WHERE id = %s", (ticket_id,))[0]
            == ("failed", "failed")
        )


def test_watchdog_queued_stale_blocks_and_expires_requests(
    provider_configured: str,
) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        pid = project["id"]

        queued_ticket = insert_ticket(db_url, pid, stage="queued")
        execute(
            db_url,
            "UPDATE tickets SET created_at = now() - interval '30 minutes', "
            "updated_at = now() - interval '30 minutes' WHERE id = %s",
            (queued_ticket,),
        )
        queued_assignment = _insert_assignment(
            db_url, pid, queued_ticket, status="queued", started_minutes_ago=None
        )

        waiting_ticket = insert_ticket(db_url, pid, stage="awaiting_answer")
        req_card = insert_card(
            db_url,
            pid,
            kind="approval",
            state="pending",
            payload={"title": "等待批准"},
            ticket_id=waiting_ticket,
        )
        request_id = insert_request(
            db_url,
            pid,
            kind="approval",
            status="pending",
            card_id=req_card,
            ticket_id=waiting_ticket,
            expires_at_sql="now() - interval '1 minute'",
        )

        from app.worker import always_on

        result = always_on.watchdog_tick_once(project_id=pid)
        assert result["blocked_tickets"] == [queued_ticket]
        assert result["expired_requests"] == [request_id]

        assert (
            query(db_url, "SELECT stage FROM tickets WHERE id = %s", (queued_ticket,))[0][0]
            == "blocked"
        )
        assert (
            query(
                db_url,
                "SELECT status, finished_at IS NOT NULL FROM assignments WHERE id = %s",
                (queued_assignment,),
            )[0]
            == ("failed", True)
        )
        problem = query(
            db_url,
            "SELECT payload FROM cards WHERE ticket_id = %s AND kind = 'system_problem'",
            (queued_ticket,),
        )
        assert len(problem) == 1
        assert problem[0][0]["retryable"] is True
        assert problem[0][0]["retry_target"] == f"ticket:{queued_ticket}"

        assert (
            query(db_url, "SELECT status FROM requests WHERE id = %s", (request_id,))[0][0]
            == "expired"
        )
        assert (
            query(db_url, "SELECT state FROM cards WHERE id = %s", (req_card,))[0][0]
            == "expired"
        )
        assert (
            query(db_url, "SELECT stage FROM tickets WHERE id = %s", (waiting_ticket,))[0][0]
            == "awaiting_answer"
        )

        # Blocked ticket retry is allowed by contract.
        retried = client.post(f"/api/tickets/{queued_ticket}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        assert retried.json()["stage"] == "queued"
        assert retried.json()["latest_assignment"]["attempt"] == 2


def test_observe_and_auto_webhook_decisions_policy_change_non_retroactive(
    provider_configured: str, monkeypatch
) -> None:
    db_url = provider_configured
    monkeypatch.setattr("app.api.webhooks._enqueue_process_inbox", lambda **_: None)
    monkeypatch.setattr("app.worker.tasks.enqueue_run_ticket_attempt", lambda **_: 1)
    from app.worker import inbox_processor, tasks

    monkeypatch.setattr(
        inbox_processor,
        "_call_milo",
        lambda snapshot: (
            MiloDecision(outcome="accept", reason="looks actionable", confidence=0.9),
            None,
        ),
    )
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        pid = project["id"]
        webhook = client.post(
            f"/api/projects/{pid}/webhooks",
            headers=headers,
            json={"label": "Orders"},
        ).json()
        webhook_id = webhook["webhook"]["id"]
        secret = webhook["secret"]

        def inbound(key: str) -> str:
            raw = json.dumps({"text": f"订单 {key}"}).encode()
            ts = str(int(time.time()))
            response = client.post(
                f"/api/webhooks/{webhook_id}",
                content=raw,
                headers={
                    "Content-Type": "application/json",
                    "X-Super-Atoms-Timestamp": ts,
                    "X-Super-Atoms-Signature": sign_payload(secret, ts, raw),
                    "X-Idempotency-Key": key,
                },
            )
            assert response.status_code == 202, response.text
            return response.json()["event_id"]

        # Default policy is observe: inferred webhook event records would_accept, no ticket.
        event1 = inbound("order-1")
        out1 = tasks.process_inbox(None, event1)
        assert str(out1).endswith("processed:would_accept")
        assert (
            query(db_url, "SELECT outcome, mode FROM decisions WHERE event_id = %s", (event1,))
            == [("would_accept", "observe")]
        )
        assert query(db_url, "SELECT count(*) FROM tickets WHERE project_id = %s", (pid,))[0][
            0
        ] == 0

        # Switch policy to auto; old decision untouched, new event executes.
        patched = client.patch(
            f"/api/projects/{pid}/policy", headers=headers, json={"accept_mode": "auto"}
        )
        assert patched.status_code == 200
        assert (
            query(db_url, "SELECT outcome, mode FROM decisions WHERE event_id = %s", (event1,))
            == [("would_accept", "observe")]
        )
        event2 = inbound("order-2")
        out2 = tasks.process_inbox(None, event2)
        assert str(out2).endswith("processed:accept")
        assert (
            query(db_url, "SELECT outcome, mode FROM decisions WHERE event_id = %s", (event2,))
            == [("accept", "auto")]
        )
        tickets = query(
            db_url,
            "SELECT source_type, stage, source_id FROM tickets WHERE project_id = %s",
            (pid,),
        )
        assert tickets == [("webhook", "queued", event2)]


def test_always_on_tasks_and_periodic_registry(provider_configured: str) -> None:
    del provider_configured
    from app.worker import always_on

    task_names = set(always_on.app.tasks)
    assert {
        "schedule_scan",
        "watchdog_tick",
        "dispatch_outbox",
        "look_around",
        "schedule_scan_periodic",
        "watchdog_tick_periodic",
        "dispatch_outbox_periodic",
        "look_around_scan_periodic",
    } <= task_names
    periodic = set(always_on.app.periodic_registry.periodic_tasks)
    assert {
        ("schedule_scan_periodic", "schedule_scan"),
        ("watchdog_tick_periodic", "watchdog_tick"),
        ("dispatch_outbox_periodic", "dispatch_outbox"),
        ("look_around_scan_periodic", "look_around_scan"),
    } <= periodic
