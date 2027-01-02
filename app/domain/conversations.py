"""Conversation and team services (docs/api/03 §2)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.canvas import ensure_bot_nodes
from app.domain.events import append_event
from app.domain.ids import parse_uuid
from app.domain.locks import lock_project
from app.domain.models import (
    AgentDefinition,
    Conversation,
    ConversationAgent,
    Project,
    Ticket,
    Version,
)
from app.domain.serialize import (
    conversation_dict,
    conversation_team_member_dict,
    sort_team_agents,
)
from app.domain.workspace import clone_project_agents

BRANCH_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,63}$")


class MainConversationRace(RuntimeError):
    """A concurrent creator won while this transaction held the project advisory.

    Callers must roll back (releasing the project advisory) and resolve the
    existing conversation again rather than enqueue while holding the project
    advisory in the conversation advisory -> project order.
    """


ACTIVE_TICKET_STAGES: tuple[str, ...] = (
    "queued",
    "working",
    "awaiting_answer",
    "awaiting_review",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _load_project_agents(session: Session, project_id: uuid.UUID) -> list[AgentDefinition]:
    agents = list(
        session.scalars(
            select(AgentDefinition).where(
                AgentDefinition.project_id == project_id,
                AgentDefinition.is_template.is_(False),
            )
        ).all()
    )
    return sort_team_agents(agents)


def project_agents(session: Session, project_id: uuid.UUID) -> list[AgentDefinition]:
    agents = _load_project_agents(session, project_id)
    if not agents:
        # S1-01 default projects were bootstrapped without project-level agents;
        # heal them once here so conversations always have Milo/Nova/Pip/Scout.
        lock_project(session, project_id)
        project = session.get(Project, project_id)
        if project is None:
            return []
        agents = _load_project_agents(session, project_id)
        if not agents:
            clone_project_agents(session, project)
            agents = _load_project_agents(session, project_id)
    else:
        project = session.get(Project, project_id)
        if project is None:
            return agents
    # Existing default projects also predate canvas bot projection; heal it lazily.
    ensure_bot_nodes(session, project, agents)
    return agents


def _agent_not_found(raw_id: str) -> AppError:
    return AppError(
        "invalid_agent",
        "Agent is not an agent of this project",
        status_code=422,
        details={"agent_id": raw_id},
    )


def _select_agents(
    session: Session,
    project_id: uuid.UUID,
    raw_agent_ids: list[str] | None,
) -> list[AgentDefinition]:
    agents = project_agents(session, project_id)
    by_id = {str(agent.id): agent for agent in agents}
    if raw_agent_ids is None:
        return agents
    selected: dict[str, AgentDefinition] = {}
    for raw_id in raw_agent_ids:
        parsed = parse_uuid(raw_id)
        agent = by_id.get(str(parsed)) if parsed is not None else None
        if agent is None:
            raise _agent_not_found(raw_id)
        selected[str(agent.id)] = agent
    milo = next((agent for agent in agents if agent.key == "milo"), None)
    if milo is not None:
        selected[str(milo.id)] = milo
    return sort_team_agents(list(selected.values()))


def create_conversation(
    session: Session,
    project: Project,
    *,
    title: str | None = None,
    agent_ids: list[str] | None = None,
) -> Conversation:
    agents = _select_agents(session, project.id, agent_ids)
    clean_title = (title or "").strip() or "新会话"
    conversation_id = uuid.uuid4()
    now = _now()
    conversation = Conversation(
        id=conversation_id,
        project_id=project.id,
        title=clean_title,
        thread_key=str(conversation_id),
        status="active",
        current_branch=project.default_branch,
        current_version_id=project.head_version_id,
        created_at=now,
        updated_at=now,
    )
    session.add(conversation)
    session.flush()
    for agent in agents:
        session.add(
            ConversationAgent(
                conversation_id=conversation.id,
                agent_definition_id=agent.id,
            )
        )
    session.flush()
    append_event(
        session,
        project.id,
        "conversation.created",
        conversation_id=conversation.id,
        data={
            "conversation": conversation_dict(session, conversation, team_agents=agents),
            "summary": f"创建会话: {conversation.title}",
        },
    )
    return conversation


def _find_main_conversation(
    session: Session, project_id: uuid.UUID
) -> Conversation | None:
    conversation = session.scalar(
        select(Conversation)
        .where(Conversation.project_id == project_id, Conversation.title == "主聊天")
        .order_by(Conversation.created_at.asc())
        .limit(1)
    )
    if conversation is not None:
        return conversation
    # Auto-naming renames the original 主聊天 once it has real content; reuse
    # the project's earliest conversation instead of creating a duplicate.
    return session.scalar(
        select(Conversation)
        .where(Conversation.project_id == project_id)
        .order_by(Conversation.created_at.asc())
        .limit(1)
    )


def _transaction_has_no_writes(session: Session) -> bool:
    # PostgreSQL assigns an xid lazily only when a transaction first writes.
    # Advisory locks (including the idempotency lock held by home POST) do not
    # assign one, so this distinguishes an uncommitted new project (which the
    # creator must create its conversation against in the same transaction)
    # from a committed project whose read-only caller can roll back a wasted
    # project advisory safely.
    assigned = session.execute(
        text("SELECT pg_current_xact_id_if_assigned()")
    ).scalar_one_or_none()
    return assigned is None


def ensure_main_conversation(
    session: Session, project: Project
) -> tuple[Conversation, bool]:
    project_id = project.id
    # Fast path: an existing main conversation needs no advisory at all; the
    # caller (home message enqueue) will acquire conversation -> project in
    # the global order. Taking the project advisory here would invert it.
    conversation = _find_main_conversation(session, project_id)
    if conversation is not None:
        return conversation, False
    lock_project(session, project_id)
    conversation = _find_main_conversation(session, project_id)
    if conversation is not None:
        # A concurrent request created the conversation while we waited for
        # the project advisory. Never return it while holding that advisory:
        # enqueue would then lock conversation while still holding project and
        # deadlock against ordinary chat/update paths. A read-only transaction
        # can roll back here; callers with pending writes must retry after
        # their outer rollback.
        if _transaction_has_no_writes(session):
            session.rollback()
            conversation = _find_main_conversation(session, project_id)
            if conversation is not None:
                return conversation, False
        raise MainConversationRace()
    agents = project_agents(session, project_id)
    conversation_id = uuid.uuid4()
    now = _now()
    conversation = Conversation(
        id=conversation_id,
        project_id=project_id,
        title="主聊天",
        thread_key=str(conversation_id),
        status="active",
        current_branch=project.default_branch,
        current_version_id=project.head_version_id,
        created_at=now,
        updated_at=now,
    )
    session.add(conversation)
    session.flush()
    for agent in agents:
        session.add(
            ConversationAgent(
                conversation_id=conversation.id,
                agent_definition_id=agent.id,
            )
        )
    session.flush()
    append_event(
        session,
        project_id,
        "conversation.created",
        conversation_id=conversation.id,
        data={
            "conversation": conversation_dict(session, conversation, team_agents=agents),
            "summary": "创建主聊天会话",
        },
    )
    return conversation, True


def find_active_ticket(session: Session, conversation_id: uuid.UUID) -> Ticket | None:
    return session.scalar(
        select(Ticket)
        .where(
            Ticket.conversation_id == conversation_id,
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .order_by(Ticket.created_at.desc())
        .limit(1)
    )


def patch_conversation(
    session: Session,
    conversation: Conversation,
    *,
    title_set: bool,
    title: str | None,
    branch_set: bool,
    current_branch: str | None,
    version_set: bool,
    current_version_id: str | None,
) -> Conversation:
    # 1. Validate the requested values before touching the row.
    new_title: str | None = None
    if title_set:
        if title is None or not isinstance(title, str) or not title.strip():
            raise AppError(
                "validation_error",
                "title must not be empty",
                status_code=422,
                details={"field": "title"},
            )
        new_title = title.strip()

    new_version_id: uuid.UUID | None = conversation.current_version_id
    new_branch: str = conversation.current_branch
    version_changed = False
    branch_changed = False

    if version_set or branch_set:
        active = find_active_ticket(session, conversation.id)
        if active is not None:
            raise AppError(
                "conversation_busy",
                "Conversation has an active ticket",
                status_code=409,
                details={"ticket_id": str(active.id)},
            )

    if version_set:
        if current_version_id is None:
            new_version_id = None
            version_changed = conversation.current_version_id is not None
            if branch_set:
                if current_branch is None or not BRANCH_RE.fullmatch(current_branch):
                    raise AppError(
                        "validation_error",
                        "Invalid branch name",
                        status_code=422,
                        details={"field": "current_branch"},
                    )
                branch_changed = current_branch != conversation.current_branch
                new_branch = current_branch
        else:
            parsed = parse_uuid(current_version_id)
            if parsed is not None:
                version = session.scalar(
                    select(Version).where(
                        Version.id == parsed,
                        Version.project_id == conversation.project_id,
                        Version.deleted_at.is_(None),
                    )
                )
            else:
                version = None
            if version is None:
                raise AppError(
                    "version_not_found", "Version not found", status_code=404
                )
            if version.status != "verified":
                raise AppError(
                    "version_not_verified",
                    "Version is not verified",
                    status_code=409,
                )
            if (
                branch_set
                and current_branch is not None
                and current_branch != version.branch
            ):
                raise AppError(
                    "branch_version_mismatch",
                    "current_branch does not match the version branch",
                    status_code=422,
                    details={
                        "current_branch": current_branch,
                        "version_branch": version.branch,
                    },
                )
            new_version_id = version.id
            version_changed = conversation.current_version_id != version.id
            branch_changed = conversation.current_branch != version.branch
            new_branch = version.branch
    elif branch_set:
        if current_branch is None or not BRANCH_RE.fullmatch(current_branch):
            raise AppError(
                "validation_error",
                "Invalid branch name",
                status_code=422,
                details={"field": "current_branch"},
            )
        branch_changed = current_branch != conversation.current_branch
        new_branch = current_branch

    title_changed = new_title is not None and new_title != conversation.title
    if not (title_changed or branch_changed or version_changed):
        return conversation

    if title_changed:
        conversation.title = new_title
    if branch_changed:
        conversation.current_branch = new_branch
    if version_set:
        conversation.current_version_id = new_version_id
    conversation.updated_at = _now()
    session.flush()
    append_event(
        session,
        conversation.project_id,
        "conversation.updated",
        conversation_id=conversation.id,
        data={
            "conversation": conversation_dict(session, conversation),
            "summary": "更新会话",
        },
    )
    return conversation


def resolve_team(session: Session, conversation: Conversation) -> list[AgentDefinition]:
    return _ordered_team(session, conversation.id)


def _ordered_team(session: Session, conversation_id: uuid.UUID) -> list[AgentDefinition]:
    from app.domain.serialize import conversation_team_agents

    return conversation_team_agents(session, conversation_id)


def set_team(
    session: Session,
    conversation: Conversation,
    raw_agent_ids: list[str],
) -> list[AgentDefinition]:
    agents = _select_agents(session, conversation.project_id, raw_agent_ids)
    session.execute(
        delete(ConversationAgent).where(
            ConversationAgent.conversation_id == conversation.id
        )
    )
    session.flush()
    for agent in agents:
        session.add(
            ConversationAgent(
                conversation_id=conversation.id,
                agent_definition_id=agent.id,
            )
        )
    session.flush()
    conversation.updated_at = _now()
    session.flush()
    append_event(
        session,
        conversation.project_id,
        "conversation.team.updated",
        conversation_id=conversation.id,
        data={
            "conversation_id": str(conversation.id),
            "agent_ids": [str(agent.id) for agent in agents],
            "team": [conversation_team_member_dict(agent) for agent in agents],
            "summary": "更新会话团队",
        },
    )
    return agents
