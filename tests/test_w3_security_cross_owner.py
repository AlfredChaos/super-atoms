"""W3-01 security acceptance: cross-owner isolation matrix and SSE isolation.

Every project-scoped and direct-id endpoint must hide resources belonging to
another owner behind 404 (never 200/403-with-details). Canvas refs, feedback
targets and eval runs must not cross project/owner boundaries either.

All tests run against the local test PostgreSQL + FastAPI app; no external
network, LLM, Composio or GitHub calls are made.
"""

from __future__ import annotations

import io
import uuid

import httpx
import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from s1_02_helpers import (
    create_conversation,
    create_project,
    insert_card,
    insert_message,
    insert_request,
    insert_ticket,
    insert_version,
)
from support import execute, query
from test_events_sse import _iter_sse, running_server

from app.main import create_app

ORIGIN = "http://testserver"


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 80, 20)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def no_enqueue(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Disable worker enqueue calls so API tests stay in-process/no worker."""
    calls: list[tuple] = []

    def recorder(*args, **kwargs):
        calls.append((args, kwargs))
        return None

    for target in (
        "app.api.assets._enqueue_asset_job",
        "app.api.messages._enqueue_process_inbox",
        "app.api.messages._enqueue_cancel_ticket",
        "app.api.requests._enqueue_resume_requirement",
        "app.api.cards._enqueue_retry_card_action",
        "app.api.webhooks._enqueue_process_inbox",
        "app.api.schedules._enqueue_process_inbox",
        "app.api.eval._enqueue_run_eval",
        "app.api.console._enqueue_cancel_ticket",
        "app.api.console._enqueue_run_ticket_attempt",
        "app.api.issues._enqueue_process_inbox",
        "app.api.home._enqueue_process_inbox",
    ):
        monkeypatch.setattr(target, recorder)
    return calls


def _new_owner(client: TestClient) -> tuple[dict[str, str], str]:
    _, cookie = bootstrap_cookie(client)
    return owner_headers(cookie), cookie


def _insert_decision(db_url: str, project_id: str) -> str:
    return query(
        db_url,
        "INSERT INTO decisions(id, project_id, mode, outcome, reason) "
        "VALUES (gen_random_uuid(), %s, 'observe', 'ignore', 'w3 decision') "
        "RETURNING id::text",
        (project_id,),
    )[0][0]


def _setup_owner_a(client: TestClient, db_url: str) -> dict:
    headers_a, cookie_a = _new_owner(client)
    project, agents = create_project(client, headers_a, db_url, name="W3 Owner A 项目")
    pid = project["id"]
    base = f"/api/projects/{pid}"

    conversation = create_conversation(client, headers_a, pid, title="A 私有会话")
    cid = conversation["id"]
    message_id = insert_message(db_url, pid, cid, content="A 私密消息")
    card_id = insert_card(
        db_url,
        pid,
        kind="preview",
        state="pending",
        conversation_id=cid,
        payload={"secret": "A card payload"},
    )
    ticket_id = insert_ticket(db_url, pid, conversation_id=cid, stage="working")
    request_id = insert_request(
        db_url,
        pid,
        card_id=card_id,
        conversation_id=cid,
        ticket_id=ticket_id,
    )
    version_id = insert_version(
        db_url, pid, number=1, status="verified", conversation_id=cid
    )

    issue = client.post(f"{base}/issues", headers=headers_a, json={"title": "A Issue"})
    assert issue.status_code == 201, issue.text
    issue_id = issue.json()["id"]

    upload = client.post(
        f"{base}/assets",
        headers=headers_a,
        files={"file": ("a-private.png", _png_bytes(), "image/png")},
    )
    assert upload.status_code == 202, upload.text
    asset_id = upload.json()["asset"]["id"]
    job_id = upload.json()["job_id"]

    snapshot = client.get(f"{base}/canvas", headers=headers_a)
    assert snapshot.status_code == 200, snapshot.text
    revision = snapshot.json()["revision"]
    group = client.post(
        f"{base}/canvas/groups",
        headers=headers_a,
        json={"label": "A 分组", "base_revision": revision},
    )
    assert group.status_code == 201, group.text
    group_id = group.json()["group"]["id"]
    revision = group.json()["revision"]
    node = client.post(
        f"{base}/canvas/nodes",
        headers=headers_a,
        json={
            "item_type": "bot",
            "ref_id": agents["milo"],
            "base_revision": revision,
        },
    )
    assert node.status_code in (200, 201), node.text
    node_id = node.json()["node"]["id"]
    revision = node.json()["revision"]

    schedule = client.post(
        f"{base}/schedules",
        headers=headers_a,
        json={
            "name": "A 定时",
            "cron": "0 8 * * *",
            "timezone": "UTC",
            "instruction": "巡检 A 项目",
        },
    )
    assert schedule.status_code == 201, schedule.text
    schedule_id = schedule.json()["id"]

    webhook = client.post(
        f"{base}/webhooks", headers=headers_a, json={"label": "A Webhook"}
    )
    assert webhook.status_code == 201, webhook.text
    webhook_id = webhook.json()["webhook"]["id"]
    webhook_secret = webhook.json()["secret"]

    decision_id = _insert_decision(db_url, pid)

    feedback = client.post(
        f"{base}/feedback",
        headers=headers_a,
        json={
            "target_type": "version",
            "target_id": version_id,
            "verdict": "down",
            "note": "A feedback",
        },
    )
    assert feedback.status_code == 201, feedback.text

    eval_run = client.post(
        "/api/eval/runs",
        headers=headers_a,
        json={"suite": "triage-20", "project_id": pid, "mock": True},
    )
    assert eval_run.status_code == 202, eval_run.text
    eval_run_id = eval_run.json()["run"]["id"]

    return {
        "headers": headers_a,
        "cookie": cookie_a,
        "project": project,
        "project_id": pid,
        "agents": agents,
        "conversation_id": cid,
        "message_id": message_id,
        "card_id": card_id,
        "ticket_id": ticket_id,
        "request_id": request_id,
        "version_id": version_id,
        "issue_id": issue_id,
        "asset_id": asset_id,
        "job_id": job_id,
        "group_id": group_id,
        "node_id": node_id,
        "revision": revision,
        "schedule_id": schedule_id,
        "webhook_id": webhook_id,
        "webhook_secret": webhook_secret,
        "decision_id": decision_id,
        "eval_run_id": eval_run_id,
    }


def test_cross_owner_resource_matrix_returns_404(
    provider_configured: str, no_enqueue: list[tuple]
) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        a = _setup_owner_a(client, db_url)
        headers_b, _cookie_b = _new_owner(client)
        pid = a["project_id"]
        base = f"/api/projects/{pid}"

        cases: list[tuple[str, str, dict, str]] = [
            # Project + project-scoped collections
            ("GET", f"/api/projects/{pid}", {}, "project_not_found"),
            (
                "PATCH",
                f"/api/projects/{pid}",
                {"json": {"name": "hijacked"}},
                "project_not_found",
            ),
            ("GET", f"{base}/overview", {}, "project_not_found"),
            ("GET", f"{base}/agents", {}, "project_not_found"),
            ("GET", f"{base}/conversations", {}, "project_not_found"),
            ("GET", f"{base}/issues", {}, "project_not_found"),
            ("GET", f"{base}/cards", {}, "project_not_found"),
            ("GET", f"{base}/assets", {}, "project_not_found"),
            ("GET", f"{base}/versions", {}, "project_not_found"),
            ("GET", f"{base}/canvas", {}, "project_not_found"),
            ("GET", f"{base}/schedules", {}, "project_not_found"),
            ("GET", f"{base}/webhooks", {}, "project_not_found"),
            ("GET", f"{base}/tickets", {}, "project_not_found"),
            ("GET", f"{base}/decisions", {}, "project_not_found"),
            ("GET", f"{base}/feedback", {}, "project_not_found"),
            ("GET", f"{base}/memory", {}, "project_not_found"),
            ("GET", f"{base}/policy", {}, "project_not_found"),
            ("GET", f"{base}/needs-you", {}, "project_not_found"),
            ("GET", f"{base}/inbox-events", {}, "project_not_found"),
            ("GET", f"{base}/outbox-messages", {}, "project_not_found"),
            ("GET", f"{base}/events", {}, "project_not_found"),
            # Issue
            ("GET", f"/api/issues/{a['issue_id']}", {}, "issue_not_found"),
            (
                "PATCH",
                f"/api/issues/{a['issue_id']}",
                {"json": {"title": "hijacked"}},
                "issue_not_found",
            ),
            # Conversation + messages
            (
                "GET",
                f"/api/conversations/{a['conversation_id']}",
                {},
                "conversation_not_found",
            ),
            (
                "PATCH",
                f"/api/conversations/{a['conversation_id']}",
                {"json": {"title": "hijacked"}},
                "conversation_not_found",
            ),
            (
                "GET",
                f"/api/conversations/{a['conversation_id']}/messages",
                {},
                "conversation_not_found",
            ),
            (
                "POST",
                f"/api/conversations/{a['conversation_id']}/messages",
                {"json": {"content": "hello"}},
                "conversation_not_found",
            ),
            (
                "GET",
                f"/api/conversations/{a['conversation_id']}/team",
                {},
                "conversation_not_found",
            ),
            (
                "PUT",
                f"/api/conversations/{a['conversation_id']}/team",
                {"json": {"agent_ids": []}},
                "conversation_not_found",
            ),
            (
                "POST",
                f"/api/conversations/{a['conversation_id']}/stop",
                {"json": {}},
                "conversation_not_found",
            ),
            (
                "PATCH",
                f"/api/messages/{a['message_id']}",
                {"json": {"content": "x"}},
                "message_not_found",
            ),
            ("DELETE", f"/api/messages/{a['message_id']}", {}, "message_not_found"),
            # Card / request / ticket
            ("GET", f"/api/cards/{a['card_id']}", {}, "card_not_found"),
            (
                "POST",
                f"/api/cards/{a['card_id']}/actions",
                {"json": {"action": "dismiss"}},
                "card_not_found",
            ),
            ("GET", f"/api/requests/{a['request_id']}", {}, "request_not_found"),
            (
                "POST",
                f"/api/requests/{a['request_id']}/respond",
                {"json": {"action": "approve"}},
                "request_not_found",
            ),
            ("GET", f"/api/tickets/{a['ticket_id']}", {}, "ticket_not_found"),
            (
                "POST",
                f"/api/tickets/{a['ticket_id']}/stop",
                {"json": {}},
                "ticket_not_found",
            ),
            ("POST", f"/api/tickets/{a['ticket_id']}/retry", {}, "ticket_not_found"),
            # Version
            ("GET", f"/api/versions/{a['version_id']}", {}, "version_not_found"),
            ("GET", f"/api/versions/{a['version_id']}/files", {}, "version_not_found"),
            (
                "GET",
                f"/api/versions/{a['version_id']}/files/src/App.tsx",
                {},
                "version_not_found",
            ),
            ("GET", f"/api/versions/{a['version_id']}/diff", {}, "version_not_found"),
            (
                "POST",
                f"{base}/versions/{a['version_id']}/restore",
                {"json": {"conversation_id": a["conversation_id"]}},
                "project_not_found",
            ),
            # Asset + asset job
            ("GET", f"/api/assets/{a['asset_id']}", {}, "asset_not_found"),
            ("GET", f"/api/assets/{a['asset_id']}/content", {}, "asset_not_found"),
            ("GET", f"/api/assets/{a['asset_id']}/thumbnail", {}, "asset_not_found"),
            ("POST", f"/api/assets/{a['asset_id']}/retry", {}, "asset_not_found"),
            ("POST", f"/api/assets/{a['asset_id']}/cancel", {}, "asset_not_found"),
            ("DELETE", f"/api/assets/{a['asset_id']}", {}, "asset_not_found"),
            ("GET", f"/api/asset-jobs/{a['job_id']}", {}, "asset_not_found"),
            # Canvas writes (project owned)
            (
                "PATCH",
                f"{base}/canvas/viewport",
                {"json": {"x": 0, "y": 0, "zoom": 1, "base_revision": a["revision"]}},
                "project_not_found",
            ),
            (
                "POST",
                f"{base}/canvas/nodes",
                {
                    "json": {
                        "item_type": "version",
                        "ref_id": a["version_id"],
                        "base_revision": a["revision"],
                    }
                },
                "project_not_found",
            ),
            (
                "PATCH",
                f"{base}/canvas/nodes/{a['node_id']}",
                {"json": {"x": 10, "base_revision": a["revision"]}},
                "project_not_found",
            ),
            (
                "DELETE",
                f"{base}/canvas/nodes/{a['node_id']}",
                {"params": {"base_revision": a["revision"]}},
                "project_not_found",
            ),
            (
                "POST",
                f"{base}/canvas/groups",
                {"json": {"label": "hijack", "base_revision": a["revision"]}},
                "project_not_found",
            ),
            (
                "PATCH",
                f"{base}/canvas/groups/{a['group_id']}",
                {"json": {"label": "hijack", "base_revision": a["revision"]}},
                "project_not_found",
            ),
            (
                "DELETE",
                f"{base}/canvas/groups/{a['group_id']}",
                {"params": {"base_revision": a["revision"]}},
                "project_not_found",
            ),
            # Schedule / webhook
            ("GET", f"/api/schedules/{a['schedule_id']}", {}, "schedule_not_found"),
            (
                "PATCH",
                f"/api/schedules/{a['schedule_id']}",
                {"json": {"name": "hijack"}},
                "schedule_not_found",
            ),
            (
                "POST",
                f"/api/schedules/{a['schedule_id']}/run-now",
                {},
                "schedule_not_found",
            ),
            ("DELETE", f"/api/schedules/{a['schedule_id']}", {}, "schedule_not_found"),
            (
                "PATCH",
                f"/api/webhooks/{a['webhook_id']}",
                {"json": {"label": "x"}},
                "webhook_not_found",
            ),
            (
                "POST",
                f"/api/webhooks/{a['webhook_id']}/rotate-secret",
                {},
                "webhook_not_found",
            ),
            ("DELETE", f"/api/webhooks/{a['webhook_id']}", {}, "webhook_not_found"),
            # Decision / eval / feedback
            (
                "POST",
                f"{base}/decisions/{a['decision_id']}/feedback",
                {"json": {"verdict": "up"}},
                "project_not_found",
            ),
            ("GET", f"/api/eval/runs/{a['eval_run_id']}", {}, "eval_run_not_found"),
            (
                "GET",
                f"/api/eval/runs/{a['eval_run_id']}/report?format=json",
                {},
                "eval_run_not_found",
            ),
            (
                "POST",
                f"/api/eval/runs/{a['eval_run_id']}/cancel",
                {},
                "eval_run_not_found",
            ),
            (
                "GET",
                f"/api/eval/runs?project_id={pid}",
                {},
                "project_not_found",
            ),
            (
                "GET",
                f"/api/eval/summary?project_id={pid}",
                {},
                "project_not_found",
            ),
            (
                "POST",
                f"{base}/feedback",
                {
                    "json": {
                        "target_type": "version",
                        "target_id": a["version_id"],
                        "verdict": "up",
                    }
                },
                "project_not_found",
            ),
            # Agents / connector grants (cross owner)
            ("GET", f"/api/agents/{a['agents']['milo']}", {}, "agent_not_found"),
            (
                "GET",
                f"/api/agents/{a['agents']['milo']}/tool-grants",
                {},
                "agent_not_found",
            ),
            (
                "PUT",
                f"/api/agents/{a['agents']['milo']}/tool-grants",
                {"json": {"grants": []}},
                "agent_not_found",
            ),
        ]

        for method, path, kwargs, expected_code in cases:
            response = client.request(method, path, headers=headers_b, **kwargs)
            assert response.status_code in (403, 404), (
                method,
                path,
                response.status_code,
                response.text,
            )
            body = response.json()
            assert body["error"]["code"] == expected_code, (
                method,
                path,
                body,
            )
            # No foreign identifiers or secrets leak in the error envelope.
            assert pid not in response.text
            assert a["webhook_secret"] not in response.text
            assert "A 私密消息" not in response.text

        # Foreign upload to A's project is rejected before any write.
        foreign_upload = client.post(
            f"{base}/assets",
            headers=headers_b,
            files={"file": ("b.png", _png_bytes(), "image/png")},
        )
        assert foreign_upload.status_code == 404
        assert foreign_upload.json()["error"]["code"] == "project_not_found"

        # Owner B's listings never contain Owner A's project or resources.
        listing = client.get("/api/projects", headers=headers_b)
        assert listing.status_code == 200
        ids_b = {item["id"] for item in listing.json()["items"]}
        assert pid not in ids_b
        eval_list_b = client.get("/api/eval/runs", headers=headers_b)
        assert eval_list_b.status_code == 200
        assert a["eval_run_id"] not in {
            item["id"] for item in eval_list_b.json()["items"]
        }

        # Owner A's data is still intact (no mutation through 404s).
        project_after = client.get(f"/api/projects/{pid}", headers=a["headers"]).json()
        assert project_after["name"] == "W3 Owner A 项目"
        assert (
            client.get(f"/api/projects/{pid}/canvas", headers=a["headers"]).status_code
            == 200
        )
        card = client.get(f"/api/cards/{a['card_id']}", headers=a["headers"])
        assert card.status_code == 200 and card.json()["state"] == "pending"
        webhook_list = client.get(f"{base}/webhooks", headers=a["headers"]).json()["items"]
        assert len(webhook_list) == 1 and webhook_list[0]["label"] == "A Webhook"
        assert (
            client.get(f"/api/assets/{a['asset_id']}/content", headers=a["headers"]).status_code
            == 200
        )


def test_cross_project_references_rejected_in_own_project(
    provider_configured: str, no_enqueue: list[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setattr(
        "app.api.assets._enqueue_asset_job", lambda **kwargs: None
    )
    with TestClient(create_app()) as client:
        a = _setup_owner_a(client, db_url)
        headers_b, _cookie_b = _new_owner(client)
        project_b, agents_b = create_project(client, headers_b, db_url, name="W3 Owner B 项目")
        pid_b = project_b["id"]
        base_b = f"/api/projects/{pid_b}"

        # Feedback target and decision must belong to B's own project.
        foreign_version_feedback = client.post(
            f"{base_b}/feedback",
            headers=headers_b,
            json={
                "target_type": "version",
                "target_id": a["version_id"],
                "verdict": "up",
            },
        )
        assert foreign_version_feedback.status_code == 404
        assert foreign_version_feedback.json()["error"]["code"] == "version_not_found"

        foreign_decision_feedback = client.post(
            f"{base_b}/decisions/{a['decision_id']}/feedback",
            headers=headers_b,
            json={"verdict": "up"},
        )
        assert foreign_decision_feedback.status_code == 404
        assert foreign_decision_feedback.json()["error"]["code"] == "decision_not_found"

        # Canvas refs cannot point at another project's objects.
        snapshot_b = client.get(f"{base_b}/canvas", headers=headers_b).json()
        revision = snapshot_b["revision"]
        for item_type, ref_id, code in (
            ("version", a["version_id"], "version_not_found"),
            ("preview", a["version_id"], "version_not_found"),
            ("card", a["card_id"], "card_not_found"),
            ("asset", a["asset_id"], "asset_not_found"),
            ("bot", a["agents"]["milo"], "agent_not_found"),
        ):
            placed = client.post(
                f"{base_b}/canvas/nodes",
                headers=headers_b,
                json={
                    "item_type": item_type,
                    "ref_id": ref_id,
                    "base_revision": revision,
                },
            )
            assert placed.status_code == 404, (item_type, placed.text)
            assert placed.json()["error"]["code"] == code

        # Group ids from another project are rejected too.
        foreign_group = client.patch(
            f"{base_b}/canvas/groups/{a['group_id']}",
            headers=headers_b,
            json={"label": "hijack", "base_revision": revision},
        )
        assert foreign_group.status_code == 404
        assert foreign_group.json()["error"]["code"] == "canvas_group_not_found"

        # Restore cannot target a version from another project.
        foreign_restore = client.post(
            f"{base_b}/versions/{a['version_id']}/restore",
            headers=headers_b,
            json={"conversation_id": a["conversation_id"]},
        )
        assert foreign_restore.status_code == 404
        assert foreign_restore.json()["error"]["code"] == "version_not_found"

        # Home: foreign project filter and foreign conversation id are rejected.
        home_foreign = client.get(
            f"/api/home?project_id={a['project_id']}", headers=headers_b
        )
        assert home_foreign.status_code == 404
        assert home_foreign.json()["error"]["code"] == "project_not_found"
        home_message = client.post(
            "/api/home/messages",
            headers=headers_b,
            json={"content": "hello", "conversation_id": a["conversation_id"]},
        )
        assert home_message.status_code == 404
        assert home_message.json()["error"]["code"] == "conversation_not_found"

        # Cross-owner message attachment reference is rejected.
        foreign_attachment = client.post(
            f"/api/conversations/{a['conversation_id']}/messages",
            headers=headers_b,
            json={"content": "x", "attachment_ids": [a["asset_id"]]},
        )
        assert foreign_attachment.status_code == 404
        assert foreign_attachment.json()["error"]["code"] == "conversation_not_found"

        # Cloud of B's default project remains untouched.
        canvas_b = client.get(f"{base_b}/canvas", headers=headers_b).json()
        assert canvas_b["revision"] == revision
        assert not any(node["ref_id"] == a["version_id"] for node in canvas_b["nodes"])
        assert agents_b["milo"]


def test_sse_same_owner_cross_project_event_isolation(
    provider_configured: str, no_enqueue: list[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setenv("SSE_POLL_INTERVAL", "0.01")
    monkeypatch.setenv("SSE_HEARTBEAT_INTERVAL", "0.05")
    with TestClient(create_app()) as client:
        headers, cookie = _new_owner(client)
        project_p1, _agents_p1 = create_project(client, headers, db_url, name="SSE P1")
        project_p2, _agents_p2 = create_project(client, headers, db_url, name="SSE P2")
        pid1 = project_p1["id"]
        pid2 = project_p2["id"]
        p1_secret = f"p1-secret-{uuid.uuid4().hex}"
        p2_marker = f"p2-visible-{uuid.uuid4().hex}"
        execute(
            db_url,
            "INSERT INTO project_events(project_id, type, payload) "
            "VALUES (%s, 'w3.test', %s::jsonb)",
            (pid1, '{"marker":"' + p1_secret + '"}'),
        )
        execute(
            db_url,
            "INSERT INTO project_events(project_id, type, payload) "
            "VALUES (%s, 'w3.test', %s::jsonb)",
            (pid2, '{"marker":"' + p2_marker + '"}'),
        )
        p2_seq = int(
            query(
                db_url,
                "SELECT max(seq) FROM project_events WHERE project_id = %s",
                (pid2,),
            )[0][0]
        )
        # Also cross-owner SSE access is rejected before streaming.
        _, cookie_b = bootstrap_cookie(client)
        headers_b = owner_headers(cookie_b)
        cross_owner = client.get(f"/api/projects/{pid1}/events", headers=headers_b)
        assert cross_owner.status_code == 404
        assert cross_owner.json()["error"]["code"] == "project_not_found"
        assert cookie and pid2

    # Stream P2 with a replay cursor and confirm only P2 events are emitted.
    url_path = f"/api/projects/{pid2}/events?after_seq={p2_seq - 1}"
    timeout = httpx.Timeout(connect=2.0, read=5.0, write=2.0, pool=2.0)
    with (
        running_server() as base_url,
        httpx.Client(timeout=timeout) as http,
        http.stream("GET", f"{base_url}{url_path}", headers={"Cookie": cookie}) as response,
    ):
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        seen: list[str] = []
        for frame in _iter_sse(response):
            if frame.event == "hello":
                hello = frame.json()
                assert hello["project_id"] == pid2
                continue
            if frame.data is not None:
                seen.append(frame.data)
                break
        assert seen, "expected the P2 event to be replayed"
        joined = "\n".join(seen)
        assert p2_marker in joined
        assert p1_secret not in joined
        assert pid1 not in joined
        assert pid2 in joined
