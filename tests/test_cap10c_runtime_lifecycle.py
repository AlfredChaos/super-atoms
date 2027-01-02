"""CAP-10c PR1 (#188): runtime state machine, adapter contract and wake service."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from support import execute, query

from app.core.config import reset_settings_cache
from app.core.db import session_scope
from app.core.errors import AppError
from app.domain.models import Project, RuntimeInstance
from app.domain.runtime import (
    RuntimeTransitionError,
    StubRuntimeAdapter,
    execute_runtime_request,
    transition_runtime,
)
from app.domain.workspace import create_project, ensure_owner

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


def _set_env(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    reset_settings_cache()


def _new_project(owner_hash: str = "owner_cap10c") -> uuid.UUID:
    with session_scope() as session:
        ensure_owner(session, owner_hash)
        project = create_project(session, owner_hash, name="Runtime", description="",
                                 priority="P1", tags=[])
        return project.id


def _call(pid: uuid.UUID, payload: dict, stub: StubRuntimeAdapter, when: datetime):
    with session_scope() as session:
        return execute_runtime_request(
            session, session.get(Project, pid), payload, adapter=stub, now=when
        )


def _row(db_url: str, pid: uuid.UUID, columns: str) -> tuple:
    sql = f"SELECT {columns} FROM runtime_instances WHERE project_id = %s"
    return query(db_url, sql, (pid,))[0]


def test_runtime_state_machine_allows_cycle_and_rejects_illegal() -> None:
    inst = RuntimeInstance(project_id=uuid.uuid4(), owner_token_hash="h", state="sleeping",
                           wake_attempts=0, cpu_seconds_used=0.0)
    transition_runtime(inst, "waking", now=NOW)
    assert (inst.state, inst.wake_attempts, inst.wake_started_at) == ("waking", 1, NOW)
    transition_runtime(inst, "running", now=NOW)
    transition_runtime(inst, "stopping", now=NOW)
    transition_runtime(inst, "sleeping", now=NOW)
    assert inst.started_at == NOW and inst.stopped_at == NOW and inst.idle_deadline is None
    transition_runtime(inst, "waking", now=NOW + timedelta(seconds=1))
    transition_runtime(inst, "wake_failed", now=NOW + timedelta(seconds=2), reason="timeout")
    assert (inst.state, inst.failure_reason) == ("wake_failed", "timeout")
    transition_runtime(inst, "waking", now=NOW + timedelta(seconds=3))
    assert inst.wake_attempts == 3 and inst.failure_reason is None
    transition_runtime(inst, "running", now=NOW + timedelta(seconds=4))
    transition_runtime(inst, "failed", now=NOW + timedelta(seconds=5), reason="boom")
    assert inst.failure_reason == "boom"
    for current_state, target in (
        ("sleeping", "running"), ("running", "waking"), ("waking", "failed"),
        ("failed", "running"), ("stopping", "running"),
    ):
        inst.state = current_state
        with pytest.raises(RuntimeTransitionError):
            transition_runtime(inst, target, now=NOW)


def test_first_request_wakes_loading_then_executes_and_idle_restops(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60, RUNTIME_WAKE_TIMEOUT_SECONDS=30,
             QUOTA_RUNTIME_MAX_RUN_SECONDS=300)
    pid, stub = _new_project(), StubRuntimeAdapter(wake_state="waking", cpu_seconds=0.5)
    first = _call(pid, {"hello": "world"}, stub, NOW)
    assert (first.state, first.ready, first.retryable, first.retry_after_seconds) == (
        "waking", False, True, 1
    )
    assert not first.executed and stub.wake_calls == 1 and stub.invoke_calls == 0
    assert _row(migrated_db, pid, "state, wake_attempts, idle_deadline, max_run_seconds") == (
        "waking", 1, None, 300
    )
    t1 = NOW + timedelta(seconds=5)
    second = _call(pid, {"hello": "world"}, stub, t1)
    assert second.ready and second.executed and not second.retryable
    assert second.output["echo"] == {"hello": "world"}
    assert stub.wake_calls == 1 and stub.invoke_calls == 1
    row = _row(migrated_db, pid, "state, last_active_at, idle_deadline, started_at, "
               "cpu_seconds_used, usage_day, failure_reason")
    assert row[0] == "running" and row[1].astimezone(UTC) == t1
    assert row[2].astimezone(UTC) == t1 + timedelta(seconds=60)
    assert row[3].astimezone(UTC) == t1 and row[4] == pytest.approx(0.5)
    assert row[5] == t1.date() and row[6] is None
    stub.wake_state, t2 = "running", t1 + timedelta(seconds=61)
    third = _call(pid, {"after": "idle"}, stub, t2)
    assert third.ready and third.executed and third.output["echo"] == {"after": "idle"}
    assert stub.stop_calls == 1 and stub.wake_calls == 2 and stub.invoke_calls == 2
    row = _row(migrated_db, pid, "state, wake_attempts, idle_deadline, last_active_at")
    assert row[0] == "running" and row[1] == 2
    assert row[2].astimezone(UTC) == t2 + timedelta(seconds=60)
    assert row[3].astimezone(UTC) == t2


def test_wake_failure_timeout_fallback_and_retry(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_WAKE_TIMEOUT_SECONDS=20, RUNTIME_IDLE_TIMEOUT_SECONDS=60,
             RUNTIME_REQUEST_TIMEOUT_SECONDS=10)
    owner, pid = "owner_cap10c_wake", _new_project("owner_cap10c_wake")
    stub = StubRuntimeAdapter(wake_state="timeout")
    failed = _call(pid, {"n": 1}, stub, NOW)
    assert failed.state == "wake_failed" and not failed.ready and failed.retryable
    assert "timed out" in (failed.error or "")
    assert _row(migrated_db, pid, "state, wake_attempts") == ("wake_failed", 1)
    stub.wake_state = "failed"
    failed2 = _call(pid, {"n": 2}, stub, NOW + timedelta(seconds=1))
    assert failed2.state == "wake_failed" and failed2.retryable
    assert _row(migrated_db, pid, "state, wake_attempts") == ("wake_failed", 2)
    stub.wake_state = "running"
    ok = _call(pid, {"n": 3}, stub, NOW + timedelta(seconds=2))
    assert ok.ready and ok.executed and ok.output["echo"] == {"n": 3}
    assert _row(migrated_db, pid, "state, wake_attempts, failure_reason") == ("running", 3, None)
    stub.invoke_state = "timeout"
    timed = _call(pid, {"n": 4}, stub, NOW + timedelta(seconds=3))
    assert (timed.state, timed.ready, timed.retryable, timed.executed) == (
        "timeout", True, True, False
    )
    stub.invoke_state = "failed"
    broken = _call(pid, {"n": 5}, stub, NOW + timedelta(seconds=4))
    assert broken.state == "failed" and broken.retryable
    assert _row(migrated_db, pid, "state, failure_reason") == ("failed", "invoke failed")
    stub.invoke_state = "running"
    recovered = _call(pid, {"n": 6}, stub, NOW + timedelta(seconds=5))
    assert recovered.ready and recovered.output["echo"] == {"n": 6}
    pid2 = _new_project(owner)
    execute(migrated_db, "INSERT INTO runtime_instances(project_id, owner_token_hash, state, "
            "wake_started_at, wake_attempts, max_run_seconds, cpu_seconds_used) "
            "VALUES (%s, %s, 'waking', %s, 1, 1800, 0)",
            (pid2, owner, NOW - timedelta(seconds=25)))
    stale = _call(pid2, {"n": 7}, stub, NOW)
    assert stale.state == "wake_failed" and stale.retryable
    assert _row(migrated_db, pid2, "state, failure_reason") == ("wake_failed", "wake_timeout")


def test_concurrent_requests_trigger_single_wake_and_one_replica(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60)
    owner, pid = "owner_cap10c_conc", _new_project("owner_cap10c_conc")
    stub = StubRuntimeAdapter(wake_state="waking", wake_delay=0.1, auto_ready=False)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _call(pid, {"x": 1}, stub, NOW), range(2)))
    assert all(r.state == "waking" and not r.ready for r in results)
    assert stub.wake_calls == 1 and stub.invoke_calls == 0
    assert _row(migrated_db, pid, "state, wake_attempts") == ("waking", 1)
    with pytest.raises(psycopg.errors.UniqueViolation):
        execute(migrated_db, "INSERT INTO runtime_instances(project_id, owner_token_hash) "
                "VALUES (%s, %s)", (pid, owner))
    stub.auto_ready = True
    result = _call(pid, {"x": 2}, stub, NOW + timedelta(seconds=1))
    assert result.ready and result.executed and result.output["echo"] == {"x": 2}
    assert stub.wake_calls == 1 and stub.invoke_calls == 1


def test_runtime_quota_max_run_and_owner_isolation(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER=1,
             QUOTA_RUNTIME_MAX_RUN_SECONDS=30, RUNTIME_IDLE_TIMEOUT_SECONDS=60,
             RUNTIME_REQUEST_TIMEOUT_SECONDS=10)
    pa, pb = _new_project("owner_quota_a"), _new_project("owner_quota_b")
    stub_a = StubRuntimeAdapter(cpu_seconds=1.0)
    assert _call(pa, {"a": 1}, stub_a, NOW).executed
    row = _row(migrated_db, pa, "max_run_seconds, idle_deadline, cpu_seconds_used, usage_day")
    assert row[0] == 30 and row[1].astimezone(UTC) == NOW + timedelta(seconds=60)
    assert row[2] == pytest.approx(1.0) and row[3] == NOW.date()
    with session_scope() as session, pytest.raises(AppError) as excinfo:
        execute_runtime_request(session, session.get(Project, pa), {"a": 2}, adapter=stub_a,
                                now=NOW + timedelta(seconds=1))
    err = excinfo.value
    assert (err.code, err.status_code) == ("runtime_quota_exceeded", 429)
    assert err.details["scope"] == "owner_daily_cpu_seconds"
    assert (err.details["limit"], err.details["used"]) == (1, pytest.approx(1.0))
    assert err.headers and err.headers["Retry-After"] == str(err.details["retry_after_seconds"])
    assert _call(pb, {"b": 1}, StubRuntimeAdapter(cpu_seconds=0.5), NOW).executed
    assert _row(migrated_db, pa, "state") == ("running",)
    assert _row(migrated_db, pb, "state") == ("running",)
    _set_env(monkeypatch, QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER=0,
             QUOTA_RUNTIME_MAX_RUN_SECONDS=30, RUNTIME_IDLE_TIMEOUT_SECONDS=600)
    pc, stub_c = _new_project("owner_quota_c"), StubRuntimeAdapter(cpu_seconds=0.1)
    assert _call(pc, {"c": 1}, stub_c, NOW).executed
    again = _call(pc, {"c": 2}, stub_c, NOW + timedelta(seconds=31))
    assert again.ready and again.executed and stub_c.stop_calls == 1
    assert stub_c.wake_calls == 2 and _row(migrated_db, pc, "state") == ("running",)
