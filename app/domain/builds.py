"""Build and Artifact persistence helpers (S1-05).

``builds`` records each sandbox build attempt (pending -> running ->
passed/failed); ``artifacts`` holds the validated dist of the latest build for
a version (one Artifact row per version, upserted on a passing build and
deleted when a build fails so stale dist is never served). ``Artifact.files``
stores the sandbox dist list verbatim:
``[{"path": str, "encoding": "utf8"|"base64", "content": str}]``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domain.events import append_event
from app.domain.models import Artifact, Build, Version
from app.domain.serialize import iso

BUILD_LOG_LIMIT = 20000


def build_summary(build: Build) -> dict[str, Any]:
    return {
        "id": str(build.id),
        "version_id": str(build.version_id),
        "status": build.status,
        "duration_ms": build.duration_ms,
        "error": build.error,
        "started_at": iso(build.started_at),
        "finished_at": iso(build.finished_at),
    }


def artifact_summary(artifact: Artifact | None) -> dict[str, Any] | None:
    if artifact is None:
        return None
    return {
        "id": str(artifact.id),
        "version_id": str(artifact.version_id),
        "file_count": int(artifact.file_count),
        "total_bytes": int(artifact.total_bytes),
    }


def emit_build_updated(
    session: Session,
    build: Build,
    *,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    append_event(
        session,
        build.project_id,
        "build.updated",
        conversation_id=conversation_id,
        ticket_id=ticket_id,
        data={
            "version_id": str(build.version_id),
            "build_id": str(build.id),
            "status": build.status,
            "error": build.error if isinstance(build.error, dict) else None,
        },
    )


def create_build(
    session: Session,
    *,
    version: Version,
    build_id: uuid.UUID | None = None,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> Build:
    kwargs: dict[str, Any] = {
        "project_id": version.project_id,
        "version_id": version.id,
        "status": "pending",
    }
    if build_id is not None:
        kwargs["id"] = build_id
    build = Build(**kwargs)
    session.add(build)
    session.flush()
    emit_build_updated(
        session, build, conversation_id=conversation_id, ticket_id=ticket_id
    )
    return build


def mark_build_running(
    session: Session,
    build: Build,
    *,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    if build.status != "pending":
        return
    build.status = "running"
    build.started_at = build.started_at or datetime.now(UTC)
    session.flush()
    emit_build_updated(
        session, build, conversation_id=conversation_id, ticket_id=ticket_id
    )


def finish_build(
    session: Session,
    build: Build,
    *,
    status: str,
    duration_ms: int | None,
    error: dict[str, Any] | None,
    log: str | None,
    conversation_id: Any | None = None,
    ticket_id: Any | None = None,
) -> None:
    now = datetime.now(UTC)
    build.status = status
    build.duration_ms = duration_ms
    build.error = error
    build.log = log[:BUILD_LOG_LIMIT] if isinstance(log, str) and log else None
    build.started_at = build.started_at or now
    build.finished_at = now
    session.flush()
    emit_build_updated(
        session, build, conversation_id=conversation_id, ticket_id=ticket_id
    )


def latest_build(
    session: Session, version_id: uuid.UUID, *, status: str | None = None
) -> Build | None:
    query = select(Build).where(Build.version_id == version_id)
    if status is not None:
        query = query.where(Build.status == status)
    return session.scalar(
        query.order_by(Build.created_at.desc(), Build.id.desc()).limit(1)
    )


def latest_artifact(session: Session, version_id: uuid.UUID) -> Artifact | None:
    return session.scalar(
        select(Artifact)
        .where(Artifact.version_id == version_id)
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
        .limit(1)
    )


def upsert_artifact(
    session: Session,
    *,
    version: Version,
    files: list[dict[str, Any]],
    total_bytes: int,
    file_count: int,
) -> Artifact:
    existing = session.scalar(
        select(Artifact)
        .where(Artifact.version_id == version.id)
        .order_by(Artifact.created_at.asc(), Artifact.id.asc())
        .limit(1)
    )
    if existing is not None:
        existing.project_id = version.project_id
        existing.files = files
        existing.total_bytes = int(total_bytes)
        existing.file_count = int(file_count)
        session.flush()
        return existing
    artifact = Artifact(
        project_id=version.project_id,
        version_id=version.id,
        files=files,
        total_bytes=int(total_bytes),
        file_count=int(file_count),
    )
    session.add(artifact)
    session.flush()
    return artifact


def delete_artifacts(session: Session, version_id: uuid.UUID) -> None:
    session.execute(delete(Artifact).where(Artifact.version_id == version_id))
    session.flush()
