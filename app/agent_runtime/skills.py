"""Skill snapshots, hashing, binding lookup and the SafeSkills wrapper."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.materialize import cleanup_skills, materialize_skills

__all__ = [
    "SafeSkills",
    "build_safe_skills",
    "cleanup_skills",
    "load_agent_skill_snapshots",
    "materialize_skills",
    "skills_hash",
]


def _skills_base_class() -> type:
    from agno.skills import Skills

    return Skills


# Local import guard: agno is only imported when submodules are used.
try:  # pragma: no cover - exercised by runtime tests
    from agno.skills import Skills as _SkillsBase
except Exception:  # pragma: no cover - agno missing or import failure
    _SkillsBase = object  # type: ignore[assignment,misc]


class SafeSkills(_SkillsBase):  # type: ignore[misc,valid-type]
    """Agno Skills subclass that makes script execution impossible."""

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
                    "error": "script execution disabled: skill scripts are omitted",
                    "skill_name": skill_name,
                    "script_path": script_path,
                },
                ensure_ascii=False,
            )
        return super()._get_skill_script(  # type: ignore[misc]
            skill_name=skill_name,
            script_path=script_path,
            execute=False,
            args=args,
            timeout=timeout,
        )


def build_safe_skills(root: str | Path) -> Any:
    """Create ``SafeSkills`` backed by a materialized run-level directory."""
    from agno.skills import LocalSkills

    loader = LocalSkills(str(root), validate=True)
    return SafeSkills([loader])


def skills_hash(snapshots: Sequence[Mapping[str, Any]]) -> str:
    """Stable hash over bound skill slug+file digests (cache key component)."""
    digest = hashlib.sha256()
    for snapshot in sorted(snapshots, key=lambda item: str(item.get("slug", ""))):
        digest.update(str(snapshot.get("slug", "")).encode("utf-8"))
        files = snapshot.get("files") or {}
        if isinstance(files, Mapping):
            for path in sorted(str(key) for key in files):
                content = files[path]
                digest.update(b"\0")
                digest.update(path.encode("utf-8"))
                digest.update(b"\0")
                digest.update(
                    hashlib.sha256(str(content).encode("utf-8")).digest()
                )
        digest.update(b"\n")
    return digest.hexdigest()


def load_agent_skill_snapshots(
    session: Session,
    *,
    agent_definition_id: Any,
    owner_token_hash: str | None,
) -> tuple[list[dict[str, Any]], str]:
    """Load only skills bound to this agent *and* owned by this owner."""
    from app.domain.models import AgentSkillBinding, OwnerSkill, SkillFile

    if owner_token_hash is None:
        return [], skills_hash([])
    rows = list(
        session.scalars(
            select(OwnerSkill)
            .join(
                AgentSkillBinding,
                AgentSkillBinding.owner_skill_id == OwnerSkill.id,
            )
            .where(
                AgentSkillBinding.agent_definition_id == agent_definition_id,
                OwnerSkill.owner_token_hash == owner_token_hash,
            )
            .order_by(OwnerSkill.slug)
        ).all()
    )
    snapshots: list[dict[str, Any]] = []
    for owner_skill in rows:
        files = list(
            session.scalars(
                select(SkillFile)
                .where(SkillFile.owner_skill_id == owner_skill.id)
                .order_by(SkillFile.path)
            ).all()
        )
        snapshots.append(
            {
                "slug": owner_skill.slug,
                "name": owner_skill.name,
                "description": owner_skill.description,
                "files": {skill_file.path: skill_file.content for skill_file in files},
            }
        )
    return snapshots, skills_hash(snapshots)
