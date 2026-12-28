"""Procrastinate app factory for the Super Atoms worker."""

from __future__ import annotations

from functools import lru_cache

from procrastinate import App, PsycopgConnector, SyncPsycopgConnector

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


def create_defer_app(settings: Settings | None = None) -> App:
    """Create the dedicated sync app used only to enqueue jobs.

    It never shares the worker's async ``PsycopgConnector`` (which cannot be
    opened synchronously once ``open_async`` has been called), so nested
    enqueues inside worker tasks cannot fail or close the worker app.
    """
    active = settings or get_settings()
    return App(
        connector=SyncPsycopgConnector(
            conninfo=active.psycopg_conninfo,
            min_size=1,
            max_size=max(2, active.worker_concurrency + 2),
        ),
    )


@lru_cache(maxsize=1)
def get_worker_app() -> App:
    return create_worker_app()


@lru_cache(maxsize=1)
def get_defer_app() -> App:
    return create_defer_app()


def reset_worker_app() -> None:
    """Clear the cached Procrastinate apps (tests)."""
    get_worker_app.cache_clear()
    get_defer_app.cache_clear()
