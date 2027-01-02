"""CAP-10b (#187): version/asset/preview/build-log retention and GC."""

from __future__ import annotations

import io
import logging
import os
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from PIL import Image
from s1_06_helpers import (
    APP_DOMAIN,
    bootstrap_project,
    events_of,
    insert_artifact,
    insert_version,
)
from sqlalchemy.orm import Session
from support import execute, query

from app.api import home as home_api
from app.core.config import get_settings, reset_settings_cache
from app.core.db import get_session_factory, session_scope
from app.core.errors import AppError
from app.domain import assets as assets_domain
from app.domain import canvas as canvas_domain
from app.domain import messages as messages_domain
from app.domain import publishing as publishing_domain
from app.domain import retention as retention_domain
from app.domain.assets import asset_dict, get_asset_store
from app.domain.canvas import canvas_snapshot
from app.domain.home_router import HomeRouteDecision
from app.domain.idempotency import IdempotencyRequest, request_fingerprint
from app.domain.models import (
    Artifact,
    Asset,
    AssetJob,
    Build,
    CanvasItem,
    Conversation,
    Message,
    Project,
    Version,
    VersionAsset,
)
from app.domain.quotas import storage_usage
from app.domain.retention import (
    cleanup_project,
    restore_deleted_version,
    run_retention_gc,
    set_version_pinned,
)
from app.domain.serialize import iso
from app.domain.versions import version_detail, version_diff
from app.domain.workspace import create_project, ensure_owner, set_default_project
from app.main import create_app


def _set_env(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    reset_settings_cache()


def _now() -> datetime:
    return datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


def _new_project(owner_hash: str, name: str = "GC 测试项目") -> uuid.UUID:
    with session_scope() as session:
        ensure_owner(session, owner_hash)
        project = create_project(
            session,
            owner_hash,
            name=name,
            description="",
            priority="P1",
            tags=[],
        )
        return project.id


def _insert_version(
    project_id: uuid.UUID,
    *,
    number: int,
    status: str = "verified",
    created_at: datetime | None = None,
    deleted_at: datetime | None = None,
    pinned: bool = False,
    preview_enabled: bool = False,
    preview_slug: str | None = None,
    preview_expires_at: datetime | None = None,
    parent_version_id: uuid.UUID | None = None,
    restored_from_version_id: uuid.UUID | None = None,
    files: dict[str, Any] | None = None,
) -> uuid.UUID:
    created = created_at or _now()
    with session_scope() as session:
        version = Version(
            project_id=project_id,
            number=number,
            status=status,
            branch="main",
            source_type="chat",
            summary=f"V{number}",
            files=files if files is not None else {"index.html": "x" * 32},
            entry_file="index.html",
            pages=[{"path": "/"}],
            preview_slug=preview_slug,
            preview_enabled=preview_enabled,
            preview_expires_at=preview_expires_at,
            pinned=pinned,
            deleted_at=deleted_at,
            parent_version_id=parent_version_id,
            restored_from_version_id=restored_from_version_id,
            verified_at=created if status == "verified" else None,
            created_at=created,
            updated_at=created,
        )
        session.add(version)
        session.flush()
        return version.id


def _bulk_insert_versions(
    project_id: uuid.UUID, specs: list[dict[str, Any]]
) -> list[uuid.UUID]:
    with session_scope() as session:
        versions = []
        for spec in specs:
            created = spec.get("created_at") or _now()
            status = spec.get("status", "verified")
            versions.append(
                Version(
                    project_id=project_id,
                    number=spec["number"],
                    status=status,
                    branch="main",
                    source_type="chat",
                    summary=f"V{spec['number']}",
                    files={"index.html": "x" * 32},
                    entry_file="index.html",
                    pages=[{"path": "/"}],
                    preview_enabled=False,
                    pinned=bool(spec.get("pinned", False)),
                    deleted_at=spec.get("deleted_at"),
                    verified_at=created if status == "verified" else None,
                    created_at=created,
                    updated_at=created,
                )
            )
        session.add_all(versions)
        session.flush()
        return [version.id for version in versions]


def _bulk_insert_referenced_assets(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    *,
    count: int,
    created_at: datetime,
    status: str = "archived",
) -> list[uuid.UUID]:
    with session_scope() as session:
        assets = []
        for index in range(count):
            asset_id = uuid.uuid4()
            assets.append(
                Asset(
                    id=asset_id,
                    project_id=project_id,
                    kind="image",
                    source="upload",
                    status=status,
                    original_filename=f"bulk-{index}.png",
                    storage_key=f"assets/{project_id}/{asset_id}/upload.png",
                    mime="image/png",
                    bytes=10,
                    sha256="b" * 64,
                    meta={},
                    created_by="owner",
                    created_at=created_at,
                    updated_at=created_at,
                )
            )
        session.add_all(assets)
        session.flush()
        session.add_all(
            [
                VersionAsset(
                    version_id=version_id,
                    asset_id=asset.id,
                    path=f"public/assets/bulk-{index}.png",
                    sha256="c" * 64,
                )
                for index, asset in enumerate(assets)
            ]
        )
        session.flush()
        return [asset.id for asset in assets]


def _insert_artifact(
    project_id: uuid.UUID, version_id: uuid.UUID, *, total_bytes: int = 128
) -> uuid.UUID:
    with session_scope() as session:
        artifact = Artifact(
            project_id=project_id,
            version_id=version_id,
            files=[{"path": "index.html", "encoding": "utf8", "content": "a" * total_bytes}],
            total_bytes=total_bytes,
            file_count=1,
        )
        session.add(artifact)
        session.flush()
        return artifact.id


def _insert_build(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    *,
    status: str = "passed",
    log: str | None = None,
    created_at: datetime | None = None,
) -> uuid.UUID:
    created = created_at or _now()
    with session_scope() as session:
        build = Build(
            project_id=project_id,
            version_id=version_id,
            status=status,
            duration_ms=100,
            log=log,
            started_at=created,
            finished_at=created,
            created_at=created,
        )
        session.add(build)
        session.flush()
        return build.id


def _create_asset(
    project_id: uuid.UUID,
    *,
    bytes_len: int = 64,
    created_at: datetime | None = None,
    status: str = "ready",
) -> tuple[uuid.UUID, str, int]:
    settings = get_settings()
    store = get_asset_store(settings)
    asset_id = uuid.uuid4()
    content = b"x" * bytes_len
    record = store.put(
        str(project_id),
        str(asset_id),
        "upload.png",
        content,
        "image/png",
        validate_mime=False,
    )
    created = created_at or _now()
    with session_scope() as session:
        session.add(
            Asset(
                id=asset_id,
                project_id=project_id,
                kind="image",
                source="upload",
                status=status,
                original_filename="upload.png",
                storage_key=record.storage_key,
                mime="image/png",
                bytes=len(content),
                sha256=record.sha256,
                meta={},
                created_by="owner",
                created_at=created,
                updated_at=created,
            )
        )
        session.flush()
    return asset_id, record.storage_key, len(content)


def _ref_version(version_id: uuid.UUID, asset_id: uuid.UUID) -> None:
    with session_scope() as session:
        session.add(
            VersionAsset(
                version_id=version_id,
                asset_id=asset_id,
                path="public/assets/a.png",
                sha256="a" * 64,
            )
        )
        session.flush()


def _run_gc(owner_hash: str | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    with session_scope() as session:
        return run_retention_gc(session, owner_token_hash=owner_hash, now=now)


def _storage(project_id: uuid.UUID) -> int:
    with session_scope() as session:
        return storage_usage(session, project_id=project_id)["total_bytes"]


def _canvas_revision(project_id: uuid.UUID) -> int:
    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        return int(project.canvas_revision)


def _insert_canvas_node(
    project_id: uuid.UUID,
    *,
    item_type: str,
    ref_id: uuid.UUID,
    x: float = 0.0,
    y: float = 0.0,
) -> uuid.UUID:
    node_id = uuid.uuid4()
    with session_scope() as session:
        session.add(
            CanvasItem(
                id=node_id,
                project_id=project_id,
                item_type=item_type,
                ref_id=ref_id,
                x=x,
                y=y,
                width=160.0,
                height=100.0,
                z_index=1,
                data={},
            )
        )
        session.flush()
    return node_id


def _asset_dir_exists(project_id: uuid.UUID, asset_id: uuid.UUID) -> bool:
    store = get_asset_store(get_settings())
    return (store.assets_root / str(project_id) / str(asset_id)).exists()


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_version_retention_published_pinned_soft_delete_and_purge(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=3,
        RETENTION_TRASH_DAYS=7,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=30,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_versions"
    project_id = _new_project(owner, "版本保留")
    now = _now()
    versions = {}
    for number in range(1, 7):
        versions[number] = _insert_version(
            project_id,
            number=number,
            created_at=now - timedelta(days=30 - number),
        )
    v1, v2, v3, v4, v5, v6 = (versions[i] for i in range(1, 7))
    with session_scope() as session:
        project = session.get(Project, project_id)
        version = session.get(Version, v2)
        set_version_pinned(session, project=project, version=version, pinned=True, now=now)
    execute(
        provider_configured,
        "UPDATE projects SET published_version_id = %s, head_version_id = %s WHERE id = %s",
        (v1, v6, project_id),
    )
    with session_scope() as session:
        target = session.get(Version, v3)
        assert target is not None
        target.preview_enabled = True
        target.preview_slug = "gcpreview1234567890"
        target.preview_expires_at = now + timedelta(days=1)
        session.flush()
    artifact_id = _insert_artifact(project_id, v3, total_bytes=321)
    log_text = "log-" + "x" * 100
    build_id = _insert_build(project_id, v3, log=log_text, created_at=now - timedelta(days=2))
    draft_dir = Path(get_settings().data_dir) / "drafts" / str(v3)
    draft_dir.mkdir(parents=True, exist_ok=True)
    (draft_dir / "index.html").write_text("draft", encoding="utf-8")
    before = _storage(project_id)

    first = _run_gc(owner, now=now)
    assert first["versions_soft_deleted"] == 1
    assert first["versions_purged"] == 0
    assert first["failed"] == 0
    rows = {
        r[0]: r[1]
        for r in query(
            provider_configured,
            "SELECT number, deleted_at IS NOT NULL FROM versions WHERE project_id = %s",
            (project_id,),
        )
    }
    assert rows == {1: False, 2: False, 3: True, 4: False, 5: False, 6: False}
    assert query(
        provider_configured,
        "SELECT preview_enabled, preview_expires_at FROM versions WHERE id = %s",
        (v3,),
    ) == [(False, None)]
    assert _storage(project_id) == before
    assert not draft_dir.exists()

    with session_scope() as session:
        project = session.get(Project, project_id)
        from app.domain.versions import list_versions

        listed, _ = list_versions(
            session, project, status=None, branch=None, limit=50, cursor=None
        )
        assert [version.number for version in listed] == [6, 5, 4, 2, 1]

    second = _run_gc(owner, now=now + timedelta(days=1))
    assert second["versions_purged"] == 0
    assert query(
        provider_configured, "SELECT id FROM versions WHERE id = %s", (v3,)
    ) == [(v3,)]

    purge_at = now + timedelta(days=8)
    third = _run_gc(owner, now=purge_at)
    assert third["versions_purged"] == 1
    assert third["artifacts_purged"] == 1
    assert third["builds_purged"] == 1
    assert third["failed"] == 0
    expected_freed = 321 + len(log_text.encode("utf-8")) + len(("x" * 32).encode("utf-8"))
    assert third["bytes_freed"] == expected_freed
    assert before - _storage(project_id) == expected_freed
    assert query(provider_configured, "SELECT id FROM versions WHERE id = %s", (v3,)) == []
    assert query(
        provider_configured, "SELECT id FROM artifacts WHERE id = %s", (artifact_id,)
    ) == []
    assert query(provider_configured, "SELECT id FROM builds WHERE id = %s", (build_id,)) == []
    assert {
        r[0]
        for r in query(
            provider_configured, "SELECT id FROM versions WHERE project_id = %s", (project_id,)
        )
    } == {v1, v2, v4, v5, v6}
    storage_after = _storage(project_id)

    fourth = _run_gc(owner, now=purge_at)
    assert fourth["versions_soft_deleted"] == 0
    assert fourth["versions_purged"] == 0
    assert fourth["artifacts_purged"] == 0
    assert fourth["builds_purged"] == 0
    assert fourth["bytes_freed"] == 0
    assert fourth["failed"] == 0
    assert _storage(project_id) == storage_after


def test_version_retention_boundary_n_minus_one_and_n_plus_one(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=3,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_boundary"
    project_id = _new_project(owner)
    now = _now()
    v1 = _insert_version(project_id, number=1, created_at=now - timedelta(days=5))
    v2 = _insert_version(project_id, number=2, created_at=now - timedelta(days=4))
    v3 = _insert_version(project_id, number=3, created_at=now - timedelta(days=3))
    exact = _run_gc(owner, now=now)
    assert exact["versions_soft_deleted"] == 0
    v4 = _insert_version(project_id, number=4, created_at=now - timedelta(days=2))
    other_owner = "owner_gc_boundary_other"
    other_project = _new_project(other_owner, "其他 owner 边界")
    other_versions = [
        _insert_version(
            other_project, number=number, created_at=now - timedelta(days=6 - number)
        )
        for number in range(1, 5)
    ]
    over = _run_gc(owner, now=now)
    assert over["versions_soft_deleted"] == 1
    rows = {
        r[0]: (r[1], r[2])
        for r in query(
            provider_configured,
            "SELECT id::text, number, deleted_at IS NOT NULL FROM versions "
            "WHERE project_id = %s",
            (project_id,),
        )
    }
    assert rows == {
        str(v1): (1, True),
        str(v2): (2, False),
        str(v3): (3, False),
        str(v4): (4, False),
    }
    assert query(
        provider_configured,
        "SELECT COUNT(*) FROM versions WHERE project_id = %s AND deleted_at IS NOT NULL",
        (other_project,),
    ) == [(0,)]
    other_result = _run_gc(other_owner, now=now)
    assert other_result["versions_soft_deleted"] == 1
    assert query(
        provider_configured,
        "SELECT id FROM versions WHERE id = %s",
        (other_versions[0],),
    ) == [(other_versions[0],)]


def test_draft_failed_ttl_protects_building_and_trash_restore(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=7,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_drafts"
    project_id = _new_project(owner, "草稿清理")
    now = _now()
    old_draft = _insert_version(
        project_id,
        number=1,
        status="draft",
        created_at=now - timedelta(days=8),
    )
    old_failed = _insert_version(
        project_id,
        number=2,
        status="failed",
        created_at=now - timedelta(days=8),
    )
    fresh_draft = _insert_version(
        project_id,
        number=3,
        status="draft",
        created_at=now - timedelta(days=1),
    )
    building = _insert_version(
        project_id,
        number=4,
        status="draft",
        created_at=now - timedelta(days=8),
    )
    _insert_build(project_id, building, status="running", created_at=now - timedelta(days=8))
    result = _run_gc(owner, now=now)
    assert result["versions_soft_deleted"] == 2
    rows = {
        r[0]: (r[1], r[2])
        for r in query(
            provider_configured,
            "SELECT id::text, number, deleted_at IS NOT NULL FROM versions "
            "WHERE project_id = %s",
            (project_id,),
        )
    }
    assert rows == {
        str(old_draft): (1, True),
        str(old_failed): (2, True),
        str(fresh_draft): (3, False),
        str(building): (4, False),
    }

    with session_scope() as session:
        project = session.get(Project, project_id)
        restored = restore_deleted_version(
            session, project=project, version_id=old_draft, now=now
        )
        assert restored.deleted_at is None
        set_version_pinned(session, project=project, version=restored, pinned=True, now=now)

    later = now + timedelta(days=8)
    second = _run_gc(owner, now=later)
    assert second["versions_purged"] == 1
    assert second["versions_soft_deleted"] == 1
    rows2 = {
        r[0]: (r[1], r[2])
        for r in query(
            provider_configured,
            "SELECT id::text, number, deleted_at IS NOT NULL FROM versions "
            "WHERE project_id = %s",
            (project_id,),
        )
    }
    assert rows2 == {
        str(old_draft): (1, False),
        str(fresh_draft): (3, True),
        str(building): (4, False),
    }
    assert query(
        provider_configured, "SELECT id FROM versions WHERE id = %s", (old_failed,)
    ) == []


def test_asset_gc_reference_protection_and_owner_isolation(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_assets"
    project_id = _new_project(owner, "资产 GC")
    now = _now()
    old = now - timedelta(days=10)
    fresh = now - timedelta(days=1)
    old_asset, _, old_bytes = _create_asset(project_id, bytes_len=100, created_at=old)
    fresh_asset, _, _ = _create_asset(project_id, bytes_len=100, created_at=fresh)

    published_version = _insert_version(project_id, number=1, created_at=old)
    published_asset, _, _ = _create_asset(project_id, bytes_len=120, created_at=old)
    _ref_version(published_version, published_asset)
    execute(
        provider_configured,
        "UPDATE projects SET published_version_id = %s WHERE id = %s",
        (published_version, project_id),
    )

    pinned_version = _insert_version(project_id, number=2, created_at=old)
    pinned_asset, _, _ = _create_asset(project_id, bytes_len=130, created_at=old)
    _ref_version(pinned_version, pinned_asset)
    with session_scope() as session:
        project = session.get(Project, project_id)
        version = session.get(Version, pinned_version)
        set_version_pinned(session, project=project, version=version, pinned=True, now=now)

    draft_version = _insert_version(
        project_id, number=3, status="draft", created_at=fresh
    )
    draft_asset, _, _ = _create_asset(project_id, bytes_len=140, created_at=old)
    _ref_version(draft_version, draft_asset)

    canvas_asset, _, _ = _create_asset(project_id, bytes_len=150, created_at=old)
    with session_scope() as session:
        session.add(
            CanvasItem(
                project_id=project_id,
                item_type="asset",
                ref_id=canvas_asset,
                x=0,
                y=0,
                width=10,
                height=10,
                z_index=0,
                data={},
            )
        )
        session.flush()

    job_asset, _, _ = _create_asset(project_id, bytes_len=160, created_at=old)
    with session_scope() as session:
        session.add(
            AssetJob(
                project_id=project_id,
                asset_id=job_asset,
                kind="upload_process",
                params={},
                status="running",
                started_at=now,
            )
        )
        session.flush()

    other_owner = "owner_gc_assets_other"
    other_project = _new_project(other_owner, "其他 owner")
    other_asset, _, _ = _create_asset(other_project, bytes_len=90, created_at=old)

    before = _storage(project_id)
    result = _run_gc(owner, now=now)
    assert result["assets_deleted"] == 1
    assert result["assets_archived"] == 2
    assert result["assets_protected"] == 2
    assert result["assets_skipped"] == 1
    assert result["failed"] == 0
    assert before - _storage(project_id) == old_bytes
    statuses = dict(
        query(
            provider_configured,
            "SELECT id::text, status FROM assets WHERE project_id = %s",
            (project_id,),
        )
    )
    assert str(old_asset) not in statuses
    assert statuses[str(fresh_asset)] == "ready"
    assert statuses[str(published_asset)] == "archived"
    assert statuses[str(pinned_asset)] == "archived"
    assert statuses[str(draft_asset)] == "ready"
    assert statuses[str(canvas_asset)] == "ready"
    assert statuses[str(job_asset)] == "ready"
    assert not _asset_dir_exists(project_id, old_asset)
    assert _asset_dir_exists(project_id, published_asset)
    assert query(
        provider_configured,
        "SELECT status FROM assets WHERE id = %s",
        (other_asset,),
    ) == [("ready",)]
    assert _asset_dir_exists(other_project, other_asset)

    other_result = _run_gc(other_owner, now=now)
    assert other_result["assets_deleted"] == 1
    assert _asset_dir_exists(other_project, other_asset) is False

    later = now + timedelta(days=60)
    _run_gc(owner, now=later)
    statuses_later = dict(
        query(
            provider_configured,
            "SELECT id::text, status FROM assets WHERE project_id = %s",
            (project_id,),
        )
    )
    assert str(published_asset) in statuses_later
    assert statuses_later[str(published_asset)] == "archived"
    assert str(pinned_asset) in statuses_later
    assert statuses_later[str(pinned_asset)] == "archived"
    assert _asset_dir_exists(project_id, published_asset)
    assert _asset_dir_exists(project_id, pinned_asset)
    assert str(fresh_asset) not in statuses_later
    assert str(draft_asset) in statuses_later
    assert str(canvas_asset) in statuses_later
    assert str(job_asset) in statuses_later


def test_gc_releases_cap10a_storage_quota(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
        QUOTA_APP_STORAGE_BYTES=300,
        QUOTA_OWNER_STORAGE_BYTES=0,
        QUOTA_MAX_ASSETS_PER_PROJECT=0,
    )
    monkeypatch.setattr("app.api.assets._enqueue_asset_job", lambda *_, **__: None)
    with TestClient(create_app()) as client:
        _, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        response = client.post("/api/projects", headers=headers, json={"name": "配额释放"})
        assert response.status_code == 201, response.text
        project_id = uuid.UUID(response.json()["id"])
        owner_hash = query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (project_id,),
        )[0][0]
        _create_asset(project_id, bytes_len=250, created_at=_now() - timedelta(days=10))
        blocked = client.post(
            f"/api/projects/{project_id}/assets",
            headers=headers,
            files={"file": ("a.png", _png(), "image/png")},
        )
        assert blocked.status_code == 413, blocked.text
        assert blocked.json()["error"]["code"] == "storage_quota_exceeded"

        result = _run_gc(owner_hash, now=_now())
        assert result["assets_deleted"] == 1
        assert result["bytes_freed"] == 250
        assert _storage(project_id) == 0
        allowed = client.post(
            f"/api/projects/{project_id}/assets",
            headers=headers,
            files={"file": ("a.png", _png(), "image/png")},
        )
        assert allowed.status_code == 202, allowed.text


def test_preview_link_ttl_expiry_refresh_rotate_and_published_unaffected(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_PREVIEW_TTL_DAYS=2,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    with TestClient(create_app()) as client:
        project, headers, _cookie = bootstrap_project(client, name="预览 TTL")
        project_id = project["id"]
        version_id = insert_version(provider_configured, project_id, number=1)
        insert_artifact(provider_configured, project_id, version_id)
        preview = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert preview.status_code == 200, preview.text
        body = preview.json()
        slug = body["preview_slug"]
        expires_at = datetime.fromisoformat(body["preview_expires_at"].replace("Z", "+00:00"))
        remaining = expires_at - datetime.now(UTC)
        assert timedelta(days=1, hours=23) < remaining <= timedelta(days=2, minutes=1)
        preview_host = f"pv-{slug}.{APP_DOMAIN}"
        assert client.get("/", headers={"Host": preview_host}).status_code == 200

        published = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "preview-ttl-app"},
        )
        assert published.status_code == 200, published.text
        publish_host = f"preview-ttl-app.{APP_DOMAIN}"
        assert client.get("/", headers={"Host": publish_host}).status_code == 200
        assert query(
            provider_configured,
            "SELECT preview_expires_at > %s FROM versions WHERE id = %s",
            (expires_at, version_id),
        ) == [(True,)]

        execute(
            provider_configured,
            "UPDATE versions SET preview_expires_at = now() - interval '1 minute' "
            "WHERE id = %s",
            (version_id,),
        )
        expired = client.get("/", headers={"Host": preview_host})
        assert expired.status_code == 410, expired.text
        error = expired.json()["error"]
        assert error["code"] == "preview_expired"
        assert "regenerate" in error["message"] and "republish" in error["message"]
        assert error["details"]["hint"] == "regenerate_preview_link_or_republish"
        assert error["details"]["expired_at"] is not None
        assert client.get("/sdk.js", headers={"Host": preview_host}).status_code == 410
        apps = client.get(
            f"/api/apps/pv-{slug}/state?client_id=c1", headers={"Host": preview_host}
        )
        assert apps.status_code == 410, apps.text
        assert apps.json()["error"]["code"] == "preview_expired"
        assert client.get("/", headers={"Host": publish_host}).status_code == 200

        versions = client.get(
            f"/api/projects/{project_id}/versions", headers=headers
        ).json()["items"]
        expired_summary = next(item for item in versions if item["id"] == version_id)
        assert expired_summary["preview_url"] is None
        assert expired_summary["preview_enabled"] is True
        assert expired_summary["preview_expires_at"] is not None

        republished = client.post(
            f"/api/projects/{project_id}/publish",
            headers=headers,
            json={"version_id": version_id, "slug": "preview-ttl-app"},
        )
        assert republished.status_code == 200, republished.text
        assert query(
            provider_configured,
            "SELECT preview_expires_at > now() FROM versions WHERE id = %s",
            (version_id,),
        ) == [(True,)]
        assert client.get("/", headers={"Host": preview_host}).status_code == 200
        assert client.get("/", headers={"Host": publish_host}).status_code == 200
        refreshed_list = client.get(
            f"/api/projects/{project_id}/versions", headers=headers
        ).json()["items"]
        republished_summary = next(
            item for item in refreshed_list if item["id"] == version_id
        )
        assert republished_summary["preview_url"] == f"https://{preview_host}"
        preview_events = events_of(provider_configured, project_id, "preview.updated")
        assert preview_events[-1]["payload"]["preview_enabled"] is True
        assert preview_events[-1]["payload"]["preview_expires_at"] is not None

        execute(
            provider_configured,
            "UPDATE versions SET preview_expires_at = now() - interval '1 minute' "
            "WHERE id = %s",
            (version_id,),
        )
        assert client.get("/", headers={"Host": preview_host}).status_code == 410
        refreshed = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": False},
        )
        assert refreshed.status_code == 200, refreshed.text
        refreshed_body = refreshed.json()
        assert refreshed_body["preview_slug"] == slug
        assert datetime.fromisoformat(
            refreshed_body["preview_expires_at"].replace("Z", "+00:00")
        ) > datetime.now(UTC)
        assert client.get("/", headers={"Host": preview_host}).status_code == 200

        rotated = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": True},
        )
        assert rotated.status_code == 200, rotated.text
        new_slug = rotated.json()["preview_slug"]
        assert new_slug != slug
        assert client.get("/", headers={"Host": preview_host}).status_code == 404
        assert (
            client.get("/", headers={"Host": f"pv-{new_slug}.{APP_DOMAIN}"}).status_code
            == 200
        )

        monkeypatch.setenv("RETENTION_PREVIEW_TTL_DAYS", "0")
        reset_settings_cache()
        no_expiry = client.post(
            f"/api/projects/{project_id}/versions/{version_id}/preview-link",
            headers=headers,
            json={"rotate": True},
        )
        assert no_expiry.status_code == 200, no_expiry.text
        assert no_expiry.json()["preview_expires_at"] is None


def test_build_log_artifact_draft_and_orphan_file_gc(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=20,
        RETENTION_DRAFT_TTL_DAYS=7,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=30,
        RETENTION_ORPHAN_FILE_TTL_DAYS=7,
        RETENTION_TEMP_TTL_DAYS=1,
    )
    owner = "owner_gc_logs"
    project_id = _new_project(owner, "日志与孤儿清理")
    now = _now()
    old_failed = _insert_version(
        project_id,
        number=1,
        status="failed",
        created_at=now - timedelta(days=10),
        files={"index.html": "f" * 40},
    )
    artifact_id = _insert_artifact(project_id, old_failed, total_bytes=333)
    old_log = "old-log-" + "y" * 500
    _insert_build(
        project_id, old_failed, status="failed", log=old_log, created_at=now - timedelta(days=40)
    )
    live_version = _insert_version(project_id, number=2, created_at=now)
    fresh_log = "fresh-log-" + "z" * 30
    _insert_build(project_id, live_version, log=fresh_log, created_at=now - timedelta(days=5))
    failed_draft_dir = Path(get_settings().data_dir) / "drafts" / str(old_failed)
    failed_draft_dir.mkdir(parents=True, exist_ok=True)
    (failed_draft_dir / "index.html").write_text("draft", encoding="utf-8")

    assets_root = get_asset_store(get_settings()).assets_root
    orphan_dir = assets_root / str(project_id) / str(uuid.uuid4())
    orphan_dir.mkdir(parents=True, exist_ok=True)
    orphan_file = orphan_dir / "upload.png"
    orphan_file.write_bytes(b"orphan")
    old_ts = (now - timedelta(days=10)).timestamp()
    os.utime(orphan_file, (old_ts, old_ts))
    fresh_orphan_dir = assets_root / str(project_id) / str(uuid.uuid4())
    fresh_orphan_dir.mkdir(parents=True, exist_ok=True)
    fresh_orphan = fresh_orphan_dir / "upload.png"
    fresh_orphan.write_bytes(b"fresh")
    os.utime(fresh_orphan, (now.timestamp(), now.timestamp()))
    live_asset, _, _ = _create_asset(project_id, bytes_len=70, created_at=now)
    live_asset_dir = assets_root / str(project_id) / str(live_asset)
    live_asset_file = live_asset_dir / "upload.png"
    os.utime(live_asset_file, (old_ts, old_ts))
    temp_upload = live_asset_dir / ".upload-stale"
    temp_upload.write_bytes(b"tmp")
    os.utime(temp_upload, (old_ts, old_ts))

    drafts_root = Path(get_settings().data_dir) / "drafts"
    orphan_draft = drafts_root / str(uuid.uuid4())
    orphan_draft.mkdir(parents=True, exist_ok=True)
    (orphan_draft / "a.txt").write_text("a", encoding="utf-8")
    os.utime(orphan_draft, (old_ts, old_ts))
    fresh_draft = drafts_root / str(uuid.uuid4())
    fresh_draft.mkdir(parents=True, exist_ok=True)
    (fresh_draft / "a.txt").write_text("a", encoding="utf-8")
    os.utime(fresh_draft, (now.timestamp(), now.timestamp()))

    before = _storage(project_id)
    result = _run_gc(now=now)
    assert result["failed"] == 0
    assert result["versions_soft_deleted"] == 1
    assert result["build_logs_cleared"] == 1
    assert result["orphan_files_deleted"] == 2
    assert result["temp_dirs_deleted"] == 2
    assert query(
        provider_configured, "SELECT log FROM builds WHERE version_id = %s", (live_version,)
    ) == [(fresh_log,)]
    assert query(
        provider_configured,
        "SELECT log FROM builds WHERE version_id = %s",
        (old_failed,),
    ) == [(None,)]
    assert old_log not in str(
        query(provider_configured, "SELECT log FROM builds WHERE version_id = %s", (old_failed,))
    )
    assert not orphan_file.exists()
    assert fresh_orphan.exists()
    assert live_asset_file.exists()
    assert not temp_upload.exists()
    assert not orphan_draft.exists()
    assert fresh_draft.exists()
    assert not failed_draft_dir.exists()
    assert before - _storage(project_id) == len(old_log.encode("utf-8"))
    assert query(
        provider_configured, "SELECT id FROM artifacts WHERE id = %s", (artifact_id,)
    ) == [(artifact_id,)]

    purge_at = now + timedelta(days=8)
    before_purge = _storage(project_id)
    purged = _run_gc(owner, now=purge_at)
    assert purged["versions_purged"] == 1
    assert purged["artifacts_purged"] == 1
    assert purged["builds_purged"] == 1
    assert query(
        provider_configured, "SELECT id FROM artifacts WHERE id = %s", (artifact_id,)
    ) == []
    remaining = _storage(project_id)
    assert remaining < before
    assert purged["bytes_freed"] == before_purge - remaining
    again = _run_gc(owner, now=purge_at)
    assert again["versions_purged"] == 0
    assert again["orphan_files_deleted"] == 0
    assert again["temp_dirs_deleted"] == 0
    assert again["bytes_freed"] == 0


def test_project_cleanup_hook_archive_delete_and_idempotency(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_cleanup"
    project_id = _new_project(owner, "项目清理")
    other_project = _new_project(owner, "另一个项目")
    now = _now()
    version = _insert_version(
        project_id,
        number=1,
        created_at=now,
        preview_enabled=True,
        preview_slug="cleanuppreview12345",
        preview_expires_at=now + timedelta(days=1),
    )
    artifact_id = _insert_artifact(project_id, version, total_bytes=222)
    build_id = _insert_build(project_id, version, log="cleanup-log-" + "q" * 50, created_at=now)
    asset_id, _, _ = _create_asset(project_id, bytes_len=180, created_at=now)
    asset_node_id = uuid.uuid4()
    with session_scope() as session:
        session.add(
            CanvasItem(
                id=asset_node_id,
                project_id=project_id,
                item_type="asset",
                ref_id=asset_id,
                x=0,
                y=0,
                width=10,
                height=10,
                z_index=0,
                data={},
            )
        )
        session.flush()
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s, published_version_id = %s, slug = %s, "
        "published_entry_route = '/', published_at = now() WHERE id = %s",
        (version, version, "cleanup-hook-app", project_id),
    )
    other_version = _insert_version(other_project, number=1, created_at=now)
    other_asset, _, _ = _create_asset(other_project, bytes_len=90, created_at=now)
    before = _storage(project_id)
    other_before = _storage(other_project)

    with TestClient(create_app()) as client:
        assert (
            client.get(
                "/", headers={"Host": f"pv-cleanuppreview12345.{APP_DOMAIN}"}
            ).status_code
            == 200
        )
        assert (
            client.get("/", headers={"Host": f"cleanup-hook-app.{APP_DOMAIN}"}).status_code
            == 200
        )
        with session_scope() as session:
            project = session.get(Project, project_id)
            archived = cleanup_project(session, project, mode="archive", now=now)
        assert archived["previews_revoked"] == 1
        assert archived["unpublished"] == 1
        assert archived["versions_deleted"] == 0
        assert archived["assets_deleted"] == 0
        assert archived["bytes_freed"] == 0
        assert archived["failed"] == 0
        assert query(
            provider_configured,
            "SELECT preview_enabled, preview_slug, preview_expires_at FROM versions WHERE id = %s",
            (version,),
        ) == [(False, None, None)]
        assert query(
            provider_configured,
            "SELECT published_version_id, head_version_id::text FROM projects WHERE id = %s",
            (project_id,),
        ) == [(None, str(version))]
        assert query(
            provider_configured, "SELECT id FROM artifacts WHERE id = %s", (artifact_id,)
        ) == [(artifact_id,)]
        assert query(provider_configured, "SELECT id FROM builds WHERE id = %s", (build_id,)) == [
            (build_id,)
        ]
        assert query(
            provider_configured, "SELECT status FROM assets WHERE id = %s", (asset_id,)
        ) == [("ready",)]
        assert _asset_dir_exists(project_id, asset_id)
        assert _storage(project_id) == before
        preview_events = events_of(provider_configured, project_id, "preview.updated")
        assert len(preview_events) == 1
        assert preview_events[0]["payload"] == {
            "version_id": str(version),
            "preview_slug": None,
            "preview_url": None,
            "preview_enabled": False,
            "preview_expires_at": None,
        }
        publish_events = events_of(provider_configured, project_id, "publish.updated")
        assert len(publish_events) == 1
        assert publish_events[0]["payload"]["project_id"] == str(project_id)
        assert publish_events[0]["payload"]["published_version_id"] is None
        assert publish_events[0]["payload"]["published_url"] is None
        assert publish_events[0]["payload"]["published_entry_route"] == "/"
        assert publish_events[0]["payload"]["published_at"] is not None
        assert publish_events[0]["payload"]["slug"] == "cleanup-hook-app"
        project_events = events_of(provider_configured, project_id, "project.updated")
        assert len(project_events) == 1
        assert project_events[0]["payload"]["summary"] == "Project archived"
        assert project_events[0]["payload"]["head_version_id"] == str(version)
        assert project_events[0]["payload"]["published_version_id"] is None
        assert events_of(provider_configured, project_id, "asset.updated") == []
        assert (
            client.get(
                "/", headers={"Host": f"pv-cleanuppreview12345.{APP_DOMAIN}"}
            ).status_code
            == 404
        )
        assert (
            client.get("/", headers={"Host": f"cleanup-hook-app.{APP_DOMAIN}"}).status_code
            == 404
        )
        with session_scope() as session:
            project = session.get(Project, project_id)
            archived_again = cleanup_project(session, project, mode="archive", now=now)
        assert archived_again["previews_revoked"] == 0
        assert archived_again["unpublished"] == 0
        assert archived_again["failed"] == 0
        assert archived_again["bytes_freed"] == 0
        assert len(events_of(provider_configured, project_id, "preview.updated")) == 1
        assert len(events_of(provider_configured, project_id, "publish.updated")) == 1
        assert len(events_of(provider_configured, project_id, "project.updated")) == 1

        cleanup_revision_before = _canvas_revision(project_id)
        with session_scope() as session:
            project = session.get(Project, project_id)
            deleted = cleanup_project(session, project, mode="delete", now=now)
        assert deleted["versions_deleted"] == 1
        assert deleted["artifacts_deleted"] == 1
        assert deleted["builds_deleted"] == 1
        assert deleted["assets_deleted"] == 1
        assert deleted["canvas_items_deleted"] == 1
        assert deleted["failed"] == 0
        assert deleted["bytes_freed"] == before
        assert _canvas_revision(project_id) == cleanup_revision_before + 1
        cleanup_canvas_events = events_of(
            provider_configured, project_id, "canvas.updated"
        )
        assert len(cleanup_canvas_events) == 1
        assert cleanup_canvas_events[0]["payload"]["revision"] == cleanup_revision_before + 1
        assert cleanup_canvas_events[0]["payload"]["changed"] == {
            "node_ids": [str(asset_node_id)],
            "group_ids": [],
            "change": "node_deleted",
            "reason": "project_cleanup",
        }
        assert _storage(project_id) == 0
        assert _asset_dir_exists(project_id, asset_id) is False
        assert query(provider_configured, "SELECT id FROM versions WHERE id = %s", (version,)) == []
        assert query(
            provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
        ) == []
        assert query(
            provider_configured,
            "SELECT head_version_id, published_version_id FROM projects WHERE id = %s",
            (project_id,),
        ) == [(None, None)]
        assert _storage(other_project) == other_before
        assert query(
            provider_configured, "SELECT id FROM versions WHERE id = %s", (other_version,)
        ) == [(other_version,)]
        assert _asset_dir_exists(other_project, other_asset)
        asset_events = events_of(provider_configured, project_id, "asset.updated")
        assert len(asset_events) == 1
        assert asset_events[0]["payload"] == {
            "asset_id": str(asset_id),
            "project_id": str(project_id),
            "status": "deleted",
            "deleted": True,
        }
        project_events = events_of(provider_configured, project_id, "project.updated")
        assert len(project_events) == 2
        assert project_events[-1]["payload"]["summary"] == "Project deleted"
        assert project_events[-1]["payload"]["head_version_id"] is None
        assert project_events[-1]["payload"]["published_version_id"] is None
        assert len(events_of(provider_configured, project_id, "preview.updated")) == 1
        assert len(events_of(provider_configured, project_id, "publish.updated")) == 1

        with session_scope() as session:
            project = session.get(Project, project_id)
            deleted_again = cleanup_project(session, project, mode="delete", now=now)
        assert deleted_again["versions_deleted"] == 0
        assert deleted_again["artifacts_deleted"] == 0
        assert deleted_again["builds_deleted"] == 0
        assert deleted_again["assets_deleted"] == 0
        assert deleted_again["canvas_items_deleted"] == 0
        assert deleted_again["failed"] == 0
        assert deleted_again["bytes_freed"] == 0
        assert deleted_again["previews_revoked"] == 0
        assert deleted_again["unpublished"] == 0
        assert _canvas_revision(project_id) == cleanup_revision_before + 1
        assert (
            len(events_of(provider_configured, project_id, "canvas.updated")) == 1
        )
        assert len(events_of(provider_configured, project_id, "preview.updated")) == 1
        assert len(events_of(provider_configured, project_id, "publish.updated")) == 1
        assert len(events_of(provider_configured, project_id, "project.updated")) == 2
        assert len(events_of(provider_configured, project_id, "asset.updated")) == 1


def test_gc_failures_are_observable_and_retryable(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_failures"
    project_id = _new_project(owner, "失败观测")
    now = _now()
    asset_id, _, asset_bytes = _create_asset(
        project_id, bytes_len=95, created_at=now - timedelta(days=10)
    )
    real_store = get_asset_store(get_settings())
    attempts = {"count": 0}

    class FlakyStore:
        def __getattr__(self, name: str) -> Any:
            return getattr(real_store, name)

        def delete_asset(self, project_id: str, asset_id: str) -> bool:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OSError("disk boom")
            return real_store.delete_asset(project_id, asset_id)

    # Make the leftover file old enough for the orphan scan to reclaim it.
    store = get_asset_store(get_settings())
    orphan_file = store.assets_root / str(project_id) / str(asset_id) / "upload.png"
    old_ts = (now - timedelta(days=10)).timestamp()
    os.utime(orphan_file, (old_ts, old_ts))
    monkeypatch.setattr(
        "app.domain.retention.get_asset_store", lambda settings=None: FlakyStore()
    )
    with caplog.at_level(logging.INFO, logger="super_atoms.retention"):
        failed = _run_gc(owner, now=now)
    # DB row delete commits before the file unlink; a post-commit unlink error
    # is observable but never leaves a surviving asset row without its bytes.
    assert failed["assets_deleted"] == 1
    assert failed["failed"] == 1
    assert failed["bytes_freed"] == asset_bytes
    failure = failed["failures"][0]
    assert failure["stage"] == "asset_file_delete"
    assert failure["project_id"] == str(project_id)
    assert failure["asset_id"] == str(asset_id)
    assert "OSError: disk boom" in failure["error"]
    assert any(
        getattr(record, "action", None) == "gc_item_failed"
        and getattr(record, "stage", None) == "asset_file_delete"
        for record in caplog.records
    )
    assert any(
        getattr(record, "action", None) == "retention_gc_completed"
        and getattr(record, "failed_count", None) == 1
        for record in caplog.records
    )
    assert _asset_dir_exists(project_id, asset_id)
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
    ) == []

    caplog.clear()
    _set_env(monkeypatch, RETENTION_ORPHAN_FILE_TTL_DAYS=7)
    recovered = _run_gc(owner, now=now)
    assert recovered["orphan_files_deleted"] == 1
    assert recovered["failed"] == 0
    assert recovered["failures"] == []
    assert _asset_dir_exists(project_id, asset_id) is False


def test_asset_gc_db_failure_keeps_file_and_row(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_db_failure"
    project_id = _new_project(owner, "资产 GC DB 失败")
    now = _now()
    asset_id, _, asset_bytes = _create_asset(
        project_id, bytes_len=91, created_at=now - timedelta(days=10)
    )
    real_append_event = retention_domain.append_event

    def failing_append_event(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("event insert failed")

    monkeypatch.setattr(retention_domain, "append_event", failing_append_event)
    failed = _run_gc(owner, now=now)
    assert failed["assets_deleted"] == 0
    assert failed["failed"] == 1
    assert failed["bytes_freed"] == 0
    assert failed["failures"][0]["stage"] == "asset_gc_delete"
    assert "RuntimeError: event insert failed" in failed["failures"][0]["error"]
    # Rollback of the asset delete must keep both the DB row and its files.
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
    ) == [(asset_id,)]
    assert _asset_dir_exists(project_id, asset_id)

    monkeypatch.setattr(retention_domain, "append_event", real_append_event)
    retried = _run_gc(owner, now=now)
    assert retried["assets_deleted"] == 1
    assert retried["failed"] == 0
    assert retried["failures"] == []
    assert retried["bytes_freed"] == asset_bytes
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
    ) == []
    assert _asset_dir_exists(project_id, asset_id) is False


def test_retention_gc_periodic_task_registered_and_runs(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del provider_configured
    from app.worker import always_on

    assert "retention_gc" in always_on.app.tasks
    assert "retention_gc_periodic" in always_on.app.tasks
    assert ("retention_gc_periodic", "retention_gc") in set(
        always_on.app.periodic_registry.periodic_tasks
    )
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_TRASH_DAYS=7,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_periodic"
    project_id = _new_project(owner, "周期任务")
    now = _now()
    _insert_version(project_id, number=1, created_at=now - timedelta(days=10))
    _insert_version(project_id, number=2, created_at=now - timedelta(days=2))
    outcome = always_on.retention_gc_once(owner_token_hash=owner, now=now)
    assert outcome["projects_scanned"] == 1
    assert outcome["versions_soft_deleted"] == 1
    assert outcome["failed"] == 0


def test_asset_gc_batch_limit_not_starved_by_protected_assets(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
        RETENTION_BATCH_LIMIT=500,
    )
    owner = "owner_gc_asset_batch"
    project_id = _new_project(owner, "资产批处理")
    now = _now()
    published_version = _insert_version(
        project_id, number=1, created_at=now - timedelta(days=40)
    )
    _bulk_insert_referenced_assets(
        project_id,
        published_version,
        count=501,
        created_at=now - timedelta(days=30),
        status="archived",
    )
    execute(
        provider_configured,
        "UPDATE projects SET published_version_id = %s WHERE id = %s",
        (published_version, project_id),
    )
    ready_published_id, _, _ = _create_asset(
        project_id, bytes_len=55, created_at=now - timedelta(days=20)
    )
    _ref_version(published_version, ready_published_id)
    unreferenced_id, _, unreferenced_bytes = _create_asset(
        project_id, bytes_len=77, created_at=now - timedelta(days=10)
    )

    result = _run_gc(owner, now=now)
    assert result["failed"] == 0
    assert result["assets_deleted"] == 1
    assert result["assets_archived"] == 1
    assert result["assets_protected"] == 501
    assert result["bytes_freed"] == unreferenced_bytes
    assert query(
        provider_configured, "SELECT status FROM assets WHERE id = %s", (ready_published_id,)
    ) == [("archived",)]
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (unreferenced_id,)
    ) == []
    assert not _asset_dir_exists(project_id, unreferenced_id)
    assert query(
        provider_configured,
        "SELECT COUNT(*) FROM assets WHERE project_id = %s",
        (project_id,),
    ) == [(502,)]


def test_trash_purge_batch_limit_not_starved_by_pinned_or_protected_versions(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
        RETENTION_BATCH_LIMIT=500,
    )
    owner = "owner_gc_purge_batch"
    project_id = _new_project(owner, "回收站批处理")
    now = _now()
    old = now - timedelta(days=10)
    protected_head = _insert_version(
        project_id,
        number=501,
        created_at=old,
        deleted_at=old - timedelta(minutes=1),
    )
    pinned_ids = _bulk_insert_versions(
        project_id,
        [
            {"number": number, "deleted_at": old, "pinned": True}
            for number in range(1, 501)
        ],
    )
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (protected_head, project_id),
    )
    clean_id = _insert_version(
        project_id,
        number=502,
        created_at=old,
        deleted_at=now - timedelta(days=8),
    )

    result = _run_gc(owner, now=now)
    assert result["failed"] == 0
    assert result["versions_purged"] == 1
    assert query(
        provider_configured, "SELECT id FROM versions WHERE id = %s", (clean_id,)
    ) == []
    remaining = {
        row[0]
        for row in query(
            provider_configured,
            "SELECT id FROM versions WHERE project_id = %s",
            (project_id,),
        )
    }
    assert len(remaining) == 501
    assert protected_head in remaining
    assert set(pinned_ids).issubset(remaining)


def test_version_tree_omits_edge_to_soft_deleted_parent(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    now = _now()
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client, name="版本树软删父节点")
        project_id = uuid.UUID(project["id"])
        owner_hash = query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (project["id"],),
        )[0][0]
        v1 = _insert_version(
            project_id, number=1, created_at=now - timedelta(days=5)
        )
        v2 = _insert_version(
            project_id,
            number=2,
            created_at=now - timedelta(days=1),
            parent_version_id=v1,
        )

        result = _run_gc(owner_hash, now=now)
        assert result["versions_soft_deleted"] == 1
        assert query(
            provider_configured,
            "SELECT deleted_at IS NOT NULL FROM versions WHERE id = %s",
            (v1,),
        ) == [(True,)]
        tree = client.get(
            f"/api/projects/{project['id']}/versions/tree", headers=headers
        )
        assert tree.status_code == 200, tree.text
        body = tree.json()
        assert [node["id"] for node in body["nodes"]] == [str(v2)]
        assert body["edges"] == []


def test_restore_checks_version_quota_and_pin_rejects_soft_deleted(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=7,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
        QUOTA_MAX_VERSIONS_PER_PROJECT=2,
    )
    owner = "owner_gc_restore_quota"
    project_id = _new_project(owner, "恢复配额")
    now = _now()
    _insert_version(project_id, number=1, created_at=now - timedelta(days=3))
    _insert_version(project_id, number=2, created_at=now - timedelta(days=2))
    trashed = _insert_version(
        project_id,
        number=3,
        status="draft",
        created_at=now - timedelta(days=10),
    )
    result = _run_gc(owner, now=now)
    assert result["versions_soft_deleted"] == 1

    with session_scope() as session:
        project = session.get(Project, project_id)
        version = session.get(Version, trashed)
        assert project is not None and version is not None
        with pytest.raises(AppError) as pin_err:
            set_version_pinned(
                session, project=project, version=version, pinned=True, now=now
            )
        assert pin_err.value.code == "version_not_found"
        assert pin_err.value.status_code == 404
        with pytest.raises(AppError) as restore_err:
            restore_deleted_version(
                session, project=project, version_id=trashed, now=now
            )
        assert restore_err.value.code == "count_quota_exceeded"
        assert restore_err.value.status_code == 429
        assert restore_err.value.details == {
            "scope": "versions",
            "limit": 2,
            "used": 2,
            "retry_hint": "请联系管理员调高 QUOTA_MAX_VERSIONS_PER_PROJECT 后再试。",
        }
        session.rollback()
    assert query(
        provider_configured,
        "SELECT deleted_at IS NOT NULL, pinned FROM versions WHERE id = %s",
        (trashed,),
    ) == [(True, False)]

    execute(
        provider_configured,
        "UPDATE versions SET deleted_at = now() WHERE project_id = %s AND number = 2",
        (project_id,),
    )
    with session_scope() as session:
        project = session.get(Project, project_id)
        restored = restore_deleted_version(
            session, project=project, version_id=trashed, now=now
        )
        assert restored.deleted_at is None
        idempotent = restore_deleted_version(
            session, project=project, version_id=trashed, now=now
        )
        assert idempotent.deleted_at is None
        pinned = set_version_pinned(
            session, project=project, version=restored, pinned=True, now=now
        )
        assert pinned.pinned is True


def test_cleanup_project_direct_delete_emits_preview_publish_and_project_events(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_cleanup_direct"
    project_id = _new_project(owner, "直接删除")
    now = _now()
    version = _insert_version(
        project_id,
        number=1,
        created_at=now,
        preview_enabled=True,
        preview_slug="directpreview123456",
        preview_expires_at=now + timedelta(days=1),
    )
    asset_id, _, _ = _create_asset(project_id, bytes_len=50, created_at=now)
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s, published_version_id = %s, "
        "slug = %s, published_entry_route = '/' WHERE id = %s",
        (version, version, "direct-delete-app", project_id),
    )
    with session_scope() as session:
        project = session.get(Project, project_id)
        result = cleanup_project(session, project, mode="delete", now=now)
    assert result["previews_revoked"] == 1
    assert result["unpublished"] == 1
    assert result["versions_deleted"] == 1
    assert result["assets_deleted"] == 1
    assert result["failed"] == 0
    preview_events = events_of(provider_configured, project_id, "preview.updated")
    assert len(preview_events) == 1
    assert preview_events[0]["payload"]["version_id"] == str(version)
    assert preview_events[0]["payload"]["preview_slug"] is None
    publish_events = events_of(provider_configured, project_id, "publish.updated")
    assert len(publish_events) == 1
    assert publish_events[0]["payload"]["published_version_id"] is None
    assert publish_events[0]["payload"]["slug"] == "direct-delete-app"
    asset_events = events_of(provider_configured, project_id, "asset.updated")
    assert len(asset_events) == 1
    assert asset_events[0]["payload"]["asset_id"] == str(asset_id)
    project_events = events_of(provider_configured, project_id, "project.updated")
    assert len(project_events) == 1
    assert project_events[0]["payload"]["summary"] == "Project deleted"
    assert project_events[0]["payload"]["head_version_id"] is None
    assert project_events[0]["payload"]["published_version_id"] is None


def _race_publish_and_preview_link(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str,
) -> None:
    """Real-PG interleaving: preview-link holds the versions row before its event
    insert while publish waits to refresh the preview TTL (Round 3 deadlock)."""
    _set_env(monkeypatch, RETENTION_PREVIEW_TTL_DAYS=7)
    owner = f"owner_gc_preview_race_{mode}"
    project_id = _new_project(owner, f"预览并发 {mode}")
    initial_slug = "aaaaaaaaaaaaaaaa"
    version_id = _insert_version(
        project_id,
        number=1,
        preview_enabled=True,
        preview_slug=initial_slug,
        preview_expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (version_id, project_id),
    )
    slug = f"preview-race-{mode}"
    settings = get_settings()
    factory = get_session_factory()
    preview_holding = threading.Event()
    release_preview = threading.Event()
    publish_has_advisory = threading.Event()
    errors: list[Exception] = []
    results: dict[str, object] = {}
    refs: dict[str, threading.Thread | None] = {"preview": None, "publish": None}

    real_emit = publishing_domain._emit_preview_events

    def wrapped_emit(session, version, active_settings):
        if threading.current_thread() is refs["preview"]:
            preview_holding.set()
            assert release_preview.wait(15)
        real_emit(session, version, active_settings)

    real_lock_owner_quota = publishing_domain.lock_owner_quota

    def wrapped_lock_owner_quota(session, owner_token_hash):
        real_lock_owner_quota(session, owner_token_hash)
        if threading.current_thread() is refs["publish"]:
            publish_has_advisory.set()

    monkeypatch.setattr(publishing_domain, "_emit_preview_events", wrapped_emit)
    monkeypatch.setattr(
        publishing_domain, "lock_owner_quota", wrapped_lock_owner_quota
    )

    def preview_worker() -> None:
        session = factory()
        try:
            version = session.get(Version, version_id)
            assert version is not None
            if mode == "disable":
                publishing_domain.disable_preview_link(
                    session, version, settings=settings
                )
            else:
                rotated = publishing_domain.enable_preview_link(
                    session, version, rotate=True, settings=settings
                )
                results["rotated_slug"] = rotated.preview_slug
            session.commit()
            results["preview_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def publish_worker() -> None:
        session = factory()
        try:
            project = session.get(Project, project_id)
            assert project is not None
            publishing_domain.publish_project(
                session,
                project,
                version_id=str(version_id) if mode == "enable" else None,
                entry_route="/",
                slug=slug,
                settings=settings,
            )
            session.commit()
            results["publish_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    preview_thread = threading.Thread(target=preview_worker)
    publish_thread = threading.Thread(target=publish_worker)
    refs["preview"] = preview_thread
    refs["publish"] = publish_thread
    try:
        preview_thread.start()
        assert preview_holding.wait(10)
        publish_thread.start()
        assert publish_has_advisory.wait(10)
        # Let publish reach its blocking point (old head: projects locked then
        # waits on versions flush; new head: waits on versions FOR UPDATE).
        time.sleep(0.5)
        assert publish_thread.is_alive()
        release_preview.set()
        preview_thread.join(20)
        publish_thread.join(20)
    finally:
        release_preview.set()
        for thread in (preview_thread, publish_thread):
            if thread.is_alive():
                thread.join(5)
    assert not preview_thread.is_alive() and not publish_thread.is_alive()
    assert errors == []
    assert results.get("preview_done") is True
    assert results.get("publish_done") is True

    version_row = query(
        provider_configured,
        "SELECT preview_enabled, preview_slug, preview_expires_at, status "
        "FROM versions WHERE id = %s",
        (version_id,),
    )[0]
    project_row = query(
        provider_configured,
        "SELECT published_version_id::text, slug, published_entry_route, published_at "
        "FROM projects WHERE id = %s",
        (project_id,),
    )[0]
    assert project_row[0] == str(version_id)
    assert project_row[1] == slug
    assert project_row[2] == "/"
    assert project_row[3] is not None

    publish_events = events_of(provider_configured, project_id, "publish.updated")
    assert len(publish_events) == 1
    publish_payload = publish_events[0]["payload"]
    assert publish_payload["project_id"] == str(project_id)
    assert publish_payload["published_version_id"] == project_row[0]
    assert publish_payload["slug"] == project_row[1]
    assert publish_payload["published_entry_route"] == project_row[2]
    assert publish_payload["published_at"] == iso(project_row[3])
    assert publish_payload["published_url"] == f"https://{slug}.{APP_DOMAIN}"

    project_events = events_of(provider_configured, project_id, "project.updated")
    assert len(project_events) == 1
    project_payload = project_events[0]["payload"]
    assert project_payload["head_version_id"] == str(version_id)
    assert project_payload["published_version_id"] == str(version_id)
    assert project_payload["slug"] == slug

    preview_events = events_of(provider_configured, project_id, "preview.updated")
    version_events = events_of(provider_configured, project_id, "version.updated")
    if mode == "enable":
        rotated_slug = str(results["rotated_slug"])
        assert rotated_slug != initial_slug
        assert version_row[0] is True
        assert version_row[1] == rotated_slug
        assert version_row[2] is not None
        assert version_row[3] == "verified"
        assert len(preview_events) == 2
        assert len(version_events) == 2
        first_preview = preview_events[0]["payload"]
        last_preview = preview_events[-1]["payload"]
        assert first_preview["preview_slug"] == rotated_slug
        assert first_preview["preview_enabled"] is True
        assert (
            first_preview["preview_expires_at"] != last_preview["preview_expires_at"]
        )
        assert last_preview == {
            "version_id": str(version_id),
            "preview_slug": version_row[1],
            "preview_url": f"https://pv-{rotated_slug}.{APP_DOMAIN}",
            "preview_enabled": version_row[0],
            "preview_expires_at": iso(version_row[2]),
        }
        last_version = version_events[-1]["payload"]["version"]
        assert last_version["preview_slug"] == version_row[1]
        assert last_version["preview_enabled"] is True
        assert last_version["preview_expires_at"] == iso(version_row[2])
    else:
        assert version_row[0] is False
        assert version_row[1] == initial_slug
        assert version_row[2] is None
        assert version_row[3] == "verified"
        assert len(preview_events) == 1
        assert len(version_events) == 1
        assert preview_events[0]["payload"] == {
            "version_id": str(version_id),
            "preview_slug": initial_slug,
            "preview_url": None,
            "preview_enabled": False,
            "preview_expires_at": None,
        }
        summary = version_events[0]["payload"]["version"]
        assert summary["preview_slug"] == initial_slug
        assert summary["preview_enabled"] is False
        assert summary["preview_expires_at"] is None


def test_publish_vs_preview_link_enable_rotate_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _race_publish_and_preview_link(provider_configured, monkeypatch, mode="enable")


def test_publish_vs_preview_link_disable_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _race_publish_and_preview_link(provider_configured, monkeypatch, mode="disable")


def test_gc_soft_delete_removes_version_canvas_nodes_and_bumps_revision(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_soft_delete_canvas"
    project_id = _new_project(owner, "软删画布节点")
    now = _now()
    v1 = _insert_version(
        project_id,
        number=1,
        created_at=now - timedelta(days=5),
        files={"index.html": "v1"},
    )
    v2 = _insert_version(
        project_id,
        number=2,
        created_at=now - timedelta(days=1),
        files={"index.html": "v2"},
    )
    v1_version_node = _insert_canvas_node(project_id, item_type="version", ref_id=v1)
    v1_preview_node = _insert_canvas_node(project_id, item_type="preview", ref_id=v1)
    v2_version_node = _insert_canvas_node(project_id, item_type="version", ref_id=v2)
    initial_revision = _canvas_revision(project_id)

    first = _run_gc(owner, now=now)
    assert first["versions_soft_deleted"] == 1
    assert first["versions_purged"] == 0
    assert first["failed"] == 0
    assert query(
        provider_configured,
        "SELECT deleted_at IS NOT NULL FROM versions WHERE id = %s",
        (v1,),
    ) == [(True,)]
    remaining_nodes = {
        row[0]
        for row in query(
            provider_configured,
            "SELECT id FROM canvas_items WHERE project_id = %s "
            "AND item_type IN ('version', 'preview')",
            (project_id,),
        )
    }
    assert remaining_nodes == {v2_version_node}
    assert _canvas_revision(project_id) == initial_revision + 1
    assert first.get("canvas_nodes_deleted") == 2
    events = events_of(provider_configured, project_id, "canvas.updated")
    assert len(events) == 1
    payload = events[0]["payload"]
    assert payload["revision"] == initial_revision + 1
    changed = payload["changed"]
    assert changed["change"] == "node_deleted"
    assert changed["reason"] == "version_deleted"
    assert changed["group_ids"] == []
    assert set(changed["node_ids"]) == {
        str(v1_version_node),
        str(v1_preview_node),
    }
    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        snapshot = canvas_snapshot(session, project)
    snapshot_ids = {node["id"] for node in snapshot["nodes"]}
    assert str(v2_version_node) in snapshot_ids
    assert str(v1_version_node) not in snapshot_ids
    assert str(v1_preview_node) not in snapshot_ids
    assert snapshot["revision"] == initial_revision + 1

    second = _run_gc(owner, now=now + timedelta(minutes=1))
    assert second["versions_soft_deleted"] == 0
    assert second["canvas_nodes_deleted"] == 0
    assert _canvas_revision(project_id) == initial_revision + 1
    assert len(events_of(provider_configured, project_id, "canvas.updated")) == 1

    # Defense in depth: a stale node pointing at a soft-deleted version is
    # hidden from the snapshot, then removed (with revision/event) by GC.
    stale_preview = _insert_canvas_node(project_id, item_type="preview", ref_id=v1)
    with session_scope() as session:
        project = session.get(Project, project_id)
        stale_snapshot = canvas_snapshot(session, project)
    assert str(stale_preview) not in {node["id"] for node in stale_snapshot["nodes"]}
    assert not any(
        edge["edge_type"] == "preview_version" and edge["source"]["id"] == str(v1)
        for edge in stale_snapshot["edges"]
    )
    third = _run_gc(owner, now=now + timedelta(minutes=2))
    assert third["versions_soft_deleted"] == 0
    assert third["canvas_nodes_deleted"] == 1
    assert _canvas_revision(project_id) == initial_revision + 2
    events_after = events_of(provider_configured, project_id, "canvas.updated")
    assert len(events_after) == 2
    last = events_after[-1]["payload"]
    assert last["revision"] == initial_revision + 2
    assert last["changed"]["node_ids"] == [str(stale_preview)]
    assert last["changed"]["reason"] == "version_deleted"


def test_version_diff_default_parent_ignores_soft_deleted_parent(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    with TestClient(create_app()) as client:
        project, headers, _ = bootstrap_project(client, name="软删父版本 diff")
        project_id = uuid.UUID(project["id"])
        owner_hash = query(
            provider_configured,
            "SELECT owner_token_hash FROM projects WHERE id = %s",
            (project["id"],),
        )[0][0]
        now = _now()
        v1 = _insert_version(
            project_id,
            number=1,
            created_at=now - timedelta(days=5),
            files={"index.html": "old\n", "legacy.js": "legacy\n"},
        )
        v2 = _insert_version(
            project_id,
            number=2,
            created_at=now - timedelta(days=1),
            parent_version_id=v1,
            files={"index.html": "new\n", "app.js": "app\n"},
        )
        before = client.get(f"/api/versions/{v2}/diff", headers=headers)
        assert before.status_code == 200, before.text
        assert before.json()["against_version_id"] == str(v1)

        result = _run_gc(owner_hash, now=now)
        assert result["versions_soft_deleted"] == 1
        assert query(
            provider_configured,
            "SELECT deleted_at IS NOT NULL FROM versions WHERE id = %s",
            (v1,),
        ) == [(True,)]

        after = client.get(f"/api/versions/{v2}/diff", headers=headers)
        assert after.status_code == 200, after.text
        body = after.json()
        assert body["against_version_id"] is None
        assert [(item["path"], item["status"]) for item in body["files"]] == [
            ("app.js", "added"),
            ("index.html", "added"),
        ]
        assert all(
            item["deletions"] == 0 and item["additions"] > 0
            for item in body["files"]
        )
        explicit = client.get(f"/api/versions/{v2}/diff?against={v1}", headers=headers)
        assert explicit.status_code == 404
        assert explicit.json()["error"]["code"] == "version_not_found"
        with session_scope() as session:
            version = session.get(Version, v2)
            assert version is not None
            domain_diff = version_diff(session, version, against=None)
        assert domain_diff["against_version_id"] is None


def test_asset_references_and_restored_from_hide_soft_deleted_versions(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_soft_refs"
    project_id = _new_project(owner, "软删引用")
    now = _now()
    old = now - timedelta(days=10)
    v1 = _insert_version(
        project_id,
        number=1,
        created_at=now - timedelta(days=5),
        files={"index.html": "v1"},
    )
    v2 = _insert_version(
        project_id,
        number=2,
        created_at=now - timedelta(days=1),
        restored_from_version_id=v1,
        files={"index.html": "v2"},
    )
    asset_id, _, _ = _create_asset(project_id, bytes_len=70, created_at=old)
    _ref_version(v1, asset_id)
    with session_scope() as session:
        project = session.get(Project, project_id)
        asset = session.get(Asset, asset_id)
        version = session.get(Version, v2)
        assert project is not None and asset is not None and version is not None
        assert [
            item["id"] for item in asset_dict(session, asset)["referenced_by_versions"]
        ] == [str(v1)]
        assert version_detail(session, version)["restored_from"]["id"] == str(v1)

    first = _run_gc(owner, now=now)
    assert first["versions_soft_deleted"] == 1
    assert first["assets_deleted"] == 0
    assert query(
        provider_configured,
        "SELECT deleted_at IS NOT NULL FROM versions WHERE id = %s",
        (v1,),
    ) == [(True,)]
    with session_scope() as session:
        project = session.get(Project, project_id)
        asset = session.get(Asset, asset_id)
        version = session.get(Version, v2)
        assert project is not None and asset is not None and version is not None
        assert asset_dict(session, asset)["referenced_by_versions"] == []
        detail = version_detail(session, version)
        assert detail["restored_from_version_id"] == str(v1)
        assert detail["restored_from"] is None

    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    second = _run_gc(owner, now=now)
    assert second["assets_protected"] == 1
    assert second["assets_deleted"] == 0
    assert query(
        provider_configured, "SELECT status FROM assets WHERE id = %s", (asset_id,)
    ) == [("ready",)]


def _race_canvas_write_and_worker(
    monkeypatch: pytest.MonkeyPatch,
    *,
    project_id: uuid.UUID,
    node_id: uuid.UUID,
    initial_revision: int,
    canvas_action: str,
    worker_action: str,
    owner: str,
    now: datetime,
) -> tuple[list[Exception], dict[str, Any], dict[str, Any]]:
    errors: list[Exception] = []
    canvas_result: dict[str, Any] = {}
    worker_result: dict[str, Any] = {}
    refs: dict[str, threading.Thread | None] = {"canvas": None, "worker": None}
    canvas_holding_project = threading.Event()
    release_canvas = threading.Event()
    worker_locked_canvas = threading.Event()
    state = {"signaled": False}

    real_get_node = canvas_domain._get_node

    def wrapped_get_node(session, project, node):
        if threading.current_thread() is refs["canvas"]:
            canvas_holding_project.set()
            if not release_canvas.wait(15):
                raise AssertionError("test did not release canvas worker")
        return real_get_node(session, project, node)

    real_execute = Session.execute

    def wrapped_execute(self, statement, *args, **kwargs):
        result = real_execute(self, statement, *args, **kwargs)
        if (
            threading.current_thread() is refs["worker"]
            and not state["signaled"]
            and "delete from canvas_items" in str(statement).lower()
        ):
            state["signaled"] = True
            worker_locked_canvas.set()
        return result

    monkeypatch.setattr(canvas_domain, "_get_node", wrapped_get_node)
    monkeypatch.setattr(Session, "execute", wrapped_execute)

    def canvas_worker() -> None:
        session = get_session_factory()()
        try:
            project = session.get(Project, project_id)
            assert project is not None
            if canvas_action == "patch":
                canvas_result.update(
                    canvas_domain.patch_node(
                        session,
                        project,
                        str(node_id),
                        fields={"x": 123},
                        base_revision=initial_revision,
                    )
                )
            else:
                canvas_result.update(
                    canvas_domain.delete_node(
                        session,
                        project,
                        str(node_id),
                        base_revision=initial_revision,
                    )
                )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def worker_fn() -> None:
        session = get_session_factory()()
        try:
            if worker_action == "gc":
                worker_result.update(
                    run_retention_gc(session, owner_token_hash=owner, now=now)
                )
            else:
                project = session.get(Project, project_id)
                assert project is not None
                worker_result.update(
                    cleanup_project(session, project, mode="delete", now=now)
                )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    canvas_thread = threading.Thread(target=canvas_worker)
    worker_thread = threading.Thread(target=worker_fn)
    refs["canvas"] = canvas_thread
    refs["worker"] = worker_thread
    try:
        canvas_thread.start()
        assert canvas_holding_project.wait(10)
        worker_thread.start()
        # Old head: worker deletes canvas_items before touching projects, so the
        # signal fires immediately. Fixed head: worker blocks on projects FOR
        # UPDATE first and times out here.
        worker_locked_canvas.wait(1.0)
        release_canvas.set()
        canvas_thread.join(20)
        worker_thread.join(20)
    finally:
        release_canvas.set()
        for thread in (canvas_thread, worker_thread):
            if thread.is_alive():
                thread.join(5)
    assert not canvas_thread.is_alive() and not worker_thread.is_alive()
    return errors, canvas_result, worker_result


def test_gc_purge_vs_canvas_patch_node_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_canvas_patch"
    project_id = _new_project(owner, "GC 画布并发 patch")
    now = _now()
    old = now - timedelta(days=10)
    trashed = _insert_version(project_id, number=1, created_at=old, deleted_at=old)
    live = _insert_version(project_id, number=2, created_at=now - timedelta(days=1))
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (live, project_id),
    )
    node_id = _insert_canvas_node(project_id, item_type="version", ref_id=trashed)
    initial_revision = _canvas_revision(project_id)
    asset_id, _, _ = _create_asset(project_id, bytes_len=88, created_at=old)

    errors, canvas_result, result = _race_canvas_write_and_worker(
        monkeypatch,
        project_id=project_id,
        node_id=node_id,
        initial_revision=initial_revision,
        canvas_action="patch",
        worker_action="gc",
        owner=owner,
        now=now,
    )
    assert errors == []
    assert result["failed"] == 0
    assert result["failures"] == []
    assert result["versions_purged"] == 1
    assert result["assets_deleted"] == 1
    assert result["canvas_nodes_deleted"] == 1
    assert canvas_result["revision"] == initial_revision + 1
    final_revision = _canvas_revision(project_id)
    assert final_revision == initial_revision + 2
    assert query(
        provider_configured, "SELECT id FROM versions WHERE id = %s", (trashed,)
    ) == []
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
    ) == []
    assert query(
        provider_configured, "SELECT id FROM canvas_items WHERE id = %s", (node_id,)
    ) == []
    canvas_events = events_of(provider_configured, project_id, "canvas.updated")
    assert [event["payload"]["revision"] for event in canvas_events] == [
        initial_revision + 1,
        final_revision,
    ]
    assert canvas_events[-1]["payload"]["changed"]["reason"] == "version_purged"
    assert canvas_events[-1]["payload"]["changed"]["node_ids"] == [str(node_id)]
    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        snapshot = canvas_snapshot(session, project)
    assert snapshot["revision"] == final_revision
    assert str(node_id) not in {node["id"] for node in snapshot["nodes"]}


def test_gc_purge_vs_canvas_delete_node_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_canvas_delete"
    project_id = _new_project(owner, "GC 画布并发 delete")
    now = _now()
    old = now - timedelta(days=10)
    trashed = _insert_version(project_id, number=1, created_at=old, deleted_at=old)
    live = _insert_version(project_id, number=2, created_at=now - timedelta(days=1))
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (live, project_id),
    )
    node_id = _insert_canvas_node(project_id, item_type="version", ref_id=trashed)
    initial_revision = _canvas_revision(project_id)
    asset_id, _, _ = _create_asset(project_id, bytes_len=88, created_at=old)

    errors, canvas_result, result = _race_canvas_write_and_worker(
        monkeypatch,
        project_id=project_id,
        node_id=node_id,
        initial_revision=initial_revision,
        canvas_action="delete",
        worker_action="gc",
        owner=owner,
        now=now,
    )
    assert errors == []
    assert result["failed"] == 0
    assert result["failures"] == []
    assert result["versions_purged"] == 1
    assert result["assets_deleted"] == 1
    assert result["canvas_nodes_deleted"] == 0
    assert canvas_result["revision"] == initial_revision + 1
    assert canvas_result["deleted_node_id"] == str(node_id)
    final_revision = _canvas_revision(project_id)
    assert final_revision == initial_revision + 1
    assert query(
        provider_configured, "SELECT id FROM versions WHERE id = %s", (trashed,)
    ) == []
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
    ) == []
    assert query(
        provider_configured, "SELECT id FROM canvas_items WHERE id = %s", (node_id,)
    ) == []
    canvas_events = events_of(provider_configured, project_id, "canvas.updated")
    assert [event["payload"]["revision"] for event in canvas_events] == [final_revision]
    assert canvas_events[-1]["payload"]["changed"]["node_ids"] == [str(node_id)]
    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        snapshot = canvas_snapshot(session, project)
    assert snapshot["revision"] == final_revision
    assert str(node_id) not in {node["id"] for node in snapshot["nodes"]}


def test_project_cleanup_delete_vs_canvas_patch_node_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_cleanup_canvas_patch"
    project_id = _new_project(owner, "清理画布并发 patch")
    now = _now()
    version = _insert_version(project_id, number=1, created_at=now)
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (version, project_id),
    )
    node_id = _insert_canvas_node(project_id, item_type="version", ref_id=version)
    initial_revision = _canvas_revision(project_id)

    errors, canvas_result, result = _race_canvas_write_and_worker(
        monkeypatch,
        project_id=project_id,
        node_id=node_id,
        initial_revision=initial_revision,
        canvas_action="patch",
        worker_action="cleanup",
        owner=owner,
        now=now,
    )
    assert errors == []
    assert result["failed"] == 0
    assert result["failures"] == []
    assert result["versions_deleted"] == 1
    assert result["canvas_items_deleted"] == 1
    assert canvas_result["revision"] == initial_revision + 1
    final_revision = _canvas_revision(project_id)
    assert final_revision == initial_revision + 2
    assert query(
        provider_configured, "SELECT id FROM versions WHERE id = %s", (version,)
    ) == []
    assert query(
        provider_configured, "SELECT id FROM canvas_items WHERE id = %s", (node_id,)
    ) == []
    assert query(
        provider_configured,
        "SELECT head_version_id, published_version_id FROM projects WHERE id = %s",
        (project_id,),
    ) == [(None, None)]
    canvas_events = events_of(provider_configured, project_id, "canvas.updated")
    assert [event["payload"]["revision"] for event in canvas_events] == [
        initial_revision + 1,
        final_revision,
    ]
    assert canvas_events[-1]["payload"]["changed"]["reason"] == "project_cleanup"
    assert canvas_events[-1]["payload"]["changed"]["node_ids"] == [str(node_id)]
    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        snapshot = canvas_snapshot(session, project)
    assert snapshot["revision"] == final_revision
    assert str(node_id) not in {node["id"] for node in snapshot["nodes"]}


def _insert_main_conversation(project_id: uuid.UUID) -> uuid.UUID:
    with session_scope() as session:
        conversation = Conversation(
            project_id=project_id,
            title="主聊天",
            thread_key=f"main-{uuid.uuid4().hex[:12]}",
        )
        session.add(conversation)
        session.flush()
        return conversation.id


def _insert_queued_message(
    project_id: uuid.UUID, conversation_id: uuid.UUID, *, content: str
) -> uuid.UUID:
    with session_scope() as session:
        message = Message(
            project_id=project_id,
            conversation_id=conversation_id,
            role="user",
            status="queued",
            queue_order=1,
            content=content,
        )
        session.add(message)
        session.flush()
        return message.id


def _home_route_stub(project_id: uuid.UUID):
    def _route(
        session: Session,
        *,
        owner_token_hash: str,
        default_project: Any,
        projects: list[Any],
        content: str,
    ) -> HomeRouteDecision:
        return HomeRouteDecision(
            target="existing_project",
            project_id=str(project_id),
            reason="并发回归测试路由",
        )

    return _route


def _create_conversation_message(project_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    with session_scope() as session:
        conversation = Conversation(
            project_id=project_id,
            title="并发附件会话",
            thread_key=f"thread-{uuid.uuid4().hex[:12]}",
        )
        session.add(conversation)
        session.flush()
        message = Message(
            project_id=project_id,
            conversation_id=conversation.id,
            role="user",
            status="queued",
            queue_order=1,
            content="replace attachments",
        )
        session.add(message)
        session.flush()
        return conversation.id, message.id


def test_gc_vs_set_default_project_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Per-project GC transactions + id-ordered default switch avoid a
    projects row-lock cycle when GC scans two projects under one owner."""
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_set_default_race"
    with session_scope() as session:
        ensure_owner(session, owner)
        first = create_project(
            session,
            owner,
            name="GC 并发默认 A",
            description="",
            priority="P1",
            tags=[],
        )
        second = create_project(
            session,
            owner,
            name="GC 并发默认 B",
            description="",
            priority="P1",
            tags=[],
        )
    small, large = sorted([first.id, second.id])
    execute(
        provider_configured,
        "UPDATE projects SET is_default = (id = %s) WHERE owner_token_hash = %s",
        (large, owner),
    )
    now = _now()
    factory = get_session_factory()
    gc_holding_first = threading.Event()
    release_gc = threading.Event()
    state = {"paused": False}
    refs: dict[str, threading.Thread | None] = {"gc": None, "setter": None}
    errors: list[Exception] = []
    completed: dict[str, object] = {}
    real_lock_project_row = canvas_domain._lock_project

    def wrapped_lock_project_row(session: Session, project_id: uuid.UUID) -> Project:
        locked = real_lock_project_row(session, project_id)
        if (
            threading.current_thread() is refs["gc"]
            and project_id == small
            and not state["paused"]
        ):
            state["paused"] = True
            gc_holding_first.set()
            if not release_gc.wait(15):
                raise AssertionError("test did not release GC")
        return locked

    monkeypatch.setattr(canvas_domain, "_lock_project", wrapped_lock_project_row)

    def gc_worker() -> None:
        session = factory()
        try:
            completed["gc"] = run_retention_gc(
                session, owner_token_hash=owner, now=now
            )
            session.commit()
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def setter_worker() -> None:
        session = factory()
        try:
            project = session.get(Project, small)
            assert project is not None
            updated = set_default_project(session, owner, project)
            session.commit()
            completed["default"] = str(updated.id)
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    gc_thread = threading.Thread(target=gc_worker)
    setter_thread = threading.Thread(target=setter_worker)
    refs["gc"], refs["setter"] = gc_thread, setter_thread
    try:
        gc_thread.start()
        assert gc_holding_first.wait(10)
        setter_thread.start()
        # Old head: setter locks the larger default row, then waits for the
        # paused GC's smaller row; GC later asks for the larger row -> cycle.
        time.sleep(0.5)
        release_gc.set()
        gc_thread.join(20)
        setter_thread.join(20)
    finally:
        release_gc.set()
        for thread in (gc_thread, setter_thread):
            if thread.is_alive():
                thread.join(5)
    assert not gc_thread.is_alive() and not setter_thread.is_alive()
    assert errors == []
    gc_result = completed["gc"]
    assert isinstance(gc_result, dict)
    assert gc_result["failed"] == 0
    assert gc_result["failures"] == []
    assert gc_result["projects_scanned"] == 2
    assert completed["default"] == str(small)
    assert query(
        provider_configured,
        "SELECT id::text FROM projects WHERE owner_token_hash = %s AND is_default",
        (owner,),
    ) == [(str(small),)]
    assert query(
        provider_configured,
        "SELECT count(*) FROM projects WHERE owner_token_hash = %s",
        (owner,),
    )[0][0] == 2


def test_gc_vs_use_asset_in_version_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_use_asset_race"
    project_id = _new_project(owner, "GC 与 use_asset 并发")
    now = _now()
    old = now - timedelta(days=10)
    version_id = _insert_version(project_id, number=1, created_at=old)
    asset_id, _, _ = _create_asset(project_id, bytes_len=88, created_at=old)
    factory = get_session_factory()
    use_paused = threading.Event()
    release_use = threading.Event()
    refs: dict[str, threading.Thread | None] = {"use": None, "gc": None}
    state = {"paused": False}
    errors: list[Exception] = []
    results: dict[str, Any] = {}
    real_emit_asset_updated = assets_domain.emit_asset_updated

    def wrapped_emit_asset_updated(
        session: Session, asset: Asset, *, summary: str | None = None
    ) -> None:
        if threading.current_thread() is refs["use"] and not state["paused"]:
            state["paused"] = True
            use_paused.set()
            if not release_use.wait(15):
                raise AssertionError("test did not release use_asset")
        real_emit_asset_updated(session, asset, summary=summary)

    monkeypatch.setattr(
        assets_domain, "emit_asset_updated", wrapped_emit_asset_updated
    )

    def use_worker() -> None:
        session = factory()
        try:
            results["use"] = assets_domain.use_asset_in_version(
                session,
                project_id=project_id,
                version_id=version_id,
                asset_id=str(asset_id),
                target_path="public/assets/a.png",
            )
            session.commit()
            results["use_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def gc_worker() -> None:
        session = factory()
        try:
            results["gc"] = run_retention_gc(
                session, owner_token_hash=owner, now=now
            )
            session.commit()
            results["gc_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    use_thread = threading.Thread(target=use_worker)
    gc_thread = threading.Thread(target=gc_worker)
    refs["use"], refs["gc"] = use_thread, gc_thread
    try:
        use_thread.start()
        assert use_paused.wait(10)
        gc_thread.start()
        time.sleep(0.5)
        release_use.set()
        use_thread.join(20)
        gc_thread.join(20)
    finally:
        release_use.set()
        for thread in (use_thread, gc_thread):
            if thread.is_alive():
                thread.join(5)
    assert not use_thread.is_alive() and not gc_thread.is_alive()
    assert errors == []
    assert results.get("use_done") is True
    assert results.get("gc_done") is True
    assert results["use"]["ok"] is True
    gc_result = results["gc"]
    assert gc_result["failed"] == 0
    assert gc_result["failures"] == []
    assert gc_result["assets_deleted"] == 0
    assert gc_result["assets_protected"] == 1
    assert query(
        provider_configured,
        "SELECT count(*) FROM version_assets WHERE asset_id = %s",
        (asset_id,),
    )[0][0] == 1
    assert query(
        provider_configured,
        "SELECT status FROM assets WHERE id = %s",
        (asset_id,),
    ) == [("ready",)]
    assert _asset_dir_exists(project_id, asset_id)


@pytest.mark.parametrize("action", ["gc", "cleanup"])
def test_gc_and_cleanup_vs_update_message_attachment_no_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=7,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = f"owner_gc_message_race_{action}"
    project_id = _new_project(owner, f"GC/清理与消息附件并发 {action}")
    now = _now()
    asset_id, _, _ = _create_asset(
        project_id, bytes_len=86, created_at=now - timedelta(days=10)
    )
    _, message_id = _create_conversation_message(project_id)
    factory = get_session_factory()
    update_paused = threading.Event()
    release_update = threading.Event()
    refs: dict[str, threading.Thread | None] = {"update": None, "worker": None}
    state = {"paused": False}
    errors: list[Exception] = []
    results: dict[str, Any] = {}
    real_append_event = messages_domain.append_event

    def wrapped_append_event(
        session: Session, project_id_arg: uuid.UUID, event_type: str, **kwargs: Any
    ) -> Any:
        if (
            threading.current_thread() is refs["update"]
            and event_type == "message.updated"
            and not state["paused"]
        ):
            state["paused"] = True
            update_paused.set()
            if not release_update.wait(15):
                raise AssertionError("test did not release update_message")
        return real_append_event(session, project_id_arg, event_type, **kwargs)

    monkeypatch.setattr(messages_domain, "append_event", wrapped_append_event)

    def update_worker() -> None:
        session = factory()
        try:
            messages_domain.update_message(
                session,
                message_id,
                content_set=False,
                content_raw=None,
                attachments_set=True,
                attachment_ids=[str(asset_id)],
            )
            session.commit()
            results["update_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    def retention_worker() -> None:
        session = factory()
        try:
            if action == "gc":
                results["result"] = run_retention_gc(
                    session, owner_token_hash=owner, now=now
                )
            else:
                project = session.get(Project, project_id)
                assert project is not None
                results["result"] = cleanup_project(
                    session, project, mode="delete", now=now
                )
            session.commit()
            results["worker_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    update_thread = threading.Thread(target=update_worker)
    worker_thread = threading.Thread(target=retention_worker)
    refs["update"], refs["worker"] = update_thread, worker_thread
    try:
        update_thread.start()
        assert update_paused.wait(10)
        worker_thread.start()
        time.sleep(0.5)
        release_update.set()
        update_thread.join(20)
        worker_thread.join(20)
    finally:
        release_update.set()
        for thread in (update_thread, worker_thread):
            if thread.is_alive():
                thread.join(5)
    assert not update_thread.is_alive() and not worker_thread.is_alive()
    assert errors == []
    assert results.get("update_done") is True
    assert results.get("worker_done") is True
    assert query(
        provider_configured,
        "SELECT count(*) FROM messages WHERE id = %s",
        (message_id,),
    )[0][0] == 1
    attachment_count = int(
        query(
            provider_configured,
            "SELECT count(*) FROM message_attachments WHERE message_id = %s "
            "AND asset_id = %s",
            (message_id, asset_id),
        )[0][0]
    )
    result = results["result"]
    assert result["failed"] == 0
    assert result["failures"] == []
    if action == "gc":
        assert result["assets_deleted"] == 0
        assert result["assets_protected"] == 1
        assert attachment_count == 1
        assert query(
            provider_configured,
            "SELECT status FROM assets WHERE id = %s",
            (asset_id,),
        ) == [("ready",)]
        assert _asset_dir_exists(project_id, asset_id)
    else:
        assert result["assets_deleted"] == 1
        # Deleting the asset cascades the message attachment in the same tx.
        assert attachment_count == 0
        assert query(
            provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
        ) == []
        assert _asset_dir_exists(project_id, asset_id) is False


def test_restore_deleted_version_rebuilds_canvas_nodes_and_revision(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_restore_canvas"
    project_id = _new_project(owner, "恢复重建画布节点")
    now = _now()
    old = now - timedelta(days=5)
    v1 = _insert_version(
        project_id,
        number=1,
        created_at=old,
        preview_enabled=True,
        preview_slug="restorepreview123456",
        preview_expires_at=now + timedelta(days=1),
    )
    v2 = _insert_version(project_id, number=2, created_at=now - timedelta(days=2))
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (v2, project_id),
    )
    _insert_canvas_node(project_id, item_type="version", ref_id=v1)
    _insert_canvas_node(project_id, item_type="preview", ref_id=v1)
    initial_revision = _canvas_revision(project_id)

    first = _run_gc(owner, now=now)
    assert first["versions_soft_deleted"] == 1
    assert first["canvas_nodes_deleted"] == 2
    assert first["failed"] == 0
    soft_deleted_revision = _canvas_revision(project_id)
    assert soft_deleted_revision == initial_revision + 1

    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        restored = restore_deleted_version(
            session, project=project, version_id=v1, now=now
        )
        assert restored.deleted_at is None
    restored_revision = _canvas_revision(project_id)
    assert restored_revision == soft_deleted_revision + 1
    nodes = query(
        provider_configured,
        "SELECT item_type FROM canvas_items WHERE project_id = %s AND ref_id = %s "
        "ORDER BY item_type",
        (project_id, v1),
    )
    assert nodes == [("preview",), ("version",)]
    canvas_events = events_of(provider_configured, project_id, "canvas.updated")
    assert canvas_events[-1]["payload"]["revision"] == restored_revision
    assert canvas_events[-1]["payload"]["changed"]["reason"] == "version_restored"
    assert sorted(canvas_events[-1]["payload"]["changed"]["node_ids"]) == sorted(
        str(row[0])
        for row in query(
            provider_configured,
            "SELECT id::text FROM canvas_items WHERE project_id = %s AND ref_id = %s",
            (project_id, v1),
        )
    )

    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        idempotent = restore_deleted_version(
            session, project=project, version_id=v1, now=now
        )
        assert idempotent.deleted_at is None
    assert _canvas_revision(project_id) == restored_revision


def test_home_resolve_vs_chat_enqueue_no_advisory_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Home no-conversation path must not hold project advisory before
    enqueue_message locks conversation -> project."""
    owner = "owner_home_chat_advisory_race"
    project_id = _new_project(owner, "home 与普通聊天并发")
    conversation_id = _insert_main_conversation(project_id)
    monkeypatch.setattr(
        home_api, "_route_home_message", _home_route_stub(project_id)
    )
    factory = get_session_factory()
    home_resolved = threading.Event()
    chat_locking_project = threading.Event()
    release_home = threading.Event()
    refs: dict[str, threading.Thread | None] = {"home": None, "chat": None}
    state = {"chat_wrapped": False}
    errors: list[Exception] = []
    results: dict[str, Any] = {}
    real_lock_project = messages_domain.lock_project

    def wrapped_lock_project(session: Session, project_id_arg: uuid.UUID) -> None:
        if threading.current_thread() is refs["chat"] and not state["chat_wrapped"]:
            state["chat_wrapped"] = True
            chat_locking_project.set()
        real_lock_project(session, project_id_arg)

    monkeypatch.setattr(messages_domain, "lock_project", wrapped_lock_project)

    def home_worker() -> None:
        session = factory()
        try:
            project, conversation = home_api._resolve_home_target(
                session, owner_token_hash=owner, content="home 并发消息"
            )
            results["home_project"] = str(project.id)
            results["home_conversation"] = str(conversation.id)
            home_resolved.set()
            if not release_home.wait(15):
                raise AssertionError("test did not release home")
            outcome = messages_domain.enqueue_message(
                session,
                conversation,
                content_raw="home 并发消息",
                attachment_ids=[],
                source="home",
                response_builder=lambda _message, message_payload: message_payload,
            )
            session.commit()
            results["home_message"] = str(outcome.message.id) if outcome.message else None
            results["home_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            home_resolved.set()
            session.close()

    def chat_worker() -> None:
        session = factory()
        try:
            conversation = session.get(Conversation, conversation_id)
            assert conversation is not None
            outcome = messages_domain.enqueue_message(
                session,
                conversation,
                content_raw="chat 并发消息",
                attachment_ids=[],
                source="chat",
                response_builder=lambda _message, message_payload: message_payload,
            )
            session.commit()
            results["chat_message"] = str(outcome.message.id) if outcome.message else None
            results["chat_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    home_thread = threading.Thread(target=home_worker)
    chat_thread = threading.Thread(target=chat_worker)
    refs["home"], refs["chat"] = home_thread, chat_thread
    try:
        home_thread.start()
        assert home_resolved.wait(10)
        assert results.get("home_project") == str(project_id)
        assert results.get("home_conversation") == str(conversation_id)
        chat_thread.start()
        assert chat_locking_project.wait(10)
        # Old head: home held project advisory from _resolve_home_target, chat
        # holds conversation advisory and waits project; home then waits chat's
        # conversation advisory -> DeadlockDetected.
        release_home.set()
        home_thread.join(20)
        chat_thread.join(20)
    finally:
        release_home.set()
        for thread in (home_thread, chat_thread):
            if thread.is_alive():
                thread.join(5)
    assert not home_thread.is_alive() and not chat_thread.is_alive()
    assert errors == []
    assert results.get("home_done") is True
    assert results.get("chat_done") is True
    contents = [
        row[0]
        for row in query(
            provider_configured,
            "SELECT content FROM messages WHERE conversation_id = %s ORDER BY queue_order",
            (conversation_id,),
        )
    ]
    assert sorted(contents) == sorted(["home 并发消息", "chat 并发消息"])


def test_home_resolve_vs_update_message_no_advisory_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = "owner_home_update_advisory_race"
    project_id = _new_project(owner, "home 与消息编辑并发")
    conversation_id = _insert_main_conversation(project_id)
    message_id = _insert_queued_message(
        project_id, conversation_id, content="原消息"
    )
    monkeypatch.setattr(
        home_api, "_route_home_message", _home_route_stub(project_id)
    )
    factory = get_session_factory()
    home_resolved = threading.Event()
    update_holding_conversation = threading.Event()
    release_home = threading.Event()
    refs: dict[str, threading.Thread | None] = {"home": None, "update": None}
    state = {"update_wrapped": False}
    errors: list[Exception] = []
    results: dict[str, Any] = {}
    real_lock_project = messages_domain.lock_project

    def wrapped_lock_project(session: Session, project_id_arg: uuid.UUID) -> None:
        if (
            threading.current_thread() is refs["update"]
            and not state["update_wrapped"]
        ):
            state["update_wrapped"] = True
            update_holding_conversation.set()
        real_lock_project(session, project_id_arg)

    monkeypatch.setattr(messages_domain, "lock_project", wrapped_lock_project)

    def home_worker() -> None:
        session = factory()
        try:
            _project, conversation = home_api._resolve_home_target(
                session, owner_token_hash=owner, content="home 与编辑并发"
            )
            results["home_conversation"] = str(conversation.id)
            home_resolved.set()
            if not release_home.wait(15):
                raise AssertionError("test did not release home")
            outcome = messages_domain.enqueue_message(
                session,
                conversation,
                content_raw="home 与编辑并发",
                attachment_ids=[],
                source="home",
                response_builder=lambda _message, message_payload: message_payload,
            )
            session.commit()
            results["home_message"] = str(outcome.message.id) if outcome.message else None
            results["home_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            home_resolved.set()
            session.close()

    def update_worker() -> None:
        session = factory()
        try:
            messages_domain.update_message(
                session,
                message_id,
                content_set=True,
                content_raw="更新后的消息",
                attachments_set=False,
                attachment_ids=None,
            )
            session.commit()
            results["update_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    home_thread = threading.Thread(target=home_worker)
    update_thread = threading.Thread(target=update_worker)
    refs["home"], refs["update"] = home_thread, update_thread
    try:
        home_thread.start()
        assert home_resolved.wait(10)
        assert results.get("home_conversation") == str(conversation_id)
        update_thread.start()
        assert update_holding_conversation.wait(10)
        release_home.set()
        home_thread.join(20)
        update_thread.join(20)
    finally:
        release_home.set()
        for thread in (home_thread, update_thread):
            if thread.is_alive():
                thread.join(5)
    assert not home_thread.is_alive() and not update_thread.is_alive()
    assert errors == []
    assert results.get("home_done") is True
    assert results.get("update_done") is True
    assert query(
        provider_configured,
        "SELECT content FROM messages WHERE id = %s",
        (message_id,),
    ) == [("更新后的消息",)]
    assert query(
        provider_configured,
        "SELECT count(*) FROM messages WHERE conversation_id = %s",
        (conversation_id,),
    ) == [(2,)]


def test_home_same_idempotency_key_concurrent_replay_no_advisory_deadlock(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = "owner_home_idempotency_advisory_race"
    project_id = _new_project(owner, "home 幂等并发")
    conversation_id = _insert_main_conversation(project_id)
    monkeypatch.setattr(
        home_api, "_route_home_message", _home_route_stub(project_id)
    )
    raw_content = "幂等并发消息"
    idempotency = IdempotencyRequest(
        owner_token_hash=owner,
        route=home_api._HOME_ROUTE,
        key="home-concurrent-idem-key",
        request_hash=request_fingerprint(
            {"content": raw_content, "attachment_ids": []}
        ),
    )

    def response_builder(_message: Any, message_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "project_id": str(project_id),
            "conversation_id": str(conversation_id),
            "message": message_payload,
        }

    factory = get_session_factory()
    a_resolved = threading.Event()
    b_locking_project = threading.Event()
    release_a = threading.Event()
    refs: dict[str, threading.Thread | None] = {"a": None, "b": None}
    state = {"b_wrapped": False}
    errors: list[Exception] = []
    results: dict[str, Any] = {}
    real_lock_project = messages_domain.lock_project

    def wrapped_lock_project(session: Session, project_id_arg: uuid.UUID) -> None:
        if threading.current_thread() is refs["b"] and not state["b_wrapped"]:
            state["b_wrapped"] = True
            b_locking_project.set()
        real_lock_project(session, project_id_arg)

    monkeypatch.setattr(messages_domain, "lock_project", wrapped_lock_project)

    def home_without_conversation() -> None:
        session = factory()
        try:
            _project, conversation = home_api._resolve_home_target(
                session, owner_token_hash=owner, content=raw_content
            )
            results["a_conversation"] = str(conversation.id)
            a_resolved.set()
            if not release_a.wait(15):
                raise AssertionError("test did not release home worker")
            outcome = messages_domain.enqueue_message(
                session,
                conversation,
                content_raw=raw_content,
                attachment_ids=[],
                source="home",
                response_builder=response_builder,
                idempotency=idempotency,
            )
            session.commit()
            results["a_replayed"] = outcome.replayed
            results["a_message_created"] = outcome.message is not None
            results["a_body"] = outcome.response_body
            results["a_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            a_resolved.set()
            session.close()

    def home_with_conversation_id() -> None:
        session = factory()
        try:
            conversation = session.get(Conversation, conversation_id)
            assert conversation is not None
            outcome = messages_domain.enqueue_message(
                session,
                conversation,
                content_raw=raw_content,
                attachment_ids=[],
                source="home",
                response_builder=response_builder,
                idempotency=idempotency,
            )
            session.commit()
            results["b_replayed"] = outcome.replayed
            results["b_message_created"] = outcome.message is not None
            results["b_body"] = outcome.response_body
            results["b_done"] = True
        except Exception as exc:  # pragma: no cover - deadlock failure path
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    a_thread = threading.Thread(target=home_without_conversation)
    b_thread = threading.Thread(target=home_with_conversation_id)
    refs["a"], refs["b"] = a_thread, b_thread
    try:
        a_thread.start()
        assert a_resolved.wait(10)
        assert results.get("a_conversation") == str(conversation_id)
        b_thread.start()
        assert b_locking_project.wait(10)
        release_a.set()
        a_thread.join(20)
        b_thread.join(20)
    finally:
        release_a.set()
        for thread in (a_thread, b_thread):
            if thread.is_alive():
                thread.join(5)
    assert not a_thread.is_alive() and not b_thread.is_alive()
    assert errors == []
    assert results.get("a_done") is True
    assert results.get("b_done") is True
    assert sorted([results["a_replayed"], results["b_replayed"]]) == [False, True]
    assert results["a_body"] == results["b_body"]
    assert sorted(
        [results["a_message_created"], results["b_message_created"]]
    ) == [False, True]
    assert query(
        provider_configured,
        "SELECT count(*) FROM messages WHERE project_id = %s",
        (project_id,),
    ) == [(1,)]
    assert query(
        provider_configured,
        "SELECT count(*) FROM idempotency_keys WHERE owner_token_hash = %s "
        "AND route = %s AND key = %s",
        (owner, home_api._HOME_ROUTE, idempotency.key),
    ) == [(1,)]


def test_restore_deleted_version_keeps_preview_on_current_head(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=1,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_restore_keep_preview"
    project_id = _new_project(owner, "恢复不抢占预览节点")
    now = _now()
    v1 = _insert_version(
        project_id,
        number=1,
        created_at=now - timedelta(days=5),
        preview_enabled=True,
        preview_slug="keepheadpreview12345",
        preview_expires_at=now + timedelta(days=1),
    )
    v2 = _insert_version(
        project_id, number=2, created_at=now - timedelta(days=2)
    )
    execute(
        provider_configured,
        "UPDATE projects SET head_version_id = %s WHERE id = %s",
        (v2, project_id),
    )
    v1_node = _insert_canvas_node(project_id, item_type="version", ref_id=v1)
    preview_node = _insert_canvas_node(project_id, item_type="preview", ref_id=v2)
    initial_revision = _canvas_revision(project_id)

    first = _run_gc(owner, now=now)
    assert first["versions_soft_deleted"] == 1
    assert first["canvas_nodes_deleted"] == 1
    assert first["failed"] == 0
    soft_deleted_revision = _canvas_revision(project_id)
    assert soft_deleted_revision == initial_revision + 1
    assert query(
        provider_configured,
        "SELECT id FROM canvas_items WHERE ref_id = %s",
        (v1_node,),
    ) == []
    assert query(
        provider_configured,
        "SELECT ref_id FROM canvas_items WHERE id = %s",
        (preview_node,),
    ) == [(v2,)]

    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        restored = restore_deleted_version(
            session, project=project, version_id=v1, now=now
        )
        assert restored.deleted_at is None
    restored_revision = _canvas_revision(project_id)
    assert restored_revision == soft_deleted_revision + 1
    assert query(
        provider_configured,
        "SELECT id, ref_id FROM canvas_items WHERE id = %s",
        (preview_node,),
    ) == [(preview_node, v2)]
    rebuilt_version_nodes = query(
        provider_configured,
        "SELECT id FROM canvas_items WHERE project_id = %s AND item_type = 'version' "
        "AND ref_id = %s",
        (project_id, v1),
    )
    assert len(rebuilt_version_nodes) == 1
    rebuilt_version_node = rebuilt_version_nodes[0][0]

    canvas_events = events_of(provider_configured, project_id, "canvas.updated")
    assert len(canvas_events) == 2
    restore_event = canvas_events[-1]
    assert restore_event["payload"]["revision"] == restored_revision
    assert restore_event["payload"]["changed"] == {
        "node_ids": [str(rebuilt_version_node)],
        "group_ids": [],
        "change": "auto_nodes",
        "reason": "version_restored",
    }
    assert query(
        provider_configured,
        "SELECT item_type, ref_id FROM canvas_items WHERE project_id = %s "
        "AND item_type = 'preview' ORDER BY id",
        (project_id,),
    ) == [("preview", v2)]

    with session_scope() as session:
        project = session.get(Project, project_id)
        assert project is not None
        idempotent = restore_deleted_version(
            session, project=project, version_id=v1, now=now
        )
        assert idempotent.deleted_at is None
    assert _canvas_revision(project_id) == restored_revision


def test_cleanup_project_delete_rollback_keeps_asset_row_and_files(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_env(
        monkeypatch,
        RETENTION_VERSION_KEEP_COUNT=0,
        RETENTION_DRAFT_TTL_DAYS=0,
        RETENTION_TRASH_DAYS=7,
        RETENTION_ASSET_TTL_DAYS=0,
        RETENTION_BUILD_LOG_TTL_DAYS=0,
        RETENTION_ORPHAN_FILE_TTL_DAYS=0,
        RETENTION_TEMP_TTL_DAYS=0,
    )
    owner = "owner_gc_cleanup_rollback"
    project_id = _new_project(owner, "清理回滚保文件")
    now = _now()
    asset_id, _, _ = _create_asset(project_id, bytes_len=73, created_at=now)
    node_id = _insert_canvas_node(project_id, item_type="asset", ref_id=asset_id)
    session = get_session_factory()()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        result = cleanup_project(session, project, mode="delete", now=now)
        assert result["assets_deleted"] == 1
        # The unlink is deferred until commit; before commit both the row and
        # files still exist so a rollback cannot orphan a live asset.
        assert _asset_dir_exists(project_id, asset_id)
        assert query(
            provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
        ) == [(asset_id,)]
        session.rollback()
    finally:
        session.close()
    assert _asset_dir_exists(project_id, asset_id)
    assert query(
        provider_configured, "SELECT id FROM assets WHERE id = %s", (asset_id,)
    ) == [(asset_id,)]
    assert query(
        provider_configured, "SELECT id FROM canvas_items WHERE id = %s", (node_id,)
    ) == [(node_id,)]
