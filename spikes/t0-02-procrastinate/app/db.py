from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg
from procrastinate import App, PsycopgConnector

from app.config import database_url

ROOT = Path(__file__).resolve().parents[1]

# Procrastinate 3.12's schema.sql is not idempotent (CREATE TYPE/TABLE without
# IF NOT EXISTS). Serialize installation with an advisory lock and skip when the
# schema is already present so repeated deploys are safe.
_SCHEMA_LOCK_KEY = 0x703002


def run_alembic_upgrade(revision: str = "head") -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    command.upgrade(cfg, revision)


def ensure_procrastinate_schema() -> str:
    """Install the Procrastinate schema in `public` once; return what happened."""
    with psycopg.connect(database_url(), autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_SCHEMA_LOCK_KEY,))
        try:
            exists = conn.execute(
                "SELECT to_regclass('procrastinate_jobs') IS NOT NULL"
            ).fetchone()[0]
            if exists:
                return "already-present"
            schema_app = App(
                connector=PsycopgConnector(conninfo=database_url(), min_size=1, max_size=1)
            )
            with schema_app.open():
                schema_app.schema_manager.apply_schema()
            return "installed"
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_SCHEMA_LOCK_KEY,))


def setup() -> str:
    run_alembic_upgrade()
    return ensure_procrastinate_schema()


async def fetch_all(query: str, params: tuple | list | None = None) -> list[tuple]:
    conn = await psycopg.AsyncConnection.connect(database_url(), autocommit=True)
    try:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            return list(await cur.fetchall()) if cur.description else []
    finally:
        await conn.close()


async def execute(query: str, params: tuple | list | None = None) -> None:
    conn = await psycopg.AsyncConnection.connect(database_url(), autocommit=True)
    try:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
    finally:
        await conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.db",
        description="Idempotent schema setup: Alembic upgrade + Procrastinate schema install",
    )
    parser.add_argument(
        "command",
        choices=["setup", "ensure-procrastinate"],
        nargs="?",
        default="setup",
    )
    args = parser.parse_args(argv)
    if args.command == "setup":
        procrastinate_status = setup()
        print(f"alembic: head; procrastinate: {procrastinate_status}")
    else:
        print(f"procrastinate: {ensure_procrastinate_schema()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
