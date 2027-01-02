"""CAP-10c PR1 (#188): runtime state machine, adapter contract and wake service."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from support import execute, query

from app.core.config import Settings, reset_settings_cache
from app.core.db import session_scope
from app.core.errors import AppError
from app.domain.models import Project, RuntimeInstance, Version
from app.domain.retention import cleanup_project, run_retention_gc
from app.domain.runtime import (
    RuntimeAdapterTimeout,
    RuntimeCallResult,
    RuntimeLaunchSpec,
    RuntimeTransitionError,
    StubRuntimeAdapter,
    execute_runtime_request,
    run_runtime_watchdog,
    transition_runtime,
)
from app.domain.workspace import create_project, ensure_owner

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


def _set_env(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    reset_settings_cache()


def _new_project(owner_hash: str = "owner_cap10c", name: str = "Runtime") -> uuid.UUID:
    with session_scope() as session:
        ensure_owner(session, owner_hash)
        project = create_project(session, owner_hash, name=name, description="",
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


def _at(seconds: int) -> datetime:
    return NOW + timedelta(seconds=seconds)


def _insert_runtime(db_url: str, pid: uuid.UUID, owner: str, **fields: object) -> None:
    fields = {"wake_attempts": 1, "max_run_seconds": 1800, "cpu_seconds_used": 0, **fields}
    cols = ", ".join(["project_id", "owner_token_hash", *fields])
    marks = ", ".join(["%s"] * (len(fields) + 2))
    execute(db_url, f"INSERT INTO runtime_instances({cols}) VALUES ({marks})",
            (pid, owner, *fields.values()))


def _watchdog(owner: str | None, when: datetime, adapter: StubRuntimeAdapter) -> dict:
    with session_scope() as session:
        return run_runtime_watchdog(session, owner_token_hash=owner, now=when, adapter=adapter)


def _cleanup(
    pid: uuid.UUID, adapter: StubRuntimeAdapter, mode: str, when: datetime
) -> dict:
    with session_scope() as session:
        return cleanup_project(
            session, session.get(Project, pid), mode=mode, adapter=adapter, now=when
        )


def _trashed_version(project_id: uuid.UUID) -> uuid.UUID:
    with session_scope() as session:
        version = Version(
            project_id=project_id, number=1, status="verified", branch="main",
            source_type="chat", summary="V1", files={"index.html": "x" * 32},
            entry_file="index.html", pages=[{"path": "/"}],
            created_at=_at(-10 * 86400), updated_at=_at(-10 * 86400),
            deleted_at=_at(-8 * 86400),
        )
        session.add(version)
        session.flush()
        return version.id


def test_runtime_state_machine_config_and_illegal_transitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    for key in ("RUNTIME_WATCHDOG_INTERVAL_SECONDS", "RUNTIME_WATCHDOG_BATCH_LIMIT"):
        monkeypatch.delenv(key, raising=False)
    s = Settings(_env_file=None)
    assert (s.runtime_watchdog_interval_seconds, s.runtime_watchdog_batch_limit) == (60, 200)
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
        ("failed", "running"), ("stopping", "running"), ("running", "sleeping"),
        ("waking", "sleeping"), ("failed", "sleeping"), ("wake_failed", "sleeping"),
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
    migrated_db: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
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
    with caplog.at_level(logging.WARNING, logger="super_atoms.runtime"), \
            session_scope() as session, pytest.raises(AppError) as excinfo:
        execute_runtime_request(session, session.get(Project, pa), {"a": 2}, adapter=stub_a,
                                now=NOW + timedelta(seconds=1))
    err = excinfo.value
    assert (err.code, err.status_code) == ("runtime_quota_exceeded", 429)
    assert err.details["scope"] == "owner_daily_cpu_seconds"
    assert (err.details["limit"], err.details["used"]) == (1, pytest.approx(1.0))
    assert err.headers and err.headers["Retry-After"] == str(err.details["retry_after_seconds"])
    rejected = [r for r in caplog.records if getattr(r, "action", None) == "quota_rejected"]
    assert len(rejected) == 1
    assert rejected[0].error_code == "runtime_quota_exceeded"
    assert rejected[0].quota_scope == "owner_daily_cpu_seconds"
    assert rejected[0].project_id == str(pa) and rejected[0].used == pytest.approx(1.0)
    # UTC day boundary resets the daily CPU usage without losing the running runtime.
    day2 = datetime(2027, 1, 3, 0, 0, 1, tzinfo=UTC)
    assert _call(pa, {"a": 3}, stub_a, day2).executed
    row = _row(migrated_db, pa, "cpu_seconds_used, usage_day")
    assert row[0] == pytest.approx(1.0) and row[1] == day2.date()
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


def test_stop_failure_retry_stub_timeout_and_invoke_state_guard(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60, RUNTIME_WAKE_TIMEOUT_SECONDS=30,
             RUNTIME_REQUEST_TIMEOUT_SECONDS=10)
    owner, pid = "owner_stop_retry", _new_project("owner_stop_retry")
    stub = StubRuntimeAdapter(cpu_seconds=0.0)
    assert _call(pid, {"k": 1}, stub, NOW).executed
    stub.stop_state = "running"  # non-stopped result
    first_fail = _call(pid, {"k": 2}, stub, NOW + timedelta(seconds=61))
    assert first_fail.state == "stopping" and not first_fail.ready and first_fail.retryable
    assert first_fail.error == "stop_failed: running"
    assert _row(migrated_db, pid, "state, failure_reason") == ("stopping", "stop_failed: running")
    stub.stop_state = "failed"  # exception contract
    second_fail = _call(pid, {"k": 3}, stub, _at(62))
    assert second_fail.state == "stopping" and second_fail.retryable
    assert _row(migrated_db, pid, "state, failure_reason") == (
        "stopping", "stop_failed: stop failed"
    )
    stub.stop_state = "stopped"
    ok = _call(pid, {"k": 4}, stub, _at(63))
    assert ok.ready and ok.executed and ok.output["echo"] == {"k": 4}
    assert stub.stop_calls == 3 and stub.wake_calls == 2
    assert _row(migrated_db, pid, "state, wake_attempts, failure_reason") == ("running", 2, None)
    spec = RuntimeLaunchSpec("r", str(pid), owner, None, "L4")
    with pytest.raises(RuntimeAdapterTimeout):
        StubRuntimeAdapter(wake_delay=5).wake(spec, timeout_seconds=0.01)
    waking = StubRuntimeAdapter(invoke_state="waking")
    not_ready = _call(pid, {"k": 5}, waking, NOW + timedelta(seconds=64))
    assert not_ready.state == "waking" and not not_ready.executed and not_ready.retryable
    assert _row(migrated_db, pid, "state") == ("running",)


def test_stale_wake_attempt_ignored_after_retry(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _set_env(monkeypatch, RUNTIME_WAKE_TIMEOUT_SECONDS=1, RUNTIME_IDLE_TIMEOUT_SECONDS=60)

    class RaceAdapter(StubRuntimeAdapter):
        def __init__(self) -> None:
            super().__init__(cpu_seconds=0.0)
            self.calls = 0
            self.started = [threading.Event(), threading.Event()]
            self.release = [threading.Event(), threading.Event()]

        def wake(self, spec, *, timeout_seconds):
            with self._lock:
                call = self.calls = self.calls + 1
            self.started[call - 1].set()
            assert self.release[call - 1].wait(timeout=5)
            if call == 1:
                raise RuntimeAdapterTimeout("first wake timed out")
            return RuntimeCallResult(state="running")

    pid, adapter = _new_project("owner_stale_wake"), RaceAdapter()
    with caplog.at_level(logging.INFO, logger="super_atoms.runtime"), \
            ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_call, pid, {"n": 1}, adapter, NOW)
        assert adapter.started[0].wait(timeout=3)
        expired = _call(pid, {"n": 2}, adapter, _at(7))
        assert expired.state == "wake_failed" and expired.error == "wake_timeout"
        second = pool.submit(_call, pid, {"n": 3}, adapter, _at(8))
        assert adapter.started[1].wait(timeout=3)
        adapter.release[0].set()
        assert not first.result(timeout=5).ready
        adapter.release[1].set()
        done = second.result(timeout=5)
    assert done.ready and done.executed and done.output["echo"] == {"n": 3}
    assert _row(migrated_db, pid, "state, wake_attempts, failure_reason") == ("running", 2, None)
    stale = [
        record for record in caplog.records
        if getattr(record, "action", None) == "runtime_wake_stale_ignored"
    ]
    assert len(stale) == 1 and stale[0].project_id == str(pid)


def test_concurrent_immediate_ready_requests_execute_with_single_wake(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60)
    pid = _new_project("owner_cap10c_imm")
    stub = StubRuntimeAdapter(wake_state="running")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _call(pid, {"x": 1}, stub, NOW), range(2)))
    assert all(r.ready and r.executed and r.output["echo"] == {"x": 1} for r in results)
    assert stub.wake_calls == 1 and stub.invoke_calls == 2
    row = _row(migrated_db, pid, "state, cpu_seconds_used")
    assert row[0] == "running" and row[1] == pytest.approx(1.0)


def test_runtime_watchdog_converges_idle_wake_stopping_and_owner_scope(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60, RUNTIME_WAKE_TIMEOUT_SECONDS=20,
             RUNTIME_WATCHDOG_INTERVAL_SECONDS=30, RUNTIME_WATCHDOG_BATCH_LIMIT=10,
             QUOTA_RUNTIME_MAX_RUN_SECONDS=300)
    owner_a, owner_b = "owner_wd_a", "owner_wd_b"
    pid_idle = _new_project(owner_a, "Idle")
    stub = StubRuntimeAdapter(wake_state="running", cpu_seconds=0.1)
    assert _call(pid_idle, {"a": 1}, stub, NOW).executed
    early = _watchdog(owner_a, _at(30), stub)
    assert early["scanned"] == 0 and early["idle_stopped"] == 0
    pid_wake = _new_project(owner_a, "Wake")
    _insert_runtime(migrated_db, pid_wake, owner_a, state="waking", wake_started_at=_at(-25),
                    max_run_seconds=300)
    pid_stop = _new_project(owner_b, "Stop")
    _insert_runtime(migrated_db, pid_stop, owner_b, state="stopping", updated_at=_at(-31),
                    failure_reason="stop_failed: boom", max_run_seconds=300)
    with caplog.at_level(logging.INFO, logger="super_atoms.runtime"):
        out = _watchdog(None, _at(61), stub)
    assert out == {"scanned": 3, "idle_stopped": 1, "max_run_stopped": 0,
                   "wake_timed_out": 1, "stopping_recovered": 1, "stop_failed": 0, "skipped": 0}
    assert _row(migrated_db, pid_idle, "state, failure_reason") == ("sleeping", None)
    assert _row(migrated_db, pid_wake, "state, failure_reason") == ("wake_failed", "wake_timeout")
    assert _row(migrated_db, pid_stop, "state, failure_reason") == ("sleeping", None)
    assert any(getattr(r, "action", None) == "runtime_watchdog_completed" for r in caplog.records)
    again = _watchdog(None, _at(62), stub)
    assert again["scanned"] == 0 and again["idle_stopped"] == 0
    pid_fail = _new_project(owner_a, "StopFail")
    _insert_runtime(migrated_db, pid_fail, owner_a, state="stopping", updated_at=_at(-31),
                    max_run_seconds=300)
    stub.stop_state = "failed"
    failed_stop = _watchdog(owner_a, _at(62), stub)
    assert failed_stop["stop_failed"] == 1
    assert _row(migrated_db, pid_fail, "state, failure_reason") == (
        "stopping", "stop_failed: stop failed"
    )
    stub.stop_state = "stopped"
    recovered = _watchdog(owner_a, _at(93), stub)
    assert recovered["stopping_recovered"] == 1
    assert _row(migrated_db, pid_fail, "state, failure_reason") == ("sleeping", None)
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=600, QUOTA_RUNTIME_MAX_RUN_SECONDS=20,
             RUNTIME_WATCHDOG_INTERVAL_SECONDS=30)
    pid_b = _new_project(owner_b, "B runtime")
    assert _call(pid_b, {"b": 1}, stub, _at(62)).executed
    assert _watchdog(owner_a, _at(200), stub)["scanned"] == 0
    assert _row(migrated_db, pid_b, "state") == ("running",)
    assert _watchdog(owner_b, _at(200), stub)["max_run_stopped"] == 1
    assert _row(migrated_db, pid_b, "state") == ("sleeping",)


def test_runtime_watchdog_periodic_task_registration(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import always_on

    assert {"runtime_watchdog", "runtime_watchdog_periodic"} <= set(always_on.app.tasks)
    assert ("runtime_watchdog_periodic", "runtime_watchdog") in set(
        always_on.app.periodic_registry.periodic_tasks
    )
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=10)
    owner, pid = "owner_cap10c_task", _new_project("owner_cap10c_task", "Periodic")
    stub = StubRuntimeAdapter()
    assert _call(pid, {"t": 1}, stub, NOW).executed
    outcome = always_on.runtime_watchdog_once(owner_token_hash=owner, now=_at(11))
    assert outcome["idle_stopped"] == 1 and _row(migrated_db, pid, "state") == ("sleeping",)
    assert _call(pid, {"t": 2}, stub, _at(20)).executed


def test_runtime_watchdog_batch_limit(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=1, RUNTIME_WATCHDOG_BATCH_LIMIT=1)
    owner = "owner_wd_batch"
    pids = [_new_project(owner, f"Batch {index}") for index in range(2)]
    for pid in pids:
        _insert_runtime(migrated_db, pid, owner, state="running", started_at=NOW,
                        idle_deadline=_at(1))
    results = [_watchdog(owner, _at(2), StubRuntimeAdapter()) for _ in range(2)]
    assert results[0]["scanned"] == results[1]["scanned"] == 1
    assert results[0]["idle_stopped"] + results[1]["idle_stopped"] == 2


def test_requests_do_not_hold_locks_across_adapter_invoke(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60, RUNTIME_REQUEST_TIMEOUT_SECONDS=10)
    owner = "owner_invoke_lock"
    pa, pb = _new_project(owner, "A"), _new_project(owner, "B")
    slow, fast = StubRuntimeAdapter(invoke_delay=0.8), StubRuntimeAdapter(cpu_seconds=0.0)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_call, pa, {"a": 1}, slow, NOW)
        deadline = time.monotonic() + 2
        while slow.invoke_calls == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert slow.invoke_calls == 1
        started = time.monotonic()
        res_b = _call(pb, {"b": 1}, fast, NOW)
        elapsed = time.monotonic() - started
        assert res_b.ready and res_b.executed and elapsed < 0.4
        assert future.result(timeout=5).executed


def test_cleanup_project_stops_runtime_idempotent_and_owner_scoped(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60, RUNTIME_WAKE_TIMEOUT_SECONDS=30)
    owner, other = "owner_cleanup_a", "owner_cleanup_b"
    pa = _new_project(owner, "Archive running")
    pb = _new_project(other, "Other owner")
    pc = _new_project(owner, "Archive waking")
    stub_a, stub_b = StubRuntimeAdapter(cpu_seconds=0.0), StubRuntimeAdapter(cpu_seconds=0.0)
    stub_wake = StubRuntimeAdapter(wake_state="waking", cpu_seconds=0.0)
    assert _call(pa, {"a": 1}, stub_a, NOW).executed
    assert _call(pb, {"b": 1}, stub_b, NOW).executed
    assert _call(pc, {"c": 1}, stub_wake, NOW).state == "waking"
    archived = _cleanup(pa, stub_a, "archive", _at(1))
    assert archived["runtime_stopped"] == 1 and archived["failed"] == 0
    assert stub_a.stop_calls == 1 and stub_b.stop_calls == 0
    assert _row(migrated_db, pa, "state, failure_reason") == ("sleeping", None)
    assert _row(migrated_db, pb, "state") == ("running",)
    assert _row(migrated_db, pc, "state") == ("waking",)
    again = _cleanup(pa, stub_a, "archive", _at(2))
    assert again["runtime_stopped"] == 0 and again["failed"] == 0
    assert stub_a.stop_calls == 1
    deleted = _cleanup(pc, stub_wake, "delete", _at(3))
    assert deleted["runtime_stopped"] == 1 and stub_wake.stop_calls == 1
    assert _row(migrated_db, pc, "state") == ("sleeping",)


def test_cleanup_project_stop_failure_keeps_stopping_and_retries(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60)
    pid = _new_project("owner_cleanup_fail")
    stub = StubRuntimeAdapter(cpu_seconds=0.0)
    assert _call(pid, {"a": 1}, stub, NOW).executed
    stub.stop_state = "failed"
    failed = _cleanup(pid, stub, "archive", _at(1))
    assert failed["runtime_stopped"] == 0 and failed["failed"] == 1
    assert [item["stage"] for item in failed["failures"]] == ["runtime_stop"]
    assert stub.stop_calls == 1
    assert _row(migrated_db, pid, "state, failure_reason") == (
        "stopping", "stop_failed: stop failed"
    )
    stub.stop_state = "stopped"
    retried = _cleanup(pid, stub, "archive", _at(2))
    assert retried["runtime_stopped"] == 1 and retried["failed"] == 0
    assert stub.stop_calls == 2
    assert _row(migrated_db, pid, "state, failure_reason") == ("sleeping", None)


def test_retention_gc_version_purge_stops_matching_runtime_only(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RETENTION_VERSION_KEEP_COUNT=0, RETENTION_DRAFT_TTL_DAYS=0,
             RETENTION_ASSET_TTL_DAYS=0, RETENTION_BUILD_LOG_TTL_DAYS=0,
             RETENTION_ORPHAN_FILE_TTL_DAYS=0, RETENTION_TEMP_TTL_DAYS=0,
             RETENTION_TRASH_DAYS=7, RUNTIME_IDLE_TIMEOUT_SECONDS=60)
    owner, other = "owner_gc_rt", "owner_gc_rt_other"
    pid, other_pid = _new_project(owner, "GC runtime"), _new_project(other, "Other owner")
    idle_pid = _new_project(owner, "Unmatched runtime")
    version_id, other_version = _trashed_version(pid), _trashed_version(other_pid)
    unmatched_version = _trashed_version(idle_pid)
    _insert_runtime(migrated_db, pid, owner, version_id=version_id, state="running",
                    started_at=NOW, idle_deadline=_at(60))
    _insert_runtime(migrated_db, other_pid, other, version_id=other_version, state="running",
                    started_at=NOW, idle_deadline=_at(60))
    _insert_runtime(migrated_db, idle_pid, owner, state="running", started_at=NOW,
                    idle_deadline=_at(60))
    stub = StubRuntimeAdapter(cpu_seconds=0.0)
    with session_scope() as session:
        out = run_retention_gc(session, owner_token_hash=owner, now=NOW, adapter=stub)
    assert out["versions_purged"] == 2 and out["runtimes_stopped"] == 1
    assert out["failed"] == 0 and stub.stop_calls == 1
    assert _row(migrated_db, pid, "state, version_id") == ("sleeping", None)
    assert _row(migrated_db, other_pid, "state, version_id") == ("running", other_version)
    assert _row(migrated_db, idle_pid, "state") == ("running",)
    assert query(migrated_db, "SELECT id FROM versions WHERE id = %s", (version_id,)) == []
    assert query(migrated_db, "SELECT id FROM versions WHERE id = %s", (other_version,)) == [
        (other_version,)
    ]
    assert query(migrated_db, "SELECT id FROM versions WHERE id = %s", (unmatched_version,)) == []
    with session_scope() as session:
        again = run_retention_gc(session, owner_token_hash=owner, now=NOW, adapter=stub)
    assert again["versions_purged"] == 0 and again["runtimes_stopped"] == 0
    assert again["failed"] == 0 and stub.stop_calls == 1


def test_retention_gc_stop_failure_records_error_and_watchdog_retries(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RETENTION_VERSION_KEEP_COUNT=0, RETENTION_DRAFT_TTL_DAYS=0,
             RETENTION_ASSET_TTL_DAYS=0, RETENTION_BUILD_LOG_TTL_DAYS=0,
             RETENTION_ORPHAN_FILE_TTL_DAYS=0, RETENTION_TEMP_TTL_DAYS=0,
             RETENTION_TRASH_DAYS=7, RUNTIME_WATCHDOG_INTERVAL_SECONDS=30,
             RUNTIME_IDLE_TIMEOUT_SECONDS=60)
    owner, pid = "owner_gc_rt_fail", _new_project("owner_gc_rt_fail", "GC fail")
    version_id = _trashed_version(pid)
    _insert_runtime(migrated_db, pid, owner, version_id=version_id, state="running",
                    started_at=NOW, idle_deadline=_at(60))
    stub = StubRuntimeAdapter(cpu_seconds=0.0, stop_state="failed")
    with session_scope() as session:
        out = run_retention_gc(session, owner_token_hash=owner, now=NOW, adapter=stub)
    assert out["versions_purged"] == 1 and out["runtimes_stopped"] == 0
    assert out["failed"] == 1 and out["failures"][0]["stage"] == "runtime_stop"
    assert _row(migrated_db, pid, "state, failure_reason") == (
        "stopping", "stop_failed: stop failed"
    )
    stub.stop_state = "stopped"
    recovered = _watchdog(owner, _at(61), stub)
    assert recovered["stopping_recovered"] == 1
    assert _row(migrated_db, pid, "state, failure_reason") == ("sleeping", None)


def test_cleanup_project_does_not_hold_locks_across_adapter_stop(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=60)
    pid = _new_project("owner_cleanup_conc", "Cleanup conc")

    class BlockingStopAdapter(StubRuntimeAdapter):
        def __init__(self) -> None:
            super().__init__(cpu_seconds=0.0)
            self.stop_started = threading.Event()
            self.release = threading.Event()
            self.blocked = False

        def stop(self, runtime_id, *, timeout_seconds):
            if not self.blocked:
                self.blocked = True
                self.stop_started.set()
                assert self.release.wait(timeout=5)
            return super().stop(runtime_id, timeout_seconds=timeout_seconds)

    blocking = BlockingStopAdapter()
    assert _call(pid, {"a": 1}, blocking, NOW).executed
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(_cleanup, pid, blocking, "archive", _at(1))
        assert blocking.stop_started.wait(timeout=3)
        started = time.monotonic()
        res = _call(pid, {"b": 1}, StubRuntimeAdapter(cpu_seconds=0.0), _at(2))
        elapsed = time.monotonic() - started
        assert res.ready and res.executed and elapsed < 0.4
        blocking.release.set()
        cleaned = future.result(timeout=5)
    assert cleaned["runtime_stopped"] == 1 and cleaned["failed"] == 0
    assert _row(migrated_db, pid, "state") == ("sleeping",)


def test_ensure_runtime_ready_reports_actual_state_after_stop(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=1, RUNTIME_REQUEST_TIMEOUT_SECONDS=10)
    pid = _new_project("owner_stop_state")

    class StateShiftAdapter(StubRuntimeAdapter):
        def stop(self, runtime_id, *, timeout_seconds):
            del timeout_seconds
            with session_scope() as session:
                row = session.get(RuntimeInstance, uuid.UUID(runtime_id))
                assert row is not None
                row.state = "failed"
                row.failure_reason = "concurrent_failed"
            return RuntimeCallResult(state="stopped")

    base = StubRuntimeAdapter(cpu_seconds=0.0)
    assert _call(pid, {"a": 1}, base, NOW).executed
    shifted = StateShiftAdapter(cpu_seconds=0.0)
    result = _call(pid, {"a": 2}, shifted, _at(2))
    assert result.state == "failed" and result.error == "concurrent_failed"
    assert not result.ready and result.retryable
