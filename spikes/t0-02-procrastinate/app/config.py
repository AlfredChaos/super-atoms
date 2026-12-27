from __future__ import annotations

import os


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set; export a PostgreSQL connection string "
            "(see .env.example) before running this spike"
        )
    return url
