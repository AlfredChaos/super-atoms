"""W2-03 schedule API, cron/next_run/preview, run-now and due scan tests."""

# ruff: noqa: RUF001 - Chinese test fixtures keep native punctuation.
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from s1_02_helpers import bootstrap_owner, create_project
from support import query

from app.agent_runtime.prompts import MiloDecision
from app.main import create_app


def _setup(client: TestClient, db_url: str) -> tuple[dict, dict]:
    headers = bootstrap_owner(client)
    project, _agents = create_project(client, headers, db_url, name="W2-03 定时测试")
    return headers, project


def test_schedule_crud_validation_preview_and_events(provider_configured: str) -> None:
    db_url = provider_configured
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        base = f"/api/projects/{project['id']}/schedules"

        empty = client.get(base, headers=headers)
        assert empty.status_code == 200, empty.text
        assert empty.json() == {"items": [], "next_cursor": None}

        bad_cron = client.post(
            base,
            headers=headers,
            json={
                "name": "bad",
                "cron": "every day",
                "timezone": "UTC",
                "instruction": "巡检",
            },
        )
        assert bad_cron.status_code == 422
        assert bad_cron.json()["error"]["code"] == "invalid_schedule"

        six_fields = client.post(
            base,
            headers=headers,
            json={
                "name": "bad6",
                "cron": "0 0 8 * * *",
                "timezone": "UTC",
                "instruction": "巡检",
            },
        )
        assert six_fields.status_code == 422
        assert six_fields.json()["error"]["code"] == "invalid_schedule"

        bad_tz = client.post(
            base,
            headers=headers,
            json={
                "name": "bad-tz",
                "cron": "30 8 * * *",
                "timezone": "Mars/Olympus",
                "instruction": "巡检",
            },
        )
        assert bad_tz.status_code == 422
        assert bad_tz.json()["error"]["code"] == "invalid_schedule"

        created = client.post(
            base,
            headers=headers,
            json={
                "name": "每天 08:30 上线巡检",
                "cron": "30 8 * * *",
                "timezone": "Asia/Shanghai",
                "instruction": "检查昨天上线的站点是否有问题，汇总给 owner",
                "enabled": True,
            },
        )
        assert created.status_code == 201, created.text
        schedule = created.json()
        assert schedule["enabled"] is True
        assert schedule["cron"] == "30 8 * * *"
        assert schedule["timezone"] == "Asia/Shanghai"
        assert schedule["next_run_at"].endswith("T00:30:00Z")
        assert schedule["last_run_at"] is None
        schedule_id = schedule["id"]
        assert (
            query(
                db_url,
                "SELECT count(*) FROM project_events WHERE project_id = %s "
                "AND type = 'schedule.created'",
                (project["id"],),
            )[0][0]
            == 1
        )

        listed = client.get(base, headers=headers)
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["items"]] == [schedule_id]
        assert client.get(base + "?enabled=true", headers=headers).json()["items"][0][
            "id"
        ] == schedule_id
        assert client.get(base + "?enabled=false", headers=headers).json()["items"] == []

        detail = client.get(f"/api/schedules/{schedule_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["id"] == schedule_id

        patched = client.patch(
            f"/api/schedules/{schedule_id}",
            headers=headers,
            json={"name": "改名巡检", "enabled": False},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["name"] == "改名巡检"
        assert patched.json()["enabled"] is False
        assert patched.json()["next_run_at"] is None
        assert (
            query(
                db_url,
                "SELECT count(*) FROM project_events WHERE project_id = %s "
                "AND type = 'schedule.updated'",
                (project["id"],),
            )[0][0]
            == 1
        )

        reenabled = client.patch(
            f"/api/schedules/{schedule_id}", headers=headers, json={"enabled": True}
        )
        assert reenabled.status_code == 200
        assert reenabled.json()["next_run_at"] is not None

        bad_patch = client.patch(
            f"/api/schedules/{schedule_id}", headers=headers, json={"cron": "61 * * * *"}
        )
        assert bad_patch.status_code == 422
        assert bad_patch.json()["error"]["code"] == "invalid_schedule"

        preview = client.post(
            "/api/schedules/preview",
            headers=headers,
            json={"cron": "0 0 * * *", "timezone": "UTC", "count": 3},
        )
        assert preview.status_code == 200, preview.text
        runs = [
            datetime.fromisoformat(item.replace("Z", "+00:00"))
            for item in preview.json()["next_runs"]
        ]
        assert len(runs) == 3
        assert all(run.hour == 0 and run.minute == 0 for run in runs)
        assert runs[0] < runs[1] < runs[2]

        bad_preview = client.post(
            "/api/schedules/preview",
            headers=headers,
            json={"cron": "not-a-cron", "timezone": "UTC", "count": 3},
        )
        assert bad_preview.status_code == 422
        assert bad_preview.json()["error"]["code"] == "invalid_schedule"

        other_headers = bootstrap_owner(client)
        assert (
            client.get(f"/api/schedules/{schedule_id}", headers=other_headers).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/schedules/{schedule_id}",
                headers=other_headers,
                json={"name": "hijack"},
            ).json()["error"]["code"]
            == "schedule_not_found"
        )
        assert (
            client.get(base, headers=other_headers).status_code == 404
        )

        deleted = client.delete(f"/api/schedules/{schedule_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "id": schedule_id}
        assert (
            query(
                db_url,
                "SELECT count(*) FROM project_events WHERE project_id = %s "
                "AND type = 'schedule.deleted'",
                (project["id"],),
            )[0][0]
            == 1
        )
        assert client.get(f"/api/schedules/{schedule_id}", headers=headers).status_code == 404
        missing = client.delete(
            "/api/schedules/00000000-0000-0000-0000-000000000000", headers=headers
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "schedule_not_found"


def test_schedule_run_now_disabled_409_and_explicit_event(
    provider_configured: str, monkeypatch
) -> None:
    db_url = provider_configured
    calls: list[str] = []

    def record(*, inbox_event_id: str) -> None:
        calls.append(inbox_event_id)

    monkeypatch.setattr("app.api.schedules._enqueue_process_inbox", record)
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        base = f"/api/projects/{project['id']}/schedules"
        created = client.post(
            base,
            headers=headers,
            json={
                "name": "立即巡检",
                "cron": "0 9 * * *",
                "timezone": "UTC",
                "instruction": "立即检查站点",
                "enabled": True,
            },
        ).json()
        schedule_id = created["id"]
        original_next = created["next_run_at"]

        ran = client.post(f"/api/schedules/{schedule_id}/run-now", headers=headers)
        assert ran.status_code == 202, ran.text
        body = ran.json()
        assert body["queued"] is True
        assert calls == [body["event_id"]]

        event_rows = query(
            db_url,
            "SELECT source, status, text, payload FROM inbox_events WHERE id = %s",
            (body["event_id"],),
        )
        assert len(event_rows) == 1
        source, status, text, payload = event_rows[0]
        assert source == "schedule"
        assert status == "received"
        assert text == "立即检查站点"
        assert payload["schedule_id"] == schedule_id
        assert payload["triggered_by"] == "manual"
        assert payload["explicit"] is True
        assert (
            query(
                db_url,
                "SELECT count(*) FROM project_events WHERE project_id = %s "
                "AND type = 'inbox.created'",
                (project["id"],),
            )[0][0]
            == 1
        )
        after = client.get(f"/api/schedules/{schedule_id}", headers=headers).json()
        assert after["next_run_at"] == original_next
        assert after["last_run_at"] is not None

        client.patch(
            f"/api/schedules/{schedule_id}", headers=headers, json={"enabled": False}
        )
        disabled = client.post(f"/api/schedules/{schedule_id}/run-now", headers=headers)
        assert disabled.status_code == 409
        assert disabled.json()["error"]["code"] == "schedule_disabled"
        assert len(calls) == 1


def test_schedule_due_scan_dedupes_and_advances_next_run(
    provider_configured: str, monkeypatch
) -> None:
    from app.core.db import session_scope
    from app.domain.models import Schedule
    from app.worker import always_on, tasks

    db_url = provider_configured
    enqueued: list[str] = []
    monkeypatch.setattr(
        tasks,
        "enqueue_process_inbox",
        lambda *, inbox_event_id: enqueued.append(inbox_event_id) or len(enqueued),
    )
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        created = client.post(
            f"/api/projects/{project['id']}/schedules",
            headers=headers,
            json={
                "name": "到期扫描",
                "cron": "0 0 * * *",
                "timezone": "UTC",
                "instruction": "每天巡检",
                "enabled": True,
            },
        ).json()
        schedule_id = created["id"]

    due_at = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    with session_scope() as session:
        schedule = session.get(Schedule, __import__("uuid").UUID(schedule_id))
        assert schedule is not None
        schedule.next_run_at = due_at
    result = always_on.schedule_scan_once(now=due_at + timedelta(seconds=30))
    assert result["created"] == 1
    assert len(enqueued) == 1
    event_id = result["event_ids"][0]
    rows = query(
        db_url,
        "SELECT source, dedupe_key, payload, status FROM inbox_events WHERE id = %s",
        (event_id,),
    )
    assert rows[0][0] == "schedule"
    assert rows[0][1] == f"schedule:tick:{schedule_id}:{due_at.isoformat()}"
    assert rows[0][2]["triggered_by"] == "tick"
    assert rows[0][2]["explicit"] is False
    next_row = query(
        db_url, "SELECT next_run_at, last_run_at FROM schedules WHERE id = %s", (schedule_id,)
    )[0]
    assert next_row[0] is not None and next_row[0] > due_at
    assert next_row[1] is not None

    # Retry safety: rewinding next_run_at to same scheduled time must not duplicate inbox.
    with session_scope() as session:
        schedule = session.get(Schedule, __import__("uuid").UUID(schedule_id))
        schedule.next_run_at = due_at
    retry = always_on.schedule_scan_once(now=due_at + timedelta(seconds=30))
    assert retry["created"] == 0
    assert enqueued == [event_id]
    assert (
        query(
            db_url,
            "SELECT count(*) FROM inbox_events WHERE project_id = %s AND source = 'schedule'",
            (project["id"],),
        )[0][0]
        == 1
    )

    # Subsequent day triggers a new event.
    next_due = due_at + timedelta(days=1)
    with session_scope() as session:
        schedule = session.get(Schedule, __import__("uuid").UUID(schedule_id))
        schedule.next_run_at = next_due
    day2 = always_on.schedule_scan_once(now=next_due + timedelta(seconds=10))
    assert day2["created"] == 1
    assert len(enqueued) == 2


def test_run_now_explicit_executes_in_observe_while_tick_would_accept(
    provider_configured: str, monkeypatch
) -> None:
    from app.core.db import session_scope
    from app.domain.models import Schedule
    from app.worker import always_on, inbox_processor, tasks

    db_url = provider_configured
    monkeypatch.setattr(
        tasks,
        "enqueue_run_ticket_attempt",
        lambda **kwargs: 1,
    )
    monkeypatch.setattr(
        inbox_processor,
        "_call_milo",
        lambda snapshot: (
            MiloDecision(outcome="would_accept", reason="observe mode", confidence=0.8),
            None,
        ),
    )
    with TestClient(create_app()) as client:
        headers, project = _setup(client, db_url)
        created = client.post(
            f"/api/projects/{project['id']}/schedules",
            headers=headers,
            json={
                "name": "observe 显式",
                "cron": "0 0 * * *",
                "timezone": "UTC",
                "instruction": "显式检查",
                "enabled": True,
            },
        ).json()
        schedule_id = created["id"]

    # Tick event (explicit=false) in observe mode -> would_accept, no ticket.
    due_at = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    with session_scope() as session:
        schedule = session.get(Schedule, __import__("uuid").UUID(schedule_id))
        schedule.next_run_at = due_at
    monkeypatch.setattr(
        tasks,
        "enqueue_process_inbox",
        lambda *, inbox_event_id: 1,
    )
    scan = always_on.schedule_scan_once(now=due_at + timedelta(seconds=5))
    tick_event_id = scan["event_ids"][0]
    out = tasks.process_inbox(None, tick_event_id)
    assert str(out).endswith("processed:would_accept")
    assert (
        query(
            db_url,
            "SELECT count(*) FROM tickets WHERE project_id = %s",
            (project["id"],),
        )[0][0]
        == 0
    )

    # Manual run-now carries explicit=true and is promoted to accept in observe.
    monkeypatch.setattr("app.api.schedules._enqueue_process_inbox", lambda *, inbox_event_id: None)
    with TestClient(create_app()) as client:
        ran = client.post(
            f"/api/schedules/{schedule_id}/run-now",
            headers={**headers, "Origin": "http://testserver"},
        )
        assert ran.status_code == 202, ran.text
        manual_event_id = ran.json()["event_id"]
    out2 = tasks.process_inbox(None, manual_event_id)
    assert str(out2).endswith("processed:accept")
    tickets = query(
        db_url,
        "SELECT source_type, stage FROM tickets WHERE project_id = %s",
        (project["id"],),
    )
    assert tickets == [("schedule", "queued")]
    decision_rows = query(
        db_url,
        "SELECT mode, outcome FROM decisions WHERE event_id = %s",
        (manual_event_id,),
    )
    assert decision_rows == [("observe", "accept")]
