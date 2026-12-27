"""Agno PostgresDb handle pinned to the dedicated ``agno`` schema.

Importing this module first loads ``app.core.config`` so ``AGNO_TELEMETRY=false``
is set before any Agno import happens anywhere in the process.
"""

from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import text

from app.agent_runtime.errors import RuntimeExecutionError
from app.core.config import Settings, get_settings
from app.core.db import get_engine

AGNO_SCHEMA = "agno"

_db_lock = threading.Lock()
_agno_db: Any | None = None
_agno_db_key: tuple[str, str] | None = None


def ensure_agno_schema(settings: Settings | None = None) -> str:
    """Create the ``agno`` schema if missing (idempotent, public schema untouched)."""
    active = settings or get_settings()
    engine = get_engine(active)
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{AGNO_SCHEMA}"'))
    return AGNO_SCHEMA


def get_agno_db(settings: Settings | None = None) -> Any:
    """Return a process-cached Agno PostgresDb with ``db_schema='agno'``."""
    global _agno_db, _agno_db_key
    active = settings or get_settings()
    key = (active.sqlalchemy_database_url, AGNO_SCHEMA)
    with _db_lock:
        if _agno_db is not None and _agno_db_key == key:
            return _agno_db
        ensure_agno_schema(active)
        from agno.db.postgres import PostgresDb

        db = PostgresDb(db_url=active.sqlalchemy_database_url, db_schema=AGNO_SCHEMA)
        _agno_db = db
        _agno_db_key = key
        return db


def reset_agno_db() -> None:
    """Drop the cached Agno DB handle (tests / engine disposal)."""
    global _agno_db, _agno_db_key
    with _db_lock:
        _agno_db = None
        _agno_db_key = None


def require_agno_db(db: Any, settings: Settings | None = None) -> Any:
    if db is not None:
        return db
    try:
        return get_agno_db(settings)
    except Exception as exc:
        raise RuntimeExecutionError(
            "agno_db_unavailable", "Could not initialize the Agno PostgresDb handle."
        ) from exc
