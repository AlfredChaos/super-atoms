from __future__ import annotations

import os
import subprocess
import time

import psycopg
import pytest
from support import PYTHON, ROOT, query, run_cmd


def test_setup_is_idempotent_and_alembic_upgrade_is_repeatable(db_url: str) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "alembic: head; procrastinate: installed" in first.stdout

    second = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert second.returncode == 0, second.stdout + second.stderr
    assert "procrastinate: already-present" in second.stdout

    for _ in range(2):
        upgrade = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
        assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr

    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr

    tables = {
        row[0]
        for row in query(db_url, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    }
    assert tables == {
        "alembic_version",
        "procrastinate_jobs",
        "procrastinate_events",
        "procrastinate_periodic_defers",
        "procrastinate_workers",
    }


def test_procrastinate_first_then_setup_also_works(db_url: str) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "ensure-procrastinate"])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "procrastinate: installed" in first.stdout

    second = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert second.returncode == 0, second.stdout + second.stderr
    assert "procrastinate: already-present" in second.stdout


def test_existing_procrastinate_jobs_skips_apply_schema(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "ensure-procrastinate"])
    assert first.returncode == 0, first.stdout + first.stderr

    from procrastinate.schema import SchemaManager

    def _fail_apply_schema(self: object, *args: object, **kwargs: object) -> None:
        raise AssertionError("apply_schema must not run when procrastinate_jobs exists")

    monkeypatch.setattr(SchemaManager, "apply_schema", _fail_apply_schema)

    from app.db import ensure_procrastinate_schema

    assert ensure_procrastinate_schema() == "already-present"


def test_procrastinate_install_is_serialized_by_advisory_lock(db_url: str) -> None:
    from app.db import SCHEMA_LOCK_KEY

    blocker = psycopg.connect(db_url, autocommit=True)
    blocker.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK_KEY,))
    proc: subprocess.Popen[str] | None = None
    try:
        env = os.environ.copy()
        env["DATABASE_URL"] = db_url
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.Popen(
            [PYTHON, "-m", "app.db", "ensure-procrastinate"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.5)
        assert proc.poll() is None, "installer must wait for the advisory lock"
        assert query(db_url, "SELECT to_regclass('procrastinate_jobs') IS NULL") == [(True,)]

        blocker.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK_KEY,))
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, out + err
        assert "procrastinate: installed" in out
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        blocker.close()
