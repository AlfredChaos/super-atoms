"""Asset job worker: upload processing and mock AIGC generation.

State machine: ``queued -> running -> succeeded | failed``; ``queued|running ->
cancelled`` is driven by the API. Jobs are idempotent per job id: only a
``queued`` job is picked up, and a cancellation observed before commit wins
(no ready asset, no orphan files). AIGC uses the mock media adapter unless a
provider explicitly configured otherwise (which fails explicitly).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.db import session_scope
from app.core.errors import AppError
from app.domain.assets import (
    AssetStoreError,
    ProcessedAsset,
    emit_asset_updated,
    emit_job_updated,
    get_asset_store,
    make_mock_image,
    make_mock_video,
    place_ready_asset,
    process_asset_bytes,
)
from app.domain.ids import parse_uuid
from app.domain.locks import lock_project
from app.domain.models import Asset, AssetJob, Project, ProviderConfig
from app.domain.quotas import (
    check_storage_quota,
    lock_owner_quota,
    lock_project_quota,
)
from app.worker.common import redact_text

logger = logging.getLogger("super_atoms.worker.asset_jobs")

DEFAULT_ASSET_JOB_STALE_SECONDS = 900
DEFAULT_ASSET_JOB_MAX_ATTEMPTS = 3


def asset_job_stale_seconds() -> int:
    """Lease timeout for a ``running`` asset job (re-delivery may reclaim it)."""
    raw = os.environ.get("ASSET_JOB_STALE_SECONDS", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_ASSET_JOB_STALE_SECONDS


def asset_job_max_attempts() -> int:
    raw = os.environ.get("ASSET_JOB_MAX_ATTEMPTS", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_ASSET_JOB_MAX_ATTEMPTS


class AssetJobError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _mock_failure_requested(params: Any) -> bool:
    if not isinstance(params, dict):
        return False
    if params.get("mock_fail") in (True, 1, "true", "1", "yes"):
        return True
    return str(params.get("mock_mode") or "").lower() == "fail"


def _store_result(
    store: Any,
    project_id: str,
    asset_id: str,
    processed: ProcessedAsset,
) -> dict[str, Any]:
    content_name = f"content.{processed.ext}"
    content_record = store.put(
        project_id, asset_id, content_name, processed.content, processed.mime, validate_mime=False
    )
    thumbnail_key: str | None = None
    if processed.thumbnail is not None and processed.thumbnail_ext:
        thumb_name = f"thumbnail.{processed.thumbnail_ext}"
        store.put(
            project_id,
            asset_id,
            thumb_name,
            processed.thumbnail,
            processed.thumbnail_mime or "image/webp",
            validate_mime=False,
        )
        thumbnail_key = f"assets/{project_id}/{asset_id}/{thumb_name}"
    return {
        "storage_key": content_record.storage_key,
        "sha256": content_record.sha256,
        "bytes": processed.bytes if hasattr(processed, "bytes") else len(processed.content),
        "mime": processed.mime,
        "width": processed.width,
        "height": processed.height,
        "duration_ms": processed.duration_ms,
        "thumbnail_key": thumbnail_key,
        "thumbnail_mime": processed.thumbnail_mime,
        "text_snapshot": processed.text_snapshot,
        "has_text": processed.has_text,
    }


def _generate(snapshot: dict[str, Any]) -> ProcessedAsset:
    job_kind = snapshot["job_kind"]
    if job_kind == "upload_process":
        data, mime = snapshot["upload_data"], snapshot["upload_mime"]
        return process_asset_bytes(data, mime)
    if _mock_failure_requested(snapshot["params"]):
        raise AssetJobError("mock_generation_failed", "Mock media provider failed as requested")
    adapter = snapshot.get("provider_adapter") or "mock"
    if adapter != "mock":
        raise AssetJobError(
            "media_provider_unavailable",
            f"Media provider adapter {adapter!r} is not available in this build",
        )
    prompt = snapshot.get("prompt") or ""
    seed = str(snapshot["asset_id"])
    if job_kind == "generate_image":
        return make_mock_image(prompt, seed=seed)
    if job_kind == "generate_video":
        duration = None
        params = snapshot.get("params")
        if isinstance(params, dict):
            duration = params.get("duration_ms")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            duration = 3000
        return make_mock_video(prompt, seed=seed, duration_ms=int(duration))
    raise AssetJobError("unsupported_job_type", f"Unsupported asset job type: {job_kind}")


def process_asset_job(job_id: str) -> str:
    """Process one asset job; safe to call repeatedly for the same job id."""
    job_uuid = parse_uuid(job_id)
    if job_uuid is None:
        return "invalid_job_id"

    # Phase 1: claim the queued job in a short transaction.
    with session_scope() as session:
        job = session.scalar(select(AssetJob).where(AssetJob.id == job_uuid))
        if job is None:
            return "not_found"
        # Serialize with asset GC/cleanup before locking asset_jobs/assets rows
        # or writing asset/job events.
        lock_project(session, job.project_id)
        job = session.scalar(
            select(AssetJob)
            .where(AssetJob.id == job_uuid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if job is None:
            return "not_found"
        if job.status == "cancelled":
            return "cancelled"
        now = datetime.now(UTC)
        if job.status in ("succeeded", "failed"):
            return "idempotent"
        if job.status == "running":
            started = job.started_at
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            lease_seconds = asset_job_stale_seconds()
            if started is not None and now - started < timedelta(seconds=lease_seconds):
                # Another worker holds a fresh lease on this job.
                return "idempotent"
            if int(job.attempts or 0) >= asset_job_max_attempts():
                job.status = "failed"
                job.finished_at = now
                job.error = json.dumps(
                    {
                        "code": "asset_job_abandoned",
                        "message": "Asset job exceeded max attempts after repeated crashes",
                    },
                    ensure_ascii=False,
                )
                session.flush()
                emit_job_updated(session, job)
                return "abandoned"
        elif job.status != "queued":
            return "idempotent"
        asset = session.scalar(
            select(Asset)
            .where(Asset.id == job.asset_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if asset is None:
            job.status = "failed"
            job.started_at = job.started_at or datetime.now(UTC)
            job.finished_at = datetime.now(UTC)
            job.error = json.dumps(
                {"code": "asset_not_found", "message": "Asset no longer exists"},
                ensure_ascii=False,
            )
            session.flush()
            emit_job_updated(session, job)
            return "failed"
        job.status = "running"
        job.attempts = int(job.attempts or 0) + 1
        job.started_at = now
        job.error = None
        if asset.status != "archived":
            asset.status = "processing"
            asset.updated_at = now
        session.flush()
        emit_job_updated(session, job)
        emit_asset_updated(session, asset, summary="资产处理中")
        provider_adapter = None
        if job.provider_config_id is not None:
            provider = session.get(ProviderConfig, job.provider_config_id)
            provider_adapter = provider.adapter if provider is not None else None
        upload_data: bytes | None = None
        if job.kind == "upload_process":
            try:
                upload_data = get_asset_store().read_key(asset.storage_key)
            except AssetStoreError:
                upload_data = None
        snapshot: dict[str, Any] = {
            "job_id": str(job.id),
            "job_kind": job.kind,
            "project_id": str(job.project_id),
            "asset_id": str(job.asset_id),
            "asset_storage_key": asset.storage_key,
            "upload_mime": asset.mime,
            "upload_data": upload_data,
            "prompt": job.prompt,
            "params": dict(job.params) if isinstance(job.params, dict) else {},
            "provider_adapter": provider_adapter,
        }

    # Phase 2: file work / mock generation outside any DB transaction.
    processed: ProcessedAsset | None = None
    new_store_info: dict[str, Any] | None = None
    error_payload: dict[str, Any] | None = None
    try:
        if snapshot["job_kind"] == "upload_process" and snapshot["upload_data"] is None:
            raise AssetJobError("upload_not_found", "Uploaded source file is missing")
        processed = _generate(snapshot)
        store = get_asset_store()
        new_store_info = _store_result(
            store, snapshot["project_id"], snapshot["asset_id"], processed
        )
    except AssetJobError as exc:
        error_payload = {"code": exc.code, "message": redact_text(exc.message)}
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("asset job %s failed unexpectedly", job_id, exc_info=True)
        error_payload = {"code": "asset_processing_failed", "message": redact_text(str(exc))}

    # Phase 3: apply result or failure atomically; cancellation wins.
    with session_scope() as session:
        project_uuid = parse_uuid(snapshot.get("project_id"))
        # No parent-row FOR UPDATE here: project_events/child writers take FK
        # KEY SHARE on projects. The project advisory lock serializes quota
        # checks and completion without FK row-lock cycles.
        project = (
            session.scalar(
                select(Project)
                .where(Project.id == project_uuid)
                .execution_options(populate_existing=True)
            )
            if project_uuid is not None
            else None
        )
        if project is not None:
            # Global order: project advisory -> owner advisory -> row locks.
            lock_project_quota(session, project.id)
            lock_owner_quota(session, project.owner_token_hash)
        job = session.scalar(
            select(AssetJob)
            .where(AssetJob.id == job_uuid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if job is None:
            _cleanup_new_keys(new_store_info, snapshot.get("asset_storage_key"))
            return "not_found"
        asset = session.scalar(
            select(Asset)
            .where(Asset.id == job.asset_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if job.status == "cancelled":
            _cleanup_new_keys(new_store_info, snapshot.get("asset_storage_key"))
            return "cancelled"
        if asset is None:
            _cleanup_new_keys(new_store_info, snapshot.get("asset_storage_key"))
            job.status = "failed"
            job.finished_at = datetime.now(UTC)
            job.error = json.dumps(
                {"code": "asset_not_found", "message": "Asset no longer exists"},
                ensure_ascii=False,
            )
            session.flush()
            emit_job_updated(session, job)
            return "failed"
        if error_payload is None and processed is not None and new_store_info is not None:
            delta = int(new_store_info["bytes"]) - int(asset.bytes or 0)
            if delta > 0 and project is not None:
                try:
                    check_storage_quota(
                        session,
                        project=project,
                        additional_bytes=delta,
                        phase="asset_job_complete",
                    )
                except AppError as exc:
                    _cleanup_new_keys(new_store_info, snapshot.get("asset_storage_key"))
                    error_payload = {
                        "code": exc.code,
                        "message": exc.message,
                        "details": exc.details,
                    }
        now = datetime.now(UTC)
        if error_payload is not None or processed is None or new_store_info is None:
            job.status = "failed"
            job.finished_at = now
            job.error = json.dumps(
                error_payload or {"code": "asset_processing_failed", "message": "处理失败"},
                ensure_ascii=False,
            )
            if asset.status != "archived":
                asset.status = "failed"
                asset.updated_at = now
            session.flush()
            emit_job_updated(session, job)
            emit_asset_updated(session, asset, summary="资产处理失败")
            return "failed"

        meta = dict(asset.meta) if isinstance(asset.meta, dict) else {}
        if processed.has_text:
            meta["has_text"] = True
            meta["text"] = processed.text_snapshot
        else:
            meta["has_text"] = False
            meta.pop("text", None)
        if processed.thumbnail_mime:
            meta["thumbnail_mime"] = processed.thumbnail_mime
        else:
            meta.pop("thumbnail_mime", None)
        meta["processed"] = True
        if job.kind != "upload_process":
            meta["is_mock"] = True

        asset.mime = processed.mime
        asset.storage_key = new_store_info["storage_key"]
        asset.bytes = int(new_store_info["bytes"])
        asset.sha256 = new_store_info["sha256"]
        asset.width = processed.width
        asset.height = processed.height
        asset.duration_ms = processed.duration_ms
        asset.meta = meta
        asset.status = "ready"
        asset.updated_at = now
        job.status = "succeeded"
        job.finished_at = now
        job.error = None
        session.flush()
        place_ready_asset(session, asset)
        emit_job_updated(session, job)
        emit_asset_updated(session, asset, summary="资产已就绪")

    # Delete the raw upload after the durable transition succeeded.
    if (
        new_store_info is not None
        and snapshot.get("asset_storage_key")
        and new_store_info["storage_key"] != snapshot["asset_storage_key"]
    ):
        _delete_key_quietly(snapshot["asset_storage_key"])
    return "succeeded"


def _cleanup_new_keys(
    new_store_info: dict[str, Any] | None, old_key: str | None
) -> None:
    if not new_store_info:
        return
    content_key = new_store_info.get("storage_key")
    if content_key and content_key != old_key:
        _delete_key_quietly(content_key)
    thumb_key = new_store_info.get("thumbnail_key")
    if thumb_key:
        _delete_key_quietly(thumb_key)


def _delete_key_quietly(storage_key: str) -> None:
    try:
        get_asset_store().delete_key(storage_key)
    except Exception:
        logger.debug("failed to delete asset key %s", storage_key, exc_info=True)


__all__ = ["AssetJobError", "process_asset_job"]
