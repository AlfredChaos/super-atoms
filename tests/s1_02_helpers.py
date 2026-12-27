"""Shared helpers for S1-02 conversation/message/card/request/SSE tests."""

from __future__ import annotations

from typing import Any

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import execute, query


class QueueRecorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _record(self, task: str, **kwargs: Any) -> int:
        self.calls.append((task, kwargs))
        return 1

    def process_inbox(self, *, inbox_event_id: str) -> int:
        return self._record("process_inbox", inbox_event_id=inbox_event_id)

    def cancel_ticket(
        self, *, ticket_id: str, project_id: str, conversation_id: str
    ) -> int:
        return self._record(
            "cancel_ticket",
            ticket_id=ticket_id,
            project_id=project_id,
            conversation_id=conversation_id,
        )

    def resume_requirement(self, *, request_id: str) -> int:
        return self._record("resume_requirement", request_id=request_id)

    def retry_card_action(
        self, *, card_id: str, retry_target: str, project_id: str
    ) -> int:
        return self._record(
            "retry_card_action",
            card_id=card_id,
            retry_target=retry_target,
            project_id=project_id,
        )

    def for_task(self, task: str) -> list[dict[str, Any]]:
        return [kwargs for name, kwargs in self.calls if name == task]


def install_recorder(monkeypatch: pytest.MonkeyPatch, recorder: QueueRecorder) -> None:
    monkeypatch.setattr("app.api.messages._enqueue_process_inbox", recorder.process_inbox)
    monkeypatch.setattr("app.api.messages._enqueue_cancel_ticket", recorder.cancel_ticket)
    monkeypatch.setattr("app.api.home._enqueue_process_inbox", recorder.process_inbox)
    monkeypatch.setattr(
        "app.api.requests._enqueue_resume_requirement", recorder.resume_requirement
    )
    monkeypatch.setattr(
        "app.api.cards._enqueue_retry_card_action", recorder.retry_card_action
    )


def bootstrap_owner(client: TestClient) -> dict[str, str]:
    _, cookie_pair = bootstrap_cookie(client)
    return owner_headers(cookie_pair)


def create_project(
    client: TestClient, headers: dict[str, str], db_url: str, name: str = "S1-02 测试项目"
) -> tuple[dict, dict[str, str]]:
    response = client.post("/api/projects", headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    project = response.json()
    rows = query(
        db_url,
        "SELECT key, id::text FROM agent_definitions "
        "WHERE project_id = %s AND is_template = false",
        (project["id"],),
    )
    agents = {key: agent_id for key, agent_id in rows}
    return project, agents


def create_conversation(
    client: TestClient,
    headers: dict[str, str],
    project_id: str,
    *,
    title: str | None = "测试会话",
    agent_ids: list[str] | None = None,
) -> dict:
    body: dict[str, Any] = {}
    if title is not None:
        body["title"] = title
    if agent_ids is not None:
        body["agent_ids"] = agent_ids
    response = client.post(
        f"/api/projects/{project_id}/conversations", headers=headers, json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


def insert_asset(
    db_url: str,
    project_id: str,
    *,
    status: str = "ready",
    archived: bool = False,
    kind: str = "image",
    mime: str = "image/png",
    filename: str = "pic.png",
) -> str:
    archived_sql = "now()" if archived else "NULL"
    return query(
        db_url,
        "INSERT INTO assets(id, project_id, kind, source, status, storage_key, "
        "original_filename, mime, bytes, archived_at) "
        f"VALUES (gen_random_uuid(), %s, %s, 'upload', %s, 'key', %s, %s, 10, {archived_sql}) "
        "RETURNING id::text",
        (project_id, kind, status, filename, mime),
    )[0][0]


def insert_card(
    db_url: str,
    project_id: str,
    *,
    kind: str = "preview",
    state: str = "pending",
    payload: dict[str, Any] | None = None,
    conversation_id: str | None = None,
    ticket_id: str | None = None,
    request_id: str | None = None,
) -> str:
    import json

    payload_json = json.dumps(payload or {})
    return query(
        db_url,
        "INSERT INTO cards(id, project_id, conversation_id, ticket_id, request_id, kind, "
        "state, payload) VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s::jsonb) "
        "RETURNING id::text",
        (
            project_id,
            conversation_id,
            ticket_id,
            request_id,
            kind,
            state,
            payload_json,
        ),
    )[0][0]


def insert_request(
    db_url: str,
    project_id: str,
    *,
    kind: str = "approval",
    status: str = "pending",
    payload: dict[str, Any] | None = None,
    card_id: str | None = None,
    conversation_id: str | None = None,
    ticket_id: str | None = None,
    expires_at_sql: str | None = None,
    action: str | None = None,
    value: Any | None = None,
    requirement_id: str = "req_internal_1",
) -> str:
    import json

    payload_json = json.dumps(payload or {})
    value_json = json.dumps(value) if value is not None else None
    expires_expr = expires_at_sql or "NULL"
    return query(
        db_url,
        "INSERT INTO requests(id, project_id, ticket_id, card_id, conversation_id, kind, "
        "status, payload, action, value, requirement_id, expires_at) "
        "VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, %s, "
        f"{expires_expr}) RETURNING id::text",
        (
            project_id,
            ticket_id,
            card_id,
            conversation_id,
            kind,
            status,
            payload_json,
            action,
            value_json,
            requirement_id,
        ),
    )[0][0]


def insert_ticket(
    db_url: str,
    project_id: str,
    *,
    conversation_id: str | None = None,
    stage: str = "working",
    source_type: str = "chat",
) -> str:
    return query(
        db_url,
        "INSERT INTO tickets(id, project_id, source_type, conversation_id, stage) "
        "VALUES (gen_random_uuid(), %s, %s, %s, %s) RETURNING id::text",
        (project_id, source_type, conversation_id, stage),
    )[0][0]


def insert_version(
    db_url: str,
    project_id: str,
    *,
    number: int = 1,
    status: str = "verified",
    branch: str = "main",
    ticket_id: str | None = None,
    conversation_id: str | None = None,
) -> str:
    return query(
        db_url,
        "INSERT INTO versions(id, project_id, number, status, branch, ticket_id, "
        "conversation_id) VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s) "
        "RETURNING id::text",
        (project_id, number, status, branch, ticket_id, conversation_id),
    )[0][0]


def insert_message(
    db_url: str,
    project_id: str,
    conversation_id: str,
    *,
    role: str = "user",
    status: str = "queued",
    queue_order: int = 1,
    content: str = "direct",
) -> str:
    return query(
        db_url,
        "INSERT INTO messages(id, project_id, conversation_id, role, status, "
        "queue_order, content) VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s) "
        "RETURNING id::text",
        (project_id, conversation_id, role, status, queue_order, content),
    )[0][0]


def event_count(db_url: str, project_id: str, event_type: str | None = None) -> int:
    if event_type is None:
        return int(
            query(
                db_url,
                "SELECT count(*) FROM project_events WHERE project_id = %s",
                (project_id,),
            )[0][0]
        )
    return int(
        query(
            db_url,
            "SELECT count(*) FROM project_events WHERE project_id = %s AND type = %s",
            (project_id, event_type),
        )[0][0]
    )


def set_cancel_requested(db_url: str, ticket_id: str) -> None:
    execute(
        db_url,
        "UPDATE tickets SET cancel_requested_at = now() WHERE id = %s",
        (ticket_id,),
    )
