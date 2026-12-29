"""JSON-safe serialization helpers shared across API slices."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.host import app_url
from app.domain.models import (
    AgentDefinition,
    Asset,
    Card,
    ConversationAgent,
    Issue,
    Message,
    MessageAttachment,
    Project,
    Request,
    Ticket,
)
from app.domain.templates import AGENT_KEYS


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def normalize_utc(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def project_published_url(project: Project, settings: Settings) -> str | None:
    if project.published_version_id is None or not project.slug:
        return None
    return app_url(settings, project.slug)


def _empty_issue_progress() -> dict[str, int]:
    return {"todo": 0, "in_progress": 0, "in_review": 0, "done": 0}


def _progress_payload(counts: dict[str, int]) -> dict[str, int]:
    return {
        "total": sum(counts.values()),
        "done": counts["done"],
        "todo": counts["todo"],
        "in_progress": counts["in_progress"],
        "in_review": counts["in_review"],
    }


ISSUE_PROGRESS_STATUSES = ("todo", "in_progress", "in_review", "done")


def issue_progress_counts(session: Session, project_id: Any) -> dict[str, int]:
    counts = _empty_issue_progress()
    rows = session.execute(
        select(Issue.status, func.count())
        .where(Issue.project_id == project_id)
        .group_by(Issue.status)
    ).all()
    for status, count in rows:
        if status in counts:
            counts[str(status)] = int(count)
    return _progress_payload(counts)


def issue_progress_columns() -> list[Any]:
    """Filtered COUNT columns that aggregate Issue progress in the project query."""
    return [
        func.count().filter(Issue.status == status).label(f"issue_{status}")
        for status in ISSUE_PROGRESS_STATUSES
    ]


def progress_from_columns(values: Any) -> dict[str, int]:
    counts = {
        status: int(value or 0)
        for status, value in zip(ISSUE_PROGRESS_STATUSES, values, strict=True)
    }
    return _progress_payload(counts)


def project_with_progress_select() -> Any:
    """Select ``(Project, todo, in_progress, in_review, done)`` in one query."""
    return (
        select(Project, *issue_progress_columns())
        .outerjoin(
            Issue,
            and_(
                Issue.project_id == Project.id,
                Issue.status.in_(ISSUE_PROGRESS_STATUSES),
            ),
        )
        .group_by(Project.id)
    )


def project_dict(
    session: Session,
    project: Project,
    settings: Settings,
    *,
    include_issue_progress: bool = True,
    issue_progress: dict[str, int] | None = None,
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
        data["issue_progress"] = (
            issue_progress
            if issue_progress is not None
            else issue_progress_counts(session, project.id)
        )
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


def _attachment_out(attachment: MessageAttachment, asset: Asset) -> dict[str, Any]:
    thumbnail_url = (
        f"/api/assets/{asset.id}/thumbnail"
        if asset.kind in {"image", "video"} and asset.status != "failed"
        else None
    )
    return {
        "asset_id": str(asset.id),
        "position": attachment.position,
        "kind": asset.kind,
        "mime": asset.mime,
        "filename": asset.original_filename,
        "width": asset.width,
        "height": asset.height,
        "thumbnail_url": thumbnail_url,
    }


def attachments_by_message(
    session: Session, message_ids: list[Any]
) -> dict[Any, list[dict[str, Any]]]:
    grouped: dict[Any, list[dict[str, Any]]] = {message_id: [] for message_id in message_ids}
    if not message_ids:
        return grouped
    rows = session.execute(
        select(MessageAttachment, Asset)
        .join(Asset, Asset.id == MessageAttachment.asset_id)
        .where(MessageAttachment.message_id.in_(message_ids))
        .order_by(MessageAttachment.message_id.asc(), MessageAttachment.position.asc())
    ).all()
    for attachment, asset in rows:
        grouped.setdefault(attachment.message_id, []).append(_attachment_out(attachment, asset))
    return grouped


def message_attachments(session: Session, message_id: Any) -> list[dict[str, Any]]:
    rows = session.execute(
        select(MessageAttachment, Asset)
        .join(Asset, Asset.id == MessageAttachment.asset_id)
        .where(MessageAttachment.message_id == message_id)
        .order_by(MessageAttachment.position.asc())
    ).all()
    return [_attachment_out(attachment, asset) for attachment, asset in rows]


def message_dict(
    session: Session,
    message: Message,
    *,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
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
        "attachments": (
            attachments if attachments is not None else message_attachments(session, message.id)
        ),
        "card_id": str(message.card_id) if message.card_id else None,
        "error": message.error,
        "created_at": iso(message.created_at),
        "updated_at": iso(message.updated_at),
    }


def _agent_sort_key(agent: AgentDefinition) -> tuple[int, int, str]:
    if agent.key == "milo":
        return (-1, 0, agent.name)
    try:
        index = AGENT_KEYS.index(agent.key)
    except ValueError:
        index = len(AGENT_KEYS)
    return (0, index, agent.name)


def sort_team_agents(agents: list[AgentDefinition]) -> list[AgentDefinition]:
    return sorted(agents, key=_agent_sort_key)


def conversation_team_agents(session: Session, conversation_id: Any) -> list[AgentDefinition]:
    rows = list(
        session.scalars(
            select(AgentDefinition)
            .join(
                ConversationAgent,
                ConversationAgent.agent_definition_id == AgentDefinition.id,
            )
            .where(ConversationAgent.conversation_id == conversation_id)
        ).all()
    )
    return sort_team_agents(rows)


def batch_conversation_teams(
    session: Session, conversation_ids: list[Any]
) -> dict[Any, list[AgentDefinition]]:
    grouped: dict[Any, list[AgentDefinition]] = {
        conversation_id: [] for conversation_id in conversation_ids
    }
    if not conversation_ids:
        return grouped
    rows = session.execute(
        select(ConversationAgent.conversation_id, AgentDefinition)
        .join(AgentDefinition, AgentDefinition.id == ConversationAgent.agent_definition_id)
        .where(ConversationAgent.conversation_id.in_(conversation_ids))
    ).all()
    for conversation_id, agent in rows:
        grouped.setdefault(conversation_id, []).append(agent)
    return {key: sort_team_agents(value) for key, value in grouped.items()}


def queued_counts(session: Session, conversation_ids: list[Any]) -> dict[Any, int]:
    counts: dict[Any, int] = {conversation_id: 0 for conversation_id in conversation_ids}
    if not conversation_ids:
        return counts
    rows = session.execute(
        select(Message.conversation_id, func.count())
        .where(
            Message.conversation_id.in_(conversation_ids),
            Message.role == "user",
            Message.status.in_(("queued", "processing")),
        )
        .group_by(Message.conversation_id)
    ).all()
    for conversation_id, count in rows:
        counts[conversation_id] = int(count)
    return counts


def agent_summary_dict(agent: AgentDefinition) -> dict[str, Any]:
    return {
        "id": str(agent.id),
        "key": agent.key,
        "name": agent.name,
        "role": agent.role,
        "avatar": agent.avatar,
        "status": "idle",
        "schedulable": True,
    }


def conversation_team_member_dict(agent: AgentDefinition) -> dict[str, Any]:
    return {
        "agent_id": str(agent.id),
        "key": agent.key,
        "name": agent.name,
        "role": agent.role,
        "avatar": agent.avatar,
        "schedulable": True,
    }


def conversation_dict(
    session: Session,
    conversation: Any,
    *,
    team_agents: list[AgentDefinition] | None = None,
    queued_count: int | None = None,
) -> dict[str, Any]:
    if team_agents is None:
        team_agents = conversation_team_agents(session, conversation.id)
    if queued_count is None:
        queued_count = queued_counts(session, [conversation.id]).get(conversation.id, 0)
    return {
        "id": str(conversation.id),
        "project_id": str(conversation.project_id),
        "title": conversation.title,
        "thread_key": conversation.thread_key,
        "status": conversation.status,
        "current_branch": conversation.current_branch,
        "current_version_id": (
            str(conversation.current_version_id) if conversation.current_version_id else None
        ),
        "team": [conversation_team_member_dict(agent) for agent in team_agents],
        "queued_count": queued_count,
        "last_message_at": iso(conversation.last_message_at),
        "created_at": iso(conversation.created_at),
        "updated_at": iso(conversation.updated_at),
    }


INTERNAL_PAYLOAD_KEY = "_runtime"


def public_request_payload(payload: Any) -> dict[str, Any]:
    """Public projection of request/card payload: never expose internal metadata."""
    if not isinstance(payload, dict):
        return {}
    return {key: value for key, value in payload.items() if key != INTERNAL_PAYLOAD_KEY}


def card_dict(card: Card) -> dict[str, Any]:
    return {
        "id": str(card.id),
        "project_id": str(card.project_id),
        "conversation_id": str(card.conversation_id) if card.conversation_id else None,
        "ticket_id": str(card.ticket_id) if card.ticket_id else None,
        "request_id": str(card.request_id) if card.request_id else None,
        "kind": card.kind,
        "state": card.state,
        "payload": public_request_payload(card.payload),
        "created_at": iso(card.created_at),
        "completed_at": iso(card.completed_at),
    }


def request_dict(request: Request) -> dict[str, Any]:
    return {
        "id": str(request.id),
        "project_id": str(request.project_id),
        "ticket_id": str(request.ticket_id) if request.ticket_id else None,
        "card_id": str(request.card_id) if request.card_id else None,
        "conversation_id": str(request.conversation_id) if request.conversation_id else None,
        "kind": request.kind,
        "status": request.status,
        "payload": public_request_payload(request.payload),
        "created_at": iso(request.created_at),
        "answered_at": iso(request.answered_at),
        "expires_at": iso(request.expires_at),
    }


def ticket_summary(ticket: Ticket) -> dict[str, Any]:
    return {
        "id": str(ticket.id),
        "project_id": str(ticket.project_id),
        "issue_id": str(ticket.issue_id) if ticket.issue_id else None,
        "conversation_id": str(ticket.conversation_id) if ticket.conversation_id else None,
        "kind": ticket.kind,
        "source_type": ticket.source_type,
        "source_id": ticket.source_id,
        "title": ticket.title,
        "stage": ticket.stage,
        "outcome": ticket.outcome,
        "cancel_requested_at": iso(ticket.cancel_requested_at),
        "created_at": iso(ticket.created_at),
        "updated_at": iso(ticket.updated_at),
    }
