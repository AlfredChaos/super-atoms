"""Application settings loaded from environment variables and ``.env``.

No real secrets live in the repository. ``SYSTEM_LLM_API_KEY`` is a
``SecretStr`` and is only meant to be referenced by name (S1-01 seeds the
provider registry from it); values are never logged or returned by the API.
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Must run before any module imports agno. GATE-T0 freezes telemetry to false.
os.environ["AGNO_TELEMETRY"] = "false"

# Default token for the shared demo owner (ADR-0017, docs/engineering/identity-and-isolation.md).
# Fixed placeholder, not a credential: demo mode intentionally gives every visitor the same
# workspace. Only its SHA-256 hash is stored in ``owners``.
DEMO_SHARED_OWNER_TOKEN_DEFAULT = "super-atoms-demo-shared-owner-v1"


def sqlalchemy_database_url(url: str) -> str:
    """Return a SQLAlchemy URL that always uses the psycopg 3 driver."""
    value = url.strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://") :]
    if value.startswith("postgresql+psycopg://"):
        return value
    if value.startswith("postgresql+psycopg2://"):
        return "postgresql+psycopg://" + value[len("postgresql+psycopg2://") :]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://") :]
    return value


def psycopg_conninfo(url: str) -> str:
    """Return a libpq/psycopg connection string (no SQLAlchemy driver suffix)."""
    value = url.strip()
    if value.startswith("postgresql+psycopg://"):
        return "postgresql://" + value[len("postgresql+psycopg://") :]
    if value.startswith("postgresql+psycopg2://"):
        return "postgresql://" + value[len("postgresql+psycopg2://") :]
    if value.startswith("postgres+psycopg://"):
        return "postgresql://" + value[len("postgres+psycopg://") :]
    if value.startswith("postgres://"):
        return "postgresql://" + value[len("postgres://") :]
    return value


_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_SENSITIVE_HEADER_MARKERS = (
    "authorization",
    "api-key",
    "api_key",
    "apikey",
    "secret",
    "password",
    "credential",
    "token",
    "cookie",
)


def normalize_extra_headers(value: Any) -> dict[str, str] | None:
    """Validate optional custom provider headers (JSON object or mapping).

    Sensitive headers are rejected because credentials must go through
    ``api_key_ref``/Secrets. Error messages never echo header values.
    """
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            value = json.loads(stripped)
        except (TypeError, ValueError) as exc:
            raise ValueError("SYSTEM_LLM_EXTRA_HEADERS must be a JSON object") from exc
        if value is None:
            return None
    if not isinstance(value, dict):
        raise ValueError("SYSTEM_LLM_EXTRA_HEADERS must be a JSON object")
    if not value:
        return None
    normalized: dict[str, str] = {}
    for raw_name, raw_value in value.items():
        if not isinstance(raw_name, str):
            raise ValueError("extra header names must be strings")
        name = raw_name.strip()
        if not name or not _HEADER_NAME_RE.fullmatch(name):
            raise ValueError("extra header name is invalid")
        lowered = name.lower()
        if any(marker in lowered for marker in _SENSITIVE_HEADER_MARKERS):
            raise ValueError(
                f"extra header {name!r} is not allowed; use api_key_ref for credentials"
            )
        if not isinstance(raw_value, str):
            raise ValueError(f"extra header {name!r} value must be a string")
        if any(ord(char) < 32 or ord(char) == 127 for char in raw_value):
            raise ValueError(f"extra header {name!r} value contains control characters")
        normalized[name] = raw_value
    return normalized or None


class Settings(BaseSettings):
    """Runtime configuration. Environment names mirror the field names."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Required: no default so a missing DATABASE_URL fails fast on first use.
    database_url: str = Field(min_length=1, description="PostgreSQL connection string")

    data_dir: Path = Path("./data")
    frontend_dist_dir: Path | None = None
    asset_store: Literal["local", "s3"] = "local"
    public_base_url: str = "http://localhost:8000"
    public_app_domain: str = "alfred-develop.online"
    builder_sandbox_url: str = "http://builder-sandbox.super-atoms.svc.cluster.local:8080"
    demo_tools_enabled: bool = False
    # Demo shared-owner mode (ADR-0017): when true every visitor resolves to one fixed
    # demo owner so a reviewer sees prepared projects. Off by default; enabling it makes
    # all workspace content public and read/write. Never log or return the token.
    demo_shared_owner: bool = False
    demo_shared_owner_token: SecretStr = SecretStr(DEMO_SHARED_OWNER_TOKEN_DEFAULT)
    # Connector provider: "mock" (deterministic local MCP + mock OAuth flow) or
    # "composio" (real Composio REST API + Session MCP; requires COMPOSIO_API_KEY
    # or connect fails explicitly with connector_unavailable, never fakes connected).
    connector_provider: Literal["mock", "composio"] = "mock"
    composio_api_key: SecretStr | None = None
    composio_api_base: str = "https://backend.composio.dev/api/v3.1"
    # Deprecated and unused since W9-C (Composio REST replace URL templates).
    # Kept so existing deployments/configs do not fail to load.
    composio_mcp_url_template: str | None = None
    composio_oauth_url_template: str | None = None
    mock_mcp_url: str = "http://127.0.0.1:8765/mcp"
    mock_mcp_session_token: str = "dev-mock-session"
    connector_oauth_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    # Forced false: the module sets AGNO_TELEMETRY=false at import time.
    agno_telemetry: bool = False

    system_llm_adapter: str = "deepseek"
    system_llm_model: str = "deepseek-chat"
    system_llm_base_url: str | None = None
    system_llm_api_key: SecretStr | None = None
    system_llm_api_key_ref: str = "SYSTEM_LLM_API_KEY"
    system_llm_extra_headers: Annotated[dict[str, str] | None, NoDecode] = None
    # Optional master key for deriving webhook signing secrets at rest (never stored plaintext).
    webhook_secret_key: SecretStr | None = None

    port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"
    environment: str = "development"

    worker_concurrency: int = Field(default=2, ge=1, le=64)
    worker_queues: str = ""
    worker_shutdown_grace_seconds: float | None = Field(default=None, gt=0)
    worker_poll_interval: float = Field(default=1.0, gt=0)

    # Platform limits (W7-PLATFORM): HTTP rate limits are enforced in-process
    # per web replica; token budgets are stored in PostgreSQL (see
    # docs/engineering/limits.md). Any *_LIMIT reached at 0 disables that check.
    rate_limit_enabled: bool = True
    rate_limit_trust_proxy_headers: bool = True
    rate_limit_api_requests: int = Field(default=300, ge=0)
    rate_limit_api_ip_requests: int = Field(default=600, ge=0)
    rate_limit_api_window_seconds: int = Field(default=60, ge=1)
    rate_limit_messages_per_owner: int = Field(default=30, ge=0)
    rate_limit_messages_per_conversation: int = Field(default=20, ge=0)
    rate_limit_messages_window_seconds: int = Field(default=60, ge=1)
    rate_limit_webhook_requests: int = Field(default=60, ge=0)
    rate_limit_webhook_ip_requests: int = Field(default=120, ge=0)
    rate_limit_webhook_window_seconds: int = Field(default=60, ge=1)
    rate_limit_sse_connections_per_owner: int = Field(default=10, ge=0)
    rate_limit_max_active_runs_per_owner: int = Field(default=2, ge=0)
    rate_limit_max_active_runs_global: int = Field(default=4, ge=0)
    rate_limit_active_run_retry_delay_seconds: int = Field(default=5, ge=1)
    demo_daily_token_budget: int = Field(default=5_000_000, ge=0)
    demo_global_daily_token_budget: int = Field(default=50_000_000, ge=0)

    # Resource quotas (CAP-10a; docs/engineering/limits.md §9). 0 disables that check.
    quota_owner_storage_bytes: int = Field(default=512 * 1024 * 1024, ge=0)
    quota_app_storage_bytes: int = Field(default=50 * 1024 * 1024, ge=0)
    quota_max_projects_per_owner: int = Field(default=20, ge=0)
    quota_max_published_apps_per_owner: int = Field(default=10, ge=0)
    quota_max_versions_per_project: int = Field(default=50, ge=0)
    quota_max_assets_per_project: int = Field(default=100, ge=0)
    quota_daily_builds_per_owner: int = Field(default=20, ge=0)
    quota_max_active_builds_per_owner: int = Field(default=2, ge=0)
    quota_max_queued_builds_per_owner: int = Field(default=20, ge=0)
    quota_build_stale_seconds: int = Field(default=300, ge=1)
    quota_build_timeout_ms: int = Field(default=120_000, ge=1)

    # Retention and GC (CAP-10b; docs/engineering/limits.md §10). Durations are
    # in days; 0 disables that cleanup unless noted (trash 0 = purge on next GC,
    # preview TTL 0 = links never expire).
    retention_version_keep_count: int = Field(default=20, ge=0)
    retention_trash_days: int = Field(default=7, ge=0)
    retention_draft_ttl_days: int = Field(default=7, ge=0)
    retention_asset_ttl_days: int = Field(default=7, ge=0)
    retention_build_log_ttl_days: int = Field(default=30, ge=0)
    retention_preview_ttl_days: int = Field(default=7, ge=0)
    retention_orphan_file_ttl_days: int = Field(default=7, ge=0)
    retention_temp_ttl_days: int = Field(default=1, ge=0)
    retention_batch_limit: int = Field(default=500, ge=1)

    # Runtime lifecycle (CAP-10c; docs/engineering/limits.md §11). Timeouts are
    # seconds; QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER=0 disables the CPU quota.
    runtime_idle_timeout_seconds: int = Field(default=900, ge=1)
    runtime_wake_timeout_seconds: int = Field(default=30, ge=1)
    runtime_request_timeout_seconds: int = Field(default=30, ge=1)
    runtime_stop_timeout_seconds: int = Field(default=15, ge=1)
    quota_runtime_max_run_seconds: int = Field(default=1800, ge=1)
    quota_runtime_cpu_seconds_per_owner: int = Field(default=600, ge=0)
    # Watchdog periodic convergence (#202): stale-stopping grace / recommended
    # cadence in seconds, and maximum candidate rows handled per pass.
    runtime_watchdog_interval_seconds: int = Field(default=60, ge=1)
    runtime_watchdog_batch_limit: int = Field(default=200, ge=1)

    @field_validator("database_url")
    @classmethod
    def _strip_database_url(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("DATABASE_URL must not be empty")
        return stripped

    @field_validator("public_app_domain")
    @classmethod
    def _validate_public_app_domain(cls, value: str) -> str:
        stripped = value.strip().lower().rstrip(".")
        if not stripped:
            raise ValueError("PUBLIC_APP_DOMAIN must not be empty")
        if any(char in stripped for char in ("/", ":", " ")):
            raise ValueError("PUBLIC_APP_DOMAIN must be a bare domain name")
        return stripped

    @field_validator("demo_shared_owner_token", mode="before")
    @classmethod
    def _normalize_demo_shared_owner_token(cls, value: object) -> object:
        if value is None:
            return DEMO_SHARED_OWNER_TOKEN_DEFAULT
        if isinstance(value, SecretStr):
            raw = value.get_secret_value().strip()
            return raw or DEMO_SHARED_OWNER_TOKEN_DEFAULT
        if isinstance(value, str):
            return value.strip() or DEMO_SHARED_OWNER_TOKEN_DEFAULT
        return value

    @field_validator("agno_telemetry")
    @classmethod
    def _force_agno_telemetry_off(cls, _value: bool) -> bool:
        # GATE-T0 freeze: telemetry must always stay false.
        return False

    @field_validator("data_dir", mode="before")
    @classmethod
    def _validate_data_dir(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("DATA_DIR must not be empty")
            return stripped
        return value

    @field_validator(
        "frontend_dist_dir",
        "system_llm_base_url",
        "system_llm_api_key",
        "webhook_secret_key",
        "worker_shutdown_grace_seconds",
        "composio_api_key",
        "composio_mcp_url_template",
        "composio_oauth_url_template",
        mode="before",
    )
    @classmethod
    def _empty_string_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("system_llm_extra_headers", mode="before")
    @classmethod
    def _validate_system_llm_extra_headers(cls, value: Any) -> dict[str, str] | None:
        return normalize_extra_headers(value)

    @property
    def sqlalchemy_database_url(self) -> str:
        return sqlalchemy_database_url(self.database_url)

    @property
    def psycopg_conninfo(self) -> str:
        return psycopg_conninfo(self.database_url)

    @property
    def worker_queue_list(self) -> list[str]:
        return [queue.strip() for queue in self.worker_queues.split(",") if queue.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Clear the cached settings; used by tests and CLI bootstrap."""
    get_settings.cache_clear()
