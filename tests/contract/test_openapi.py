from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from app.main import app

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_PATHS = {"/health/live", "/health/ready"}
AGENTOS_ROUTE_FRAGMENTS = (
    "/agents",
    "/databases",
    "/approvals",
    "/sessions",
    "/teams",
    "/workflows",
    "/knowledge",
    "/memory",
    "/memories",
    "/metrics",
    "/a2a",
    "/config",
    "/models",
    "/traces",
    "/evals",
    "/mcp",
)


def test_openapi_exports_health_paths_only() -> None:
    schema = app.openapi()
    paths = set(schema["paths"])
    assert paths >= EXPECTED_PATHS
    # S0-01 has no business API routes; S1-01 extends this contract test.
    assert paths == EXPECTED_PATHS
    for path in paths:
        assert "get" in schema["paths"][path]


def test_openapi_has_no_agentos_default_route_leakage() -> None:
    schema = app.openapi()
    paths = list(schema["paths"])
    for path in paths:
        for fragment in AGENTOS_ROUTE_FRAGMENTS:
            assert not path.startswith(fragment), path
            assert f"{fragment}/" not in path, path
    # AgentOS 3.3.6 get_app() registers 119 paths; P0 must stay tiny.
    assert len(paths) < 10
    assert schema["info"]["title"] == "Super Atoms API"


def test_export_openapi_script_works_without_database_and_matches_app() -> None:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/export_openapi.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    exported = json.loads(result.stdout)
    assert exported == json.loads(json.dumps(app.openapi()))
    assert set(exported["paths"]) == EXPECTED_PATHS
