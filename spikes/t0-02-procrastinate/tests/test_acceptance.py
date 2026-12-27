from __future__ import annotations

import time

import pytest
from procrastinate.exceptions import AlreadyEnqueued

from support import PYTHON, query, run_cmd, start_worker, stop_worker, wait_until


def _setup() -> None:
    result = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert result.returncode == 0, result.stdout + result.stderr


def test_setup_is_repeatable_and_alembic_check_passes(fresh_db: None) -> None:
    started = time.monotonic()

    first = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "procrastinate: installed" in first.stdout

    second = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert second.returncode == 0, second.stdout + second.stderr
    assert "procrastinate: already-present" in second.stdout

    alembic_again = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
    assert alembic_again.returncode == 0, alembic_again.stdout + alembic_again.stderr

    # Alembic autogenerate must not treat procrastinate_* tables as drift to drop.
    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr

    tables = {
        row[0]
        for row in query(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
    }
    assert {
        "alembic_version",
        "spike_side_effects",
        "spike_side_effect_events",
        "spike_attempts",
        "spike_lock_runs",
        "spike_periodic_ticks",
        "procrastinate_jobs",
        "procrastinate_events",
        "procrastinate_periodic_defers",
        "procrastinate_workers",
    } <= tables

    print(
        f"setup x2 + alembic repeat + alembic check: "
        f"{time.monotonic() - started:.2f}s"
    )


def test_procrastinate_schema_first_then_alembic(fresh_db: None) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "ensure-procrastinate"])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "installed" in first.stdout

    upgrade = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
    assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr

    setup = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert setup.returncode == 0, setup.stdout + setup.stderr
    assert "already-present" in setup.stdout

    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr


def test_worker_executes_retries_locks_and_dedupes(fresh_db: None) -> None:
    _setup()
    from app.tasks import app, build_version, process_inbox, run_eval

    with app.open():
        j_inbox_first = process_inbox.defer(
            dedupe_key="inbox-dup-1", simulate_failures=1
        )
        j_inbox_dup = process_inbox.defer(dedupe_key="inbox-dup-1")
        j_queued = process_inbox.configure(
            queueing_lock="inbox:queued-1"
        ).defer(dedupe_key="inbox-queued-1")
        with pytest.raises(AlreadyEnqueued):
            process_inbox.configure(queueing_lock="inbox:queued-1").defer(
                dedupe_key="inbox-queued-1"
            )
        j_eval_fail = run_eval.defer(eval_id="eval-fail", always_fail=True)
        build_version.configure(lock="build:version-v1").defer(
            version_id="version-v1", duration=0.7
        )
        build_version.configure(lock="build:version-v1").defer(
            version_id="version-v1", duration=0.7
        )
        build_version.configure(lock="build:version-v2").defer(
            version_id="version-v2", duration=0.7
        )

    assert query(
        "SELECT count(*) FROM procrastinate_jobs"
        " WHERE task_name = 'process_inbox' AND queueing_lock = 'inbox:queued-1'"
    ) == [(1,)]

    started = time.monotonic()
    worker = start_worker(WORKER_CONCURRENCY=2)
    try:
        drain_elapsed = wait_until(
            lambda: query(
                "SELECT count(*) FROM procrastinate_jobs"
                " WHERE status IN ('todo', 'doing')"
            )
            == [(0,)],
            timeout=40,
            label="worker drains all queued jobs",
        )
    finally:
        rc, output = stop_worker(worker)
    elapsed = time.monotonic() - started
    assert rc == 0, output
    print(f"worker drained jobs in {elapsed:.2f}s (last job wait {drain_elapsed:.2f}s)")

    # 1. Idempotency: two deliveries of inbox-dup-1 => one side effect/event.
    assert query(
        "SELECT count(*) FROM spike_side_effects WHERE dedupe_key = 'inbox-dup-1'"
    ) == [(1,)]
    assert query(
        "SELECT count(*) FROM spike_side_effect_events WHERE dedupe_key = 'inbox-dup-1'"
    ) == [(1,)]
    assert query(
        "SELECT count(*) FROM spike_side_effects WHERE dedupe_key = 'inbox-queued-1'"
    ) == [(1,)]
    dup_outcomes = query(
        "SELECT outcome FROM spike_attempts"
        " WHERE task_name = 'process_inbox' AND dedupe_key = 'inbox-dup-1'"
    )
    from collections import Counter

    assert Counter(r[0] for r in dup_outcomes) == Counter(
        {"failed": 1, "succeeded": 1, "duplicate_skipped": 1}
    )

    # 2. Retry: first delivery fails once then succeeds; events recorded.
    job_row = query(
        "SELECT status, attempts FROM procrastinate_jobs WHERE id = %s",
        (j_inbox_first,),
    )
    assert job_row == [("succeeded", 2)]
    events = [
        r[0]
        for r in query(
            "SELECT type FROM procrastinate_events WHERE job_id = %s ORDER BY id",
            (j_inbox_first,),
        )
    ]
    assert events.count("started") == 2, events
    assert events.count("deferred_for_retry") == 1, events
    assert events.count("succeeded") == 1, events

    assert query(
        "SELECT status, attempts FROM procrastinate_jobs WHERE id = %s",
        (j_inbox_dup,),
    ) == [("succeeded", 1)]
    assert query(
        "SELECT status, attempts FROM procrastinate_jobs WHERE id = %s",
        (j_queued,),
    ) == [("succeeded", 1)]

    # 3. Exhausted retries: run_eval fails twice (initial + 1 retry), then failed.
    assert query(
        "SELECT status, attempts FROM procrastinate_jobs WHERE id = %s",
        (j_eval_fail,),
    ) == [("failed", 2)]
    eval_events = [
        r[0]
        for r in query(
            "SELECT type FROM procrastinate_events WHERE job_id = %s ORDER BY id",
            (j_eval_fail,),
        )
    ]
    assert eval_events.count("started") == 2, eval_events
    assert eval_events.count("deferred_for_retry") == 1, eval_events
    assert eval_events.count("failed") == 1, eval_events
    assert query(
        "SELECT count(*) FROM spike_attempts"
        " WHERE task_name = 'run_eval' AND dedupe_key = 'eval-fail' AND outcome = 'failed'"
    ) == [(2,)]

    # 4. Locks: jobs sharing lock=build:version-v1 never overlap; a different lock
    #    can run concurrently (worker concurrency=2).
    runs = query(
        "SELECT resource, job_id, started_at, finished_at FROM spike_lock_runs"
        " ORDER BY started_at, id"
    )
    assert len(runs) == 3
    assert all(row[3] is not None for row in runs)
    v1 = [row for row in runs if row[0] == "version-v1"]
    v2 = [row for row in runs if row[0] == "version-v2"]
    assert len(v1) == 2 and len(v2) == 1
    assert v1[1][2] >= v1[0][3], f"same-lock runs overlapped: {v1}"

    def overlaps(a: tuple, b: tuple) -> bool:
        return a[2] < b[3] and b[2] < a[3]

    assert any(overlaps(a, b) for a in v1 for b in v2), (v1, v2)

    print("events(job1)=" + ",".join(events))
    print("events(eval)=" + ",".join(eval_events))
    print(f"lock_runs={runs}")


def test_periodic_scan_fires_twice_across_two_workers(fresh_db: None) -> None:
    _setup()
    t0 = time.monotonic()
    workers = [start_worker(WORKER_CONCURRENCY=1), start_worker(WORKER_CONCURRENCY=1)]
    try:
        wait_until(
            lambda: query("SELECT count(*) FROM spike_periodic_ticks")[0][0] >= 2,
            timeout=25,
            label="schedule_scan fires at least twice",
        )
        tick_elapsed = time.monotonic() - t0
    finally:
        results = [stop_worker(worker) for worker in workers]
    elapsed = time.monotonic() - t0
    for rc, output in results:
        assert rc == 0, output

    ticks = query("SELECT tick_ts FROM spike_periodic_ticks ORDER BY tick_ts")
    assert len(ticks) >= 2
    assert len({row[0] for row in ticks}) == len(ticks)

    jobs = query(
        "SELECT args->>'timestamp' AS ts, count(*), min(status::text) FROM procrastinate_jobs"
        " WHERE task_name = 'schedule_scan' GROUP BY 1 ORDER BY 1"
    )
    assert len(jobs) >= 2
    # Two workers + DB unique (task_name, periodic_id, defer_timestamp): exactly
    # one job per scheduled slot.
    assert all(count == 1 for _, count, _ in jobs), jobs
    assert len({ts for ts, _, _ in jobs}) == len(jobs)
    assert sum(1 for _, _, status in jobs if status == "succeeded") >= 2
    tick_values = {str(row[0]) for row in ticks}
    assert tick_values <= {ts for ts, _, _ in jobs}

    defers = query(
        "SELECT count(*), count(DISTINCT defer_timestamp) FROM procrastinate_periodic_defers"
        " WHERE task_name = 'schedule_scan'"
    )
    assert defers[0][0] >= 1 and defers[0][0] == defers[0][1]

    print(
        f"periodic: ticks={len(ticks)} in {tick_elapsed:.2f}s; "
        f"stopped 2 workers in total {elapsed:.2f}s"
    )
    print(f"periodic jobs (ts, count, status)={jobs}")


def test_graceful_shutdown_waits_for_running_task(fresh_db: None) -> None:
    _setup()
    from app.tasks import app, run_eval

    with app.open():
        job_id = run_eval.defer(eval_id="eval-graceful", sleep=2.0, always_fail=False)

    worker = start_worker(WORKER_CONCURRENCY=1)
    wait_until(
        lambda: query(
            "SELECT status FROM procrastinate_jobs WHERE id = %s", (job_id,)
        )
        == [("doing",)],
        timeout=15,
        label="run_eval job picked up",
    )
    t_sig = time.monotonic()
    rc, output = stop_worker(worker, timeout=20)
    stop_elapsed = time.monotonic() - t_sig

    assert rc == 0, output
    assert query(
        "SELECT status, attempts FROM procrastinate_jobs WHERE id = %s", (job_id,)
    ) == [("succeeded", 1)]
    assert query(
        "SELECT outcome FROM spike_attempts"
        " WHERE task_name = 'run_eval' AND dedupe_key = 'eval-graceful'"
    ) == [("succeeded",)]
    assert "Stop requested" in output, output
    assert stop_elapsed >= 0.5, stop_elapsed
    assert query("SELECT count(*) FROM procrastinate_workers") == [(0,)]

    print(f"graceful stop waited {stop_elapsed:.2f}s for in-flight task; rc={rc}")
