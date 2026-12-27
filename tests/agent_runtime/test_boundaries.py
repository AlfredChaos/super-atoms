from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _probe(script: str) -> str:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("AGNO_TELEMETRY", None)
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def test_importing_agent_runtime_packages_does_not_import_agno_or_fastapi() -> None:
    out = _probe(
        """
import sys
import app.agent_runtime
import app.agent_runtime.errors
import app.agent_runtime.prompts
import app.agent_runtime.tools
import app.agent_runtime.hitl
import app.agent_runtime.starter
import app.agent_runtime.models
forbidden = ("agno", "fastapi")
loaded = [m for m in sys.modules if any(m == f or m.startswith(f + ".") for f in forbidden)]
assert not loaded, loaded
print("ok")
"""
    )
    assert out == "ok"


def test_runtime_imports_set_telemetry_false_before_agno() -> None:
    out = _probe(
        """
import os
import app.agent_runtime.runtime
assert os.environ.get("AGNO_TELEMETRY") == "false", os.environ.get("AGNO_TELEMETRY")
import agno
assert agno is not None
print("ok")
"""
    )
    assert out == "ok"


def test_layer_import_boundaries_hold_for_domain_and_api() -> None:
    out = _probe(
        """
import sys
import app.domain
import app.api.health
forbidden = ("agno", "app.agent_runtime")
loaded = [m for m in sys.modules if any(m == f or m.startswith(f + ".") for f in forbidden)]
assert not loaded, loaded
print("ok")
"""
    )
    assert out == "ok"
