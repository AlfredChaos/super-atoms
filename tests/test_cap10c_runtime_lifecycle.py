"""CAP-10c PR1 (#188): runtime state machine, adapter contract and wake service."""

from __future__ import annotations

import logging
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
from app.domain.models import Project, RuntimeInstance
from app.domain.runtime import (
    RuntimeAdapterTimeout,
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


def test_runtime_state_machine_config_and_illegal_transitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    for key in ("RUNTIME_IDLE_TIMEOUT_SECONDS", "RUNTIME_WAKE_TIMEOUT_SECONDS",
                "RUNTIME_REQUEST_TIMEOUT_SECONDS", "RUNTIME_STOP_TIMEOUT_SECONDS",
                "QUOTA_RUNTIME_MAX_RUN_SECONDS", "QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER",
                "RUNTIME_WATCHDOG_INTERVAL_SECONDS", "RUNTIME_WATCHDOG_BATCH_LIMIT"):
        monkeypatch.delenv(key, raising=False)
    s = Settings(_env_file=None)
    assert (s.runtime_idle_timeout_seconds, s.runtime_wake_timeout_seconds,
            s.runtime_request_timeout_seconds, s.runtime_stop_timeout_seconds,
            s.quota_runtime_max_run_seconds, s.quota_runtime_cpu_seconds_per_owner,
            s.runtime_watchdog_interval_seconds, s.runtime_watchdog_batch_limit) == (
        900, 30, 30, 15, 1800, 600, 60, 200
    )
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
    second_fail = _call(pid, {"k": 3}, stub, NOW + timedelta(seconds=62))
    assert second_fail.state == "stopping" and second_fail.retryable
    row = _row(migrated_db, pid, "state, failure_reason")
    assert row == ("stopping", "stop_failed: stop failed")
    stub.stop_state = "stopped"
    ok = _call(pid, {"k": 4}, stub, NOW + timedelta(seconds=63))
    assert ok.ready and ok.executed and ok.output["echo"] == {"k": 4}
    assert stub.stop_calls == 3 and stub.wake_calls == 2
    assert _row(migrated_db, pid, "state, wake_attempts, failure_reason") == (
        "running", 2, None
    )
    spec = RuntimeLaunchSpec("r", str(pid), owner, None, "L4")
    with pytest.raises(RuntimeAdapterTimeout):
        StubRuntimeAdapter(wake_delay=5).wake(spec, timeout_seconds=0.01)
    waking = StubRuntimeAdapter(invoke_state="waking")
    not_ready = _call(pid, {"k": 5}, waking, NOW + timedelta(seconds=64))
    assert not_ready.state == "waking" and not not_ready.executed and not_ready.retryable
    assert _row(migrated_db, pid, "state") == ("running",)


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
    with session_scope() as session:
        early = run_runtime_watchdog(session, owner_token_hash=owner_a,
                                     now=NOW + timedelta(seconds=30), adapter=stub)
    assert early["scanned"] == 0 and early["idle_stopped"] == 0
    pid_wake = _new_project(owner_a, "Wake")
    execute(migrated_db, "INSERT INTO runtime_instances(project_id, owner_token_hash, state, "
            "wake_started_at, wake_attempts, max_run_seconds, cpu_seconds_used) "
            "VALUES (%s, %s, 'waking', %s, 1, 300, 0)",
            (pid_wake, owner_a, NOW - timedelta(seconds=25)))
    pid_stop = _new_project(owner_b, "Stop")
    execute(migrated_db, "INSERT INTO runtime_instances(project_id, owner_token_hash, state, "
            "updated_at, failure_reason, wake_attempts, max_run_seconds, cpu_seconds_used) "
            "VALUES (%s, %s, 'stopping', %s, 'stop_failed: boom', 1, 300, 0)",
            (pid_stop, owner_b, NOW - timedelta(seconds=31)))
    with caplog.at_level(logging.INFO, logger="super_atoms.runtime"), \
            session_scope() as session:
        out = run_runtime_watchdog(session, now=NOW + timedelta(seconds=61), adapter=stub)
    assert out == {"scanned": 3, "idle_stopped": 1, "max_run_stopped": 0,
                   "wake_timed_out": 1, "stopping_recovered": 1, "stop_failed": 0, "skipped": 0}
    assert _row(migrated_db, pid_idle, "state, failure_reason") == ("sleeping", None)
    assert _row(migrated_db, pid_wake, "state, failure_reason") == ("wake_failed", "wake_timeout")
    assert _row(migrated_db, pid_stop, "state, failure_reason") == ("sleeping", None)
    assert any(getattr(r, "action", None) == "runtime_watchdog_completed" for r in caplog.records)
    with session_scope() as session:
        again = run_runtime_watchdog(session, now=NOW + timedelta(seconds=62), adapter=stub)
    assert again["scanned"] == 0 and again["idle_stopped"] == 0
    pid_fail = _new_project(owner_a, "StopFail")
    execute(migrated_db, "INSERT INTO runtime_instances(project_id, owner_token_hash, state, "
            "updated_at, wake_attempts, max_run_seconds, cpu_seconds_used) "
            "VALUES (%s, %s, 'stopping', %s, 1, 300, 0)",
            (pid_fail, owner_a, NOW - timedelta(seconds=31)))
    stub.stop_state = "failed"
    with session_scope() as session:
        failed_stop = run_runtime_watchdog(
            session, owner_token_hash=owner_a, now=NOW + timedelta(seconds=62), adapter=stub
        )
    assert failed_stop["stop_failed"] == 1
    assert _row(migrated_db, pid_fail, "state, failure_reason") == (
        "stopping", "stop_failed: stop failed"
    )
    stub.stop_state = "stopped"
    with session_scope() as session:
        recovered = run_runtime_watchdog(
            session, owner_token_hash=owner_a, now=NOW + timedelta(seconds=93), adapter=stub
        )
    assert recovered["stopping_recovered"] == 1
    assert _row(migrated_db, pid_fail, "state, failure_reason") == ("sleeping", None)
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=600, QUOTA_RUNTIME_MAX_RUN_SECONDS=20,
             RUNTIME_WATCHDOG_INTERVAL_SECONDS=30)
    pid_b = _new_project(owner_b, "B runtime")
    assert _call(pid_b, {"b": 1}, stub, NOW + timedelta(seconds=62)).executed
    with session_scope() as session:
        scoped_a = run_runtime_watchdog(session, owner_token_hash=owner_a,
                                        now=NOW + timedelta(seconds=200), adapter=stub)
    assert scoped_a["scanned"] == 0 and _row(migrated_db, pid_b, "state") == ("running",)
    with session_scope() as session:
        scoped_b = run_runtime_watchdog(session, owner_token_hash=owner_b,
                                        now=NOW + timedelta(seconds=200), adapter=stub)
    assert scoped_b["max_run_stopped"] == 1
    assert _row(migrated_db, pid_b, "state") == ("sleeping",)


def test_runtime_watchdog_periodic_task_registration(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.worker import always_on

    assert "runtime_watchdog" in always_on.app.tasks
    assert "runtime_watchdog_periodic" in always_on.app.tasks
    assert ("runtime_watchdog_periodic", "runtime_watchdog") in set(
        always_on.app.periodic_registry.periodic_tasks
    )
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=10)
    owner, pid = "owner_cap10c_task", _new_project("owner_cap10c_task", "Periodic")
    stub = StubRuntimeAdapter()
    assert _call(pid, {"t": 1}, stub, NOW).executed
    outcome = always_on.runtime_watchdog_once(
        owner_token_hash=owner, now=NOW + timedelta(seconds=11)
    )
    assert outcome["idle_stopped"] == 1 and _row(migrated_db, pid, "state") == ("sleeping",)
    assert _call(pid, {"t": 2}, stub, NOW + timedelta(seconds=20)).executed


def test_runtime_watchdog_batch_limit(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(monkeypatch, RUNTIME_IDLE_TIMEOUT_SECONDS=1, RUNTIME_WATCHDOG_BATCH_LIMIT=1)
    owner = "owner_wd_batch"
    pids = [_new_project(owner, f"Batch {index}") for index in range(2)]
    for pid in pids:
        execute(
            migrated_db,
            "INSERT INTO runtime_instances(project_id, owner_token_hash, state, started_at, "
            "idle_deadline, wake_attempts, max_run_seconds, cpu_seconds_used) "
            "VALUES (%s, %s, 'running', %s, %s, 1, 1800, 0)",
            (pid, owner, NOW, NOW + timedelta(seconds=1)),
        )
    results = []
    for _ in range(2):
        with session_scope() as session:
            results.append(run_runtime_watchdog(
                session, owner_token_hash=owner, now=NOW + timedelta(seconds=2),
                adapter=StubRuntimeAdapter(),
            ))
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
        assert res_b.ready and res_b.executed
        assert elapsed < 0.4
        assert future.result(timeout=5).executed
