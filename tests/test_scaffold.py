from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_required_scaffold_paths_exist() -> None:
    required = [
        "app/api",
        "app/domain",
        "app/agent_runtime",
        "app/worker",
        "app/eval",
        "app/core",
        "alembic/versions",
        "tests",
        "scripts/export_openapi.py",
        "scripts/local_pg.sh",
        "skills/builtin/.gitkeep",
        ".env.example",
        "Makefile",
    ]
    for rel in required:
        assert (ROOT / rel).exists(), rel


def test_env_example_contains_only_placeholders_and_required_keys() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "sk-" not in text
    assert "Bearer " not in text

    entries: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, _, value = stripped.partition("=")
        entries[key] = value

    for key in (
        "DATABASE_URL",
        "DATA_DIR",
        "ASSET_STORE",
        "FRONTEND_DIST_DIR",
        "PORT",
        "LOG_LEVEL",
        "SYSTEM_LLM_ADAPTER",
        "SYSTEM_LLM_MODEL",
        "SYSTEM_LLM_API_KEY",
        "SYSTEM_LLM_API_KEY_REF",
        "AGNO_TELEMETRY",
        "WORKER_CONCURRENCY",
        "WORKER_QUEUES",
        "WORKER_SHUTDOWN_GRACE_SECONDS",
        "WORKER_POLL_INTERVAL",
    ):
        assert key in entries, key

    assert entries["SYSTEM_LLM_API_KEY"] == ""
    assert entries["FRONTEND_DIST_DIR"] == ""
    assert entries["AGNO_TELEMETRY"] == "false"
    assert entries["DATABASE_URL"] == (
        "postgresql://USER:PASSWORD@127.0.0.1:5432/super_atoms"
    )
