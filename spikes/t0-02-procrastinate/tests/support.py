from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable


def db_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL must point at a disposable PostgreSQL database for spike tests"
        )
    return url


def query(sql: str, params: tuple | list | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(db_url(), autocommit=True) as conn:
        return conn.execute(sql, params).fetchall()


def reset_database() -> None:
    with psycopg.connect(db_url(), autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")


def run_cmd(args: list[str], timeout: float = 90, env: dict | None = None) -> subprocess.CompletedProcess:
    full_env = os.environ.copy()
    full_env.setdefault("PYTHONUNBUFFERED", "1")
    if env:
        full_env.update({k: str(v) for k, v in env.items()})
    return subprocess.run(
        args,
        cwd=ROOT,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def start_worker(**env_overrides: Any) -> subprocess.Popen:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env.update({k: str(v) for k, v in env_overrides.items()})
    return subprocess.Popen(
        [PYTHON, "-m", "app.worker"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def stop_worker(proc: subprocess.Popen, timeout: float = 30) -> tuple[int, str]:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
    out, _ = proc.communicate(timeout=timeout)
    return proc.returncode, out


def wait_until(
    predicate: Callable[[], bool],
    *,
    timeout: float,
    label: str,
    interval: float = 0.1,
) -> float:
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        if predicate():
            return time.monotonic() - started
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout}s waiting for: {label}")
