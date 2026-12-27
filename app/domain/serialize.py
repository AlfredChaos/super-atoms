"""JSON-safe serialization helpers shared across API slices."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.models import Asset, Issue, Message, MessageAttachment, Project


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def wildcard_base(settings: Settings) -> tuple[str, str]:
    """Return ``(scheme, base_host)`` for ``<slug>.<base_host>`` app URLs."""
    parsed = urlsplit(settings.public_base_url or "http://localhost:8000")
    scheme = parsed.scheme or "http"
    host = parsed.hostname or "localhost"
    parts = host.split(".")
    base = ".".join(parts[1:]) if len(parts) >= 3 else host
    if base == "localhost" and parsed.port:
        return scheme, f"{base}:{parsed.port}"
    return scheme, base


def project_published_url(project: Project, settings: Settings) -> str | None:
    if project.published_version_id is None or not project.slug:
        return None
    scheme, base = wildcard_base(settings)
    return f"{scheme}://{project.slug}.{base}"


def issue_progress_counts(session: Session, project_id: Any) -> dict[str, int]:
    counts = {"todo": 0, "in_progress": 0, "in_review": 0, "done": 0}
    rows = session.execute(
        select(Issue.status, func.count())
        .where(Issue.project_id == project_id)
        .group_by(Issue.status)
    ).all()
    for status, count in rows:
        if status in counts:
            counts[str(status)] = int(count)
    return {
        "total": sum(counts.values()),
        "done": counts["done"],
        "todo": counts["todo"],
        "in_progress": counts["in_progress"],
        "in_review": counts["in_review"],
    }


def project_dict(
    session: Session,
    project: Project,
    settings: Settings,
    *,
    include_issue_progress: bool = True,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(project.id),
        "key": project.key,
        "name": project.name,
        "description": project.description,
        "status": project.status,
        "priority": project.priority,
        "tags": list(project.tags or []),
        "is_default": project.is_default,
        "default_branch": project.default_branch,
        "slug": project.slug,
        "head_version_id": str(project.head_version_id) if project.head_version_id else None,
        "published_version_id": (
            str(project.published_version_id) if project.published_version_id else None
        ),
        "published_entry_route": project.published_entry_route,
        "published_at": iso(project.published_at),
        "published_url": project_published_url(project, settings),
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
        "last_activity_at": iso(project.last_activity_at),
    }
    if include_issue_progress:
        data["issue_progress"] = issue_progress_counts(session, project.id)
    return data


def project_brief(project: Project) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "key": project.key,
        "name": project.name,
        "is_default": project.is_default,
        "status": project.status,
        "priority": project.priority,
    }


def default_project_brief(project: Project) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "key": project.key,
        "name": project.name,
        "is_default": project.is_default,
        "default_branch": project.default_branch,
        "status": project.status,
        "priority": project.priority,
    }


def message_attachments(session: Session, message_id: Any) -> list[dict[str, Any]]:
    rows = session.execute(
        select(MessageAttachment, Asset)
        .join(Asset, Asset.id == MessageAttachment.asset_id)
        .where(MessageAttachment.message_id == message_id)
        .order_by(MessageAttachment.position.asc())
    ).all()
    result: list[dict[str, Any]] = []
    for attachment, asset in rows:
        thumbnail_url = (
            f"/api/assets/{asset.id}/thumbnail"
            if asset.kind in {"image", "video"} and asset.status != "failed"
            else None
        )
        result.append(
            {
                "asset_id": str(asset.id),
                "position": attachment.position,
                "kind": asset.kind,
                "mime": asset.mime,
                "filename": asset.original_filename,
                "width": asset.width,
                "height": asset.height,
                "thumbnail_url": thumbnail_url,
            }
        )
    return result


def message_dict(session: Session, message: Message) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "project_id": str(message.project_id),
        "conversation_id": str(message.conversation_id),
        "role": message.role,
        "agent_key": message.agent_key,
        "status": message.status,
        "queue_order": int(message.queue_order),
        "reply_to_message_id": (
            str(message.reply_to_message_id) if message.reply_to_message_id else None
        ),
        "content": message.content,
        "attachments": message_attachments(session, message.id),
        "card_id": str(message.card_id) if message.card_id else None,
        "error": message.error,
        "created_at": iso(message.created_at),
        "updated_at": iso(message.updated_at),
    }
