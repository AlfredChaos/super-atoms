"""ASGI entry point: ``uvicorn app.main:app``.

P0 deliberately does not mount AgentOS routes (GATE-T0 freeze). Only health
probes are registered as API routes in S0-01; business API routes arrive from
S1-01. When ``FRONTEND_DIST_DIR`` points at a built SPA (directory with
``index.html``), GET/HEAD requests are served from it with SPA history
fallback while API/health/docs paths remain untouched.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from pydantic import ValidationError as PydanticValidationError

from app.api.agents import router as agents_router
from app.api.app_host import HostRoutingMiddleware
from app.api.apps import router as apps_router
from app.api.assets import router as assets_router
from app.api.canvas import router as canvas_router
from app.api.cards import router as cards_router
from app.api.compression import ResponseCompressionMiddleware
from app.api.connectors import router as connectors_router
from app.api.console import router as console_router
from app.api.conversations import router as conversations_router
from app.api.eval import router as eval_router
from app.api.events import router as events_router
from app.api.health import router as health_router
from app.api.home import router as home_router
from app.api.issues import router as issues_router
from app.api.messages import router as messages_router
from app.api.middleware import OriginCheckMiddleware, RateLimitMiddleware, RequestIdMiddleware
from app.api.projects import router as projects_router
from app.api.providers import router as providers_router
from app.api.publish import router as publish_router
from app.api.requests import router as requests_router
from app.api.schedules import router as schedules_router
from app.api.session import router as session_router
from app.api.skills import router as skills_router
from app.api.static import FrontendStaticMiddleware, resolve_frontend_dist
from app.api.tool_grants import router as tool_grants_router
from app.api.versions import router as versions_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.ratelimit import RateLimiter, load_rate_limit_config

logger = logging.getLogger("super_atoms.main")


def _seed_startup_defaults() -> None:
    """Best-effort idempotent seed; readiness/bootstrap still enforce provider state."""
    if not os.environ.get("DATABASE_URL"):
        return
    try:
        from app.domain.providers import seed_system_defaults

        seed_system_defaults()
    except Exception:
        logger.warning("startup system defaults seed skipped", exc_info=True)


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    _seed_startup_defaults()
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
        description="Super Atoms backend service.",
        lifespan=_lifespan,
    )
    dist = resolve_frontend_dist(_configured_frontend_dist())
    if dist is not None:
        root, index = dist
        application.add_middleware(FrontendStaticMiddleware, root=root, index=index)
    limiter = RateLimiter(load_rate_limit_config())
    application.state.rate_limiter = limiter
    application.add_middleware(OriginCheckMiddleware)
    application.add_middleware(HostRoutingMiddleware)
    application.add_middleware(RateLimitMiddleware, limiter=limiter)
    application.add_middleware(RequestIdMiddleware)
    # Outermost: compress complete responses from API routes, the SPA static
    # middleware and app-subdomain hosting (single-chunk bodies only).
    application.add_middleware(ResponseCompressionMiddleware)
    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(session_router)
    application.include_router(home_router)
    application.include_router(projects_router)
    application.include_router(issues_router)
    application.include_router(versions_router)
    application.include_router(eval_router)
    application.include_router(publish_router)
    application.include_router(apps_router)
    application.include_router(conversations_router)
    application.include_router(messages_router)
    application.include_router(cards_router)
    application.include_router(requests_router)
    application.include_router(events_router)
    application.include_router(agents_router)
    application.include_router(skills_router)
    application.include_router(providers_router)
    application.include_router(schedules_router)
    application.include_router(webhooks_router)
    application.include_router(console_router)
    application.include_router(assets_router)
    application.include_router(canvas_router)
    application.include_router(connectors_router)
    application.include_router(tool_grants_router)
    return application


app = create_app()
