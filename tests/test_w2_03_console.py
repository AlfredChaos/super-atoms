"""W2-03 console API tests: memory, policy, inbox/tickets/decisions/needs-you,
outbox and look around.
"""

# ruff: noqa: RUF001 - Chinese test fixtures keep native punctuation.
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from s1_02_helpers import (
    bootstrap_owner,
    create_conversation,
    create_project,
    insert_card,
    insert_message,
    insert_request,
    insert_ticket,
    insert_version,
)
from support import execute, query

from app.main import create_app


def _setup(client: TestClient, db_url: str) -> tuple[dict, dict, dict]:
    headers = bootstrap_owner(client)
    project, _agents = create_project(client, headers, db_url, name="W2-03 控制台测试")
    conversation = create_conversation(client, headers, project["id"])
    return headers, project, conversation


def _event_count(db_url: str, project_id: str, event_type: str) -> int:
    return int(
        query(
            db_url,
            "SELECT count(*) FROM project_events WHERE project_id = %s AND type = %s",
            (project_id, event_type),
        )[0][0]
    )


def test_memory_four_files_get_put_limit_and_audit(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers, project, _conversation = _setup(client, db_url)
        base = f"/api/projects/{project['id']}/memory"

        listed = client.get(base, headers=headers)
        assert listed.status_code == 200, listed.text
        files = listed.json()["files"]
        assert [item["name"] for item in files] == [
            "instructions",
            "notes",
            "progress",
            "reported",
        ]
        assert all(item["content"] == "" and item["bytes"] == 0 for item in files)
        assert all(item["updated_at"] is None for item in files)

        single = client.get(f"{base}/notes", headers=headers)
        assert single.status_code == 200
        assert single.json()["name"] == "notes"
        assert single.json()["content"] == ""

        missing = client.get(f"{base}/unknown", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"
        assert (
            client.put(f"{base}/unknown", headers=headers, json={"content": "x"}).status_code
            == 404
        )

        content = "记住：用户喜欢手冲咖啡。"
        saved = client.put(f"{base}/notes", headers=headers, json={"content": content})
        assert saved.status_code == 200, saved.text
        saved_body = saved.json()
        assert saved_body["name"] == "notes"
        assert saved_body["content"] == content
        assert saved_body["bytes"] == len(content.encode("utf-8"))
        assert saved_body["updated_at"] is not None

        refetched = client.get(f"{base}/notes", headers=headers).json()
        assert refetched["content"] == content
        listed_after = client.get(base, headers=headers).json()["files"]
        assert {item["name"]: item["content"] for item in listed_after}["notes"] == content

        audit_rows = query(
            db_url,
            "SELECT payload FROM project_events WHERE project_id = %s "
            "AND type = 'project.updated' ORDER BY seq DESC LIMIT 1",
            (project["id"],),
        )
        assert audit_rows[0][0]["memory_file"]["name"] == "notes"
        assert audit_rows[0][0]["memory_file"]["bytes"] == len(content.encode("utf-8"))

        too_large = client.put(
            f"{base}/instructions", headers=headers, json={"content": "a" * (64 * 1024 + 1)}
        )
        assert too_large.status_code == 413
        assert too_large.json()["error"]["code"] == "payload_too_large"

        exact_limit = client.put(
            f"{base}/reported", headers=headers, json={"content": "b" * (64 * 1024)}
        )
        assert exact_limit.status_code == 200
        assert exact_limit.json()["bytes"] == 64 * 1024

        other_headers = bootstrap_owner(client)
        assert client.get(base, headers=other_headers).status_code == 404
        assert (
            client.put(
                f"{base}/notes", headers=other_headers, json={"content": "hack"}
            ).status_code
            == 404
        )


def test_policy_get_patch_validation_and_placeholder(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers, project, _conversation = _setup(client, db_url)
        url = f"/api/projects/{project['id']}/policy"

        initial = client.get(url, headers=headers)
        assert initial.status_code == 200, initial.text
        assert initial.json() == {
            "accept_mode": "observe",
            "allowed_sources": [
                "chat",
                "home",
                "schedule",
                "webhook",
                "connector",
                "issue",
                "dependency",
                "manual",
                "watchdog",
            ],
            "paused": False,
            "rules": [],
            "daily_token_budget": None,
            "quota_enforcement": "placeholder",
        }

        patched = client.patch(
            url,
            headers=headers,
            json={
                "accept_mode": "auto",
                "allowed_sources": ["chat", "schedule", "webhook"],
                "paused": True,
                "rules": [
                    {
                        "id": "rule_1",
                        "type": "always_allow",
                        "request_id": "r_1",
                        "kind": "approval",
                    }
                ],
            },
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["accept_mode"] == "auto"
        assert patched.json()["allowed_sources"] == ["chat", "schedule", "webhook"]
        assert patched.json()["paused"] is True
        assert patched.json()["rules"][0]["type"] == "always_allow"
        assert patched.json()["quota_enforcement"] == "placeholder"

        persisted = client.get(url, headers=headers).json()
        assert persisted["accept_mode"] == "auto"
        assert persisted["paused"] is True

        for body in (
            {"accept_mode": "sometimes"},
            {"allowed_sources": ["chat", "telepathy"]},
            {"allowed_sources": "chat"},
            {"paused": "yes"},
            {"rules": [{"type": "evil_rule"}]},
            {"rules": ["not-an-object"]},
        ):
            bad = client.patch(url, headers=headers, json=body)
            assert bad.status_code == 422, body
            assert bad.json()["error"]["code"] == "validation_error"
        assert (
            query(
                db_url,
                "SELECT accept_mode, paused FROM policies WHERE project_id = %s",
                (project["id"],),
            )[0]
            == ("auto", True)
        )

        other_headers = bootstrap_owner(client)
        assert client.get(url, headers=other_headers).status_code == 404
        assert client.patch(url, headers=other_headers, json={"paused": False}).status_code == 404


def test_console_inbox_events_tickets_decisions_needs_you(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers, project, conversation = _setup(client, db_url)
        pid = project["id"]

        now = datetime.now(UTC)
        for index, (source, status, minutes) in enumerate(
            [
                ("schedule", "processed", 5),
                ("webhook", "received", 3),
                ("schedule", "ignored", 1),
            ]
        ):
            execute(
                db_url,
                "INSERT INTO inbox_events(id, project_id, source, source_id, dedupe_key, "
                "text, payload, status, received_at) VALUES (gen_random_uuid(), %s, %s, "
                "%s, %s, %s, %s::jsonb, %s, %s)",
                (
                    pid,
                    source,
                    f"src-{index}",
                    f"dedupe-{index}",
                    f"事件 {index}",
                    json.dumps({"idx": index}),
                    status,
                    now - timedelta(minutes=minutes),
                ),
            )

        inbox_list = client.get(f"/api/projects/{pid}/inbox-events", headers=headers)
        assert inbox_list.status_code == 200, inbox_list.text
        items = inbox_list.json()["items"]
        assert [item["text"] for item in items] == ["事件 2", "事件 1", "事件 0"]
        required_fields = {
            "id",
            "project_id",
            "source",
            "external_id",
            "dedupe_key",
            "text",
            "payload",
            "thread_key",
            "status",
            "decision_id",
            "received_at",
            "processed_at",
        }
        assert required_fields <= set(items[0])
        assert client.get(
            f"/api/projects/{pid}/inbox-events?source=schedule&status=processed",
            headers=headers,
        ).json()["items"][0]["text"] == "事件 0"
        page = client.get(f"/api/projects/{pid}/inbox-events?limit=1", headers=headers).json()
        assert len(page["items"]) == 1 and page["next_cursor"] is not None
        page2 = client.get(
            f"/api/projects/{pid}/inbox-events?limit=1&cursor={page['next_cursor']}",
            headers=headers,
        ).json()
        assert page2["items"][0]["text"] == "事件 1"
        assert (
            client.get(
                f"/api/projects/{pid}/inbox-events?source=bogus", headers=headers
            ).status_code
            == 422
        )
        assert (
            client.get(
                f"/api/projects/{pid}/inbox-events?status=bogus", headers=headers
            ).status_code
            == 422
        )

        ticket_a = insert_ticket(
            db_url, pid, conversation_id=conversation["id"], stage="done", source_type="chat"
        )
        ticket_b = insert_ticket(
            db_url, pid, conversation_id=conversation["id"], stage="working", source_type="schedule"
        )
        execute(
            db_url,
            "UPDATE tickets SET outcome = 'delivered', created_at = now() - interval '5 minutes' "
            "WHERE id = %s",
            (ticket_a,),
        )
        execute(
            db_url,
            "UPDATE tickets SET created_at = now() - interval '1 minute' WHERE id = %s",
            (ticket_b,),
        )
        assignment_id = query(
            db_url,
            "INSERT INTO assignments(id, project_id, ticket_id, worker, status, attempt, run_id) "
            "VALUES (gen_random_uuid(), %s, %s, 'nova', 'done', 1, 'run_1') RETURNING id::text",
            (pid, ticket_a),
        )[0][0]
        req_card = insert_card(
            db_url, pid, kind="approval", state="answered", conversation_id=conversation["id"],
            ticket_id=ticket_a,
        )
        request_id = insert_request(
            db_url,
            pid,
            kind="approval",
            status="answered",
            payload={"title": "批准发布"},
            card_id=req_card,
            conversation_id=conversation["id"],
            ticket_id=ticket_a,
        )
        version_id = insert_version(db_url, pid, number=1, status="verified", ticket_id=ticket_a)

        tickets = client.get(f"/api/projects/{pid}/tickets", headers=headers)
        assert tickets.status_code == 200, tickets.text
        ticket_items = tickets.json()["items"]
        assert [item["id"] for item in ticket_items] == [ticket_b, ticket_a]
        assert ticket_items[0]["latest_assignment"] is None
        assert ticket_items[1]["latest_assignment"]["id"] == assignment_id
        assert ticket_items[1]["latest_assignment"]["run_id"] == "run_1"
        assert ticket_items[1]["mandate"] == {}
        filtered = client.get(
            f"/api/projects/{pid}/tickets?stage=done&outcome=delivered", headers=headers
        ).json()["items"]
        assert [item["id"] for item in filtered] == [ticket_a]
        paged = client.get(f"/api/projects/{pid}/tickets?limit=1", headers=headers).json()
        assert paged["next_cursor"] is not None
        assert (
            client.get(
                f"/api/projects/{pid}/tickets?limit=1&cursor={paged['next_cursor']}",
                headers=headers,
            ).json()["items"][0]["id"]
            == ticket_a
        )
        for query_string in ("stage=bogus", "outcome=bogus", "issue_id=not-a-uuid"):
            assert (
                client.get(
                    f"/api/projects/{pid}/tickets?{query_string}", headers=headers
                ).status_code
                == 422
            )

        detail = client.get(f"/api/tickets/{ticket_a}", headers=headers)
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["ticket"]["id"] == ticket_a
        assert [item["id"] for item in body["assignments"]] == [assignment_id]
        assert body["requests"][0]["id"] == request_id
        assert body["requests"][0]["card_id"] == req_card
        assert body["cards"][0]["id"] == req_card
        assert body["versions"] == [
            {"id": version_id, "number": 1, "status": "verified", "preview_url": None}
        ]

        other_headers = bootstrap_owner(client)
        assert client.get(f"/api/tickets/{ticket_a}", headers=other_headers).status_code == 404
        assert (
            client.get(f"/api/projects/{pid}/tickets", headers=other_headers).status_code == 404
        )
        assert (
            client.get(f"/api/projects/{pid}/inbox-events", headers=other_headers).status_code
            == 404
        )

        for index, outcome in enumerate(("accept", "would_accept")):
            execute(
                db_url,
                "INSERT INTO decisions(id, project_id, mode, model, outcome, reason, confidence, "
                "tokens, created_at) VALUES (gen_random_uuid(), %s, 'observe', 'fake', %s, %s, "
                "0.9, '{\"in\": 1, \"out\": 2}'::jsonb, %s)",
                (pid, outcome, f"reason-{index}", now - timedelta(minutes=index)),
            )
        decisions = client.get(f"/api/projects/{pid}/decisions", headers=headers)
        assert decisions.status_code == 200
        decision_items = decisions.json()["items"]
        assert [item["outcome"] for item in decision_items] == ["accept", "would_accept"]
        assert decision_items[0]["tokens"] == {"in": 1, "out": 2}
        assert decision_items[0]["mode"] == "observe"
        dec_page = client.get(
            f"/api/projects/{pid}/decisions?limit=1", headers=headers
        ).json()
        assert dec_page["next_cursor"] is not None
        assert (
            client.get(
                f"/api/projects/{pid}/decisions?limit=1&cursor={dec_page['next_cursor']}",
                headers=headers,
            ).json()["items"][0]["outcome"]
            == "would_accept"
        )

        # Pending request + unlinked pending system_problem card aggregate in needs-you.
        pending_card = insert_card(
            db_url, pid, kind="approval", state="pending", conversation_id=conversation["id"]
        )
        pending_req = insert_request(
            db_url,
            pid,
            kind="approval",
            status="pending",
            payload={"title": "请批准写入"},
            card_id=pending_card,
            conversation_id=conversation["id"],
            ticket_id=ticket_b,
        )
        problem_card = insert_card(
            db_url,
            pid,
            kind="system_problem",
            state="pending",
            payload={"title": "构建失败", "detail": "timeout", "retryable": True},
            ticket_id=ticket_b,
        )
        completed_problem = insert_card(
            db_url,
            pid,
            kind="system_problem",
            state="completed",
            payload={"title": "已完成"},
        )
        needs = client.get(f"/api/projects/{pid}/needs-you", headers=headers)
        assert needs.status_code == 200, needs.text
        needs_body = needs.json()
        assert needs_body["count"] == 2
        by_request = {item["request_id"]: item for item in needs_body["items"]}
        assert by_request[pending_req]["title"] == "请批准写入"
        assert by_request[pending_req]["ticket_id"] == ticket_b
        assert by_request[pending_req]["card_id"] == pending_card
        card_only = [item for item in needs_body["items"] if item["request_id"] is None]
        assert len(card_only) == 1
        assert card_only[0]["card_id"] == problem_card
        assert card_only[0]["title"] == "构建失败"
        assert card_only[0]["kind"] == "system_problem"
        assert all(item["card_id"] != completed_problem for item in needs_body["items"])
        assert (
            client.get(f"/api/projects/{pid}/needs-you", headers=other_headers).status_code == 404
        )


def test_ticket_stop_and_retry_contracts(provider_configured: str, monkeypatch) -> None:
    db_url = provider_configured
    cancel_calls: list[dict] = []
    retry_calls: list[dict] = []
    monkeypatch.setattr(
        "app.api.console._enqueue_cancel_ticket", lambda **kwargs: cancel_calls.append(kwargs)
    )
    monkeypatch.setattr(
        "app.api.console._enqueue_run_ticket_attempt",
        lambda **kwargs: retry_calls.append(kwargs),
    )
    with TestClient(create_app()) as client:
        headers, project, conversation = _setup(client, db_url)
        pid = project["id"]

        ticket_id = insert_ticket(
            db_url, pid, conversation_id=conversation["id"], stage="working"
        )
        card_id = insert_card(
            db_url,
            pid,
            kind="approval",
            state="pending",
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
        )
        request_id = insert_request(
            db_url,
            pid,
            kind="approval",
            status="pending",
            card_id=card_id,
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
        )
        queued_message = insert_message(
            db_url, pid, conversation["id"], status="queued", queue_order=1
        )

        stopped = client.post(f"/api/tickets/{ticket_id}/stop", headers=headers)
        assert stopped.status_code == 202, stopped.text
        assert stopped.json() == {"stopping": True, "ticket_id": ticket_id}
        assert len(cancel_calls) == 1
        assert cancel_calls[0] == {
            "ticket_id": ticket_id,
            "project_id": pid,
            "conversation_id": conversation["id"],
        }
        row = query(
            db_url,
            "SELECT cancel_requested_at IS NOT NULL, stage FROM tickets WHERE id = %s",
            (ticket_id,),
        )[0]
        assert row[0] is True and row[1] == "working"
        assert (
            query(db_url, "SELECT status FROM requests WHERE id = %s", (request_id,))[0][0]
            == "cancelled"
        )
        assert (
            query(db_url, "SELECT state FROM cards WHERE id = %s", (card_id,))[0][0]
            == "cancelled"
        )
        assert (
            query(db_url, "SELECT status FROM messages WHERE id = %s", (queued_message,))[0][0]
            == "cancelled"
        )
        assert _event_count(db_url, pid, "ticket.updated") >= 1

        # Calling stop again while still active is idempotent (no duplicate worker enqueue).
        again = client.post(f"/api/tickets/{ticket_id}/stop", headers=headers)
        assert again.status_code == 202
        assert len(cancel_calls) == 1

        from app.worker import tasks

        finalized = tasks.cancel_ticket(None, ticket_id, pid, conversation["id"])
        assert str(finalized).endswith(":stopped")
        terminal = client.post(f"/api/tickets/{ticket_id}/stop", headers=headers)
        assert terminal.status_code == 200
        assert terminal.json() == {
            "stopping": False,
            "ticket_id": ticket_id,
            "stage": "done",
            "outcome": "stopped",
        }
        assert len(cancel_calls) == 1

        # cancel_queued=false keeps queued messages.
        conversation2 = create_conversation(client, headers, pid, title="保留队列")
        ticket2 = insert_ticket(
            db_url, pid, conversation_id=conversation2["id"], stage="queued"
        )
        keep_message = insert_message(
            db_url, pid, conversation2["id"], status="queued", queue_order=1
        )
        stop_keep = client.post(
            f"/api/tickets/{ticket2}/stop",
            headers=headers,
            json={"cancel_queued": False},
        )
        assert stop_keep.status_code == 202
        assert (
            query(db_url, "SELECT status FROM messages WHERE id = %s", (keep_message,))[0][0]
            == "queued"
        )

        failed_ticket = insert_ticket(db_url, pid, stage="failed")
        execute(
            db_url,
            "UPDATE tickets SET outcome = 'failed', "
            "mandate = '{\"error\": {\"code\": \"x\"}}'::jsonb WHERE id = %s",
            (failed_ticket,),
        )
        pending_problem = insert_card(
            db_url,
            pid,
            kind="system_problem",
            state="pending",
            payload={
                "title": "执行超时",
                "retryable": True,
                "retry_target": f"ticket:{failed_ticket}",
            },
            ticket_id=failed_ticket,
        )
        retried = client.post(f"/api/tickets/{failed_ticket}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        retried_body = retried.json()
        assert retried_body["id"] == failed_ticket
        assert retried_body["stage"] == "queued"
        assert retried_body["outcome"] is None
        assert retried_body["cancel_requested_at"] is None
        assert "error" not in retried_body["mandate"]
        assert retried_body["latest_assignment"]["attempt"] == 1
        assert retried_body["latest_assignment"]["status"] == "queued"
        assert len(retry_calls) == 1
        assert retry_calls[0]["ticket_id"] == failed_ticket
        assert retry_calls[0]["assignment_id"] == retried_body["latest_assignment"]["id"]
        assert (
            query(db_url, "SELECT state FROM cards WHERE id = %s", (pending_problem,))[0][0]
            == "completed"
        )
        not_retryable = client.post(f"/api/tickets/{failed_ticket}/retry", headers=headers)
        assert not_retryable.status_code == 409
        assert not_retryable.json()["error"]["code"] == "ticket_not_retryable"

        blocked_ticket = insert_ticket(db_url, pid, stage="blocked")
        blocked_retry = client.post(f"/api/tickets/{blocked_ticket}/retry", headers=headers)
        assert blocked_retry.status_code == 202
        assert blocked_retry.json()["stage"] == "queued"

        done_ticket = insert_ticket(db_url, pid, stage="done")
        execute(db_url, "UPDATE tickets SET outcome = 'delivered' WHERE id = %s", (done_ticket,))
        done_retry = client.post(f"/api/tickets/{done_ticket}/retry", headers=headers)
        assert done_retry.status_code == 409
        assert done_retry.json()["error"]["code"] == "ticket_not_retryable"

        other_headers = bootstrap_owner(client)
        assert (
            client.post(f"/api/tickets/{blocked_ticket}/retry", headers=other_headers).status_code
            == 404
        )
        assert (
            client.post(f"/api/tickets/{done_ticket}/stop", headers=other_headers).json()["error"][
                "code"
            ]
            == "ticket_not_found"
        )


def test_outbox_ui_placeholder_and_look_around_read_only(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers, project, _conversation = _setup(client, db_url)
        pid = project["id"]
        base = f"/api/projects/{pid}/outbox-messages"

        ui = client.post(
            base,
            headers=headers,
            json={"channel": "ui", "payload": {"title": "构建通过", "level": "info"}},
        )
        assert ui.status_code == 201, ui.text
        ui_body = ui.json()
        assert ui_body["channel"] == "ui"
        assert ui_body["status"] == "sent"
        assert ui_body["sent_at"] is not None
        assert ui_body["placeholder"] is False
        notice = query(
            db_url,
            "SELECT payload FROM project_events WHERE project_id = %s "
            "AND type = 'system.notice' ORDER BY seq DESC LIMIT 1",
            (pid,),
        )
        assert notice[0][0]["outbox_message"]["id"] == ui_body["id"]

        email = client.post(
            base,
            headers=headers,
            json={"channel": "email", "payload": {"to": "a@example.com", "subject": "报表"}},
        )
        assert email.status_code == 201, email.text
        email_body = email.json()
        assert email_body["status"] == "pending"
        assert email_body["sent_at"] is None
        assert email_body["placeholder"] is True

        composio = client.post(
            base,
            headers=headers,
            json={"channel": "composio", "payload": {"tool": "GMAIL_SEND_EMAIL"}},
        )
        assert composio.status_code == 201
        assert composio.json()["placeholder"] is True
        assert composio.json()["status"] == "pending"

        listed = client.get(base, headers=headers)
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["items"]] == [
            composio.json()["id"],
            email.json()["id"],
            ui_body["id"],
        ]
        assert client.get(f"{base}?channel=email", headers=headers).json()["items"][0][
            "id"
        ] == email_body["id"]
        assert client.get(f"{base}?status=pending", headers=headers).json()["items"][0][
            "status"
        ] == "pending"

        for query_string in ("channel=bogus", "status=bogus"):
            assert client.get(f"{base}?{query_string}", headers=headers).status_code == 422
        assert (
            client.post(
                base, headers=headers, json={"channel": "pigeon", "payload": {}}
            ).status_code
            == 422
        )
        assert (
            client.post(
                base,
                headers=headers,
                json={"channel": "ui", "payload": {"blob": "x" * 70000}},
            ).status_code
            == 413
        )

        # dispatch_outbox delivers pending UI rows and leaves email/composio pending.
        pending_ui_id = query(
            db_url,
            "INSERT INTO outbox_messages(id, project_id, channel, payload, status) "
            "VALUES (gen_random_uuid(), %s, 'ui', '{\"title\": \"排队通知\"}'::jsonb, 'pending') "
            "RETURNING id::text",
            (pid,),
        )[0][0]
        from app.worker import always_on

        dispatched = always_on.dispatch_outbox_once()
        assert dispatched["dispatched"] >= 1
        assert pending_ui_id in dispatched["ids"]
        assert (
            query(
                db_url,
                "SELECT status, sent_at IS NOT NULL FROM outbox_messages WHERE id = %s",
                (pending_ui_id,),
            )[0]
            == ("sent", True)
        )
        assert (
            query(db_url, "SELECT status FROM outbox_messages WHERE id = %s", (email_body["id"],))[
                0
            ][0]
            == "pending"
        )
        second_dispatch = always_on.dispatch_outbox_once()
        assert pending_ui_id not in second_dispatch["ids"]

        other_headers = bootstrap_owner(client)
        assert client.get(base, headers=other_headers).status_code == 404

        # Look around creates only a suggestion_chips card + card.created event.
        business_tables = (
            "issues",
            "tickets",
            "versions",
            "schedules",
            "policies",
            "memory_files",
            "assets",
            "requests",
        )
        before = {
            table: int(query(db_url, f"SELECT count(*) FROM {table}")[0][0])
            for table in business_tables
        }
        events_before = _event_count(db_url, pid, "card.created")
        look = client.post(f"/api/projects/{pid}/look-around", headers=headers)
        assert look.status_code == 201, look.text
        look_body = look.json()
        assert look_body["read_only"] is True
        card = look_body["card"]
        assert card["kind"] == "suggestion_chips"
        assert card["state"] == "pending"
        assert card["payload"]["read_only"] is True
        assert isinstance(card["payload"]["suggestions"], list)
        assert len(card["payload"]["suggestions"]) >= 2
        assert all(
            set(item) >= {"label", "prompt"} for item in card["payload"]["suggestions"]
        )
        after = {
            table: int(query(db_url, f"SELECT count(*) FROM {table}")[0][0])
            for table in business_tables
        }
        assert after == before
        assert _event_count(db_url, pid, "card.created") == events_before + 1
        cards = client.get(f"/api/projects/{pid}/cards?kind=suggestion_chips", headers=headers)
        assert cards.status_code == 200
        assert cards.json()["items"][0]["id"] == card["id"]
        assert (
            client.post(f"/api/projects/{pid}/look-around", headers=other_headers).status_code
            == 404
        )
