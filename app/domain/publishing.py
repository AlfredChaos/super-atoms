"""Preview-link and publish lifecycle services (S1-06, docs/api/05, ADR-0015)."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.host import app_url, preview_is_expired, preview_url_for_version
from app.domain.ids import parse_uuid
from app.domain.models import Project, Version
from app.domain.quotas import (
    ensure_published_app_quota,
    lock_owner_quota,
    lock_project_quota,
)
from app.domain.serialize import iso
from app.domain.versions import version_summary

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$")
RESERVED_SLUGS = frozenset(
    {
        "www",
        "app",
        "api",
        "admin",
        "super-atoms",
        "auth",
        "docs",
        "help",
        "status",
        "assets",
        "static",
        "cdn",
        "mail",
        "preview",
        "pv",
    }
)
PREVIEW_SLUG_BYTES = 8  # secrets.token_hex(8) -> 16 hex chars (>=16 chars per docs)


def validate_slug(value: str) -> None:
    if isinstance(value, str) and (
        value in RESERVED_SLUGS or value.startswith("pv-")
    ):
        raise AppError("slug_reserved", "Project slug is reserved", status_code=422)
    if not isinstance(value, str) or not SLUG_RE.fullmatch(value):
        raise AppError("invalid_slug", "Invalid project slug", status_code=422)


def _slug_taken(session: Session, project: Project, slug: str) -> bool:
    existing = session.scalar(
        select(Project.id).where(Project.slug == slug, Project.id != project.id)
    )
    return existing is not None


def generate_slug(session: Session) -> str:
    """Generate a free ``app-<hex>`` slug (valid, non-reserved, globally unique)."""
    for _ in range(50):
        candidate = f"app-{secrets.token_hex(4)}"
        if session.scalar(select(Project.id).where(Project.slug == candidate)) is None:
            return candidate
    raise AppError("conflict", "Could not generate a unique slug", status_code=409)


# --------------------------------------------------------------------------- #
# Preview links
# --------------------------------------------------------------------------- #
def _lock_version(session: Session, version: Version) -> Version:
    return session.execute(
        select(Version)
        .where(Version.id == version.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def _generate_preview_slug(session: Session, *, previous: str | None) -> str:
    for _ in range(50):
        candidate = secrets.token_hex(PREVIEW_SLUG_BYTES)
        if candidate == previous:
            continue
        taken = session.scalar(
            select(Version.id).where(Version.preview_slug == candidate)
        )
        if taken is None:
            return candidate
    raise AppError("conflict", "Could not generate a unique preview slug", status_code=409)


def _emit_preview_events(session: Session, version: Version, settings: Settings) -> None:
    append_event(
        session,
        version.project_id,
        "preview.updated",
        conversation_id=version.conversation_id,
        ticket_id=version.ticket_id,
        data={
            "version_id": str(version.id),
            "preview_slug": version.preview_slug,
            "preview_url": preview_url_for_version(version, settings),
            "preview_enabled": bool(version.preview_enabled),
            "preview_expires_at": iso(version.preview_expires_at),
        },
    )
    append_event(
        session,
        version.project_id,
        "version.updated",
        conversation_id=version.conversation_id,
        ticket_id=version.ticket_id,
        data={"version": version_summary(version)},
    )


def _preview_expiry(settings: Settings, now: datetime) -> datetime | None:
    days = max(0, int(settings.retention_preview_ttl_days))
    return now + timedelta(days=days) if days > 0 else None


def enable_preview_link(
    session: Session,
    version: Version,
    *,
    rotate: bool,
    settings: Settings,
) -> Version:
    """Create, rotate or re-enable a preview link; refreshes an expired link."""
    version = _lock_version(session, version)
    if version.deleted_at is not None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    if version.status != "verified":
        raise AppError(
            "version_not_verified",
            "Only verified versions can have a preview link",
            status_code=409,
        )
    now = datetime.now(UTC)
    expires_at = _preview_expiry(settings, now)
    if rotate or version.preview_slug is None:
        version.preview_slug = _generate_preview_slug(
            session, previous=version.preview_slug
        )
        version.preview_enabled = True
        version.preview_expires_at = expires_at
        version.updated_at = now
        session.flush()
        _emit_preview_events(session, version, settings)
        return version
    if not version.preview_enabled:
        version.preview_enabled = True
        version.preview_expires_at = expires_at
        version.updated_at = now
        session.flush()
        _emit_preview_events(session, version, settings)
        return version
    if preview_is_expired(version, now):
        version.preview_expires_at = expires_at
        version.updated_at = now
        session.flush()
        _emit_preview_events(session, version, settings)
        return version
    # Already enabled, unexpired and not rotating: return the same link unchanged.
    return version


def disable_preview_link(
    session: Session,
    version: Version,
    *,
    settings: Settings,
) -> Version:
    """Disable preview; idempotent (no state change or event when already off)."""
    version = _lock_version(session, version)
    if not version.preview_enabled:
        return version
    version.preview_enabled = False
    version.preview_expires_at = None
    version.updated_at = datetime.now(UTC)
    session.flush()
    _emit_preview_events(session, version, settings)
    return version


# --------------------------------------------------------------------------- #
# Publish status
# --------------------------------------------------------------------------- #
def latest_verified_version_id(
    session: Session, project_id: uuid.UUID
) -> uuid.UUID | None:
    """Newest verified version: highest number, then newest created_at/id."""
    return session.scalar(
        select(Version.id)
        .where(
            Version.project_id == project_id,
            Version.status == "verified",
            Version.deleted_at.is_(None),
        )
        .order_by(Version.number.desc(), Version.created_at.desc(), Version.id.desc())
        .limit(1)
    )


def publish_status(session: Session, project: Project, settings: Settings) -> dict[str, Any]:
    latest_verified = latest_verified_version_id(session, project.id)
    published_id = project.published_version_id
    published_url = (
        app_url(settings, project.slug)
        if published_id is not None and project.slug
        else None
    )
    update_available = (
        (published_id is None and latest_verified is not None)
        or (published_id is not None and published_id != latest_verified)
    )
    return {
        "project_id": str(project.id),
        "slug": project.slug,
        "published_version_id": str(published_id) if published_id else None,
        "published_url": published_url,
        "published_entry_route": project.published_entry_route,
        "published_at": iso(project.published_at),
        "head_version_id": str(project.head_version_id) if project.head_version_id else None,
        "latest_verified_version_id": (
            str(latest_verified) if latest_verified else None
        ),
        "update_available": bool(update_available),
    }


# --------------------------------------------------------------------------- #
# Publish / unpublish
# --------------------------------------------------------------------------- #
def _lock_project(session: Session, project: Project) -> Project:
    return session.execute(
        select(Project)
        .where(Project.id == project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def _page_paths(version: Version) -> list[str]:
    pages = version.pages
    if isinstance(pages, dict):
        pages = [pages]
    if not isinstance(pages, list):
        return []
    paths: list[str] = []
    for item in pages:
        if isinstance(item, str):
            paths.append(item)
        elif isinstance(item, dict):
            path = item.get("path")
            if isinstance(path, str):
                paths.append(path)
    return paths


def _publish_target_version_id(
    session: Session, project: Project, version_id: str | None
) -> uuid.UUID | None:
    if version_id is not None:
        parsed = parse_uuid(version_id)
        if parsed is None:
            raise AppError("version_not_found", "Version not found", status_code=404)
        return parsed
    if project.head_version_id is not None:
        return project.head_version_id
    return latest_verified_version_id(session, project.id)


def _lock_publish_version(
    session: Session, project: Project, target_id: uuid.UUID | None
) -> Version | None:
    if target_id is None:
        return None
    return session.execute(
        select(Version)
        .where(Version.id == target_id, Version.project_id == project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()


def _select_publish_version(
    session: Session,
    project: Project,
    version_id: str | None,
    *,
    locked_version: Version | None,
) -> Version:
    if version_id is not None:
        expected_id = parse_uuid(version_id)
        if expected_id is None:
            raise AppError("version_not_found", "Version not found", status_code=404)
    else:
        expected_id = project.head_version_id
        if expected_id is None:
            expected_id = latest_verified_version_id(session, project.id)
        if expected_id is None:
            raise AppError(
                "version_not_found",
                "No verified version available to publish",
                status_code=404,
            )
    version = locked_version
    if (
        version is None
        or version.id != expected_id
        or version.project_id != project.id
    ):
        if version_id is None and version is not None:
            # The project advisory serializes head writes; treat an unexpected
            # target move as a retryable conflict instead of publishing stale.
            raise AppError(
                "conflict", "Project changed during publish, please retry", status_code=409
            )
        raise AppError("version_not_found", "Version not found", status_code=404)
    if version.deleted_at is not None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    if version.status != "verified":
        raise AppError(
            "version_not_verified",
            "Only verified versions can be published",
            status_code=409,
        )
    return version


def _resolve_publish_slug(
    session: Session, project: Project, requested: str | None
) -> str:
    if requested is not None:
        if not isinstance(requested, str):
            raise AppError("invalid_slug", "Invalid project slug", status_code=422)
        validate_slug(requested)
        if project.published_at is not None:
            if requested != project.slug:
                raise AppError(
                    "slug_locked",
                    "Project slug cannot change after first publish",
                    status_code=409,
                )
            return requested
        if requested != project.slug:
            if _slug_taken(session, project, requested):
                raise AppError(
                    "slug_taken", "Project slug is already taken", status_code=409
                )
            return requested
        return requested
    if project.slug is not None:
        return project.slug
    return generate_slug(session)


def _project_updated_event(session: Session, project: Project, summary: str) -> None:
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


def publish_project(
    session: Session,
    project: Project,
    *,
    version_id: str | None,
    entry_route: str | None,
    slug: str | None,
    settings: Settings,
) -> dict[str, Any]:
    """Publish a verified version; pointer change and events share one transaction."""
    # Global order: project advisory -> owner advisory -> row locks in
    # ``versions -> projects`` order. The owner advisory is taken before any
    # row lock so set_default_project / restore / publish cycles cannot form.
    # Lock the target version row before ``projects FOR UPDATE``: preview-link
    # writers lock versions first and then touch project_events (FK KEY SHARE
    # on projects), and preview TTL refresh writes the version row.
    lock_project_quota(session, project.id)
    lock_owner_quota(session, project.owner_token_hash)
    # Refresh under the project advisory so implicit target selection reads the
    # current head before locking the version row.
    session.refresh(project)
    target_id = _publish_target_version_id(session, project, version_id)
    locked_version = _lock_publish_version(session, project, target_id)
    project = _lock_project(session, project)
    ensure_published_app_quota(session, project, locks_acquired=True)
    version = _select_publish_version(
        session, project, version_id, locked_version=locked_version
    )
    route = entry_route if entry_route is not None else "/"
    if not isinstance(route, str) or not route or route not in _page_paths(version):
        raise AppError(
            "entry_route_not_found",
            "Entry route is not present in the version pages",
            status_code=409,
        )
    resolved_slug = _resolve_publish_slug(session, project, slug)
    now = datetime.now(UTC)
    preview_refreshed = False
    if version.preview_enabled and version.preview_slug:
        expires_at = _preview_expiry(settings, now)
        if version.preview_expires_at != expires_at:
            version.preview_expires_at = expires_at
            version.updated_at = now
            preview_refreshed = True
    project.published_version_id = version.id
    project.published_entry_route = route
    project.published_at = now
    project.slug = resolved_slug
    project.updated_at = now
    project.last_activity_at = now
    session.flush()
    if preview_refreshed:
        _emit_preview_events(session, version, settings)
    status = publish_status(session, project, settings)
    append_event(
        session,
        project.id,
        "publish.updated",
        data={
            "project_id": str(project.id),
            "published_version_id": str(version.id),
            "published_url": status["published_url"],
            "published_entry_route": route,
            "published_at": iso(now),
            "slug": project.slug,
        },
    )
    _project_updated_event(session, project, f"Published version V{version.number}")
    return status


def unpublish_project(
    session: Session,
    project: Project,
    *,
    slug: str | None,
    settings: Settings,
) -> dict[str, Any]:
    """Take the live app offline; idempotent, keeps slug/published_at/app_state."""
    project = _lock_project(session, project)
    if slug is not None and project.published_at is not None and slug != project.slug:
        raise AppError(
            "slug_locked",
            "Project slug cannot change after first publish",
            status_code=409,
        )
    if project.published_version_id is None:
        return publish_status(session, project, settings)
    now = datetime.now(UTC)
    project.published_version_id = None
    project.updated_at = now
    project.last_activity_at = now
    session.flush()
    status = publish_status(session, project, settings)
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
    _project_updated_event(session, project, "Project unpublished")
    return status
