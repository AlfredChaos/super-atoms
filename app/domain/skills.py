"""Built-in skills discovery and owner snapshot installation (ADR-0012, ADR-0016).

Built-in skills live under ``skills/builtin/<slug>/SKILL.md`` (plus optional
``references/``/``scripts/`` text files). They are snapshotted into
``owner_skills``/``skill_files`` on bootstrap. The directory may be empty.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import OwnerSkill, SkillCatalog, SkillFile

ROOT = Path(__file__).resolve().parents[2]
BUILTIN_SKILLS_ROOT = ROOT / "skills" / "builtin"
MAX_SKILL_FILES = 100
MAX_SKILL_BYTES = 2 * 1024 * 1024
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


@dataclass(frozen=True)
class BuiltinSkill:
    slug: str
    name: str
    description: str
    license: str | None
    files: tuple[tuple[str, str, str, int], ...]  # path, content, sha256, bytes
    content_sha256: str
    total_bytes: int


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        key, _, raw_value = line.partition(":")
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key.strip():
            meta[key.strip().lower()] = value
    return meta, text[match.end() :]


def _read_builtin_skill(skill_dir: Path) -> BuiltinSkill | None:
    skill_md = skill_dir / "SKILL.md"
    if not skill_dir.is_dir() or not skill_md.is_file():
        return None
    try:
        root = skill_dir.resolve()
    except OSError:
        return None

    files: list[tuple[str, str, str, int]] = []
    total_bytes = 0
    for candidate in sorted(skill_dir.rglob("*")):
        if not candidate.is_file():
            continue
        if any(part.startswith(".") for part in candidate.relative_to(skill_dir).parts):
            continue
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if not resolved.is_relative_to(root):
            continue
        try:
            content = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        raw = content.encode("utf-8")
        if len(files) >= MAX_SKILL_FILES or total_bytes + len(raw) > MAX_SKILL_BYTES:
            raise ValueError(f"builtin skill {skill_dir.name} exceeds size limits")
        rel_path = candidate.relative_to(skill_dir).as_posix()
        files.append((rel_path, content, hashlib.sha256(raw).hexdigest(), len(raw)))
        total_bytes += len(raw)

    if not files:
        return None
    skill_md_text = next((content for path, content, _, _ in files if path == "SKILL.md"), "")
    meta, _ = _parse_frontmatter(skill_md_text)
    slug = skill_dir.name.strip()
    name = meta.get("name") or slug.replace("-", " ").title()
    description = meta.get("description") or ""
    overall = hashlib.sha256(
        "\n".join(f"{path}\0{digest}" for path, _, digest, _ in files).encode("utf-8")
    ).hexdigest()
    return BuiltinSkill(
        slug=slug,
        name=name,
        description=description,
        license=meta.get("license"),
        files=tuple(files),
        content_sha256=overall,
        total_bytes=total_bytes,
    )


def discover_builtin_skills(root: Path | None = None) -> list[BuiltinSkill]:
    base = Path(root) if root is not None else BUILTIN_SKILLS_ROOT
    if not base.is_dir():
        return []
    found: list[BuiltinSkill] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        skill = _read_builtin_skill(child)
        if skill is not None:
            found.append(skill)
    return found


def _catalog_id(slug: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", slug.lower()).strip("_")
    return f"sk_builtin_{normalized}"


def upsert_builtin_catalog(session: Session, skills: list[BuiltinSkill]) -> dict[str, str]:
    """Ensure every built-in skill has a ``skill_catalog`` row; return slug -> id."""
    mapping: dict[str, str] = {}
    for skill in skills:
        catalog = session.scalar(select(SkillCatalog).where(SkillCatalog.slug == skill.slug))
        if catalog is None:
            catalog = SkillCatalog(
                id=_catalog_id(skill.slug),
                slug=skill.slug,
                name=skill.name,
                description=skill.description,
                category="general",
                source_type="official",
                repo_url=None,
                path=f"skills/builtin/{skill.slug}",
                ref="builtin",
                license=skill.license,
                verified=True,
            )
            session.add(catalog)
            session.flush()
        else:
            catalog.name = skill.name
            catalog.description = skill.description
            catalog.path = f"skills/builtin/{skill.slug}"
            catalog.verified = True
        mapping[skill.slug] = catalog.id
    return mapping


def install_builtin_skills(
    session: Session, owner_token_hash: str, root: Path | None = None
) -> int:
    """Install all built-in skill snapshots for an owner; idempotent."""
    skills = discover_builtin_skills(root)
    if not skills:
        return 0
    catalog_ids = upsert_builtin_catalog(session, skills)
    existing = set(
        session.scalars(
            select(OwnerSkill.slug).where(OwnerSkill.owner_token_hash == owner_token_hash)
        ).all()
    )
    installed = 0
    for skill in skills:
        if skill.slug in existing:
            continue
        owner_skill = OwnerSkill(
            owner_token_hash=owner_token_hash,
            catalog_id=catalog_ids.get(skill.slug),
            slug=skill.slug,
            name=skill.name,
            description=skill.description,
            source_type="builtin",
            source={
                "type": "builtin",
                "repo_url": None,
                "path": f"skills/builtin/{skill.slug}",
                "ref": "builtin",
                "commit": skill.content_sha256,
            },
            content_sha256=skill.content_sha256,
            license=skill.license,
            file_count=len(skill.files),
            total_bytes=skill.total_bytes,
        )
        session.add(owner_skill)
        session.flush()
        for path, content, digest, size in skill.files:
            session.add(
                SkillFile(
                    owner_skill_id=owner_skill.id,
                    path=path,
                    content=content,
                    sha256=digest,
                    bytes=size,
                )
            )
        installed += 1
    session.flush()
    return installed
