"""Built-in skills discovery and owner snapshot installation (ADR-0012, ADR-0016).

Built-in skills live under ``skills/builtin/<slug>/SKILL.md`` (plus optional
``references/``/``scripts/`` text files). They are snapshotted into
``owner_skills``/``skill_files`` on bootstrap. The directory may be empty.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from sqlalchemy import case, delete, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event, now_utc
from app.domain.models import (
    AgentDefinition,
    AgentSkillBinding,
    OwnerSkill,
    SkillCatalog,
    SkillFile,
)
from app.domain.serialize import iso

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
    category: str = "general"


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
        category=(meta.get("category") or "general").strip() or "general",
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
                category=skill.category,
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
            catalog.category = skill.category
            catalog.path = f"skills/builtin/{skill.slug}"
            catalog.verified = True
        mapping[skill.slug] = catalog.id
    return mapping


def _insert_builtin_snapshot(
    session: Session,
    owner_token_hash: str,
    catalog_id: str | None,
    skill: BuiltinSkill,
) -> OwnerSkill:
    now = now_utc()
    owner_skill = OwnerSkill(
        owner_token_hash=owner_token_hash,
        catalog_id=catalog_id,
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
        installed_at=now,
        updated_at=now,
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
    session.flush()
    return owner_skill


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
        _insert_builtin_snapshot(
            session, owner_token_hash, catalog_ids.get(skill.slug), skill
        )
        installed += 1
    session.flush()
    return installed


# ---------------------------------------------------------------------------
# Skill catalog, remote snapshot installation and owner skill APIs (W2-05)
# ---------------------------------------------------------------------------

CATALOG_ID_PREFIX = "sk_"
MAX_SKILL_DIRS = ("references", "scripts")
_COMMIT_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_GITHUB_PART_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_SECRET_PARAM_KEYS = frozenset(
    {"api_key", "apikey", "api-key", "authorization", "secret", "password"}
)
_MAX_JSON_BYTES = 2 * 1024 * 1024
_FETCH_TIMEOUT_SECONDS = 10.0

# Upstream probe 2026-12-28: every path below exists in anthropics/skills at this
# commit (raw SKILL.md HTTP 200). Seeds pin the commit instead of a branch so
# installs cannot drift. Per-skill LICENSE.txt is Apache-2.0; doc-coauthoring
# ships no license file, so its license falls back to None.
PINNED_SEED_COMMIT = "719bc4d770751e89b8937629f83a2f87bcdef070"
_SEED_REPO_URL = "https://github.com/anthropics/skills"

# Market seeds only carry GitHub links; no skill body is stored in skill_catalog.
OFFICIAL_CATALOG_SEEDS: tuple[dict[str, Any], ...] = (
    {
        "id": "sk_official_webapp_testing",
        "slug": "webapp-testing",
        "name": "Webapp Testing",
        "description": (
            "用 Playwright 验证本地 Web 应用功能、截图与浏览器日志 "
            "(来源: 官方技能库 anthropics/skills)"
        ),
        "category": "ops",
        "source_type": "official",
        "repo_url": _SEED_REPO_URL,
        "path": "skills/webapp-testing",
        "ref": PINNED_SEED_COMMIT,
        "license": "Apache-2.0",
        "verified": True,
    },
    {
        "id": "sk_official_skill_creator",
        "slug": "skill-creator",
        "name": "Skill Creator",
        "description": (
            "创建、迭代与评估 Agent Skills 的工作流 "
            "(来源: 官方技能库 anthropics/skills)"
        ),
        "category": "general",
        "source_type": "official",
        "repo_url": _SEED_REPO_URL,
        "path": "skills/skill-creator",
        "ref": PINNED_SEED_COMMIT,
        "license": "Apache-2.0",
        "verified": True,
    },
)

COMMUNITY_SKILL_SEEDS: tuple[dict[str, Any], ...] = (
    {
        "id": "sk_community_frontend_design",
        "slug": "frontend-design-review",
        "name": "Frontend Design Review",
        "description": (
            "前端视觉方向、排版与交互设计指导 "
            "(来源: GitHub anthropics/skills)"
        ),
        "category": "design",
        "source_type": "community",
        "repo_url": _SEED_REPO_URL,
        "path": "skills/frontend-design",
        "ref": PINNED_SEED_COMMIT,
        "license": "Apache-2.0",
        "verified": True,
    },
    {
        "id": "sk_community_doc_coauthoring",
        "slug": "doc-coauthoring",
        "name": "Doc Co-Authoring",
        "description": (
            "结构化协作文档撰写与读者验证流程 "
            "(来源: GitHub anthropics/skills)"
        ),
        "category": "research",
        "source_type": "community",
        "repo_url": _SEED_REPO_URL,
        "path": "skills/doc-coauthoring",
        "ref": PINNED_SEED_COMMIT,
        "license": None,
        "verified": True,
    },
)


@dataclass(frozen=True)
class FetchedSkill:
    commit: str
    files: dict[str, str]
    license: str | None = None


def _skill_invalid(message: str, **details: Any) -> AppError:
    return AppError("invalid_skill", message, status_code=422, details=details or None)


def _skill_fetch_failed(message: str, **details: Any) -> AppError:
    return AppError(
        "skill_fetch_failed", message, status_code=502, details=details or None
    )


def _skill_too_large(message: str, **details: Any) -> AppError:
    return AppError(
        "skill_too_large", message, status_code=413, details=details or None
    )


def _header_value(headers: Any, name: str) -> str | None:
    if headers is None or not hasattr(headers, "get"):
        return None
    value = headers.get(name)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _github_http_error(exc: HTTPError) -> AppError:
    """Map GitHub HTTP failures to readable 502 errors without exposing secrets."""
    status = int(getattr(exc, "code", 0) or 0)
    headers = getattr(exc, "headers", None) or getattr(exc, "hdrs", None)
    remaining = _header_value(headers, "X-RateLimit-Remaining")
    retry_after = _header_value(headers, "Retry-After")
    reset = _header_value(headers, "X-RateLimit-Reset")
    body = ""
    try:
        raw = exc.read(2048)
        if isinstance(raw, bytes):
            body = raw.decode("utf-8", "replace")
    except Exception:
        body = ""
    if status == 429 or (
        status == 403 and (remaining == "0" or "rate limit" in body.lower())
    ):
        details: dict[str, Any] = {"reason": "rate_limited", "http_status": status}
        if retry_after:
            details["retry_after"] = retry_after
        if reset:
            details["reset_at"] = reset
        if retry_after:
            message = (
                f"GitHub API rate limit exceeded; retry after {retry_after}s "
                "or set GITHUB_TOKEN"
            )
        else:
            message = "GitHub API rate limit exceeded; set GITHUB_TOKEN or retry later"
        return _skill_fetch_failed(message, **details)
    if status == 404:
        return _skill_fetch_failed(
            "Skill path not found on GitHub (HTTP 404); check repo_url, path and ref",
            reason="not_found",
            http_status=status,
        )
    if status == 401:
        return _skill_fetch_failed(
            "GitHub authentication failed (HTTP 401); check GITHUB_TOKEN",
            reason="unauthorized",
            http_status=status,
        )
    return _skill_fetch_failed(
        f"GitHub request failed (HTTP {status})",
        reason="http_error",
        http_status=status,
    )


def seed_skill_catalog(session: Session) -> None:
    """Idempotently seed built-in + community catalog entries (links only)."""
    builtin = discover_builtin_skills()
    if builtin:
        upsert_builtin_catalog(session, builtin)
    for seed in (*OFFICIAL_CATALOG_SEEDS, *COMMUNITY_SKILL_SEEDS):
        existing = session.get(SkillCatalog, seed["id"])
        if existing is None:
            existing = session.scalar(
                select(SkillCatalog).where(SkillCatalog.slug == seed["slug"])
            )
        if existing is None:
            session.add(
                SkillCatalog(
                    id=seed["id"],
                    slug=seed["slug"],
                    name=seed["name"],
                    description=seed["description"],
                    category=seed["category"],
                    icon=seed.get("icon"),
                    source_type=seed["source_type"],
                    repo_url=seed["repo_url"],
                    path=seed["path"],
                    ref=seed["ref"],
                    license=seed["license"],
                    verified=bool(seed.get("verified", False)),
                )
            )
            continue
        # Realign rows seeded before paths/refs were corrected.
        existing.name = seed["name"]
        existing.description = seed["description"]
        existing.category = seed["category"]
        existing.icon = seed.get("icon")
        existing.source_type = seed["source_type"]
        existing.repo_url = seed["repo_url"]
        existing.path = seed["path"]
        existing.ref = seed["ref"]
        existing.license = seed["license"]
        existing.verified = bool(seed.get("verified", False))
    session.flush()


def _get_catalog_or_404(session: Session, skill_id: str) -> SkillCatalog:
    row = session.get(SkillCatalog, skill_id)
    if row is None:
        raise AppError("skill_not_found", "Skill not found", status_code=404)
    return row


def _installed_owner_skills(
    session: Session, owner_token_hash: str, catalog_rows: list[SkillCatalog]
) -> tuple[dict[str, OwnerSkill], dict[str, OwnerSkill]]:
    if not catalog_rows:
        return {}, {}
    catalog_ids = [row.id for row in catalog_rows]
    slugs = [row.slug for row in catalog_rows]
    owners = list(
        session.scalars(
            select(OwnerSkill).where(
                OwnerSkill.owner_token_hash == owner_token_hash,
                or_(OwnerSkill.catalog_id.in_(catalog_ids), OwnerSkill.slug.in_(slugs)),
            )
        ).all()
    )
    by_catalog = {row.catalog_id: row for row in owners if row.catalog_id}
    by_slug = {row.slug: row for row in owners}
    return by_catalog, by_slug


def _catalog_item_dict(
    catalog: SkillCatalog,
    by_catalog: Mapping[str, OwnerSkill],
    by_slug: Mapping[str, OwnerSkill],
) -> dict[str, Any]:
    installed = by_catalog.get(catalog.id) or by_slug.get(catalog.slug)
    return {
        "id": catalog.id,
        "slug": catalog.slug,
        "name": catalog.name,
        "description": catalog.description,
        "category": catalog.category,
        "icon": catalog.icon,
        "source_type": catalog.source_type,
        "repo_url": catalog.repo_url,
        "path": catalog.path,
        "ref": catalog.ref,
        "license": catalog.license,
        "verified": bool(catalog.verified),
        "installed": installed is not None,
        "installed_skill_id": str(installed.id) if installed is not None else None,
    }


def list_catalog_items(
    session: Session,
    owner_token_hash: str,
    *,
    category: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], bool]:
    seed_skill_catalog(session)
    query = select(SkillCatalog)
    if category:
        query = query.where(SkillCatalog.category == category)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        query = query.where(
            or_(
                SkillCatalog.name.ilike(needle),
                SkillCatalog.description.ilike(needle),
                SkillCatalog.slug.ilike(needle),
            )
        )
    rows = list(
        session.scalars(
            query.order_by(
                case((SkillCatalog.source_type == "official", 0), else_=1),
                SkillCatalog.slug.asc(),
                SkillCatalog.id.asc(),
            )
            .offset(offset)
            .limit(limit + 1)
        ).all()
    )
    has_more = len(rows) > limit
    page = rows[:limit]
    by_catalog, by_slug = _installed_owner_skills(session, owner_token_hash, page)
    return [_catalog_item_dict(row, by_catalog, by_slug) for row in page], has_more


def get_catalog_detail(
    session: Session, owner_token_hash: str, skill_id: str
) -> dict[str, Any]:
    seed_skill_catalog(session)
    catalog = _get_catalog_or_404(session, skill_id)
    by_catalog, by_slug = _installed_owner_skills(session, owner_token_hash, [catalog])
    item = _catalog_item_dict(catalog, by_catalog, by_slug)
    installed = by_catalog.get(catalog.id) or by_slug.get(catalog.slug)
    files_preview: list[dict[str, Any]] = []
    if installed is not None:
        files = list(
            session.scalars(
                select(SkillFile)
                .where(SkillFile.owner_skill_id == installed.id)
                .order_by(SkillFile.path.asc())
            ).all()
        )
        files_preview = [
            {"path": row.path, "bytes": row.bytes, "sha256": row.sha256}
            for row in files
        ]
    item["files_preview"] = files_preview
    return item


def _unsafe_path_part(part: str) -> bool:
    return (
        not part
        or part in (".", "..")
        or part.startswith(".")
        or any(ord(char) < 32 or char in "\\\x00" for char in part)
    )


def _normalize_skill_file_path(raw: Any) -> str:
    if not isinstance(raw, str) or not raw:
        raise _skill_invalid("Skill file path must be a non-empty string")
    if "\x00" in raw or "\\" in raw or raw.startswith("/"):
        raise _skill_invalid("Unsafe skill file path")
    pure = PurePosixPath(raw)
    parts = pure.parts
    if not parts:
        raise _skill_invalid("Unsafe skill file path")
    for part in parts:
        if _unsafe_path_part(part):
            raise _skill_invalid("Unsafe skill file path")
    normalized = "/".join(parts)
    if normalized == "SKILL.md":
        return normalized
    if any(normalized.startswith(f"{directory}/") for directory in MAX_SKILL_DIRS):
        if len(parts) < 2:
            raise _skill_invalid("Unsafe skill file path")
        return normalized
    raise _skill_invalid("Skill install only accepts SKILL.md, references/ and scripts/ files")


def _normalize_skill_dir_path(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise _skill_invalid("Catalog skill path is required")
    trimmed = raw.strip().strip("/")
    if not trimmed or "\x00" in trimmed or "\\" in trimmed:
        raise _skill_invalid("Unsafe catalog skill path")
    parts = trimmed.split("/")
    for part in parts:
        if _unsafe_path_part(part):
            raise _skill_invalid("Unsafe catalog skill path")
    return "/".join(parts)


def _parse_remote_frontmatter(text: str) -> tuple[str, str]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise _skill_invalid("SKILL.md must start with YAML frontmatter")
    meta, _body = _parse_frontmatter(text)
    name = (meta.get("name") or "").strip()
    description = (meta.get("description") or "").strip()
    if not name or len(name) > 64 or not _SKILL_NAME_RE.fullmatch(name):
        raise _skill_invalid(
            "SKILL.md frontmatter name must be lowercase letters, digits and hyphens (<=64)"
        )
    if not description or len(description) > 1024:
        raise _skill_invalid(
            "SKILL.md frontmatter description must be 1-1024 characters"
        )
    return name, description


def validate_fetched_skill(catalog: SkillCatalog, fetched: Any) -> dict[str, Any]:
    if not isinstance(fetched, FetchedSkill):
        files = getattr(fetched, "files", None)
        commit = getattr(fetched, "commit", None)
        license_value = getattr(fetched, "license", None)
    else:
        files = fetched.files
        commit = fetched.commit
        license_value = fetched.license
    if not isinstance(commit, str) or not _COMMIT_RE.fullmatch(commit):
        raise _skill_fetch_failed("Skill fetch did not resolve a valid commit SHA")
    if not isinstance(files, Mapping):
        raise _skill_invalid("Fetched skill files must be a mapping")
    if not files:
        raise _skill_invalid("SKILL.md is required")
    if len(files) > MAX_SKILL_FILES:
        raise _skill_too_large(
            f"Skill exceeds {MAX_SKILL_FILES} files", max_files=MAX_SKILL_FILES
        )

    normalized: dict[str, str] = {}
    total_bytes = 0
    for raw_path, content in files.items():
        path = _normalize_skill_file_path(str(raw_path))
        if path in normalized:
            raise _skill_invalid("Duplicate skill file path")
        if not isinstance(content, str):
            raise _skill_invalid("Skill files must be UTF-8 text")
        if "\x00" in content:
            raise _skill_invalid("Skill files must be UTF-8 text (binary rejected)")
        encoded_len = len(content.encode("utf-8"))
        total_bytes += encoded_len
        if total_bytes > MAX_SKILL_BYTES:
            raise _skill_too_large(
                "Skill exceeds the 2MB text limit", max_bytes=MAX_SKILL_BYTES
            )
        normalized[path] = content

    if "SKILL.md" not in normalized:
        raise _skill_invalid("SKILL.md is required")
    _frontmatter_name, description = _parse_remote_frontmatter(normalized["SKILL.md"])

    ordered = sorted(normalized.items())
    entries: list[tuple[str, str, str, int]] = []
    digest_parts: list[str] = []
    for path, content in ordered:
        raw = content.encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        entries.append((path, content, digest, len(raw)))
        digest_parts.append(f"{path}\0{digest}")
    overall = hashlib.sha256("\n".join(digest_parts).encode("utf-8")).hexdigest()
    return {
        "commit": commit,
        "files": entries,
        "description": description,
        "content_sha256": overall,
        "total_bytes": total_bytes,
        "license": license_value or catalog.license,
    }


def _parse_github_repo(repo_url: Any) -> tuple[str, str]:
    if not isinstance(repo_url, str) or not repo_url.strip():
        raise _skill_invalid("Catalog skill has no GitHub repository URL")
    parsed = urlsplit(repo_url.strip())
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in {
        "github.com",
        "www.github.com",
    }:
        raise _skill_invalid("Catalog repo_url must be a GitHub repository URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise _skill_invalid("Catalog repo_url must be a plain GitHub repository URL")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2:
        raise _skill_invalid("Catalog repo_url must point at a repository root")
    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not _GITHUB_PART_RE.fullmatch(owner) or not _GITHUB_PART_RE.fullmatch(repo):
        raise _skill_invalid("Catalog repo_url has an invalid repository name")
    return owner, repo


class GitHubSkillFetcher:
    """Fetch only one skill subdirectory from GitHub, pinned to a commit SHA.

    The production path uses GitHub's contents API (subtree listings only) and
    raw file URLs; tests inject ``get_json``/``get_text`` to avoid the network.
    """

    API_BASE = "https://api.github.com"
    RAW_BASE = "https://raw.githubusercontent.com"

    def __init__(
        self,
        *,
        get_json: Callable[[str], Any] | None = None,
        get_text: Callable[[str, int], str] | None = None,
        timeout: float = _FETCH_TIMEOUT_SECONDS,
        token: str | None = None,
    ) -> None:
        self._get_json = get_json or self._default_get_json
        self._get_text = get_text or self._default_get_text
        self.timeout = timeout
        if token is None:
            token = os.environ.get("GITHUB_TOKEN", "")
        self._token = token.strip() or None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "super-atoms",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _default_get_json(self, url: str) -> Any:
        request = Request(url, headers=self._headers())
        with urlopen(request, timeout=self.timeout) as response:
            raw = response.read(_MAX_JSON_BYTES + 1)
        if len(raw) > _MAX_JSON_BYTES:
            raise _skill_fetch_failed("GitHub response exceeds the size limit")
        return json.loads(raw.decode("utf-8"))

    def _default_get_text(self, url: str, max_bytes: int) -> str:
        request = Request(url, headers=self._headers())
        with urlopen(request, timeout=self.timeout) as response:
            raw = response.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise _skill_too_large(
                "Skill exceeds the 2MB text limit", max_bytes=MAX_SKILL_BYTES
            )
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _skill_invalid("Skill files must be UTF-8 text (binary rejected)") from exc

    def _resolve_commit(self, owner: str, repo: str, ref: str) -> str:
        normalized = ref.strip()
        # A pinned full SHA needs no API round-trip (saves rate-limit budget).
        if _COMMIT_RE.fullmatch(normalized) and len(normalized) in {40, 64}:
            return normalized
        url = (
            f"{self.API_BASE}/repos/{owner}/{repo}/commits/"
            f"{quote(ref, safe='')}"
        )
        data = self._get_json(url)
        sha = data.get("sha") if isinstance(data, dict) else None
        if not isinstance(sha, str) or not _COMMIT_RE.fullmatch(sha):
            raise _skill_fetch_failed("Skill fetch did not resolve a valid commit SHA")
        return sha

    def _fetch_license(self, owner: str, repo: str, commit: str) -> str | None:
        try:
            data = self._get_json(f"{self.API_BASE}/repos/{owner}/{repo}")
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        license_info = data.get("license")
        if not isinstance(license_info, dict):
            return None
        value = license_info.get("spdx_id") or license_info.get("name")
        if not isinstance(value, str) or not value.strip() or value == "NOASSERTION":
            return None
        return value.strip()

    def fetch(self, catalog: SkillCatalog) -> FetchedSkill:
        owner, repo = _parse_github_repo(catalog.repo_url)
        base_path = _normalize_skill_dir_path(catalog.path)
        ref = (catalog.ref or "main").strip() or "main"
        files: dict[str, str] = {}
        total_bytes = [0]

        def walk(full_path: str, rel_prefix: str) -> None:
            encoded = quote(full_path, safe="/")
            url = (
                f"{self.API_BASE}/repos/{owner}/{repo}/contents/{encoded}"
                f"?ref={quote(commit, safe='')}"
            )
            entries = self._get_json(url)
            if not isinstance(entries, list):
                raise _skill_invalid("Catalog skill path must be a directory")
            for entry in entries:
                if not isinstance(entry, dict):
                    raise _skill_invalid("Invalid GitHub contents entry")
                raw_name = entry.get("name")
                if (
                    not isinstance(raw_name, str)
                    or "/" in raw_name
                    or _unsafe_path_part(raw_name)
                ):
                    raise _skill_invalid("Unsafe skill file path")
                entry_type = entry.get("type")
                rel_path = f"{rel_prefix}/{raw_name}" if rel_prefix else raw_name
                if entry_type == "dir":
                    if rel_prefix:
                        if any(
                            part in MAX_SKILL_DIRS for part in rel_prefix.split("/")
                        ):
                            walk(f"{full_path}/{raw_name}", rel_path)
                    elif raw_name in MAX_SKILL_DIRS:
                        walk(f"{full_path}/{raw_name}", rel_path)
                    continue
                if entry_type != "file":
                    continue
                if not (
                    rel_path == "SKILL.md"
                    or any(
                        rel_path.startswith(f"{directory}/")
                        for directory in MAX_SKILL_DIRS
                    )
                ):
                    continue
                if len(files) >= MAX_SKILL_FILES:
                    raise _skill_too_large(
                        f"Skill exceeds {MAX_SKILL_FILES} files",
                        max_files=MAX_SKILL_FILES,
                    )
                if rel_path in files:
                    raise _skill_invalid("Duplicate skill file path")
                raw_url = (
                    f"{self.RAW_BASE}/{owner}/{repo}/{commit}/"
                    f"{quote(f'{base_path}/{rel_path}', safe='/')}"
                )
                remaining = MAX_SKILL_BYTES - total_bytes[0]
                if remaining <= 0:
                    raise _skill_too_large(
                        "Skill exceeds the 2MB text limit", max_bytes=MAX_SKILL_BYTES
                    )
                text = self._get_text(raw_url, remaining)
                size = len(text.encode("utf-8"))
                total_bytes[0] += size
                if total_bytes[0] > MAX_SKILL_BYTES:
                    raise _skill_too_large(
                        "Skill exceeds the 2MB text limit", max_bytes=MAX_SKILL_BYTES
                    )
                files[rel_path] = text

        try:
            commit = self._resolve_commit(owner, repo, ref)
            walk(base_path, "")
        except AppError:
            raise
        except HTTPError as exc:
            raise _github_http_error(exc) from exc
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            raise _skill_fetch_failed(
                "Could not fetch skill from GitHub; check the repository link or retry",
                reason="network_error",
            ) from exc
        license_value = self._fetch_license(owner, repo, commit)
        return FetchedSkill(
            commit=commit, files=files, license=license_value or catalog.license
        )


def default_skill_fetcher(catalog: SkillCatalog) -> FetchedSkill:
    return GitHubSkillFetcher().fetch(catalog)


def find_owner_skill(
    session: Session, owner_token_hash: str, catalog: SkillCatalog
) -> OwnerSkill | None:
    existing = session.scalar(
        select(OwnerSkill).where(
            OwnerSkill.owner_token_hash == owner_token_hash,
            OwnerSkill.catalog_id == catalog.id,
        )
    )
    if existing is not None:
        return existing
    return session.scalar(
        select(OwnerSkill).where(
            OwnerSkill.owner_token_hash == owner_token_hash,
            OwnerSkill.slug == catalog.slug,
        )
    )


def install_catalog_skill(
    session: Session,
    owner_token_hash: str,
    catalog: SkillCatalog,
    *,
    fetcher: Callable[[SkillCatalog], FetchedSkill] | None = None,
) -> tuple[OwnerSkill, bool]:
    existing = find_owner_skill(session, owner_token_hash, catalog)
    if existing is not None:
        return existing, True

    is_builtin = catalog.ref == "builtin" or catalog.id.startswith("sk_builtin_")
    if is_builtin:
        builtin = next(
            (skill for skill in discover_builtin_skills() if skill.slug == catalog.slug),
            None,
        )
        if builtin is None:
            raise _skill_invalid("Built-in skill snapshot is unavailable")
        return (
            _insert_builtin_snapshot(session, owner_token_hash, catalog.id, builtin),
            False,
        )

    if not catalog.repo_url:
        raise _skill_invalid("Catalog skill has no GitHub repository URL")
    active_fetcher = fetcher or default_skill_fetcher
    fetched = active_fetcher(catalog)
    validated = validate_fetched_skill(catalog, fetched)
    now = now_utc()
    owner_skill = OwnerSkill(
        owner_token_hash=owner_token_hash,
        catalog_id=catalog.id,
        slug=catalog.slug,
        name=catalog.name,
        description=validated["description"] or catalog.description,
        source_type=catalog.source_type,
        source={
            "repo_url": catalog.repo_url,
            "path": catalog.path,
            "ref": catalog.ref or "main",
            "commit": validated["commit"],
        },
        content_sha256=validated["content_sha256"],
        license=validated["license"],
        file_count=len(validated["files"]),
        total_bytes=validated["total_bytes"],
        installed_at=now,
        updated_at=now,
    )
    session.add(owner_skill)
    session.flush()
    for path, content, digest, size in validated["files"]:
        session.add(
            SkillFile(
                owner_skill_id=owner_skill.id,
                path=path,
                content=content,
                sha256=digest,
                bytes=size,
            )
        )
    session.flush()
    return owner_skill, False


def get_owner_skill_or_404(
    session: Session, owner_token_hash: str, owner_skill_id: str
) -> OwnerSkill:
    try:
        parsed = uuid.UUID(str(owner_skill_id))
    except (ValueError, AttributeError, TypeError):
        parsed = None
    row = None
    if parsed is not None:
        row = session.scalar(
            select(OwnerSkill).where(
                OwnerSkill.id == parsed,
                OwnerSkill.owner_token_hash == owner_token_hash,
            )
        )
    if row is None:
        raise AppError("owner_skill_not_found", "Installed skill not found", status_code=404)
    return row


def owner_skill_dict(
    session: Session, owner_skill: OwnerSkill, *, include_content: bool = False
) -> dict[str, Any]:
    files = list(
        session.scalars(
            select(SkillFile)
            .where(SkillFile.owner_skill_id == owner_skill.id)
            .order_by(SkillFile.path.asc())
        ).all()
    )
    file_payloads: list[dict[str, Any]] = []
    for row in files:
        payload: dict[str, Any] = {
            "path": row.path,
            "bytes": row.bytes,
            "sha256": row.sha256,
        }
        if include_content:
            payload["content"] = row.content
        file_payloads.append(payload)
    return {
        "id": str(owner_skill.id),
        "catalog_id": owner_skill.catalog_id,
        "slug": owner_skill.slug,
        "name": owner_skill.name,
        "description": owner_skill.description,
        "source_type": owner_skill.source_type,
        "source": dict(owner_skill.source or {}),
        "content_sha256": owner_skill.content_sha256,
        "license": owner_skill.license,
        "file_count": owner_skill.file_count,
        "total_bytes": owner_skill.total_bytes,
        "files": file_payloads,
        "installed_at": iso(owner_skill.installed_at),
        "updated_at": iso(owner_skill.updated_at),
    }


def list_owner_skills(session: Session, owner_token_hash: str) -> list[dict[str, Any]]:
    rows = list(
        session.scalars(
            select(OwnerSkill)
            .where(OwnerSkill.owner_token_hash == owner_token_hash)
            .order_by(OwnerSkill.slug.asc(), OwnerSkill.id.asc())
        ).all()
    )
    return [owner_skill_dict(session, row) for row in rows]


def get_owner_skill_file(
    session: Session, owner_skill: OwnerSkill, raw_path: str
) -> dict[str, Any]:
    if not isinstance(raw_path, str) or not raw_path:
        raise AppError("file_not_found", "Skill file not found", status_code=404)
    if "\x00" in raw_path or "\\" in raw_path or raw_path.startswith("/"):
        raise AppError("file_not_found", "Skill file not found", status_code=404)
    pure = PurePosixPath(raw_path)
    parts = pure.parts
    if not parts or any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        raise AppError("file_not_found", "Skill file not found", status_code=404)
    normalized = "/".join(parts)
    row = session.scalar(
        select(SkillFile).where(
            SkillFile.owner_skill_id == owner_skill.id,
            SkillFile.path == normalized,
        )
    )
    if row is None:
        raise AppError("file_not_found", "Skill file not found", status_code=404)
    return {
        "path": row.path,
        "content": row.content,
        "bytes": row.bytes,
        "sha256": row.sha256,
    }


def delete_owner_skill(
    session: Session, owner_token_hash: str, owner_skill_id: str
) -> dict[str, Any]:
    owner_skill = get_owner_skill_or_404(session, owner_token_hash, owner_skill_id)
    agents = list(
        session.scalars(
            select(AgentDefinition)
            .join(
                AgentSkillBinding,
                AgentSkillBinding.agent_definition_id == AgentDefinition.id,
            )
            .where(
                AgentSkillBinding.owner_skill_id == owner_skill.id,
                AgentDefinition.owner_token_hash == owner_token_hash,
            )
        ).all()
    )
    agents.sort(key=lambda agent: (agent.key, str(agent.id)))
    session.execute(
        delete(AgentSkillBinding).where(
            AgentSkillBinding.owner_skill_id == owner_skill.id
        )
    )
    session.flush()
    for agent in agents:
        agent.revision = int(agent.revision) + 1
        agent.updated_at = now_utc()
        if agent.project_id is not None:
            append_event(
                session,
                agent.project_id,
                "agent.updated",
                data={
                    "agent_id": str(agent.id),
                    "revision": int(agent.revision),
                    "changed": ["skills"],
                },
            )
    session.execute(delete(SkillFile).where(SkillFile.owner_skill_id == owner_skill.id))
    session.flush()
    session.delete(owner_skill)
    session.flush()
    return {
        "removed": True,
        "owner_skill_id": str(owner_skill.id),
        "affected_agents": [str(agent.id) for agent in agents],
    }
