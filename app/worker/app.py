"""Procrastinate app factory for the Super Atoms worker."""

from __future__ import annotations

from functools import lru_cache

from procrastinate import App, PsycopgConnector

from app.core.config import Settings, get_settings


def create_worker_app(settings: Settings | None = None) -> App:
    active = settings or get_settings()
    return App(
        connector=PsycopgConnector(
            conninfo=active.psycopg_conninfo,
            min_size=1,
            max_size=max(2, active.worker_concurrency + 2),
        ),
        import_paths=["app.worker.tasks", "app.worker.always_on"],
    )


@lru_cache(maxsize=1)
def get_worker_app() -> App:
    return create_worker_app()


def reset_worker_app() -> None:
    """Clear the cached Procrastinate app (tests)."""
    get_worker_app.cache_clear()
