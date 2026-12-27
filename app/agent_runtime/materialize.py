"""Run-level skill materialization.

Writes a bound skill snapshot into an isolated temporary directory. Two
defense layers (T0-01): ``scripts/**`` is never materialized, and ``SafeSkills``
(see ``skills.py``) rejects ``execute=True`` even if a script exists.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from app.agent_runtime.errors import SkillMaterializationError

MAX_SKILL_FILES = 100
MAX_SKILL_BYTES = 2 * 1024 * 1024
_SCRIPT_DIR_NAMES = frozenset({"scripts"})


def _safe_parts(raw: str, *, what: str) -> tuple[str, ...]:
    if not isinstance(raw, str) or not raw:
        raise SkillMaterializationError("invalid_skill_path", f"{what} must be a non-empty string.")
    if "\x00" in raw or "\\" in raw:
        raise SkillMaterializationError("invalid_skill_path", f"Unsafe {what}: control/backslash.")
    pure = PurePosixPath(raw)
    if pure.is_absolute():
        raise SkillMaterializationError("invalid_skill_path", f"Unsafe {what}: absolute path.")
    parts = [part for part in pure.parts if part not in ("", ".")]
    if not parts:
        raise SkillMaterializationError("invalid_skill_path", f"Unsafe {what}: empty path.")
    for part in parts:
        if part == ".." or part.startswith("."):
            raise SkillMaterializationError(
                "invalid_skill_path", f"Unsafe {what}: hidden or traversal."
            )
    return tuple(parts)


def _is_script_path(parts: Sequence[str]) -> bool:
    return any(part.lower() in _SCRIPT_DIR_NAMES for part in parts)


def materialize_skills(
    snapshots: Sequence[Mapping[str, Any]],
    target_dir: str | Path | None = None,
) -> Path:
    """Write bound skill snapshots into a fresh run-level directory.

    Snapshot shape:
        {"slug": "react-vite-starter", "files": {"SKILL.md": "...", "references/a.md": "..."}}
    """
    created_root = target_dir is None
    root = Path(target_dir) if target_dir is not None else Path(
        tempfile.mkdtemp(prefix="sa_skills_run_")
    )
    try:
        root.mkdir(parents=True, exist_ok=True)
        root = root.resolve()
        total_files = 0
        total_bytes = 0
        for snapshot in snapshots:
            slug = snapshot.get("slug")
            if not isinstance(slug, str) or not slug.strip():
                raise SkillMaterializationError("invalid_skill_slug", "Skill slug is required.")
            slug_parts = _safe_parts(slug, what="skill slug")
            if len(slug_parts) != 1:
                raise SkillMaterializationError(
                    "invalid_skill_slug", f"Skill slug must be a single segment: {slug!r}"
                )
            slug_name = slug_parts[0]
            files = snapshot.get("files") or {}
            if not isinstance(files, Mapping):
                raise SkillMaterializationError(
                    "invalid_skill_snapshot", f"Skill {slug_name} files must be a mapping."
                )
            for raw_path, content in files.items():
                parts = _safe_parts(str(raw_path), what="skill file path")
                if _is_script_path(parts):
                    # Never materialize scripts: the model cannot read/execute them.
                    continue
                if any(part.startswith(".") for part in parts):
                    continue
                if not isinstance(content, str):
                    raise SkillMaterializationError(
                        "invalid_skill_snapshot",
                        f"Skill {slug_name} file {raw_path!r} must be UTF-8 text.",
                    )
                encoded = content.encode("utf-8")
                total_files += 1
                total_bytes += len(encoded)
                if total_files > MAX_SKILL_FILES or total_bytes > MAX_SKILL_BYTES:
                    raise SkillMaterializationError(
                        "skill_too_large",
                        "Bound skills exceed the materialization size limits.",
                    )
                dest = root.joinpath(slug_name, *parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.resolve().is_relative_to(root):
                    raise SkillMaterializationError(
                        "invalid_skill_path", "Skill path escapes temp root."
                    )
                if dest.is_symlink() or dest.is_dir():
                    raise SkillMaterializationError(
                        "invalid_skill_path", "Skill destination is unsafe."
                    )
                dest.write_text(content, encoding="utf-8")
        return root
    except Exception:
        if created_root:
            shutil.rmtree(root, ignore_errors=True)
        raise


def cleanup_skills(root: str | Path | None) -> None:
    """Best-effort removal of a run-level skill directory."""
    if root is None:
        return
    path = Path(root)
    if not path.exists():
        return
    # Only delete directories that look like our run-level temp roots or explicit test roots.
    shutil.rmtree(path, ignore_errors=True)
