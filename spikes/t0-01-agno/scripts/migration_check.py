#!/usr/bin/env python3
"""Verify Alembic domain tables and Agno tables coexist in one database."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env={**os.environ})


def main() -> int:
    engine = create_engine(settings.db_url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT schemaname, tablename FROM pg_tables "
                "WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2"
            )
        ).all()
        agno_version = None
        if any(schema == settings.agno_schema for schema, _ in rows):
            agno_version = conn.execute(
                text(f"SELECT table_name, version FROM {settings.agno_schema}.agno_schema_versions ORDER BY table_name")
            ).all()
        alembic_version = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()

    public_tables = sorted(t for s, t in rows if s == "public")
    agno_tables = sorted(t for s, t in rows if s == settings.agno_schema)
    other = sorted((s, t) for s, t in rows if s not in {"public", settings.agno_schema})

    print(f"schemas: public={len(public_tables)} {settings.agno_schema}={len(agno_tables)} other={other}")
    print(f"public tables: {public_tables}")
    print(f"{settings.agno_schema} tables: {agno_tables}")
    print(f"alembic_version: {alembic_version}")

    expected_public = {"alembic_version", "spike_events", "spike_requests", "spike_runs", "spike_tool_calls"}
    assert expected_public.issubset(set(public_tables)), public_tables
    assert agno_tables, "no agno tables; start the spike server once before running this check"
    assert all(t.startswith("agno_") for t in agno_tables), agno_tables
    overlap = set(public_tables) & set(agno_tables)
    assert not overlap, overlap
    assert alembic_version == ["0001_spike_domain"], alembic_version
    print("PASS: Agno tables live in separate schema; no table name overlap; alembic_version intact")
    if agno_version:
        print(
            "PASS: agno_schema_versions rows="
            + ", ".join(f"{t}={v}" for t, v in agno_version[:6])
            + (" ..." if len(agno_version) > 6 else "")
        )

    alembic_bin = str(ROOT / ".venv" / "bin" / "alembic")
    twice = run([alembic_bin, "upgrade", "head"])
    assert twice.returncode == 0, twice.stderr
    print("PASS: alembic upgrade head re-run is idempotent (exit 0)")

    check = run([alembic_bin, "check"])
    print(f"alembic check rc={check.returncode} stdout={check.stdout.strip()!r} stderr={check.stderr.strip()[:300]!r}")
    assert check.returncode == 0 and "No new upgrade operations detected" in check.stdout, (check.stdout, check.stderr)
    print("PASS: alembic check ignores agno_* tables and reports no pending domain operations")

    current = run([alembic_bin, "current"])
    assert current.returncode == 0 and "0001_spike_domain" in current.stdout, current.stdout
    print(f"alembic current: {current.stdout.strip()}")
    print("MIGRATION_ACCEPTANCE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
