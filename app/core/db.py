"""SQLAlchemy 2 engine/session factory and Alembic helpers."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings, sqlalchemy_database_url

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT_PATH = ROOT / "pyproject.toml"

_engine_lock = threading.Lock()
_engine: Engine | None = None
_engine_url: str | None = None


def alembic_config() -> AlembicConfig:
    """Alembic config backed by ``[tool.alembic]`` in pyproject.toml."""
    return AlembicConfig(toml_file=str(PYPROJECT_PATH))


@lru_cache(maxsize=1)
def alembic_heads() -> frozenset[str]:
    return frozenset(ScriptDirectory.from_config(alembic_config()).get_heads())


def create_db_engine(url: str) -> Engine:
    # Sync endpoints run on AnyIO's 40-token threadpool. A smaller pool can
    # deadlock: every thread blocks on pool checkout while dependency teardown
    # (session close) waits for a free thread token. Keep total capacity at the
    # threadpool limit so a thread never waits on a connection it could starve.
    return create_engine(
        sqlalchemy_database_url(url),
        pool_pre_ping=True,
        pool_size=20,
        max_overflow=20,
        pool_timeout=10,
        connect_args={"connect_timeout": 2},
    )


def get_engine(settings: Settings | None = None) -> Engine:
    """Lazily create and cache the process-wide SQLAlchemy engine."""
    active = settings or get_settings()
    url = sqlalchemy_database_url(active.database_url)
    global _engine, _engine_url
    with _engine_lock:
        if _engine is None or _engine_url != url:
            if _engine is not None:
                _engine.dispose()
            _engine = create_db_engine(url)
            _engine_url = url
        return _engine


def dispose_engine() -> None:
    """Dispose the cached engine (FastAPI shutdown, tests)."""
    global _engine, _engine_url
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _engine_url = None


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    return sessionmaker(
        bind=get_engine(settings),
        autoflush=False,
        expire_on_commit=False,
    )


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a request-scoped session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope(settings: Settings | None = None) -> Iterator[Session]:
    """Transactional scope for scripts and worker tasks."""
    session = get_session_factory(settings)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
