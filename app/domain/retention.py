# ruff: noqa: RUF001 - Chinese cleanup summaries keep their native punctuation.
"""Retention and garbage collection (CAP-10b; docs/engineering/limits.md §10).

Single-project services (``cleanup_project``/``restore_deleted_version``/
``set_version_pinned``) take the project advisory then owner advisory before
any row lock or child write. ``run_retention_gc`` is deletion-only and takes
only the project advisory per project before row writes; each project and the
orphan/temp scans run in their own short transaction so project row locks are
released immediately. GC is idempotent: soft-deleted versions stay in trash
for ``RETENTION_TRASH_DAYS`` before their rows/artifacts/builds are physically
deleted; unreferenced old assets are deleted only when no version, message
attachment or canvas node references them, while assets referenced by a
published or pinned version are archived and never physically removed. Asset
files are unlinked only after the DB transaction commits (rollback keeps
files intact; failed unlinks leave an orphan directory for the orphan scan).
"""

from __future__ import annotations

import contextlib
import logging
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import and_, func, not_, or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domain.assets import (
    asset_thumbnail_key,
    emit_asset_updated,
    get_asset_store,
    schedule_asset_file_deletion,
)
from app.domain.canvas import (
    ensure_version_nodes,
    remove_deleted_version_nodes,
    remove_projected_nodes,
)
from app.domain.events import append_event
from app.domain.locks import lock_project, lock_quota_owner
from app.domain.models import (
    Artifact,
    Asset,
    AssetJob,
    Build,
    CanvasItem,
    Conversation,
    MessageAttachment,
    Project,
    RuntimeInstance,
    Ticket,
    Version,
    VersionAsset,
)
from app.domain.quotas import ensure_version_quota, storage_usage
from app.domain.runtime import RuntimeAdapter, stop_runtime_for_project
from app.domain.serialize import iso
from app.domain.tickets import TERMINAL_TICKET_STAGES

logger = logging.getLogger("super_atoms.retention")


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def _empty_counts() -> dict[str, int]:
    return {
        "versions_soft_deleted": 0,
        "versions_purged": 0,
        "artifacts_purged": 0,
        "builds_purged": 0,
        "build_logs_cleared": 0,
        "assets_archived": 0,
        "assets_deleted": 0,
        "assets_protected": 0,
        "assets_skipped": 0,
        "orphan_files_deleted": 0,
        "temp_dirs_deleted": 0,
        "canvas_nodes_deleted": 0,
        "runtimes_stopped": 0,
        "bytes_freed": 0,
    }


def _merge_counts(target: dict[str, int], source: dict[str, int]) -> None:
    for key, value in source.items():
        target[key] = target.get(key, 0) + value


def _record_failure(
    failures: list[dict[str, Any]],
    stage: str,
    exc: Exception,
    *,
    project_id: Any = None,
    **extra: Any,
) -> None:
    detail = f"{type(exc).__name__}: {exc}"
    record: dict[str, Any] = {
        "stage": stage,
        "project_id": str(project_id) if project_id is not None else None,
        "error": detail,
    }
    for key, value in extra.items():
        if value is not None:
            record[key] = str(value)
    failures.append(record)
    logger.warning(
        "retention gc item failed",
        extra={
            "action": "gc_item_failed",
            "stage": stage,
            "project_id": record["project_id"],
            "error": detail,
        },
    )


# --------------------------------------------------------------------------- #
# Version retention / trash
# --------------------------------------------------------------------------- #
def _stop_runtime_for_project(
    session: Session,
    project: Project,
    *,
    adapter: RuntimeAdapter | None,
    now: datetime,
    settings: Settings,
    reason: str,
    failures: list[dict[str, Any]],
) -> int:
    try:
        stopped = stop_runtime_for_project(
            session, project, adapter=adapter, now=now, settings=settings, reason=reason
        )
    except Exception as exc:
        _record_failure(failures, "runtime_stop", exc, project_id=project.id)
        return 0
    if stopped is None:
        return 0
    if stopped.state == "sleeping":
        return 1
    detail = stopped.failure_reason or (
        "runtime stop failed" if stopped.state == "stopping"
        else f"runtime state {stopped.state} after stop"
    )
    _record_failure(failures, "runtime_stop", RuntimeError(detail), project_id=project.id)
    return 0


def _lock_project_row(session: Session, project: Project) -> Project:
    locked = session.scalar(
        select(Project)
        .where(Project.id == project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return locked


def _protected_version_ids(session: Session, project: Project) -> set[uuid.UUID]:
    protected: set[uuid.UUID] = set()
    if project.published_version_id is not None:
        protected.add(project.published_version_id)
    if project.head_version_id is not None:
        protected.add(project.head_version_id)
    current_ids = session.scalars(
        select(Conversation.current_version_id).where(
            Conversation.project_id == project.id,
            Conversation.current_version_id.is_not(None),
        )
    ).all()
    protected.update(item for item in current_ids if item is not None)
    return protected


def _draft_root(settings: Settings) -> Path:
    return Path(settings.data_dir) / "drafts"


def _remove_draft_dir(
    version_id: uuid.UUID,
    settings: Settings,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
    *,
    project_id: Any = None,
) -> None:
    target = _draft_root(settings) / str(version_id)
    try:
        if target.is_dir():
            shutil.rmtree(target)
            counts["temp_dirs_deleted"] += 1
    except OSError as exc:
        _record_failure(
            failures,
            "temp_dir_delete",
            exc,
            project_id=project_id,
            version_id=version_id,
        )


def _soft_delete_versions(
    session: Session,
    project: Project,
    settings: Settings,
    now: datetime,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
) -> None:
    keep = max(0, int(settings.retention_version_keep_count))
    draft_ttl_days = max(0, int(settings.retention_draft_ttl_days))
    if keep <= 0 and draft_ttl_days <= 0:
        return
    versions = list(
        session.scalars(
            select(Version)
            .where(Version.project_id == project.id, Version.deleted_at.is_(None))
            .order_by(Version.number.desc(), Version.id.desc())
        ).all()
    )
    protected = _protected_version_ids(session, project)

    def is_protected(version: Version) -> bool:
        return bool(version.pinned) or version.id in protected

    candidates: list[Version] = []
    if keep > 0:
        verified = [version for version in versions if version.status == "verified"]
        candidates.extend(
            version for version in verified[keep:] if not is_protected(version)
        )
    if draft_ttl_days > 0:
        cutoff = now - timedelta(days=draft_ttl_days)
        active_build_versions = set(
            session.scalars(
                select(Build.version_id).where(
                    Build.project_id == project.id,
                    Build.status.in_(("pending", "running")),
                )
            ).all()
        )
        active_ticket_ids = set(
            session.scalars(
                select(Ticket.id).where(
                    Ticket.project_id == project.id,
                    Ticket.stage.notin_(TERMINAL_TICKET_STAGES),
                )
            ).all()
        )
        for version in versions:
            if version.status not in ("draft", "failed") or is_protected(version):
                continue
            created_at = _normalize_now(version.created_at)
            if created_at > cutoff:
                continue
            if version.id in active_build_versions:
                continue
            if version.ticket_id is not None and version.ticket_id in active_ticket_ids:
                continue
            candidates.append(version)

    selected: list[Version] = []
    seen: set[uuid.UUID] = set()
    for version in candidates:
        if version.id in seen:
            continue
        seen.add(version.id)
        selected.append(version)
        if len(selected) >= max(1, int(settings.retention_batch_limit)):
            break

    for version in selected:
        version.deleted_at = now
        version.preview_enabled = False
        version.preview_expires_at = None
        version.updated_at = now
        session.flush()
        counts["versions_soft_deleted"] += 1
        _remove_draft_dir(
            version.id, settings, counts, failures, project_id=project.id
        )


def _purge_trashed_versions(
    session: Session,
    project: Project,
    settings: Settings,
    now: datetime,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
) -> bool:
    cutoff = now - timedelta(days=max(0, int(settings.retention_trash_days)))
    batch = max(1, int(settings.retention_batch_limit))
    protected = _protected_version_ids(session, project)
    # Filter pinned/protected rows in SQL before LIMIT so protected trash can
    # never occupy the whole batch and starve eligible purge candidates.
    conditions = [
        Version.project_id == project.id,
        Version.deleted_at.is_not(None),
        Version.deleted_at <= cutoff,
        Version.pinned.is_(False),
    ]
    if protected:
        conditions.append(Version.id.notin_(protected))
    trashed = list(
        session.scalars(
            select(Version)
            .where(*conditions)
            .order_by(Version.deleted_at.asc(), Version.id.asc())
            .limit(batch)
            .with_for_update()
        ).all()
    )
    if not trashed:
        return False
    runtime_row = session.execute(
        select(RuntimeInstance.version_id, RuntimeInstance.state).where(
            RuntimeInstance.project_id == project.id,
            RuntimeInstance.owner_token_hash == project.owner_token_hash,
        )
    ).one_or_none()
    runtime_version_id = (
        runtime_row.version_id
        if runtime_row is not None and runtime_row.state in ("running", "waking", "stopping")
        else None
    )
    runtime_affected = False
    # Version rows are locked before the project row (versions -> projects).
    # Only after all version-row locks do we take projects FOR UPDATE, then
    # delete canvas nodes / versions / bump the canvas revision.
    project = _lock_project_row(session, project)
    for version in trashed:
        if version.pinned or version.id in protected:
            continue
        version_id = version.id
        artifact_count = int(
            session.scalar(
                select(func.count())
                .select_from(Artifact)
                .where(Artifact.version_id == version_id)
            )
            or 0
        )
        build_count = int(
            session.scalar(
                select(func.count())
                .select_from(Build)
                .where(Build.version_id == version_id)
            )
            or 0
        )
        try:
            with session.begin_nested():
                node_ids = remove_projected_nodes(
                    session,
                    project,
                    item_types=("version", "preview"),
                    ref_ids={version_id},
                    reason="version_purged",
                )
                session.delete(version)
                session.flush()
        except Exception as exc:
            _record_failure(
                failures,
                "version_purge",
                exc,
                project_id=project.id,
                version_id=version_id,
            )
            continue
        counts["versions_purged"] += 1
        counts["artifacts_purged"] += artifact_count
        counts["builds_purged"] += build_count
        counts["canvas_nodes_deleted"] += len(node_ids)
        if runtime_version_id is not None and version_id == runtime_version_id:
            runtime_affected = True
        _remove_draft_dir(version_id, settings, counts, failures, project_id=project.id)
    return runtime_affected


# --------------------------------------------------------------------------- #
# Build logs / assets / orphan files / temp dirs
# --------------------------------------------------------------------------- #
def _clear_build_logs(
    session: Session,
    project: Project,
    settings: Settings,
    now: datetime,
    counts: dict[str, int],
) -> None:
    days = max(0, int(settings.retention_build_log_ttl_days))
    if days <= 0:
        return
    cutoff = now - timedelta(days=days)
    result = session.execute(
        update(Build)
        .where(
            Build.project_id == project.id,
            Build.log.is_not(None),
            func.coalesce(Build.finished_at, Build.created_at) < cutoff,
        )
        .values(log=None)
        .execution_options(synchronize_session=False)
    )
    counts["build_logs_cleared"] += int(result.rowcount or 0)


def _gc_assets(
    session: Session,
    project: Project,
    settings: Settings,
    now: datetime,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
) -> None:
    days = max(0, int(settings.retention_asset_ttl_days))
    if days <= 0:
        return
    # Project row lock before asset/canvas/event writes: matches canvas writers
    # (projects -> canvas_items) and serializes asset protection checks.
    project = _lock_project_row(session, project)
    cutoff = now - timedelta(days=days)
    batch = max(1, int(settings.retention_batch_limit))
    base_conditions = [Asset.project_id == project.id, Asset.created_at <= cutoff]
    active_job = (
        select(AssetJob.id)
        .where(
            AssetJob.asset_id == Asset.id,
            AssetJob.status.in_(("queued", "running")),
        )
        .exists()
    )
    version_ref = (
        select(VersionAsset.version_id).where(VersionAsset.asset_id == Asset.id).exists()
    )
    message_ref = (
        select(MessageAttachment.asset_id)
        .where(MessageAttachment.asset_id == Asset.id)
        .exists()
    )
    canvas_ref = (
        select(CanvasItem.id)
        .where(
            CanvasItem.project_id == project.id,
            CanvasItem.item_type == "asset",
            CanvasItem.ref_id == Asset.id,
        )
        .exists()
    )
    published_or_pinned = (
        select(Version.id)
        .join(VersionAsset, VersionAsset.version_id == Version.id)
        .where(
            Version.project_id == project.id,
            VersionAsset.asset_id == Asset.id,
            or_(
                Version.id == project.published_version_id,
                Version.pinned.is_(True),
            ),
        )
        .exists()
    )

    # Classify in SQL before LIMIT. Protected/archived rows must never consume
    # the batch budget and starve unreferenced assets waiting for deletion.
    counts["assets_skipped"] += int(
        session.scalar(
            select(func.count()).select_from(Asset).where(*base_conditions, active_job)
        )
        or 0
    )
    counts["assets_protected"] += int(
        session.scalar(
            select(func.count())
            .select_from(Asset)
            .where(
                *base_conditions,
                not_(active_job),
                or_(version_ref, message_ref, canvas_ref),
                not_(and_(published_or_pinned, Asset.status != "archived")),
            )
        )
        or 0
    )
    delete_candidates = list(
        session.scalars(
            select(Asset)
            .where(
                *base_conditions,
                not_(active_job),
                not_(version_ref),
                not_(message_ref),
                not_(canvas_ref),
            )
            .order_by(Asset.created_at.asc(), Asset.id.asc())
            .limit(batch)
        ).all()
    )
    remaining = max(0, batch - len(delete_candidates))
    archive_candidates: list[Asset] = []
    if remaining > 0:
        archive_candidates = list(
            session.scalars(
                select(Asset)
                .where(
                    *base_conditions,
                    not_(active_job),
                    published_or_pinned,
                    Asset.status != "archived",
                )
                .order_by(Asset.created_at.asc(), Asset.id.asc())
                .limit(remaining)
            ).all()
        )

    store = get_asset_store(settings)
    project_id = project.id
    for asset in delete_candidates:
        asset_id = asset.id
        try:
            with session.begin_nested():
                node_ids = remove_projected_nodes(
                    session,
                    project,
                    item_types=("asset",),
                    ref_ids={asset_id},
                    reason="asset_deleted",
                )
                append_event(
                    session,
                    project_id,
                    "asset.updated",
                    data={
                        "asset_id": str(asset_id),
                        "project_id": str(project_id),
                        "status": "deleted",
                        "deleted": True,
                    },
                )
                session.delete(asset)
                session.flush()
        except Exception as exc:
            _record_failure(
                failures,
                "asset_gc_delete",
                exc,
                project_id=project_id,
                asset_id=asset_id,
            )
            continue

        def _on_file_delete_error(
            exc: Exception, *, asset_id: uuid.UUID = asset_id
        ) -> None:
            _record_failure(
                failures,
                "asset_file_delete",
                exc,
                project_id=project_id,
                asset_id=asset_id,
            )

        # Only unlink bytes after the DB delete commits; a rollback/deadlock
        # discards this callback, so an existing asset row never loses files.
        schedule_asset_file_deletion(
            session,
            store=store,
            project_id=project_id,
            asset_id=asset_id,
            on_error=_on_file_delete_error,
        )
        counts["assets_deleted"] += 1
        counts["canvas_nodes_deleted"] += len(node_ids)
    for asset in archive_candidates:
        asset_id = asset.id
        try:
            with session.begin_nested():
                asset.status = "archived"
                asset.archived_at = now
                asset.updated_at = now
                emit_asset_updated(
                    session,
                    asset,
                    summary="资产被已发布或固定版本引用，仅归档",
                )
                session.flush()
        except Exception as exc:
            _record_failure(
                failures,
                "asset_gc_archive",
                exc,
                project_id=project.id,
                asset_id=asset_id,
            )
            continue
        counts["assets_archived"] += 1


def _cleanup_orphan_files(
    session: Session,
    settings: Settings,
    now: datetime,
    owner_token_hash: str | None,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
) -> None:
    ttl_days = max(0, int(settings.retention_orphan_file_ttl_days))
    if ttl_days <= 0:
        return
    cutoff = (now - timedelta(days=ttl_days)).timestamp()
    store = get_asset_store(settings)
    root = store.assets_root
    if not root.is_dir():
        return
    if owner_token_hash is not None:
        asset_stmt = (
            select(Asset)
            .join(Project, Project.id == Asset.project_id)
            .where(Project.owner_token_hash == owner_token_hash)
        )
        allowed_projects: set[str] | None = {
            str(project_id)
            for project_id in session.scalars(
                select(Project.id).where(Project.owner_token_hash == owner_token_hash)
            ).all()
        }
    else:
        asset_stmt = select(Asset)
        allowed_projects = None
    referenced: set[str] = set()
    for asset in session.scalars(asset_stmt).all():
        if asset.storage_key:
            referenced.add(asset.storage_key)
        thumbnail_key = asset_thumbnail_key(asset)
        if thumbnail_key:
            referenced.add(thumbnail_key)
    for project_dir in root.iterdir():
        if not project_dir.is_dir():
            continue
        if allowed_projects is not None and project_dir.name not in allowed_projects:
            continue
        for asset_dir in project_dir.iterdir():
            if not asset_dir.is_dir():
                continue
            for file_path in asset_dir.iterdir():
                if not file_path.is_file():
                    continue
                key = f"assets/{project_dir.name}/{asset_dir.name}/{file_path.name}"
                if key in referenced:
                    continue
                try:
                    if file_path.stat().st_mtime > cutoff:
                        continue
                    file_path.unlink()
                    counts["orphan_files_deleted"] += 1
                except OSError as exc:
                    _record_failure(
                        failures,
                        "orphan_file_delete",
                        exc,
                        project_id=project_dir.name,
                    )
            with contextlib.suppress(OSError):
                asset_dir.rmdir()
        with contextlib.suppress(OSError):
            project_dir.rmdir()


def _cleanup_temp_dirs(
    session: Session,
    settings: Settings,
    now: datetime,
    owner_token_hash: str | None,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
) -> None:
    ttl_days = max(0, int(settings.retention_temp_ttl_days))
    if ttl_days <= 0:
        return
    drafts = _draft_root(settings)
    if not drafts.is_dir():
        return
    cutoff = (now - timedelta(days=ttl_days)).timestamp()
    live_ids = {
        str(version_id)
        for version_id in session.scalars(
            select(Version.id).where(Version.deleted_at.is_(None))
        ).all()
    }
    scope_ids: set[str] | None = None
    if owner_token_hash is not None:
        scope_ids = {
            str(version_id)
            for version_id in session.scalars(
                select(Version.id)
                .join(Project, Project.id == Version.project_id)
                .where(Project.owner_token_hash == owner_token_hash)
            ).all()
        }
    for entry in drafts.iterdir():
        if not entry.is_dir():
            continue
        if owner_token_hash is not None and entry.name not in (scope_ids or set()):
            continue
        if entry.name in live_ids:
            continue
        try:
            if entry.stat().st_mtime > cutoff:
                continue
            shutil.rmtree(entry)
            counts["temp_dirs_deleted"] += 1
        except OSError as exc:
            _record_failure(failures, "temp_dir_delete", exc, project_id=None)


def _process_project(
    session: Session,
    project: Project,
    settings: Settings,
    now: datetime,
    counts: dict[str, int],
    failures: list[dict[str, Any]],
) -> bool:
    # GC is a deletion-only path (storage usage can only drop), so it takes
    # only the project advisory before row writes. Each project runs in its own
    # transaction (committed by run_retention_gc right after this returns), so
    # project row locks are never held across projects and the owner advisory
    # is not needed.
    lock_project(session, project.id)
    session.refresh(project)
    before = storage_usage(session, project_id=project.id)["total_bytes"]
    _soft_delete_versions(session, project, settings, now, counts, failures)
    _clear_build_logs(session, project, settings, now, counts)
    runtime_affected = _purge_trashed_versions(
        session, project, settings, now, counts, failures
    )
    # All version/build row writes are done before the projects row lock inside
    # remove_deleted_version_nodes; this removes nodes for soft-deleted versions
    # and bumps canvas_revision / emits canvas.updated in one batch.
    node_ids = remove_deleted_version_nodes(
        session, project, reason="version_deleted"
    )
    counts["canvas_nodes_deleted"] += len(node_ids)
    _gc_assets(session, project, settings, now, counts, failures)
    session.flush()
    after = storage_usage(session, project_id=project.id)["total_bytes"]
    counts["bytes_freed"] += max(0, before - after)
    return runtime_affected


def _retention_session_factory(session: Session) -> sessionmaker[Session]:
    """Independent transactions for per-project GC and orphan/temp scans."""
    bind = session.get_bind()
    engine = bind if isinstance(bind, Engine) else bind.engine
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def run_retention_gc(
    session: Session,
    *,
    owner_token_hash: str | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
    adapter: RuntimeAdapter | None = None,
) -> dict[str, Any]:
    """Run one idempotent retention/GC pass (owner-scoped or all owners).

    Each project commits in its own short transaction before the next one is
    locked, and the orphan/temp scans run in separate transactions. The passed
    session is used only to resolve the bound engine; caller pending state is
    never committed or rolled back by GC. Runtime adapter stops run outside
    all DB locks after the project transaction commits.
    """
    active = settings or get_settings()
    current = _normalize_now(now)
    counts = _empty_counts()
    failures: list[dict[str, Any]] = []
    factory = _retention_session_factory(session)
    project_stmt = select(Project.id).order_by(Project.id.asc())
    if owner_token_hash is not None:
        project_stmt = project_stmt.where(Project.owner_token_hash == owner_token_hash)
    with factory() as probe:
        project_ids = list(probe.scalars(project_stmt).all())
    for project_id in project_ids:
        local = _empty_counts()
        local_failures: list[dict[str, Any]] = []
        runtime_affected = False
        with factory() as project_session:
            try:
                project = project_session.get(Project, project_id)
                if project is None:
                    continue
                runtime_affected = _process_project(
                    project_session, project, active, current, local, local_failures
                )
                # Commit per project: releases the projects row lock before the
                # next project and runs post-commit asset file unlinks.
                project_session.commit()
            except Exception as exc:
                project_session.rollback()
                _record_failure(
                    failures, "project_retention", exc, project_id=project_id
                )
                continue
            if runtime_affected:
                local["runtimes_stopped"] += _stop_runtime_for_project(
                    project_session, project, adapter=adapter, now=current,
                    settings=active, reason="version_purged",
                    failures=local_failures,
                )
        _merge_counts(counts, local)
        failures.extend(local_failures)

    for stage, handler in (
        ("orphan_files", _cleanup_orphan_files),
        ("temp_dirs", _cleanup_temp_dirs),
    ):
        local = _empty_counts()
        local_failures = []
        with factory() as stage_session:
            try:
                handler(
                    stage_session,
                    active,
                    current,
                    owner_token_hash,
                    local,
                    local_failures,
                )
                stage_session.commit()
            except Exception as exc:
                stage_session.rollback()
                _record_failure(failures, stage, exc)
        _merge_counts(counts, local)
        failures.extend(local_failures)

    result: dict[str, Any] = {
        "projects_scanned": len(project_ids),
        **counts,
        "failed": len(failures),
        "failures": failures,
    }
    logger.info(
        "retention gc completed",
        extra={
            "action": "retention_gc_completed",
            "owner_scoped": owner_token_hash is not None,
            "projects_scanned": len(project_ids),
            "versions_soft_deleted": counts["versions_soft_deleted"],
            "versions_purged": counts["versions_purged"],
            "artifacts_purged": counts["artifacts_purged"],
            "builds_purged": counts["builds_purged"],
            "build_logs_cleared": counts["build_logs_cleared"],
            "assets_archived": counts["assets_archived"],
            "assets_deleted": counts["assets_deleted"],
            "orphan_files_deleted": counts["orphan_files_deleted"],
            "temp_dirs_deleted": counts["temp_dirs_deleted"],
            "canvas_nodes_deleted": counts["canvas_nodes_deleted"],
            "runtimes_stopped": counts["runtimes_stopped"],
            "bytes_freed": counts["bytes_freed"],
            "failed_count": len(failures),
        },
    )
    return result


# --------------------------------------------------------------------------- #
# Reusable services (trash restore / pin / project cleanup hook)
# --------------------------------------------------------------------------- #
def set_version_pinned(
    session: Session,
    *,
    project: Project,
    version: Version,
    pinned: bool = True,
    now: datetime | None = None,
) -> Version:
    """Pin/unpin a version so retention/trash cleanup never removes it."""
    lock_project(session, project.id)
    lock_quota_owner(session, project.owner_token_hash)
    version = session.execute(
        select(Version)
        .where(Version.id == version.id, Version.project_id == project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if version is None or version.deleted_at is not None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    version.pinned = bool(pinned)
    version.updated_at = _normalize_now(now)
    session.flush()
    return version


def restore_deleted_version(
    session: Session,
    *,
    project: Project,
    version_id: uuid.UUID | str,
    now: datetime | None = None,
) -> Version:
    """Restore a soft-deleted version from trash before physical purge (idempotent)."""
    try:
        parsed = version_id if isinstance(version_id, uuid.UUID) else uuid.UUID(str(version_id))
    except (TypeError, ValueError) as exc:
        raise AppError("version_not_found", "Version not found", status_code=404) from exc
    lock_project(session, project.id)
    lock_quota_owner(session, project.owner_token_hash)
    version = session.execute(
        select(Version)
        .where(Version.id == parsed, Version.project_id == project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if version is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    if version.deleted_at is not None:
        # Restoring must not push active versions past the project quota.
        ensure_version_quota(session, project)
        version.deleted_at = None
        version.updated_at = _normalize_now(now)
        session.flush()
        if version.status == "verified":
            # Soft-delete removed the projected canvas nodes; rebuild the
            # missing version node after the version row update (row order
            # versions -> projects). Only move preview when the restored
            # version is the current head; restoring an older version must
            # not hijack preview from head.
            ensure_version_nodes(
                session,
                project,
                version,
                reason="version_restored",
                update_preview=(
                    project.head_version_id is None
                    or project.head_version_id == version.id
                ),
            )
    return version


def _emit_preview_revoked_event(session: Session, version: Version) -> None:
    append_event(
        session,
        version.project_id,
        "preview.updated",
        conversation_id=version.conversation_id,
        ticket_id=version.ticket_id,
        data={
            "version_id": str(version.id),
            "preview_slug": None,
            "preview_url": None,
            "preview_enabled": False,
            "preview_expires_at": None,
        },
    )


def _emit_publish_unpublished_event(session: Session, project: Project) -> None:
    append_event(
        session,
        project.id,
        "publish.updated",
        data={
            "project_id": str(project.id),
            "published_version_id": None,
            "published_url": None,
            "published_entry_route": project.published_entry_route,
            "published_at": iso(project.published_at),
            "slug": project.slug,
        },
    )


def _emit_project_updated_event(session: Session, project: Project, summary: str) -> None:
    append_event(
        session,
        project.id,
        "project.updated",
        data={
            "project_id": str(project.id),
            "name": project.name,
            "status": project.status,
            "priority": project.priority,
            "slug": project.slug,
            "head_version_id": (
                str(project.head_version_id) if project.head_version_id else None
            ),
            "published_version_id": (
                str(project.published_version_id)
                if project.published_version_id
                else None
            ),
            "summary": summary,
        },
    )


def cleanup_project(
    session: Session,
    project: Project,
    *,
    mode: Literal["archive", "delete"] = "archive",
    now: datetime | None = None,
    settings: Settings | None = None,
    adapter: RuntimeAdapter | None = None,
) -> dict[str, Any]:
    """Project archive/delete cleanup hook (#125 calls this from its endpoint).

    ``archive`` revokes preview links and takes the app offline (unpublish) while
    keeping versions/artifacts/assets as read-only data. ``delete`` also deletes
    versions (cascading artifacts/builds/version_assets), asset files/rows and
    asset/version canvas nodes so storage/quota usage is released. It never
    deletes the ``projects`` row itself and is idempotent. The app runtime is
    stopped before this transaction's locks are taken via independent short
    transactions (caller session must hold no uncommitted writes/row locks).
    """
    if mode not in ("archive", "delete"):
        raise ValueError("mode must be 'archive' or 'delete'")
    active = settings or get_settings()
    current = _normalize_now(now)
    failures: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "mode": mode,
        "project_id": str(project.id),
        "previews_revoked": 0,
        "unpublished": 0,
        "versions_deleted": 0,
        "artifacts_deleted": 0,
        "builds_deleted": 0,
        "assets_deleted": 0,
        "canvas_items_deleted": 0,
        "temp_dirs_deleted": 0,
        "runtime_stopped": 0,
        "bytes_freed": 0,
        "failed": 0,
        "failures": failures,
    }
    # Stop the app runtime before this transaction takes project/owner advisory
    # and row locks: stops use independent short transactions and adapter.stop
    # runs outside all locks (CAP-10c, limits.md §11).
    result["runtime_stopped"] = _stop_runtime_for_project(
        session, project, adapter=adapter, now=current, settings=active,
        reason=f"project_{mode}", failures=failures,
    )
    # Global advisory order: project advisory -> owner advisory before row writes.
    lock_project(session, project.id)
    lock_quota_owner(session, project.owner_token_hash)
    session.flush()
    session.refresh(project)
    before = storage_usage(session, project_id=project.id)["total_bytes"]
    changed = False
    unpublished = project.published_version_id is not None
    # Row-lock order: conversations -> versions -> projects. Update/lock the
    # conversations rows before taking any version row lock.
    conversations: list[Conversation] = []
    if mode == "delete":
        conversations = list(
            session.scalars(
                select(Conversation).where(Conversation.project_id == project.id)
            ).all()
        )
        for conversation in conversations:
            if conversation.current_version_id is not None:
                conversation.current_version_id = None
                conversation.updated_at = current
                changed = True
        if conversations:
            session.flush()
    versions_stmt = (
        select(Version)
        .where(Version.project_id == project.id)
        .order_by(Version.number.asc(), Version.id.asc())
    )
    if mode == "delete":
        # Lock all version rows before taking the project row lock or touching
        # canvas/asset rows.
        versions = list(session.scalars(versions_stmt.with_for_update()).all())
    else:
        versions = list(session.scalars(versions_stmt).all())
    preview_versions: list[Version] = []
    for version in versions:
        if (
            version.preview_enabled
            or version.preview_slug is not None
            or version.preview_expires_at is not None
        ):
            version.preview_enabled = False
            version.preview_slug = None
            version.preview_expires_at = None
            version.updated_at = current
            preview_versions.append(version)
            result["previews_revoked"] += 1
            changed = True
    if preview_versions:
        session.flush()

    # Version-row phase is complete: take the projects row lock before any
    # canvas_items delete, asset row write, or project_events insert.
    project = _lock_project_row(session, project)
    for version in preview_versions:
        _emit_preview_revoked_event(session, version)

    if mode == "archive":
        if unpublished:
            project.published_version_id = None
            result["unpublished"] = 1
            changed = True
        if changed:
            project.updated_at = current
            project.last_activity_at = current
        session.flush()
        if unpublished:
            _emit_publish_unpublished_event(session, project)
        if changed:
            _emit_project_updated_event(session, project, "Project archived")
    else:
        if unpublished:
            result["unpublished"] = 1
            changed = True
        project.published_version_id = None
        project.head_version_id = None
        version_ids: list[uuid.UUID] = []
        if versions:
            result["artifacts_deleted"] = int(
                session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.project_id == project.id)
                )
                or 0
            )
            result["builds_deleted"] = int(
                session.scalar(
                    select(func.count())
                    .select_from(Build)
                    .where(Build.project_id == project.id)
                )
                or 0
            )
            version_ids = [version.id for version in versions]
            node_ids = remove_projected_nodes(
                session,
                project,
                item_types=("version", "preview"),
                ref_ids=set(version_ids),
                reason="project_cleanup",
            )
            result["canvas_items_deleted"] += len(node_ids)
            for version in versions:
                session.delete(version)
            session.flush()
            result["versions_deleted"] = len(version_ids)
            changed = True
            for version_id in version_ids:
                counts: dict[str, int] = {"temp_dirs_deleted": 0}
                _remove_draft_dir(
                    version_id, active, counts, failures, project_id=project.id
                )
                result["temp_dirs_deleted"] += counts["temp_dirs_deleted"]
        assets = list(
            session.scalars(
                select(Asset).where(Asset.project_id == project.id)
            ).all()
        )
        if changed:
            project.updated_at = current
            project.last_activity_at = current
        session.flush()
        if unpublished:
            _emit_publish_unpublished_event(session, project)
        if assets:
            store = get_asset_store(active)
            deleted_asset_ids = {asset.id for asset in assets}
            node_ids = remove_projected_nodes(
                session,
                project,
                item_types=("asset",),
                ref_ids=deleted_asset_ids,
                reason="project_cleanup",
            )
            result["canvas_items_deleted"] += len(node_ids)
            cleanup_project_id = project.id
            for asset in assets:
                asset_id = asset.id
                append_event(
                    session,
                    cleanup_project_id,
                    "asset.updated",
                    data={
                        "asset_id": str(asset_id),
                        "project_id": str(cleanup_project_id),
                        "status": "deleted",
                        "deleted": True,
                    },
                )
                session.delete(asset)

                def _on_cleanup_file_error(
                    exc: Exception,
                    *,
                    aid: uuid.UUID = asset_id,
                    pid: uuid.UUID = cleanup_project_id,
                ) -> None:
                    _record_failure(
                        failures,
                        "project_cleanup_asset_file",
                        exc,
                        project_id=pid,
                        asset_id=aid,
                    )
                    result["failed"] = len(failures)

                # Unlink files only after the DB delete commits (rollback keeps
                # every surviving asset row's bytes intact).
                schedule_asset_file_deletion(
                    session,
                    store=store,
                    project_id=cleanup_project_id,
                    asset_id=asset_id,
                    on_error=_on_cleanup_file_error,
                )
            session.flush()
            result["assets_deleted"] = len(assets)
            changed = True
        if changed:
            project.updated_at = current
            project.last_activity_at = current
            session.flush()
            _emit_project_updated_event(session, project, "Project deleted")
    after = storage_usage(session, project_id=project.id)["total_bytes"]
    result["bytes_freed"] = max(0, before - after)
    result["failed"] = len(failures)
    logger.info(
        "project cleanup completed",
        extra={
            "action": "project_cleanup_completed",
            "mode": mode,
            "project_id": str(project.id),
            "previews_revoked": result["previews_revoked"],
            "unpublished": result["unpublished"],
            "versions_deleted": result["versions_deleted"],
            "assets_deleted": result["assets_deleted"],
            "runtime_stopped": result["runtime_stopped"],
            "bytes_freed": result["bytes_freed"],
            "failed_count": len(failures),
        },
    )
    return result
