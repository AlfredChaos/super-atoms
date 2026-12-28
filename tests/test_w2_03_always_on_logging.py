"""Regression tests: always_on task outcome keys must not overwrite LogRecord attributes.

Business outcomes use keys like ``created``; forwarding them straight into
``extra`` triggers ``KeyError: Attempt to overwrite 'created' in LogRecord``.
"""

from __future__ import annotations

import io
import json
import logging
from types import SimpleNamespace

import pytest

from app.core.logging import JsonFormatter, SecretRedactionFilter

LOGGER_NAME = "super_atoms.worker.always_on"
CONTEXT = SimpleNamespace(job=SimpleNamespace(id=42))


def _patch_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.worker import always_on

    monkeypatch.setattr(
        always_on, "schedule_scan_once", lambda: {"created": 2, "event_ids": ["e1", "e2"]}
    )
    monkeypatch.setattr(
        always_on,
        "watchdog_tick_once",
        lambda: {
            "failed_tickets": ["t1"],
            "blocked_tickets": [],
            "expired_requests": [],
            "failed_count": 1,
            "blocked_count": 0,
            "expired_request_count": 0,
        },
    )
    monkeypatch.setattr(
        always_on, "dispatch_outbox_once", lambda: {"dispatched": 1, "ids": ["m1"]}
    )
    monkeypatch.setattr(
        always_on,
        "look_around_project",
        lambda project_id: {"card_id": "c1", "project_id": project_id},
    )
    monkeypatch.setattr(
        always_on, "look_around_all", lambda: {"created": 3, "card_ids": ["c1", "c2", "c3"]}
    )


def test_always_on_tasks_log_outcomes_without_reserved_key_collision(
    db_url: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    del db_url
    from app.worker import always_on

    _patch_outcomes(monkeypatch)
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)

    assert always_on.schedule_scan_periodic(CONTEXT, 60) == {
        "created": 2,
        "event_ids": ["e1", "e2"],
    }
    assert always_on.watchdog_tick_periodic(CONTEXT, 60)["failed_count"] == 1
    assert always_on.dispatch_outbox_periodic(CONTEXT, 60) == {
        "dispatched": 1,
        "ids": ["m1"],
    }
    assert always_on.look_around_task(CONTEXT, "p1") == {
        "card_id": "c1",
        "project_id": "p1",
    }
    assert always_on.look_around_scan_periodic(CONTEXT, 60) == {
        "created": 3,
        "card_ids": ["c1", "c2", "c3"],
    }

    records = {
        record.action: record
        for record in caplog.records
        if record.name == LOGGER_NAME
    }
    assert set(records) == {
        "schedule_scan_completed",
        "watchdog_tick_completed",
        "dispatch_outbox_completed",
        "look_around_completed",
        "look_around_scan_completed",
    }
    for record in records.values():
        assert record.job_id == 42

    schedule = records["schedule_scan_completed"]
    assert schedule.created_count == 2
    assert schedule.event_ids == ["e1", "e2"]
    # Standard LogRecord.created stays the timestamp, not the business counter.
    assert isinstance(schedule.created, float)
    assert schedule.created != 2

    assert records["look_around_scan_completed"].created_count == 3
    assert records["look_around_scan_completed"].card_ids == ["c1", "c2", "c3"]
    assert records["watchdog_tick_completed"].failed_count == 1
    assert records["dispatch_outbox_completed"].dispatched == 1
    assert records["look_around_completed"].project_id == "p1"


def test_always_on_json_logs_include_created_count(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del db_url
    from app.worker import always_on

    _patch_outcomes(monkeypatch)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter())
    logger = logging.getLogger(LOGGER_NAME)
    previous_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        always_on.schedule_scan_periodic(CONTEXT, 60)
        always_on.look_around_scan_periodic(CONTEXT, 60)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)

    lines = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
    assert [line["action"] for line in lines] == [
        "schedule_scan_completed",
        "look_around_scan_completed",
    ]
    assert lines[0]["created_count"] == 2
    assert lines[0]["event_ids"] == ["e1", "e2"]
    assert lines[1]["created_count"] == 3
    assert "created" not in lines[0]
