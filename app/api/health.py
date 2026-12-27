"""Health/readiness probes (docs/api/01-auth-session.md §1)."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings, get_settings
from app.core.db import alembic_heads

logger = logging.getLogger("super_atoms.health")

router = APIRouter(tags=["health"])

# S1-01 owns the provider_configs table and the real system-provider check.
# Until then readiness reports an explicit placeholder, never "ok".
SYSTEM_PROVIDER_PLACEHOLDER = "not_implemented"
UNIMPLEMENTED = "not_implemented"


class LiveResponse(BaseModel):
    status: Literal["alive"] = "alive"
    service: Literal["super-atoms"] = "super-atoms"


class ReadyChecks(BaseModel):
    database: str
    migrations: str
    system_provider: str
    asset_store: str


class ReadyResponse(BaseModel):
    status: Literal["ready"] = "ready"
    checks: ReadyChecks


class ReadyError(BaseModel):
    code: str
    message: str


class NotReadyResponse(BaseModel):
    status: Literal["not_ready"] = "not_ready"
    checks: ReadyChecks
    error: ReadyError


def _check_database_and_migrations(settings: Settings) -> tuple[str, str]:
    """Return (database_check, migrations_check) using one short-lived connection."""
    try:
        with psycopg.connect(settings.psycopg_conninfo, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
            row = conn.execute("SELECT to_regclass('alembic_version') IS NOT NULL").fetchone()
            has_version_table = bool(row and row[0])
            if not has_version_table:
                return "ok", "missing"
            applied_rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    except Exception:
        logger.warning("readiness database check failed", exc_info=True)
        return "error", "unknown"

    applied = {str(row[0]) for row in applied_rows}
    try:
        heads = alembic_heads()
    except Exception:
        logger.error("failed to read alembic heads", exc_info=True)
        return "ok", "unknown"
    if heads and heads.issubset(applied):
        return "ok", "ok"
    return "ok", "pending"


def _check_asset_store(settings: Settings) -> str:
    """Read-only probe that DATA_DIR is (or can be created as) a writable directory."""
    if settings.asset_store != "local":
        return UNIMPLEMENTED
    try:
        path = Path(settings.data_dir).expanduser().resolve()
        if path.exists():
            return "ok" if path.is_dir() and os.access(path, os.W_OK | os.X_OK) else "error"
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if parent.is_dir() and os.access(parent, os.W_OK | os.X_OK):
            return "ok"
        return "error"
    except OSError:
        return "error"


def _check_system_provider() -> str:
    """Placeholder until S1-01 seeds provider_configs; must never fake "ok"."""
    return SYSTEM_PROVIDER_PLACEHOLDER


def _not_ready(checks: ReadyChecks, message: str) -> JSONResponse:
    body = NotReadyResponse(
        checks=checks,
        error=ReadyError(code="service_unavailable", message=message),
    )
    return JSONResponse(status_code=503, content=body.model_dump())


@router.get("/health/live", response_model=LiveResponse, summary="Liveness probe")
def health_live() -> LiveResponse:
    return LiveResponse()


@router.get(
    "/health/ready",
    response_model=ReadyResponse,
    responses={503: {"model": NotReadyResponse}},
    summary="Readiness probe",
)
def health_ready() -> JSONResponse:
    try:
        settings = get_settings()
    except PydanticValidationError:
        checks = ReadyChecks(
            database="error",
            migrations="unknown",
            system_provider=SYSTEM_PROVIDER_PLACEHOLDER,
            asset_store="unknown",
        )
        return _not_ready(checks, "service configuration is incomplete")

    database, migrations = _check_database_and_migrations(settings)
    asset_store = _check_asset_store(settings)
    checks = ReadyChecks(
        database=database,
        migrations=migrations,
        system_provider=_check_system_provider(),
        asset_store=asset_store,
    )

    if database == "ok" and migrations == "ok" and asset_store == "ok":
        body = ReadyResponse(checks=checks)
        return JSONResponse(status_code=200, content=body.model_dump())

    if database != "ok":
        message = "database unavailable"
    elif migrations != "ok":
        message = "database migrations not applied"
    else:
        message = "asset store unavailable"
    return _not_ready(checks, message)
