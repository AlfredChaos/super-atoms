from __future__ import annotations

import asyncio
import logging

from procrastinate import App, JobContext, PsycopgConnector, RetryStrategy

from app.config import database_url
from app.db import execute, fetch_all

logger = logging.getLogger("spike.tasks")

# 6-field cron in Procrastinate: seconds are the 6th column. Production schedule
# scans run per minute (`* * * * *`); the spike uses 2s so acceptance finishes fast.
PERIODIC_SCAN_CRON = "* * * * * */2"

app = App(
    connector=PsycopgConnector(conninfo=database_url(), min_size=1, max_size=10),
    import_paths=["app.tasks"],
)


@app.task(
    name="process_inbox",
    pass_context=True,
    retry=RetryStrategy(max_attempts=3, wait=1),
)
async def process_inbox(
    context: JobContext,
    dedupe_key: str,
    simulate_failures: int = 0,
) -> str:
    job = context.job
    attempt = job.attempts
    if attempt < simulate_failures:
        await execute(
            "INSERT INTO spike_attempts (task_name, dedupe_key, job_id, attempt, outcome)"
            " VALUES (%s, %s, %s, %s, %s)",
            ("process_inbox", dedupe_key, job.id, attempt, "failed"),
        )
        logger.warning(
            "process_inbox simulated failure job_id=%s attempt=%s dedupe_key=%s",
            job.id,
            attempt,
            dedupe_key,
        )
        raise RuntimeError(f"simulated transient failure on attempt {attempt}")

    # Single atomic statement: the unique dedupe_key makes duplicate deliveries
    # (including concurrent ones) create at most one side effect.
    rows = await fetch_all(
        """
        WITH inserted AS (
            INSERT INTO spike_side_effects (dedupe_key, task_name, payload)
            VALUES (%s, %s, %s::jsonb)
            ON CONFLICT (dedupe_key) DO NOTHING
            RETURNING id
        )
        INSERT INTO spike_side_effect_events (side_effect_id, dedupe_key, task_name)
        SELECT id, %s, %s FROM inserted
        RETURNING side_effect_id
        """,
        (
            dedupe_key,
            "process_inbox",
            '{"dedupe": true}',
            dedupe_key,
            "process_inbox",
        ),
    )
    outcome = "succeeded" if rows else "duplicate_skipped"
    await execute(
        "INSERT INTO spike_attempts (task_name, dedupe_key, job_id, attempt, outcome)"
        " VALUES (%s, %s, %s, %s, %s)",
        ("process_inbox", dedupe_key, job.id, attempt, outcome),
    )
    logger.info(
        "process_inbox %s job_id=%s attempt=%s dedupe_key=%s",
        outcome,
        job.id,
        attempt,
        dedupe_key,
    )
    return outcome


@app.task(name="build_version", pass_context=True)
async def build_version(
    context: JobContext,
    version_id: str,
    duration: float = 0.5,
) -> None:
    job = context.job
    rows = await fetch_all(
        "INSERT INTO spike_lock_runs (resource, job_id) VALUES (%s, %s) RETURNING id",
        (version_id, job.id),
    )
    run_id = rows[0][0]
    logger.info(
        "build_version start job_id=%s version=%s run_id=%s",
        job.id,
        version_id,
        run_id,
    )
    await asyncio.sleep(duration)
    await execute(
        "UPDATE spike_lock_runs SET finished_at = clock_timestamp() WHERE id = %s",
        (run_id,),
    )
    logger.info(
        "build_version done job_id=%s version=%s run_id=%s", job.id, version_id, run_id
    )


@app.task(
    name="run_eval",
    pass_context=True,
    retry=RetryStrategy(max_attempts=1, wait=0),
)
async def run_eval(
    context: JobContext,
    eval_id: str,
    always_fail: bool = False,
    sleep: float = 0.0,
) -> None:
    job = context.job
    if sleep:
        await asyncio.sleep(sleep)
    if always_fail:
        await execute(
            "INSERT INTO spike_attempts (task_name, dedupe_key, job_id, attempt, outcome)"
            " VALUES (%s, %s, %s, %s, %s)",
            ("run_eval", eval_id, job.id, job.attempts, "failed"),
        )
        logger.error(
            "run_eval simulated deterministic failure job_id=%s attempt=%s eval_id=%s",
            job.id,
            job.attempts,
            eval_id,
        )
        raise RuntimeError(f"simulated eval failure for {eval_id}")
    await execute(
        "INSERT INTO spike_attempts (task_name, dedupe_key, job_id, attempt, outcome)"
        " VALUES (%s, %s, %s, %s, %s)",
        ("run_eval", eval_id, job.id, job.attempts, "succeeded"),
    )
    logger.info("run_eval done job_id=%s eval_id=%s", job.id, eval_id)


@app.periodic(cron=PERIODIC_SCAN_CRON, periodic_id="spike-scan")
@app.task(name="schedule_scan")
async def schedule_scan(timestamp: int) -> None:
    # Proves a recurring scan tick. Production would scan `schedules` due rows and
    # enqueue inbox events; tick_ts primary key keeps it idempotent per deferred slot.
    rows = await fetch_all(
        "INSERT INTO spike_periodic_ticks (tick_ts) VALUES (%s)"
        " ON CONFLICT (tick_ts) DO NOTHING RETURNING tick_ts",
        (timestamp,),
    )
    logger.info(
        "schedule_scan tick_ts=%s %s",
        timestamp,
        "fired" if rows else "duplicate_skipped",
    )
