"""ASGI entry point: ``uvicorn app.main:app``.

P0 deliberately does not mount AgentOS routes (GATE-T0 freeze). Only health
probes are registered as API routes in S0-01; business API routes arrive from
S1-01. When ``FRONTEND_DIST_DIR`` points at a built SPA (directory with
``index.html``), GET/HEAD requests are served from it with SPA history
fallback while API/health/docs paths remain untouched.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from pydantic import ValidationError as PydanticValidationError

from app.api.health import router as health_router
from app.api.middleware import RequestIdMiddleware
from app.api.static import FrontendStaticMiddleware, resolve_frontend_dist
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    try:
        yield
    finally:
        dispose_engine()


def _configured_frontend_dist() -> Path | None:
    try:
        return get_settings().frontend_dist_dir
    except PydanticValidationError:
        # Importing the app for OpenAPI export or tests must not require DATABASE_URL.
        return None


def create_app() -> FastAPI:
    configure_logging()
    application = FastAPI(
        title="Super Atoms API",
        version="0.1.0",
        description="Super Atoms backend service (S0-01 scaffold).",
        lifespan=_lifespan,
    )
    dist = resolve_frontend_dist(_configured_frontend_dist())
    if dist is not None:
        root, index = dist
        application.add_middleware(FrontendStaticMiddleware, root=root, index=index)
    application.add_middleware(RequestIdMiddleware)
    register_exception_handlers(application)
    application.include_router(health_router)
    return application


app = create_app()
