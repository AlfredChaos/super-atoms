"""Run-level skill materialization + safe Skills wrapper.

Security finding (T0-01): Agno 3.3.6 `Skills.get_tools()` exposes
`get_skill_script(..., execute=True)` which calls `subprocess.run` in
`agno/skills/utils.py:run_script`. Remote skills must never execute scripts.

Two layers of defense:
1. `materialize_skills` never writes `scripts/` from the DB snapshot.
2. `SafeSkills` rejects `execute=True` even if a script file is present.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from agno.skills import LocalSkills, Skills


class SafeSkills(Skills):
    """Skills subclass that makes script execution impossible."""

    def _get_skill_script(
        self,
        skill_name: str,
        script_path: str | None = None,
        execute: bool = False,
        args: list[str] | None = None,
        timeout: int = 30,
    ) -> str:
        if execute:
            return json.dumps(
                {
                    "error": "script execution disabled by spike policy (remote scripts are read-only/omitted)",
                    "skill_name": skill_name,
                    "script_path": script_path,
                },
                ensure_ascii=False,
            )
        return super()._get_skill_script(
            skill_name=skill_name,
            script_path=script_path,
            execute=False,
            args=args,
            timeout=timeout,
        )


def _safe_relative(path: str) -> PurePosixPath:
    rel = PurePosixPath(path)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise ValueError(f"unsafe skill file path: {path!r}")
    return rel


def materialize_skills(snapshots: list[dict[str, Any]], target_dir: str | Path | None = None) -> Path:
    """Write skills from a DB-shaped snapshot into a run-level temp directory.

    Snapshot shape:
        {"slug": "react-vite-starter", "files": {"SKILL.md": "...", "references/a.md": "...", "scripts/x.sh": "..."}}

    `scripts/*` entries are deliberately dropped and never written to disk.
    """
    root = Path(target_dir) if target_dir else Path(tempfile.mkdtemp(prefix="sa_skills_run_"))
    root.mkdir(parents=True, exist_ok=True)
    for snap in snapshots:
        slug = _safe_relative(snap["slug"])
        if len(slug.parts) != 1:
            raise ValueError(f"invalid skill slug: {snap['slug']!r}")
        skill_dir = root / slug.name
        skill_dir.mkdir(parents=True, exist_ok=True)
        for rel_path, content in snap.get("files", {}).items():
            rel = _safe_relative(rel_path)
            if rel.parts[0] == "scripts":
                continue  # never materialize remote scripts
            dest = skill_dir.joinpath(*rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
    return root


def cleanup_skills(root: Path) -> None:
    shutil.rmtree(root, ignore_errors=True)


def load_snapshot_from_dir(skill_dir: Path) -> dict[str, Any]:
    """Read a fixture skill directory into the snapshot shape stored in DB."""
    files: dict[str, str] = {}
    for p in sorted(skill_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(skill_dir).as_posix()
            files[rel] = p.read_text(encoding="utf-8")
    return {"slug": skill_dir.name, "files": files}


def build_safe_skills(root: Path) -> SafeSkills:
    return SafeSkills([LocalSkills(str(root), validate=True)])
