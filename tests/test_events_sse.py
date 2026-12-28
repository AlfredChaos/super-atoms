from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
import uvicorn
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_project, insert_card, insert_request
from support import execute, query

from app.main import create_app


@dataclass
class Frame:
    event: str | None = None
    data: str | None = None
    id: str | None = None
    comment: str | None = None

    def json(self) -> Any:
        assert self.data is not None
        return json.loads(self.data)


def _iter_sse(response: httpx.Response) -> Iterator[Frame]:
    event: str | None = None
    data_lines: list[str] = []
    frame_id: str | None = None
    for line in response.iter_lines():
        if line == "":
            if event is not None or data_lines or frame_id is not None:
                yield Frame(
                    event=event,
                    data="\n".join(data_lines) if data_lines else None,
                    id=frame_id,
                )
            event = None
            data_lines = []
            frame_id = None
            continue
        if line.startswith(":"):
            yield Frame(comment=line[1:].strip())
        elif line.startswith("id:"):
            frame_id = line[3:].strip()
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())


@contextmanager
def running_server() -> Iterator[str]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    application = create_app()
    config = uvicorn.Config(
        application,
        host="127.0.0.1",
        port=port,
        log_level="error",
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("uvicorn test server did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _timeout(read: float = 3.0) -> httpx.Timeout:
    return httpx.Timeout(connect=2.0, read=read, write=2.0, pool=2.0)


def test_sse_headers_auth_cross_owner_and_hello(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        _, cookie_a = bootstrap_cookie(client)
        headers_a = owner_headers(cookie_a)
        project, _agents = create_project(client, headers_a, provider_configured)
        _, cookie_b = bootstrap_cookie(client)
        owners = query(provider_configured, "SELECT token_hash FROM owners ORDER BY created_at")
        assert len(owners) == 2
        # bootstrap_cookie returns "sa_owner=<token>".
        cookie_a_pair = cookie_a
        cookie_b_pair = cookie_b
        project_id = project["id"]

    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project_id}/events"
        unauthenticated = httpx.get(url, timeout=_timeout())
        assert unauthenticated.status_code == 401
        assert unauthenticated.json()["error"]["code"] == "unauthenticated"

        cross_owner = httpx.get(url, headers={"Cookie": cookie_b_pair}, timeout=_timeout())
        assert cross_owner.status_code == 404
        assert cross_owner.json()["error"]["code"] == "project_not_found"

        missing_project = httpx.get(
            f"{base_url}/api/projects/00000000-0000-0000-0000-000000000000/events",
            headers={"Cookie": cookie_a_pair},
            timeout=_timeout(),
        )
        assert missing_project.status_code == 404

        with (
            httpx.Client(timeout=_timeout()) as client,
            client.stream("GET", url, headers={"Cookie": cookie_a_pair}) as response,
        ):
            assert response.status_code == 200
            content_type = response.headers["content-type"]
            assert content_type.startswith("text/event-stream")
            assert "charset=utf-8" in content_type
            assert response.headers["cache-control"] == "no-cache"
            assert response.headers["x-accel-buffering"] == "no"
            frames = _iter_sse(response)
            hello = next(frames)
            assert hello.event == "hello"
            assert hello.id is None
            assert hello.data is not None
            assert hello.data.startswith("{")
            hello_data = hello.json()
            assert hello_data == {
                "project_id": project_id,
                "latest_seq": 0,
                "retained_from_seq": 0,
                "replayed": False,
            }


def test_sse_no_cursor_only_new_events_and_live_cross_process(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        project, _agents = create_project(client, headers, provider_configured)
    project_id = project["id"]

    # Insert an old event through a separate process/connection (psycopg).
    old_seq = query(
        provider_configured,
        "INSERT INTO project_events(project_id, type, payload) "
        "VALUES (%s, 'project.updated', '{\"summary\":\"old\"}'::jsonb) RETURNING seq",
        (project_id,),
    )[0][0]
    monkeypatch.setenv("SSE_POLL_INTERVAL", "0.02")
    monkeypatch.setenv("SSE_HEARTBEAT_INTERVAL", "5")
    monkeypatch.setenv("SSE_RETENTION_EVENTS", "1000")

    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project_id}/events"
        with (
            httpx.Client(timeout=_timeout()) as client,
            client.stream("GET", url, headers={"Cookie": cookie}) as response,
        ):
            frames = _iter_sse(response)
            hello = next(frames)
            assert hello.event == "hello"
            hello_data = hello.json()
            assert hello_data["latest_seq"] == old_seq
            assert hello_data["replayed"] is False

            new_seq = query(
                provider_configured,
                "INSERT INTO project_events(project_id, type, payload) "
                "VALUES (%s, 'message.created', "
                "'{\"summary\":\"live\",\"data\":{\"message\":{\"id\":\"m1\"}}}'::jsonb) "
                "RETURNING seq",
                (project_id,),
            )[0][0]
            assert new_seq > old_seq

            event = next(frames)
            assert event.event == "message.created"
            assert event.id == str(new_seq)
            envelope = event.json()
            assert envelope == {
                "seq": new_seq,
                "type": "message.created",
                "project_id": project_id,
                "conversation_id": None,
                "ticket_id": None,
                "issue_id": None,
                "created_at": envelope["created_at"],
                "data": {
                    "summary": "live",
                    "data": {"message": {"id": "m1"}},
                },
            }
            assert envelope["created_at"].endswith("Z")

        # After disconnecting, the server remains healthy.
        health = httpx.get(f"{base_url}/health/live", timeout=_timeout())
        assert health.status_code == 200
        detail = httpx.get(
            f"{base_url}/api/projects/{project_id}",
            headers={"Cookie": cookie},
            timeout=_timeout(),
        )
        assert detail.status_code == 200


def test_sse_last_event_id_and_after_seq_replay_priority(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        project, _agents = create_project(client, headers, provider_configured)
    project_id = project["id"]
    seqs = []
    for index in range(3):
        seqs.append(
            query(
                provider_configured,
                "INSERT INTO project_events(project_id, type, payload) "
                "VALUES (%s, 'message.updated', %s::jsonb) RETURNING seq",
                (project_id, json.dumps({"summary": f"event-{index}"})),
            )[0][0]
        )
    s1, s2, s3 = seqs
    monkeypatch.setenv("SSE_POLL_INTERVAL", "0.02")
    monkeypatch.setenv("SSE_HEARTBEAT_INTERVAL", "5")

    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project_id}/events"
        with httpx.Client(timeout=_timeout()) as client:
            # after_seq replays strictly newer events.
            with client.stream(
                "GET", f"{url}?after_seq={s1}", headers={"Cookie": cookie}
            ) as response:
                frames = _iter_sse(response)
                hello = next(frames)
                assert hello.json()["replayed"] is True
                assert hello.json()["latest_seq"] == s3
                replayed_ids = []
                replayed_seqs = []
                for frame in frames:
                    if frame.event is None:
                        continue
                    replayed_ids.append(frame.id)
                    replayed_seqs.append(frame.json()["seq"])
                    if len(replayed_ids) == 2:
                        break
                assert replayed_ids == [str(s2), str(s3)]
                assert replayed_seqs == [s2, s3]

            # Last-Event-ID takes priority over after_seq.
            with client.stream(
                "GET",
                f"{url}?after_seq={s3}",
                headers={"Cookie": cookie, "Last-Event-ID": str(s1)},
            ) as response:
                frames = _iter_sse(response)
                hello = next(frames)
                assert hello.json()["replayed"] is True
                frames_seen = []
                for frame in frames:
                    if frame.event != "message.updated":
                        continue
                    frames_seen.append(frame.id)
                    if len(frames_seen) == 2:
                        break
                assert frames_seen == [str(s2), str(s3)]

            # after_seq with no newer events replays nothing.
            with client.stream(
                "GET", f"{url}?after_seq={s3}", headers={"Cookie": cookie}
            ) as response:
                frames = _iter_sse(response)
                hello = next(frames)
                assert hello.event == "hello"
                assert hello.json()["replayed"] is True

        for bad_cursor in ("abc", "-1"):
            bad = httpx.get(
                f"{url}?after_seq={bad_cursor}",
                headers={"Cookie": cookie},
                timeout=_timeout(),
            )
            assert bad.status_code == 422
            assert bad.json()["error"]["code"] == "validation_error"
        bad_header = httpx.get(
            url,
            headers={"Cookie": cookie, "Last-Event-ID": "not-an-int"},
            timeout=_timeout(),
        )
        assert bad_header.status_code == 422


def test_sse_resync_on_expired_cursor_and_retention(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        project, _agents = create_project(client, headers, provider_configured)
        project_two, _ = create_project(
            client, headers, provider_configured, name="时间窗口项目"
        )
    project_id = project["id"]
    monkeypatch.setenv("SSE_POLL_INTERVAL", "0.02")
    monkeypatch.setenv("SSE_HEARTBEAT_INTERVAL", "5")
    monkeypatch.setenv("SSE_RETENTION_EVENTS", "2")
    monkeypatch.setenv("SSE_RETENTION_DAYS", "7")

    seqs = []
    for index in range(3):
        seqs.append(
            query(
                provider_configured,
                "INSERT INTO project_events(project_id, type, payload) "
                "VALUES (%s, 'message.updated', %s::jsonb) RETURNING seq",
                (project_id, json.dumps({"summary": f"m-{index}"})),
            )[0][0]
        )
    s1, s2, s3 = seqs

    old_seq = query(
        provider_configured,
        "INSERT INTO project_events(project_id, type, payload, created_at) "
        "VALUES (%s, 'project.updated', '{}'::jsonb, now() - interval '8 days') "
        "RETURNING seq",
        (project_two["id"],),
    )[0][0]

    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project_id}/events"
        with httpx.Client(timeout=_timeout()) as client:
            # Cursor older than retention window -> hello, resync, close.
            with client.stream(
                "GET", f"{url}?after_seq=0", headers={"Cookie": cookie}
            ) as response:
                frames = [frame for frame in _iter_sse(response)]
            assert [frame.event for frame in frames if frame.event] == [
                "hello",
                "resync",
            ]
            assert all(frame.id is None for frame in frames if frame.event)
            hello = next(frame for frame in frames if frame.event == "hello")
            resync = next(frame for frame in frames if frame.event == "resync")
            assert hello.json()["latest_seq"] == s3
            assert hello.json()["retained_from_seq"] == s2
            assert resync.json() == {
                "project_id": project_id,
                "latest_seq": s3,
                "retained_from_seq": s2,
                "reason": "cursor_expired",
            }

            # Cursor at the retention boundary is accepted and replays newer events.
            with client.stream(
                "GET", f"{url}?after_seq={s2}", headers={"Cookie": cookie}
            ) as response:
                frames = _iter_sse(response)
                hello = next(frames)
                assert hello.json()["retained_from_seq"] == s2
                event = next(frame for frame in frames if frame.event == "message.updated")
                assert event.id == str(s3)
                assert event.json()["seq"] == s3

            # Time window: an 8-day-old event is not retained, so cursor 0 resyncs.
            url_two = f"{base_url}/api/projects/{project_two['id']}/events"
            with client.stream(
                "GET", f"{url_two}?after_seq=0", headers={"Cookie": cookie}
            ) as response:
                frames = [frame for frame in _iter_sse(response)]
            events = [frame for frame in frames if frame.event]
            assert [frame.event for frame in events] == ["hello", "resync"]
            resync_two = next(frame for frame in events if frame.event == "resync")
            data_two = resync_two.json()
            assert data_two["latest_seq"] == old_seq
            assert data_two["retained_from_seq"] == old_seq + 1
            assert data_two["reason"] == "cursor_expired"
            assert s1 < s2 < s3


def test_sse_heartbeat_and_disconnect_leaves_pool_healthy(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        project, _agents = create_project(client, headers, provider_configured)
    project_id = project["id"]
    monkeypatch.setenv("SSE_POLL_INTERVAL", "0.01")
    monkeypatch.setenv("SSE_HEARTBEAT_INTERVAL", "0.06")

    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project_id}/events"
        with httpx.Client(timeout=_timeout(read=2.0)) as client:
            with client.stream("GET", url, headers={"Cookie": cookie}) as response:
                frames = _iter_sse(response)
                hello = next(frames)
                assert hello.event == "hello"
                saw_ping = False
                for frame in frames:
                    if frame.comment == "ping":
                        saw_ping = True
                        break
                assert saw_ping is True

            # Open/close more connections than the SQLAlchemy pool size (5+5).
            for _ in range(7):
                with client.stream("GET", url, headers={"Cookie": cookie}) as response:
                    frames = _iter_sse(response)
                    hello = next(frames)
                    assert hello.event == "hello"

        # The API still answers normally after all disconnects.
        detail = httpx.get(
            f"{base_url}/api/projects/{project_id}",
            headers={"Cookie": cookie},
            timeout=_timeout(),
        )
        assert detail.status_code == 200
    active = query(
        provider_configured,
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()",
    )[0][0]
    assert active < 20


def test_sse_request_updated_strips_internal_runtime_payload(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        _, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        project, _agents = create_project(client, headers, provider_configured)
        owner_hash = query(
            provider_configured, "SELECT token_hash FROM owners LIMIT 1"
        )[0][0]
        internal_payload = {
            "title": "批准写入",
            "actions": [{"id": "approve", "label": "批准"}],
            "_runtime": {
                "session_id": "sess-sse-secret",
                "agent_definition_id": "agent-def-sse",
                "root": "/tmp/sse-private-root",
                "user_id": owner_hash,
            },
        }
        request_id = insert_request(
            provider_configured,
            project["id"],
            kind="approval",
            payload=internal_payload,
        )
        card_id = insert_card(
            provider_configured,
            project["id"],
            kind="approval",
            state="pending",
            payload={"title": "批准写入"},
            request_id=request_id,
        )
        execute(
            provider_configured,
            "UPDATE requests SET card_id = %s WHERE id = %s",
            (card_id, request_id),
        )
        responded = client.post(
            f"/api/requests/{request_id}/respond",
            headers=headers,
            json={"action": "approve", "value": "ok"},
        )
        assert responded.status_code == 200, responded.text

    project_id = project["id"]
    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project_id}/events?after_seq=0"
        with (
            httpx.Client(timeout=_timeout()) as client,
            client.stream("GET", url, headers={"Cookie": cookie}) as response,
        ):
            assert response.status_code == 200
            frames = _iter_sse(response)
            hello = next(frames)
            assert hello.event == "hello"
            request_frame = None
            for frame in frames:
                if frame.event == "request.updated":
                    request_frame = frame
                    break
            assert request_frame is not None
            envelope = request_frame.json()
            raw = json.dumps(envelope, ensure_ascii=False)
            for leak in (
                "_runtime",
                owner_hash,
                "/tmp/sse-private-root",
                "sess-sse-secret",
                "agent-def-sse",
            ):
                assert leak not in raw, (leak, envelope)
            request_payload = envelope["data"]["request"]
            assert request_payload["id"] == request_id
            assert request_payload["kind"] == "approval"
            assert request_payload["status"] == "answered"
            assert request_payload["payload"] == {
                "title": "批准写入",
                "actions": [{"id": "approve", "label": "批准"}],
            }
            assert "requirement_id" not in request_payload
