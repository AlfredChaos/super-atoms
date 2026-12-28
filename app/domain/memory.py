
"""Project memory four files GET/PUT with 64 KB limit and audit event (docs/api/02 §3)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.models import MemoryFile, Project
from app.domain.serialize import iso

MEMORY_FILE_NAMES: tuple[str, ...] = ("instructions", "notes", "progress", "reported")
MAX_MEMORY_BYTES = 64 * 1024


def _validate_file_name(name: str) -> str:
    if name not in MEMORY_FILE_NAMES:
        raise AppError("not_found", "Memory file not found", status_code=404)
    return name


def _content_bytes(content: str) -> int:
    return len(content.encode("utf-8"))


def memory_file_dict(name: str, content: str, updated_at: datetime | None) -> dict[str, Any]:
    return {
        "name": name,
        "content": content,
        "bytes": _content_bytes(content),
        "updated_at": iso(updated_at),
    }


def _row_for(session: Session, project_id: uuid.UUID, name: str) -> MemoryFile | None:
    return session.scalar(
        select(MemoryFile).where(
            MemoryFile.project_id == project_id,
            MemoryFile.bot == "",
            MemoryFile.name == name,
        )
    )


def get_memory_file(session: Session, project_id: uuid.UUID, name: str) -> dict[str, Any]:
    clean = _validate_file_name(name)
    row = _row_for(session, project_id, clean)
    if row is None:
        return memory_file_dict(clean, "", None)
    return memory_file_dict(clean, row.content, row.updated_at)


def list_memory_files(session: Session, project_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = {
        row.name: row
        for row in session.scalars(
            select(MemoryFile).where(
                MemoryFile.project_id == project_id,
                MemoryFile.bot == "",
                MemoryFile.name.in_(MEMORY_FILE_NAMES),
            )
        ).all()
    }
    return [
        memory_file_dict(
            name,
            rows[name].content if name in rows else "",
            rows[name].updated_at if name in rows else None,
        )
        for name in MEMORY_FILE_NAMES
    ]


def put_memory_file(
    session: Session,
    project: Project,
    name: str,
    *,
    content: Any,
) -> dict[str, Any]:
    clean = _validate_file_name(name)
    if not isinstance(content, str):
        raise AppError(
            "validation_error",
            "content must be a string",
            status_code=422,
            details={"field": "content"},
        )
    size = _content_bytes(content)
    if size > MAX_MEMORY_BYTES:
        raise AppError(
            "payload_too_large",
            f"Memory file exceeds {MAX_MEMORY_BYTES} bytes",
            status_code=413,
            details={"field": "content", "max_bytes": MAX_MEMORY_BYTES},
        )
    now = datetime.now(UTC)
    row = _row_for(session, project.id, clean)
    if row is None:
        row = MemoryFile(
            project_id=project.id,
            bot="",
            name=clean,
            content=content,
            updated_at=now,
        )
        session.add(row)
    else:
        row.content = content
        row.updated_at = now
    session.flush()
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
            "head_version_id": str(project.head_version_id) if project.head_version_id else None,
            "published_version_id": (
                str(project.published_version_id) if project.published_version_id else None
            ),
            "memory_file": {"name": clean, "bytes": size},
            "summary": f"Memory file updated: {clean}",
        },
    )
    return memory_file_dict(clean, content, now)
