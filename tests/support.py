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


def query(url: str, sql: str, params: tuple | list | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(url, autocommit=True) as conn:
        if params is None:
            return conn.execute(sql).fetchall()
        return conn.execute(sql, params).fetchall()


def execute(url: str, sql: str, params: tuple | list | None = None) -> None:
    """Run a write statement that does not return rows."""
    with psycopg.connect(url, autocommit=True) as conn:
        if params is None:
            conn.execute(sql)
        else:
            conn.execute(sql, params)


def run_cmd(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: float = 90.0,
) -> subprocess.CompletedProcess[str]:
    full_env = os.environ.copy()
    full_env.setdefault("PYTHONUNBUFFERED", "1")
    if env:
        full_env.update({key: str(value) for key, value in env.items()})
    return subprocess.run(
        args,
        cwd=ROOT,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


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


def start_worker(url: str, **env_overrides: Any) -> subprocess.Popen[str]:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["DATABASE_URL"] = url
    env.update({key: str(value) for key, value in env_overrides.items()})
    return subprocess.Popen(
        [PYTHON, "-m", "app.worker"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def stop_worker(proc: subprocess.Popen[str], timeout: float = 20.0) -> tuple[int, str]:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
    out, _ = proc.communicate(timeout=timeout)
    return proc.returncode, out
