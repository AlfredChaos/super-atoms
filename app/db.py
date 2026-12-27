"""Idempotent database setup CLI: ``python -m app.db setup``.

Order (T0-02 freeze): Alembic upgrade to head, then install the Procrastinate
schema once under a PostgreSQL advisory lock. Procrastinate 3.12's
``apply_schema()`` is not idempotent (duplicate CREATE TYPE), so existing
``procrastinate_jobs`` is skipped.
"""

from __future__ import annotations

import argparse
import logging
import sys

import psycopg
from procrastinate import App, PsycopgConnector

from alembic import command
from app.core.config import get_settings
from app.core.db import alembic_config
from app.core.logging import configure_logging

logger = logging.getLogger("super_atoms.db")

# Session-level advisory lock key; serializes concurrent schema installs.
SCHEMA_LOCK_KEY = 0x5341_0001


def run_alembic_upgrade(revision: str = "head") -> None:
    command.upgrade(alembic_config(), revision)


def ensure_procrastinate_schema() -> str:
    """Install the Procrastinate schema in ``public`` once; return what happened."""
    settings = get_settings()
    conninfo = settings.psycopg_conninfo
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK_KEY,))
        try:
            exists = conn.execute(
                "SELECT to_regclass('procrastinate_jobs') IS NOT NULL"
            ).fetchone()[0]
            if exists:
                return "already-present"
            schema_app = App(
                connector=PsycopgConnector(conninfo=conninfo, min_size=1, max_size=1)
            )
            with schema_app.open():
                schema_app.schema_manager.apply_schema()
            return "installed"
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK_KEY,))


def setup() -> str:
    run_alembic_upgrade("head")
    status = ensure_procrastinate_schema()
    from app.domain.providers import seed_system_defaults

    seed_system_defaults()
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.db",
        description="Idempotent schema setup: Alembic upgrade + Procrastinate schema install",
    )
    parser.add_argument(
        "command",
        choices=["setup", "migrate", "ensure-procrastinate", "seed"],
        nargs="?",
        default="setup",
    )
    args = parser.parse_args(argv)
    configure_logging()
    try:
        if args.command == "setup":
            status = setup()
            print(f"alembic: head; procrastinate: {status}", flush=True)
        elif args.command == "migrate":
            run_alembic_upgrade("head")
            print("alembic: head", flush=True)
        elif args.command == "seed":
            from app.domain.providers import seed_system_defaults

            result = seed_system_defaults()
            provider_state = "configured" if result["system_provider"] else "not_configured"
            print(
                f"system_provider: {provider_state}; "
                f"agent_templates: {result['agent_templates']}",
                flush=True,
            )
        else:
            status = ensure_procrastinate_schema()
            print(f"procrastinate: {status}", flush=True)
    except Exception as exc:
        # Never print connection strings or credentials; logging is redacted.
        logger.error("database command failed: %s", exc, exc_info=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
