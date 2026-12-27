from __future__ import annotations

import signal

import pytest
from support import PYTHON, query, run_cmd, start_worker, stop_worker, wait_until


def _setup(db_url: str) -> None:
    result = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert result.returncode == 0, result.stdout + result.stderr


def _defer_ping(db_url: str, *, message: str = "hello", delay: float = 0.0) -> int:
    script = (
        "from app.worker.tasks import app, ping\n"
        "with app.open():\n"
        f"    job_id = ping.defer(message={message!r}, delay={delay!r})\n"
        "    print(f'JOB_ID={job_id}')\n"
    )
    result = run_cmd(
        [PYTHON, "-c", script],
        env={"DATABASE_URL": db_url},
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for line in result.stdout.splitlines():
        if line.startswith("JOB_ID="):
            return int(line.split("=", 1)[1])
    raise AssertionError(f"JOB_ID not printed: {result.stdout}\n{result.stderr}")


def test_worker_runs_ping_and_exits_gracefully_on_sigterm(db_url: str) -> None:
    _setup(db_url)
    job_id = _defer_ping(db_url, message="hello", delay=1.0)

    worker = start_worker(
        db_url,
        WORKER_CONCURRENCY=1,
        WORKER_POLL_INTERVAL=0.1,
        WORKER_SHUTDOWN_GRACE_SECONDS=10,
        LOG_LEVEL="INFO",
    )
    try:
        wait_until(
            lambda: query(
                db_url, "SELECT status FROM procrastinate_jobs WHERE id = %s", (job_id,)
            )
            == [("doing",)],
            timeout=15,
            label="ping job starts running",
        )
        worker.send_signal(signal.SIGTERM)
        output, _ = worker.communicate(timeout=20)
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait()

    assert worker.returncode == 0, output
    assert query(
        db_url, "SELECT status FROM procrastinate_jobs WHERE id = %s", (job_id,)
    ) == [("succeeded",)]
    assert query(db_url, "SELECT count(*) FROM procrastinate_workers") == [(0,)]
    assert "ping task completed" in output


def test_worker_idle_sigterm_exits_zero(db_url: str) -> None:
    _setup(db_url)
    worker = start_worker(
        db_url,
        WORKER_CONCURRENCY=1,
        WORKER_POLL_INTERVAL=0.1,
        LOG_LEVEL="INFO",
    )
    try:
        wait_until(
            lambda: query(db_url, "SELECT count(*) FROM procrastinate_workers") != [(0,)],
            timeout=15,
            label="worker registers in procrastinate_workers",
        )
        returncode, output = stop_worker(worker)
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait()
    assert returncode == 0, output


def test_worker_options_come_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:5432/super_atoms")
    monkeypatch.setenv("WORKER_CONCURRENCY", "3")
    monkeypatch.setenv("WORKER_QUEUES", "default, builds")
    monkeypatch.setenv("WORKER_SHUTDOWN_GRACE_SECONDS", "25")
    monkeypatch.setenv("WORKER_POLL_INTERVAL", "0.25")

    from app.core.config import Settings
    from app.worker.__main__ import build_worker_options

    settings = Settings(_env_file=None)
    assert build_worker_options(settings) == {
        "concurrency": 3,
        "wait": True,
        "install_signal_handlers": True,
        "fetch_job_polling_interval": 0.25,
        "queues": ["default", "builds"],
        "shutdown_graceful_timeout": 25.0,
    }


def test_s1_02_placeholder_tasks_are_registered(db_url: str) -> None:
    from app.worker import tasks

    assert {
        "ping",
        "process_inbox",
        "resume_requirement",
        "cancel_ticket",
        "retry_card_action",
        "build_version",
    } <= set(tasks.app.tasks)

