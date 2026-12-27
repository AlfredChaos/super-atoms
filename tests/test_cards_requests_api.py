from __future__ import annotations

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from s1_02_helpers import (
    QueueRecorder,
    bootstrap_owner,
    create_conversation,
    create_project,
    event_count,
    insert_card,
    insert_request,
    insert_ticket,
    install_recorder,
)
from support import execute, query

from app.core.db import get_session_factory
from app.domain.requests import respond_to_request
from app.main import create_app


def test_cards_list_filters_pagination_and_detail(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        ticket_id = insert_ticket(
            provider_configured,
            project["id"],
            conversation_id=conversation["id"],
            stage="working",
        )
        card_a = insert_card(provider_configured, project["id"], kind="preview")
        card_b = insert_card(
            provider_configured, project["id"], kind="eval_report", state="completed"
        )
        card_c = insert_card(
            provider_configured,
            project["id"],
            kind="approval",
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
        )
        card_d = insert_card(
            provider_configured,
            project["id"],
            kind="system_problem",
            payload={"title": "构建失败", "detail": "timeout", "retryable": True},
        )
        for card_id, minutes_ago in (
            (card_a, 4),
            (card_b, 3),
            (card_c, 2),
            (card_d, 1),
        ):
            execute(
                provider_configured,
                f"UPDATE cards SET created_at = now() - interval '{minutes_ago} minutes' "
                "WHERE id = %s",
                (card_id,),
            )

        url = f"/api/projects/{project['id']}/cards"
        listed = client.get(url, headers=headers)
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert [item["id"] for item in body["items"]] == [
            card_d,
            card_c,
            card_b,
            card_a,
        ]
        assert body["next_cursor"] is None
        assert body["items"][0]["payload"]["title"] == "构建失败"

        page_one = client.get(f"{url}?limit=2", headers=headers).json()
        assert [item["id"] for item in page_one["items"]] == [card_d, card_c]
        assert page_one["next_cursor"] is not None
        page_two = client.get(
            f"{url}?limit=2&cursor={page_one['next_cursor']}", headers=headers
        ).json()
        assert [item["id"] for item in page_two["items"]] == [card_b, card_a]
        assert page_two["next_cursor"] is None

        only_completed = client.get(f"{url}?state=completed", headers=headers).json()
        assert [item["id"] for item in only_completed["items"]] == [card_b]
        only_approval = client.get(f"{url}?kind=approval", headers=headers).json()
        assert [item["id"] for item in only_approval["items"]] == [card_c]
        by_conversation = client.get(
            f"{url}?conversation_id={conversation['id']}", headers=headers
        ).json()
        assert [item["id"] for item in by_conversation["items"]] == [card_c]
        by_ticket = client.get(f"{url}?ticket_id={ticket_id}", headers=headers).json()
        assert [item["id"] for item in by_ticket["items"]] == [card_c]

        assert client.get(f"{url}?state=bogus", headers=headers).status_code == 422
        assert client.get(f"{url}?kind=bogus", headers=headers).status_code == 422
        assert (
            client.get(f"{url}?conversation_id=nope", headers=headers).status_code
            == 422
        )

        detail = client.get(f"/api/cards/{card_c}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["id"] == card_c
        assert detail.json()["request_id"] is None
        missing = client.get(
            "/api/cards/00000000-0000-0000-0000-000000000000", headers=headers
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "card_not_found"

        other_headers = bootstrap_owner(client)
        assert (
            client.get(f"/api/cards/{card_c}", headers=other_headers).status_code == 404
        )
        assert (
            client.get(
                f"/api/projects/{project['id']}/cards", headers=other_headers
            ).status_code
            == 404
        )
        assert agents["milo"]


def test_card_actions_dismiss_retry_and_errors(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)

        dismiss_card = insert_card(
            provider_configured, project["id"], kind="preview", state="pending"
        )
        dismissed = client.post(
            f"/api/cards/{dismiss_card}/actions",
            headers=headers,
            json={"action": "dismiss", "payload": {}},
        )
        assert dismissed.status_code == 200, dismissed.text
        assert dismissed.json()["state"] == "dismissed"
        assert dismissed.json()["completed_at"] is not None
        assert event_count(provider_configured, project["id"], "card.updated") == 1

        again = client.post(
            f"/api/cards/{dismiss_card}/actions",
            headers=headers,
            json={"action": "dismiss"},
        )
        assert again.status_code == 409
        assert again.json()["error"]["code"] == "conflict"

        completed_card = insert_card(
            provider_configured, project["id"], kind="eval_report", state="completed"
        )
        dismiss_completed = client.post(
            f"/api/cards/{completed_card}/actions",
            headers=headers,
            json={"action": "dismiss"},
        )
        assert dismiss_completed.status_code == 200
        assert dismiss_completed.json()["state"] == "dismissed"

        for kind in ("approval", "question", "connector_auth"):
            request_card = insert_card(
                provider_configured, project["id"], kind=kind, state="pending"
            )
            rejected = client.post(
                f"/api/cards/{request_card}/actions",
                headers=headers,
                json={"action": "dismiss"},
            )
            assert rejected.status_code == 422, kind
            assert rejected.json()["error"]["code"] == "card_action_not_supported"
            assert query(
                provider_configured,
                "SELECT state FROM cards WHERE id = %s",
                (request_card,),
            ) == [("pending",)]

        retry_card = insert_card(
            provider_configured,
            project["id"],
            kind="system_problem",
            state="pending",
            payload={
                "title": "构建失败",
                "detail": "sandbox timeout",
                "retryable": True,
                "retry_target": "ticket:t1",
            },
        )
        retried = client.post(
            f"/api/cards/{retry_card}/actions",
            headers=headers,
            json={"action": "retry", "payload": {}},
        )
        assert retried.status_code == 200, retried.text
        assert retried.json()["state"] == "completed"
        assert retried.json()["completed_at"] is not None
        assert recorder.for_task("retry_card_action") == [
            {
                "card_id": retry_card,
                "retry_target": "ticket:t1",
                "project_id": project["id"],
            }
        ]
        retry_again = client.post(
            f"/api/cards/{retry_card}/actions",
            headers=headers,
            json={"action": "retry"},
        )
        assert retry_again.status_code == 409
        assert retry_again.json()["error"]["code"] == "conflict"

        override_card = insert_card(
            provider_configured,
            project["id"],
            kind="system_problem",
            state="pending",
            payload={"retryable": True, "retry_target": "ticket:t1"},
        )
        overridden = client.post(
            f"/api/cards/{override_card}/actions",
            headers=headers,
            json={"action": "retry", "payload": {"retry_target": "build:9"}},
        )
        assert overridden.status_code == 200
        assert recorder.for_task("retry_card_action")[-1]["retry_target"] == "build:9"

        not_retryable = insert_card(
            provider_configured,
            project["id"],
            kind="system_problem",
            state="pending",
            payload={"retryable": False, "retry_target": "ticket:t1"},
        )
        conflict = client.post(
            f"/api/cards/{not_retryable}/actions",
            headers=headers,
            json={"action": "retry"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "conflict"

        missing_target = insert_card(
            provider_configured,
            project["id"],
            kind="system_problem",
            state="pending",
            payload={"retryable": True},
        )
        no_target = client.post(
            f"/api/cards/{missing_target}/actions",
            headers=headers,
            json={"action": "retry", "payload": {}},
        )
        assert no_target.status_code == 422
        assert no_target.json()["error"]["code"] == "validation_error"

        preview_retry = client.post(
            f"/api/cards/{dismiss_card}/actions",
            headers=headers,
            json={"action": "retry"},
        )
        assert preview_retry.status_code == 422
        assert preview_retry.json()["error"]["code"] == "card_action_not_supported"

        unknown_action = client.post(
            f"/api/cards/{override_card}/actions",
            headers=headers,
            json={"action": "explode"},
        )
        assert unknown_action.status_code == 422
        assert unknown_action.json()["error"]["code"] == "card_action_not_supported"
        assert len(recorder.for_task("retry_card_action")) == 2

        other_headers = bootstrap_owner(client)
        assert (
            client.post(
                f"/api/cards/{dismiss_card}/actions",
                headers=other_headers,
                json={"action": "dismiss"},
            ).status_code
            == 404
        )
        assert agents["milo"]


def _create_request_with_card(
    db_url: str,
    project_id: str,
    *,
    kind: str = "approval",
    payload: dict | None = None,
    card_kind: str | None = None,
    ticket_id: str | None = None,
    conversation_id: str | None = None,
) -> tuple[str, str]:
    request_id = insert_request(
        db_url,
        project_id,
        kind=kind,
        payload=payload or {"title": "测试请求"},
        ticket_id=ticket_id,
        conversation_id=conversation_id,
    )
    if card_kind is None:
        card_kind = "connector_auth" if kind == "oauth" else kind
    card_id = insert_card(
        db_url,
        project_id,
        kind=card_kind,
        state="pending",
        payload=payload or {"title": "测试请求"},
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


def test_request_get_and_approval_respond_idempotency(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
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
            kind="approval",
            payload={
                "title": "接入预约表单",
                "blast_radius": "新增 bookings 集合",
                "actions": [{"id": "approve", "label": "批准"}],
            },
            ticket_id=ticket_id,
            conversation_id=conversation["id"],
        )

        detail = client.get(f"/api/requests/{request_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        detail_body = detail.json()
        assert detail_body["status"] == "pending"
        assert detail_body["kind"] == "approval"
        assert detail_body["card_id"] == card_id
        assert "requirement_id" not in detail_body
        assert detail_body["expires_at"] is None
        assert detail_body["answered_at"] is None
        assert (
            client.get(
                "/api/requests/00000000-0000-0000-0000-000000000000", headers=headers
            ).status_code
            == 404
        )

        responded = client.post(
            f"/api/requests/{request_id}/respond",
            headers=headers,
            json={"action": "approve", "value": "备注: 可以"},
        )
        assert responded.status_code == 200, responded.text
        body = responded.json()
        assert body["accepted"] is True
        assert body["idempotent"] is False
        assert body["request"]["status"] == "answered"
        assert body["request"]["answered_at"] is not None
        assert "requirement_id" not in body["request"]
        assert body["card"]["id"] == card_id
        assert body["card"]["state"] == "answered"
        assert body["card"]["completed_at"] is not None

        stored = query(
            provider_configured,
            "SELECT status, action, value, answered_at IS NOT NULL FROM requests "
            "WHERE id = %s",
            (request_id,),
        )[0]
        assert stored == ("answered", "approve", "备注: 可以", True)
        assert query(
            provider_configured,
            "SELECT payload->>'title' FROM requests WHERE id = %s",
            (request_id,),
        ) == [("接入预约表单",)]
        assert event_count(provider_configured, project["id"], "request.updated") == 1
        assert event_count(provider_configured, project["id"], "card.updated") == 1
        assert recorder.for_task("resume_requirement") == [{"request_id": request_id}]

        # Same action + value -> 200 idempotent:true, no new events or task.
        replay = client.post(
            f"/api/requests/{request_id}/respond",
            headers=headers,
            json={"action": "approve", "value": "备注: 可以"},
        )
        assert replay.status_code == 200, replay.text
        replay_body = replay.json()
        assert replay_body["idempotent"] is True
        assert replay_body["accepted"] is True
        assert replay_body["request"]["status"] == "answered"
        assert event_count(provider_configured, project["id"], "request.updated") == 1
        assert event_count(provider_configured, project["id"], "card.updated") == 1
        assert len(recorder.for_task("resume_requirement")) == 1

        # Different value or different action -> 409 request_already_answered.
        different_value = client.post(
            f"/api/requests/{request_id}/respond",
            headers=headers,
            json={"action": "approve", "value": "另一个备注"},
        )
        assert different_value.status_code == 409
        assert different_value.json()["error"]["code"] == "request_already_answered"
        different_action = client.post(
            f"/api/requests/{request_id}/respond",
            headers=headers,
            json={"action": "deny", "value": "备注: 可以"},
        )
        assert different_action.status_code == 409
        assert different_action.json()["error"]["code"] == "request_already_answered"

        # Invalid action / value on a fresh pending approval.
        fresh_id, _ = _create_request_with_card(provider_configured, project["id"])
        invalid_action = client.post(
            f"/api/requests/{fresh_id}/respond",
            headers=headers,
            json={"action": "answer", "value": "x"},
        )
        assert invalid_action.status_code == 422
        assert invalid_action.json()["error"]["code"] == "invalid_action"
        invalid_value = client.post(
            f"/api/requests/{fresh_id}/respond",
            headers=headers,
            json={"action": "approve", "value": {"not": "a string"}},
        )
        assert invalid_value.status_code == 422
        assert invalid_value.json()["error"]["code"] == "validation_error"

        other_headers = bootstrap_owner(client)
        assert (
            client.get(
                f"/api/requests/{request_id}", headers=other_headers
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/requests/{request_id}/respond",
                headers=other_headers,
                json={"action": "approve"},
            ).status_code
            == 404
        )
        assert agents["milo"]


def test_request_question_always_allow_oauth(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)

        # question: answer value required, dict equality for idempotency.
        question_id, question_card = _create_request_with_card(
            provider_configured,
            project["id"],
            kind="question",
            payload={"title": "偏好", "questions": [{"id": "q1", "text": "风格?"}]},
        )
        answer_value = {"q1": {"choice": "warm"}}
        answered = client.post(
            f"/api/requests/{question_id}/respond",
            headers=headers,
            json={"action": "answer", "value": answer_value},
        )
        assert answered.status_code == 200, answered.text
        assert answered.json()["request"]["status"] == "answered"
        assert answered.json()["card"]["state"] == "answered"
        stored_value = query(
            provider_configured,
            "SELECT value FROM requests WHERE id = %s",
            (question_id,),
        )[0][0]
        assert stored_value == answer_value
        replay = client.post(
            f"/api/requests/{question_id}/respond",
            headers=headers,
            json={"action": "answer", "value": answer_value},
        )
        assert replay.status_code == 200
        assert replay.json()["idempotent"] is True

        missing_value_id, _ = _create_request_with_card(
            provider_configured, project["id"], kind="question"
        )
        missing = client.post(
            f"/api/requests/{missing_value_id}/respond",
            headers=headers,
            json={"action": "answer"},
        )
        assert missing.status_code == 422
        assert missing.json()["error"]["code"] == "validation_error"
        wrong_action = client.post(
            f"/api/requests/{missing_value_id}/respond",
            headers=headers,
            json={"action": "approve"},
        )
        assert wrong_action.status_code == 422
        assert wrong_action.json()["error"]["code"] == "invalid_action"
        assert question_card

        # always_allow writes policies.rules.
        allowance_id, allowance_card = _create_request_with_card(
            provider_configured,
            project["id"],
            kind="approval",
            payload={"title": "允许写入", "actions": []},
        )
        assert query(
            provider_configured,
            "SELECT rules FROM policies WHERE project_id = %s",
            (project["id"],),
        ) == [([],)]
        allowed = client.post(
            f"/api/requests/{allowance_id}/respond",
            headers=headers,
            json={"action": "always_allow", "value": "不再询问"},
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["card"]["state"] == "answered"
        rules = query(
            provider_configured,
            "SELECT rules FROM policies WHERE project_id = %s",
            (project["id"],),
        )[0][0]
        assert len(rules) == 1
        assert rules[0]["id"] == f"rule_{allowance_id}"
        assert rules[0]["type"] == "always_allow"
        assert rules[0]["request_id"] == allowance_id
        assert rules[0]["note"] == "不再询问"
        replay_allow = client.post(
            f"/api/requests/{allowance_id}/respond",
            headers=headers,
            json={"action": "always_allow", "value": "不再询问"},
        )
        assert replay_allow.status_code == 200
        assert replay_allow.json()["idempotent"] is True
        assert len(
            query(
                provider_configured,
                "SELECT rules FROM policies WHERE project_id = %s",
                (project["id"],),
            )[0][0]
        ) == 1
        assert allowance_card

        # oauth complete -> completed; cancel -> cancelled.
        oauth_complete_id, oauth_complete_card = _create_request_with_card(
            provider_configured, project["id"], kind="oauth"
        )
        completed = client.post(
            f"/api/requests/{oauth_complete_id}/respond",
            headers=headers,
            json={"action": "complete", "value": {"account_id": "acct_1"}},
        )
        assert completed.status_code == 200, completed.text
        assert completed.json()["card"]["state"] == "completed"

        oauth_cancel_id, oauth_cancel_card = _create_request_with_card(
            provider_configured, project["id"], kind="oauth"
        )
        cancelled = client.post(
            f"/api/requests/{oauth_cancel_id}/respond",
            headers=headers,
            json={"action": "cancel"},
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["card"]["state"] == "cancelled"
        oauth_invalid = client.post(
            f"/api/requests/{oauth_complete_id}/respond",
            headers=headers,
            json={"action": "approve"},
        )
        assert oauth_invalid.status_code == 422
        # Each non-idempotent answer (question, always_allow, complete, cancel) enqueued once.
        assert len(recorder.for_task("resume_requirement")) == 4
        assert {
            call["request_id"]
            for call in recorder.for_task("resume_requirement")
        } == {question_id, allowance_id, oauth_complete_id, oauth_cancel_id}
        assert oauth_complete_card and oauth_cancel_card and agents["milo"]


def test_request_expired_cancelled_and_lazy_expiry(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)

        already_expired_id, _ = _create_request_with_card(
            provider_configured, project["id"]
        )
        execute(
            provider_configured,
            "UPDATE requests SET status = 'expired' WHERE id = %s",
            (already_expired_id,),
        )
        expired = client.post(
            f"/api/requests/{already_expired_id}/respond",
            headers=headers,
            json={"action": "approve"},
        )
        assert expired.status_code == 410
        assert expired.json()["error"]["code"] == "request_expired"

        cancelled_id, _ = _create_request_with_card(
            provider_configured, project["id"]
        )
        execute(
            provider_configured,
            "UPDATE requests SET status = 'cancelled' WHERE id = %s",
            (cancelled_id,),
        )
        cancelled = client.post(
            f"/api/requests/{cancelled_id}/respond",
            headers=headers,
            json={"action": "approve"},
        )
        assert cancelled.status_code == 409
        assert cancelled.json()["error"]["code"] == "request_cancelled"

        # Pending request whose expires_at already passed -> 410, lazily persisted.
        lazy_id, lazy_card = _create_request_with_card(
            provider_configured, project["id"]
        )
        execute(
            provider_configured,
            "UPDATE requests SET expires_at = now() - interval '1 hour' WHERE id = %s",
            (lazy_id,),
        )
        lazy = client.post(
            f"/api/requests/{lazy_id}/respond",
            headers=headers,
            json={"action": "approve"},
        )
        assert lazy.status_code == 410
        assert lazy.json()["error"]["code"] == "request_expired"
        assert query(
            provider_configured,
            "SELECT status FROM requests WHERE id = %s",
            (lazy_id,),
        ) == [("expired",)]
        assert query(
            provider_configured, "SELECT state FROM cards WHERE id = %s", (lazy_card,)
        ) == [("expired",)]
        assert event_count(provider_configured, project["id"], "request.updated") == 1
        assert event_count(provider_configured, project["id"], "card.updated") == 1
        assert recorder.for_task("resume_requirement") == []
        # Expired replay stays 410 and writes no further events.
        replay = client.post(
            f"/api/requests/{lazy_id}/respond",
            headers=headers,
            json={"action": "approve"},
        )
        assert replay.status_code == 410
        assert event_count(provider_configured, project["id"], "request.updated") == 1

        # Invalid JSON payload details are not leaked in error responses.
        detail = client.get(
            f"/api/requests/{lazy_id}", headers=headers
        )
        assert detail.status_code == 200
        assert json.loads(json.dumps(detail.json()))["status"] == "expired"


def test_request_respond_concurrent_same_answer_only_one_claim(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        request_id, card_id = _create_request_with_card(
            provider_configured, project["id"]
        )
    barrier = threading.Barrier(2)

    def respond() -> bool:
        session = get_session_factory()()
        try:
            barrier.wait(timeout=10)
            outcome = respond_to_request(
                session,
                uuid.UUID(request_id),
                action="approve",
                value="并发",
            )
            session.commit()
            return outcome.idempotent
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: respond(), range(2)))
    assert sorted(results) == [False, True]
    assert query(
        provider_configured,
        "SELECT status, action, value FROM requests WHERE id = %s",
        (request_id,),
    ) == [("answered", "approve", "并发")]
    assert query(
        provider_configured, "SELECT state FROM cards WHERE id = %s", (card_id,)
    ) == [("answered",)]
    assert event_count(provider_configured, project["id"], "request.updated") == 1
    assert event_count(provider_configured, project["id"], "card.updated") == 1
