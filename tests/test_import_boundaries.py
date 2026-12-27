from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"


def _resolve_import_from(node: ast.ImportFrom, path: Path) -> list[str]:
    if node.level == 0:
        return [node.module] if node.module else []
    rel = path.relative_to(ROOT).with_suffix("")
    pkg_parts = list(rel.parts[:-1])
    keep = len(pkg_parts) - (node.level - 1)
    base_parts = pkg_parts[:keep]
    if node.module:
        base_parts += node.module.split(".")
    return [".".join(base_parts)]


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.update(m for m in _resolve_import_from(node, path) if m)
    return modules


def _package_files(package: str, *, skip_debug: bool = False) -> list[Path]:
    files = sorted((APP / package).rglob("*.py"))
    if skip_debug:
        files = [file for file in files if not file.name.startswith("debug")]
    return files


def _violations(
    package: str, forbidden: tuple[str, ...], *, skip_debug: bool = False
) -> dict[str, list[str]]:
    violations: dict[str, list[str]] = {}
    for file in _package_files(package, skip_debug=skip_debug):
        modules = _imported_modules(file)
        found = sorted(
            module
            for module in modules
            if any(module == prefix or module.startswith(prefix + ".") for prefix in forbidden)
        )
        if found:
            violations[str(file.relative_to(ROOT))] = found
    return violations


def test_domain_does_not_import_agno_api_worker_or_agent_runtime() -> None:
    violations = _violations(
        "domain",
        ("agno", "app.api", "app.worker", "app.agent_runtime"),
    )
    assert not violations, violations


def test_api_does_not_import_agno_or_agent_runtime() -> None:
    violations = _violations("api", ("agno", "app.agent_runtime"), skip_debug=True)
    assert not violations, violations


def _run_import_probe(script: str) -> str:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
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


def test_importing_domain_loads_no_forbidden_modules() -> None:
    out = _run_import_probe(
        """
import sys
import app.domain
forbidden = ("agno", "app.api", "app.worker", "app.agent_runtime")
loaded = [m for m in sys.modules if any(m == f or m.startswith(f + ".") for f in forbidden)]
assert not loaded, loaded
print("ok")
"""
    )
    assert out == "ok"


def test_importing_api_and_app_loads_no_agno_or_agent_runtime() -> None:
    out = _run_import_probe(
        """
import sys
import app.api.health
import app.main
forbidden = ("agno", "app.agent_runtime")
loaded = [m for m in sys.modules if any(m == f or m.startswith(f + ".") for f in forbidden)]
assert not loaded, loaded
print("ok")
"""
    )
    assert out == "ok"


def test_agent_runtime_is_an_empty_skeleton_for_now() -> None:
    out = _run_import_probe(
        """
import sys
import app.agent_runtime
loaded = [m for m in sys.modules if m == "agno" or m.startswith("agno.")]
assert not loaded, loaded
print("ok")
"""
    )
    assert out == "ok"
