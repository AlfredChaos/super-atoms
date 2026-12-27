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
from app.domain.providers import has_system_llm_key

logger = logging.getLogger("super_atoms.health")

router = APIRouter(tags=["health"])


class LiveResponse(BaseModel):
    status: Literal["alive"] = "alive"
    service: Literal["super-atoms"] = "super-atoms"


class ReadyChecks(BaseModel):
    database: str
    migrations: str
    system_provider: str
    asset_store: str


class SystemDefaultInfo(BaseModel):
    provider_id: str
    adapter: str
    default_model: str


class ReadyResponse(BaseModel):
    status: Literal["ready"] = "ready"
    checks: ReadyChecks
    system_default: SystemDefaultInfo | None = None


class ReadyError(BaseModel):
    code: str
    message: str


class NotReadyResponse(BaseModel):
    status: Literal["not_ready"] = "not_ready"
    checks: ReadyChecks
    error: ReadyError


def _database_probe(
    settings: Settings,
) -> tuple[str, str, bool, tuple[str, str, str] | None]:
    """Return (database, migrations, provider_table_exists, system_provider_row)."""
    try:
        with psycopg.connect(settings.psycopg_conninfo, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
            version_table = conn.execute(
                "SELECT to_regclass('alembic_version') IS NOT NULL"
            ).fetchone()
            has_version_table = bool(version_table and version_table[0])
            applied: set[str] = set()
            if has_version_table:
                applied = {
                    str(row[0])
                    for row in conn.execute("SELECT version_num FROM alembic_version").fetchall()
                }
            provider_table = conn.execute(
                "SELECT to_regclass('provider_configs') IS NOT NULL"
            ).fetchone()
            provider_table_exists = bool(provider_table and provider_table[0])
            provider_row: tuple[str, str, str] | None = None
            if provider_table_exists:
                row = conn.execute(
                    "SELECT id::text, adapter, COALESCE(default_model, '') "
                    "FROM provider_configs "
                    "WHERE scope = 'system' AND kind = 'llm' "
                    "AND is_default = true AND enabled = true "
                    "ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
                if row is not None:
                    provider_row = (str(row[0]), str(row[1]), str(row[2]))
    except Exception:
        logger.warning("readiness database check failed", exc_info=True)
        return "error", "unknown", False, None

    try:
        heads = alembic_heads()
    except Exception:
        logger.error("failed to read alembic heads", exc_info=True)
        return "ok", "unknown", provider_table_exists, provider_row

    if not has_version_table:
        migrations = "missing"
    elif heads and heads.issubset(applied):
        migrations = "ok"
    else:
        migrations = "pending"
    return "ok", migrations, provider_table_exists, provider_row


def _check_asset_store(settings: Settings) -> str:
    """Read-only probe that DATA_DIR is (or can be created as) a writable directory."""
    if settings.asset_store != "local":
        return "error"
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


def _not_ready(
    checks: ReadyChecks, code: str, message: str
) -> JSONResponse:
    body = NotReadyResponse(
        checks=checks,
        error=ReadyError(code=code, message=message),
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
            system_provider="unknown",
            asset_store="unknown",
        )
        return _not_ready(checks, "service_unavailable", "service configuration is incomplete")

    database, migrations, provider_table_exists, provider_row = _database_probe(settings)
    asset_store = _check_asset_store(settings)

    system_default: tuple[str, str, str] | None = None
    if database != "ok":
        system_provider = "unknown"
    elif (
        not has_system_llm_key(settings)
        or migrations != "ok"
        or not provider_table_exists
        or provider_row is None
    ):
        system_provider = "missing"
    else:
        system_provider = "ok"
        system_default = provider_row

    checks = ReadyChecks(
        database=database,
        migrations=migrations,
        system_provider=system_provider,
        asset_store=asset_store,
    )

    if database != "ok":
        return _not_ready(checks, "service_unavailable", "database unavailable")
    if migrations != "ok":
        return _not_ready(checks, "service_unavailable", "database migrations not applied")
    if system_provider != "ok" or system_default is None:
        return _not_ready(
            checks, "provider_not_configured", "system default provider missing"
        )
    if asset_store != "ok":
        return _not_ready(checks, "service_unavailable", "asset store unavailable")

    body = ReadyResponse(
        checks=checks,
        system_default=SystemDefaultInfo(
            provider_id=system_default[0],
            adapter=system_default[1],
            default_model=system_default[2],
        ),
    )
    return JSONResponse(status_code=200, content=body.model_dump())
