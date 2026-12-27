"""Spike configuration. All values come from env; no secrets are stored in the repo."""

from __future__ import annotations

import os
from dataclasses import dataclass

# Must be set before importing agno modules anywhere in the process.
os.environ.setdefault("AGNO_TELEMETRY", "false")


def _env_url() -> str:
    host = os.environ.get("SPIKE_PG_HOST", "127.0.0.1")
    port = os.environ.get("SPIKE_PG_PORT", "55439")
    user = os.environ.get("SPIKE_PG_USER", "postgres")
    name = os.environ.get("SPIKE_PG_DB", "spike_t0_01")
    return os.environ.get("SPIKE_DB_URL", f"postgresql+psycopg://{user}@{host}:{port}/{name}")


@dataclass(frozen=True)
class Settings:
    db_url: str
    agno_schema: str
    deepseek_api_key: str | None
    deepseek_model: str
    owner_cookie_name: str = "sa_owner"

    @classmethod
    def load(cls) -> "Settings":
        key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("DEEPSEEK_OFFICE_KEY")
        return cls(
            db_url=_env_url(),
            agno_schema=os.environ.get("SPIKE_AGNO_SCHEMA", "agno"),
            deepseek_api_key=key,
            deepseek_model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        )


settings = Settings.load()
