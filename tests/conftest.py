from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
for path in (str(ROOT), str(TESTS_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def reset_database(url: str) -> None:
    with psycopg.connect(url, autocommit=True) as conn:
        for schema in ("public", "agno", "custom"):
            conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.execute("CREATE SCHEMA public")


@pytest.fixture(autouse=True)
def _isolate_frontend_dist(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep host FRONTEND_DIST_DIR out of tests unless a test opts in."""
    from app.core.config import reset_settings_cache

    monkeypatch.delenv("FRONTEND_DIST_DIR", raising=False)
    reset_settings_cache()
    yield
    reset_settings_cache()


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """Disposable PostgreSQL URL.

    Set ``TEST_DATABASE_URL`` to a throwaway database, otherwise start a
    temporary local cluster with ``initdb``/``pg_ctl`` (no Docker).
    """
    provided = os.environ.get("TEST_DATABASE_URL", "").strip()
    if provided:
        yield provided
        return

    initdb = shutil.which("initdb")
    pg_ctl = shutil.which("pg_ctl")
    if not initdb or not pg_ctl:
        pytest.skip(
            "PostgreSQL not available: set TEST_DATABASE_URL or install local "
            "PostgreSQL binaries (initdb/pg_ctl)"
        )

    port = _free_port()
    tmpdir = Path(tempfile.mkdtemp(prefix="super-atoms-pg-"))
    data_dir = tmpdir / "data"
    log_file = tmpdir / "postgres.log"
    subprocess.run(
        [
            initdb,
            "-D",
            str(data_dir),
            "-U",
            "postgres",
            "--auth=trust",
            "--encoding=UTF8",
            "--locale=C",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            pg_ctl,
            "-D",
            str(data_dir),
            "-l",
            str(log_file),
            "-o",
            f"-p {port} -k {tmpdir} -c listen_addresses=127.0.0.1",
            "-w",
            "start",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        admin_url = f"postgresql://postgres@127.0.0.1:{port}/postgres"
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute("CREATE DATABASE super_atoms_test")
        yield f"postgresql://postgres@127.0.0.1:{port}/super_atoms_test"
    finally:
        subprocess.run(
            [pg_ctl, "-D", str(data_dir), "-m", "immediate", "stop"],
            capture_output=True,
            text=True,
        )
        shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.fixture
def db_url(
    pg_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[str]:
    reset_database(pg_url)
    monkeypatch.setenv("DATABASE_URL", pg_url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ASSET_STORE", "local")
    monkeypatch.delenv("SYSTEM_LLM_API_KEY", raising=False)

    from app.core.config import reset_settings_cache
    from app.core.db import dispose_engine

    reset_settings_cache()
    dispose_engine()
    yield pg_url
    dispose_engine()
    reset_settings_cache()


@pytest.fixture
def migrated_db(db_url: str) -> Iterator[str]:
    """Database upgraded to Alembic head (no system provider key configured)."""
    from app.db import run_alembic_upgrade

    run_alembic_upgrade("head")
    yield db_url


@pytest.fixture
def provider_configured(migrated_db: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Database at head plus an idempotently seeded system default LLM provider."""
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", "sk-test-provider-secret-1234567890")
    monkeypatch.setenv("SYSTEM_LLM_API_KEY_REF", "SYSTEM_LLM_API_KEY")
    # Keep owner-visible secret refs deterministic regardless of the host env.
    for ref in (
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "MISTRAL_API_KEY",
    ):
        monkeypatch.delenv(ref, raising=False)
    from app.core.config import reset_settings_cache

    reset_settings_cache()
    from app.domain.providers import seed_system_defaults

    seed_system_defaults()
    yield migrated_db
