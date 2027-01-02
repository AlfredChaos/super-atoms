# ruff: noqa: RUF001 - Chinese quota messages keep their native punctuation.
"""Resource quotas and build preflight (CAP-10a; docs/engineering/limits.md §9).

Limits live on Settings (QUOTA_* env; 0 disables that check). Usage is derived
from existing rows (assets/artifacts/versions/builds) so no counter table or
migration is needed; owner queries always filter owner_token_hash.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domain.locks import lock_project, lock_quota_owner
from app.domain.models import Asset, Build, Project, Version

logger = logging.getLogger("super_atoms.quotas")

_MIB = 1024 * 1024
_USAGE_SQL = (
    "SELECT "
    "COALESCE((SELECT SUM(a.bytes) FROM assets a JOIN projects p ON p.id = a.project_id "
    "WHERE {where}), 0), "
    "COALESCE((SELECT SUM(ar.total_bytes) FROM artifacts ar "
    "JOIN projects p ON p.id = ar.project_id WHERE {where}), 0), "
    "COALESCE((SELECT SUM(octet_length(f.value)) FROM versions v "
    "JOIN projects p ON p.id = v.project_id CROSS JOIN LATERAL jsonb_each_text("
    "CASE WHEN jsonb_typeof(v.files) = 'object' THEN v.files ELSE '{{}}'::jsonb END"
    ") AS f(key, value) WHERE {where}), 0), "
    "COALESCE((SELECT SUM(octet_length(b.log)) FROM builds b "
    "JOIN projects p ON p.id = b.project_id WHERE {where}), 0)"
)


def _fmt_bytes(value: int) -> str:
    if value >= _MIB:
        return f"{value / _MIB:.1f} MiB"
    return f"{value / 1024:.1f} KiB" if value >= 1024 else f"{value} B"


def _reject(
    code: str,
    message: str,
    details: dict[str, Any],
    *,
    status: int,
    project_id: Any = None,
    headers: dict[str, str] | None = None,
    log: bool = True,
) -> AppError:
    if log:
        used = details.get("used")
        if used is None:
            used = details.get("used_bytes")
        if used is None:
            used = details.get("actual")
        logger.warning(
            "quota rejected",
            extra={
                "action": "quota_rejected",
                "error_code": code,
                "quota_scope": details.get("scope"),
                "limit": details.get("limit", details.get("limit_bytes")),
                "used": used,
                "project_id": str(project_id) if project_id is not None else None,
            },
        )
    return AppError(code, message, status_code=status, details=details, headers=headers)


def lock_owner_quota(session: Session, owner_token_hash: str) -> None:
    """Serialize owner quota writes across projects (advisory, never ``owners`` row).

    Lock order: after the project advisory lock (when used) and before any
    ``owners``/``projects`` row lock, owner-FK child write/FK check
    (idempotency_keys/projects/tickets), or project-child write. Write paths
    that call ``check_storage_quota``/``ensure_*_quota`` must take this lock
    before row locks so no transaction holds a row while waiting for it.
    """
    lock_quota_owner(session, owner_token_hash)


def lock_project_quota(session: Session, project_id: Any) -> None:
    """Serialize project quota writes with the shared project advisory lock.

    ``projects`` is an FK parent for almost every project child; a row-level
    ``FOR UPDATE`` here deadlocks with child-first writers (events, assets,
    version finalization). The advisory lock avoids that and matches
    ``lock_project`` ordering already used by version pipelines/canvas.
    """
    lock_project(session, project_id)


def storage_usage(
    session: Session, *, owner_hash: str | None = None, project_id: Any = None
) -> dict[str, int]:
    """Sum stored bytes: assets + artifacts + version source + build logs."""
    if project_id is not None:
        where, params = "p.id = :project_id", {"project_id": project_id}
    elif owner_hash is not None:
        where, params = "p.owner_token_hash = :owner_hash", {"owner_hash": owner_hash}
    else:  # pragma: no cover - internal misuse
        raise ValueError("owner_hash or project_id is required")
    row = session.execute(text(_USAGE_SQL.format(where=where)), params).one()
    assets, artifacts, source, logs = (int(value or 0) for value in row)
    return {
        "assets_bytes": assets,
        "artifacts_bytes": artifacts,
        "source_bytes": source,
        "logs_bytes": logs,
        "total_bytes": assets + artifacts + source + logs,
    }


def _storage_scope_error(
    session: Session, project: Project, *, scope: str, limit: int,
    extra: int, phase: str, hint: str,
) -> None:
    used = storage_usage(
        session,
        owner_hash=project.owner_token_hash if scope == "owner" else None,
        project_id=project.id if scope == "app" else None,
    )["total_bytes"]
    if used + extra <= limit:
        return
    details = {
        "scope": scope, "phase": phase, "limit_bytes": limit,
        "used_bytes": used, "requested_bytes": extra, "retry_hint": hint,
    }
    label = "owner" if scope == "owner" else "应用"
    message = (
        f"{label} 存储配额不足：已用 {_fmt_bytes(used)} / 上限 {_fmt_bytes(limit)}，"
        f"本次还需 {_fmt_bytes(extra)}。{hint}"
    )
    raise _reject(
        "storage_quota_exceeded", message, details, status=413, project_id=project.id
    )


def check_storage_quota(
    session: Session, *, project: Project, additional_bytes: int = 0,
    phase: str = "write", settings: Settings | None = None,
) -> None:
    """Reject (413 storage_quota_exceeded) when owner/app storage would overflow."""
    active = settings or get_settings()
    owner_limit = max(0, int(active.quota_owner_storage_bytes))
    app_limit = max(0, int(active.quota_app_storage_bytes))
    if owner_limit <= 0 and app_limit <= 0:
        return
    extra = max(0, int(additional_bytes))
    # Global order: project advisory -> owner advisory, before any row locks.
    # Callers that already lock rows must acquire lock_owner_quota before them.
    lock_project_quota(session, project.id)
    if owner_limit > 0:
        lock_owner_quota(session, project.owner_token_hash)
    scopes = (
        ("owner", owner_limit,
         "请删除无引用资产（物理删除后释放存储）后重试，或联系管理员调高 "
         "QUOTA_OWNER_STORAGE_BYTES。"),
        ("app", app_limit,
         "请删除无引用资产（物理删除后释放存储）后重试，或联系管理员调高 "
         "QUOTA_APP_STORAGE_BYTES。"),
    )
    for scope, limit, hint in scopes:
        if limit > 0:
            _storage_scope_error(
                session, project, scope=scope, limit=limit, extra=extra, phase=phase, hint=hint
            )


def _count(session: Session, stmt: Any) -> int:
    return int(session.scalar(stmt) or 0)


def _require_count(
    session: Session, *, scope: str, used: int, limit: int, message: str,
    retry_hint: str, project_id: Any = None,
) -> None:
    if used < limit:
        return
    details = {"scope": scope, "limit": limit, "used": used, "retry_hint": retry_hint}
    raise _reject("count_quota_exceeded", message, details, status=429, project_id=project_id)


def ensure_project_quota(session: Session, owner_token_hash: str) -> None:
    limit = max(0, int(get_settings().quota_max_projects_per_owner))
    if limit <= 0:
        return
    lock_owner_quota(session, owner_token_hash)
    used = _count(
        session,
        select(func.count()).select_from(Project).where(
            Project.owner_token_hash == owner_token_hash
        ),
    )
    _require_count(
        session, scope="projects", used=used, limit=limit,
        message=f"项目数量已达上限（{limit} 个/owner），请联系管理员调高 "
        "QUOTA_MAX_PROJECTS_PER_OWNER 后再试。",
        retry_hint="请联系管理员调高 QUOTA_MAX_PROJECTS_PER_OWNER 后再试。",
    )


def ensure_published_app_quota(
    session: Session, project: Project, *, locks_acquired: bool = False
) -> None:
    limit = max(0, int(get_settings().quota_max_published_apps_per_owner))
    if limit <= 0 or project.published_version_id is not None:
        return
    if not locks_acquired:
        lock_project_quota(session, project.id)
        lock_owner_quota(session, project.owner_token_hash)
    used = _count(
        session,
        select(func.count()).select_from(Project).where(
            Project.owner_token_hash == project.owner_token_hash,
            Project.published_version_id.is_not(None),
            Project.id != project.id,
        ),
    )
    _require_count(
        session, scope="apps", used=used, limit=limit, project_id=project.id,
        message=f"已发布应用数量已达上限（{limit} 个/owner），请先下线不用的应用（unpublish）"
        "后重试，或联系管理员调高 QUOTA_MAX_PUBLISHED_APPS_PER_OWNER。",
        retry_hint="请先下线不用的应用（unpublish）后重试，或联系管理员调高 "
        "QUOTA_MAX_PUBLISHED_APPS_PER_OWNER。",
    )


def ensure_version_quota(session: Session, project: Project) -> None:
    limit = max(0, int(get_settings().quota_max_versions_per_project))
    if limit <= 0:
        return
    lock_project_quota(session, project.id)
    used = _count(
        session,
        select(func.count())
        .select_from(Version)
        .where(Version.project_id == project.id, Version.deleted_at.is_(None)),
    )
    _require_count(
        session, scope="versions", used=used, limit=limit, project_id=project.id,
        message=f"项目版本数已达上限（{limit} 个/项目），请联系管理员调高 "
        "QUOTA_MAX_VERSIONS_PER_PROJECT 后再试。",
        retry_hint="请联系管理员调高 QUOTA_MAX_VERSIONS_PER_PROJECT 后再试。",
    )


def ensure_asset_quota(session: Session, project: Project) -> None:
    limit = max(0, int(get_settings().quota_max_assets_per_project))
    if limit <= 0:
        return
    # Serialize count + insert even when both storage quotas are disabled (0).
    lock_project_quota(session, project.id)
    used = _count(
        session,
        select(func.count()).select_from(Asset).where(
            Asset.project_id == project.id, Asset.archived_at.is_(None)
        ),
    )
    _require_count(
        session, scope="assets", used=used, limit=limit, project_id=project.id,
        message=f"项目资产数量已达上限（{limit} 个），请删除不再使用的资产后重试，或联系管理员"
        "调高 QUOTA_MAX_ASSETS_PER_PROJECT。",
        retry_hint="请删除不再使用的资产后重试，或联系管理员调高 "
        "QUOTA_MAX_ASSETS_PER_PROJECT。",
    )


def _day_start(now: datetime) -> datetime:
    return datetime.combine(now.date(), time.min, tzinfo=UTC)


def _owner_builds_today(session: Session, owner_hash: str, now: datetime) -> int:
    return _count(
        session,
        select(func.count()).select_from(Build).join(Project, Project.id == Build.project_id)
        .where(
            Project.owner_token_hash == owner_hash,
            Build.started_at.is_not(None),
            Build.started_at >= _day_start(now),
        ),
    )


def _owner_active_builds(
    session: Session, owner_hash: str, now: datetime, stale_seconds: int
) -> int:
    return _count(
        session,
        select(func.count()).select_from(Build).join(Project, Project.id == Build.project_id)
        .where(
            Project.owner_token_hash == owner_hash,
            Build.status == "running",
            Build.started_at.is_not(None),
            Build.started_at >= now - timedelta(seconds=stale_seconds),
        ),
    )


def _owner_queued_builds(session: Session, owner_hash: str) -> int:
    return _count(
        session,
        select(func.count()).select_from(Version).join(Project, Project.id == Version.project_id)
        .where(
            Project.owner_token_hash == owner_hash,
            Version.status == "draft",
            Version.deleted_at.is_(None),
        ),
    )


def _build_error(
    *, scope: str, limit: int, used: int, message: str, retry_after: int,
    reset_at: str | None = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "scope": scope, "limit": limit, "used": used,
        "retryable": True, "retry_after_seconds": retry_after,
    }
    if reset_at is not None:
        details["reset_at"] = reset_at
    return {"code": "build_quota_exceeded", "message": message, "details": details}


def build_quota_error(
    session: Session, *, owner_token_hash: str, project_id: Any = None,
    now: datetime | None = None, settings: Settings | None = None,
    pending_drafts: int = 0,
) -> dict[str, Any] | None:
    """Return a retryable build_quota_exceeded error dict, or None."""
    active = settings or get_settings()
    current = now or datetime.now(UTC)
    daily = max(0, int(active.quota_daily_builds_per_owner))
    if daily > 0:
        used = _owner_builds_today(session, owner_token_hash, current)
        if used >= daily:
            next_day = _day_start(current) + timedelta(days=1)
            details_error = _build_error(
                scope="daily_builds", limit=daily, used=used,
                retry_after=max(1, math.ceil((next_day - current).total_seconds())),
                reset_at=next_day.isoformat(),
                message=f"今日构建次数已达上限（{daily} 次/日），请在 UTC 次日 0 点"
                f"（{next_day.isoformat()}）后重试。",
            )
            _reject(
                details_error["code"], details_error["message"],
                details_error["details"], status=429, project_id=project_id,
            )
            return details_error
    active_limit = max(0, int(active.quota_max_active_builds_per_owner))
    if active_limit > 0:
        stale = max(1, int(active.quota_build_stale_seconds))
        used = _owner_active_builds(session, owner_token_hash, current, stale)
        if used >= active_limit:
            details_error = _build_error(
                scope="active_builds", limit=active_limit, used=used,
                retry_after=5,
                message=f"同时进行的构建已达上限（{active_limit} 个），请等待当前构建结束后重试。",
            )
            _reject(
                details_error["code"], details_error["message"],
                details_error["details"], status=429, project_id=project_id,
            )
            return details_error
    queue_limit = max(0, int(active.quota_max_queued_builds_per_owner))
    if queue_limit > 0:
        existing = _owner_queued_builds(session, owner_token_hash)
        used = existing + max(0, int(pending_drafts))
        if used > queue_limit:
            details_error = _build_error(
                scope="queue_full", limit=queue_limit, used=used,
                retry_after=10,
                message=f"排队中的构建超过上限（{queue_limit} 个），请等待已有构建完成后再试。",
            )
            _reject(
                details_error["code"], details_error["message"],
                details_error["details"], status=429, project_id=project_id,
            )
            return details_error
    return None


def ensure_build_quota(
    session: Session, *, owner_token_hash: str, project_id: Any = None,
    pending_drafts: int = 0,
) -> None:
    """API precheck: raise 429 build_quota_exceeded with Retry-After."""
    error = build_quota_error(
        session, owner_token_hash=owner_token_hash, project_id=project_id,
        pending_drafts=pending_drafts,
    )
    if error is None:
        return
    details = error.get("details") or {}
    headers = {"Retry-After": str(max(1, int(details.get("retry_after_seconds") or 1)))}
    raise _reject(
        error["code"], error["message"], details, status=429,
        project_id=project_id, headers=headers, log=False,
    )


def _source_limit_error(
    field: str, limit: int, actual: int, message: str, *,
    path: str | None = None, project_id: Any = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "scope": "build_preflight", "phase": "source", "field": field,
        "limit": limit, "actual": actual, "retryable": False,
    }
    if path is not None:
        details["path"] = path
    _reject(
        "source_limits_exceeded", message, details, status=413, project_id=project_id
    )
    return {"code": "source_limits_exceeded", "message": message, "details": details}


def preflight_version_build(
    version: Version, limits: dict[str, Any], *, project_id: Any = None
) -> dict[str, Any] | None:
    """Reject oversized source payloads before calling builder-sandbox."""
    raw = version.files if isinstance(version.files, dict) else {}
    files = {str(key): value for key, value in raw.items() if isinstance(value, str)}
    max_files = max(0, int(limits.get("max_files", 0) or 0))
    max_file = max(0, int(limits.get("max_source_file_bytes", 0) or 0))
    max_total = max(0, int(limits.get("max_source_bytes", 0) or 0))
    total = 0
    for path, content in files.items():
        size = len(content.encode("utf-8"))
        if max_file > 0 and size > max_file:
            return _source_limit_error(
                "max_source_file_bytes", max_file, size,
                f"文件 {path} 超过单文件源码上限（{max_file} 字节），请拆分或精简后再构建。",
                path=path, project_id=project_id,
            )
        total += size
    if max_files > 0 and len(files) > max_files:
        return _source_limit_error(
            "max_files", max_files, len(files),
            f"源码文件数超过构建前预检上限（{max_files} 个），请合并或精简后再构建。",
            project_id=project_id,
        )
    if max_total > 0 and total > max_total:
        return _source_limit_error(
            "max_source_bytes", max_total, total,
            f"源码总大小超过构建前预检上限（{max_total} 字节），请精简后再构建。",
            project_id=project_id,
        )
    return None
