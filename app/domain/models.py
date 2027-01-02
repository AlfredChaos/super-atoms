"""P0 domain schema (architecture §5.4, docs/api/01-12, ADRs 0011/0012/0014/0015/0016).

All tables live in ``public`` and are owned by Alembic. ``uuid`` primary keys
are generated server-side (``gen_random_uuid()``) and exposed to the API as
UUID strings. Framework tables (Procrastinate, Agno) are intentionally absent.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base

SOURCES = (
    "home",
    "chat",
    "schedule",
    "webhook",
    "connector",
    "issue",
    "dependency",
    "manual",
    "watchdog",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=sa_text("gen_random_uuid()"),
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


def _updated_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Owner(Base):
    """Anonymous owner identity: only the SHA-256 hash of the cookie token is stored."""

    __tablename__ = "owners"

    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("owner_token_hash", "key", name="uq_projects_owner_key"),
        UniqueConstraint("slug", name="uq_projects_slug"),
        CheckConstraint("key ~ '^[A-Z0-9]{2,4}$'", name="key_format"),
        CheckConstraint(
            _in("status", ("in_progress", "awaiting_confirm", "completed", "draft")),
            name="status_valid",
        ),
        CheckConstraint(_in("priority", ("P0", "P1", "P2", "P3")), name="priority_valid"),
        Index(
            "uq_projects_owner_default",
            "owner_token_hash",
            unique=True,
            postgresql_where=sa_text("is_default"),
        ),
        Index("ix_projects_owner_updated_at", "owner_token_hash", "updated_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(4), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'in_progress'")
    )
    priority: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'P1'"))
    tags: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    default_branch: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'main'")
    )
    slug: Mapped[str | None] = mapped_column(Text, nullable=True)
    head_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_projects_head_version_id_versions",
        ),
        nullable=True,
    )
    published_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_projects_published_version_id_versions",
        ),
        nullable=True,
    )
    published_entry_route: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    canvas_viewport: Mapped[Any] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"x": 0, "y": 0, "zoom": 1},
        server_default=sa_text("'{\"x\": 0, \"y\": 0, \"zoom\": 1}'::jsonb"),
    )
    canvas_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProviderConfig(Base):
    __tablename__ = "provider_configs"
    __table_args__ = (
        CheckConstraint(_in("kind", ("llm", "media")), name="kind_valid"),
        CheckConstraint(_in("scope", ("system", "owner")), name="scope_valid"),
        CheckConstraint(
            "(scope = 'system' AND owner_token_hash IS NULL AND read_only) OR "
            "(scope = 'owner' AND owner_token_hash IS NOT NULL AND NOT read_only)",
            name="scope_owner_consistency",
        ),
        Index(
            "uq_provider_configs_system_default",
            "kind",
            unique=True,
            postgresql_where=sa_text("scope = 'system' AND is_default"),
        ),
        Index(
            "uq_provider_configs_owner_default",
            "owner_token_hash",
            "kind",
            unique=True,
            postgresql_where=sa_text("scope = 'owner' AND is_default"),
        ),
        Index("ix_provider_configs_owner_kind", "owner_token_hash", "kind"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'llm'"))
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'owner'"))
    owner_token_hash: Mapped[str | None] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=True
    )
    adapter: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_ref: Mapped[str] = mapped_column(Text, nullable=False)
    default_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    params: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    capabilities: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    read_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("project_id", name="uq_policies_project_id"),
        CheckConstraint(_in("accept_mode", ("observe", "auto")), name="accept_mode_valid"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    accept_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'observe'")
    )
    allowed_sources: Mapped[Any] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: list(SOURCES),
        server_default=sa_text(
            "'[\"chat\", \"home\", \"schedule\", \"webhook\", \"connector\", "
            "\"issue\", \"dependency\", \"manual\", \"watchdog\"]'::jsonb"
        ),
    )
    paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    rules: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    daily_token_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quota_enforcement: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'enforced'")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class MemoryFile(Base):
    __tablename__ = "memory_files"
    __table_args__ = (
        CheckConstraint(
            _in("name", ("instructions", "notes", "progress", "reported")),
            name="name_valid",
        ),
        Index("ix_memory_files_project_id", "project_id"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    bot: Mapped[str] = mapped_column(Text, primary_key=True, server_default=sa_text("''"))
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    updated_at: Mapped[datetime] = _updated_at()


class AgentDefinition(Base):
    __tablename__ = "agent_definitions"
    __table_args__ = (
        CheckConstraint(
            "(is_template AND project_id IS NULL) OR (NOT is_template AND project_id IS NOT NULL)",
            name="template_project_consistency",
        ),
        UniqueConstraint("project_id", "key", name="uq_agent_definitions_project_key"),
        Index(
            "uq_agent_definitions_template_key",
            "template_key",
            unique=True,
            postgresql_where=sa_text("is_template"),
        ),
        Index("ix_agent_definitions_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_token_hash: Mapped[str | None] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    is_template: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    template_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    avatar: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    instructions: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    soul: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=sa_text("''")
    )
    model_config: Mapped[Any] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"provider_config_id": None, "model": None, "params": {}},
        server_default=sa_text(
            "'{\"provider_config_id\": null, \"model\": null, \"params\": {}}'::jsonb"
        ),
    )
    tools_whitelist: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    triggers: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=sa_text("1")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(_in("status", ("active", "archived")), name="status_valid"),
        Index("ix_conversations_project_updated_at", "project_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'主聊天'"))
    thread_key: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'active'"))
    current_branch: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'main'")
    )
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_conversations_current_version_id_versions",
        ),
        nullable=True,
    )
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ConversationAgent(Base):
    __tablename__ = "conversation_agents"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    agent_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_definitions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_issues_project_number"),
        CheckConstraint(
            _in("status", ("todo", "in_progress", "in_review", "done")), name="status_valid"
        ),
        CheckConstraint(_in("priority", ("low", "medium", "high")), name="priority_valid"),
        CheckConstraint(
            _in("assignee_type", ("agent", "owner", "none")), name="assignee_type_valid"
        ),
        CheckConstraint("source IS NULL OR " + _in("source", SOURCES), name="source_valid"),
        Index("ix_issues_project_number", "project_id", "number"),
        Index("ix_issues_project_status", "project_id", "status"),
        Index("ix_issues_assignee_agent_id", "assignee_agent_id"),
        Index("ix_issues_key", "key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'todo'"))
    priority: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'medium'"))
    assignee_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'none'")
    )
    assignee_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_definitions.id", ondelete="SET NULL"),
        nullable=True,
    )
    assignee_owner_token_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    labels: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    branch: Mapped[str | None] = mapped_column(Text, nullable=True)
    acceptance_checklist: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "tickets.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_issues_source_ticket_id_tickets",
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IssueDependency(Base):
    __tablename__ = "issue_dependencies"
    __table_args__ = (
        CheckConstraint("issue_id <> depends_on_issue_id", name="not_self"),
        Index("ix_issue_dependencies_depends_on", "depends_on_issue_id"),
    )

    issue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True
    )
    depends_on_issue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class InboxEvent(Base):
    __tablename__ = "inbox_events"
    __table_args__ = (
        UniqueConstraint("project_id", "dedupe_key", name="uq_inbox_events_project_dedupe"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
        CheckConstraint(
            _in("status", ("received", "processing", "processed", "ignored", "failed")),
            name="status_valid",
        ),
        Index("ix_inbox_events_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    thread_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'received'"))
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "decisions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_inbox_events_decision_id_decisions",
        ),
        nullable=True,
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint(_in("mode", ("observe", "auto")), name="mode_valid"),
        CheckConstraint(
            _in("outcome", ("accept", "ignore", "stop", "would_accept", "clarify")),
            name="outcome_valid",
        ),
        Index("ix_decisions_project_created_at", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inbox_events.id", ondelete="SET NULL"), nullable=True
    )
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    matched_rule: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Double, nullable=True)
    needs_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    capability_route: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens: Mapped[Any] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"in": 0, "out": 0},
        server_default=sa_text("'{\"in\": 0, \"out\": 0}'::jsonb"),
    )
    created_at: Mapped[datetime] = _created_at()


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint(_in("source_type", SOURCES), name="source_type_valid"),
        CheckConstraint(
            _in(
                "stage",
                (
                    "queued",
                    "working",
                    "awaiting_answer",
                    "awaiting_review",
                    "blocked",
                    "failed",
                    "done",
                ),
            ),
            name="stage_valid",
        ),
        CheckConstraint(
            "outcome IS NULL OR " + _in("outcome", ("delivered", "stopped", "failed")),
            name="outcome_valid",
        ),
        Index("ix_tickets_project_created_at", "project_id", "created_at"),
        Index("ix_tickets_issue_id", "issue_id"),
        Index("ix_tickets_conversation_id", "conversation_id"),
        Index("ix_tickets_project_stage", "project_id", "stage"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    issue_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("issues.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'delivery'"))
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    mandate: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    stage: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'queued'"))
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str | None] = mapped_column(Text, nullable=True)
    thread_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Request(Base):
    __tablename__ = "requests"
    __table_args__ = (
        CheckConstraint(_in("kind", ("approval", "question", "oauth")), name="kind_valid"),
        CheckConstraint(
            _in("status", ("pending", "answered", "expired", "cancelled")), name="status_valid"
        ),
        Index("ix_requests_project_status", "project_id", "status"),
        Index("ix_requests_ticket_id", "ticket_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    card_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "cards.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_requests_card_id_cards",
        ),
        nullable=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    issue_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("issues.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'pending'"))
    payload: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    action: Mapped[str | None] = mapped_column(Text, nullable=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=True)
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirement_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint(
            _in(
                "kind",
                (
                    "approval",
                    "question",
                    "preview",
                    "eval_report",
                    "connector_auth",
                    "tool_result",
                    "schedule_created",
                    "system_problem",
                    "suggestion_chips",
                    "decision",
                ),
            ),
            name="kind_valid",
        ),
        CheckConstraint(
            _in(
                "state",
                ("pending", "answered", "completed", "dismissed", "expired", "cancelled"),
            ),
            name="state_valid",
        ),
        Index("ix_cards_project_created_at", "project_id", "created_at"),
        Index("ix_cards_conversation_id", "conversation_id"),
        Index("ix_cards_ticket_id", "ticket_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("requests.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'pending'"))
    payload: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(_in("role", ("user", "bot", "system")), name="role_valid"),
        CheckConstraint(
            "agent_key IS NULL OR " + _in("agent_key", ("milo", "nova", "pip", "scout")),
            name="agent_key_valid",
        ),
        CheckConstraint(
            _in("status", ("queued", "processing", "completed", "failed", "cancelled")),
            name="status_valid",
        ),
        Index(
            "uq_messages_conversation_queue_order",
            "conversation_id",
            "queue_order",
            unique=True,
            postgresql_where=sa_text("role = 'user'"),
        ),
        Index("ix_messages_conversation_created_at", "conversation_id", "created_at"),
        Index("ix_messages_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    agent_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'queued'"))
    queue_order: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    reply_to_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    card_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cards.id", ondelete="SET NULL"), nullable=True
    )
    error: Mapped[Any] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint(
            _in("kind", ("image", "video", "audio", "text", "other")), name="kind_valid"
        ),
        CheckConstraint(_in("source", ("upload", "aigc", "app")), name="source_valid"),
        CheckConstraint(
            _in("status", ("pending", "processing", "ready", "failed", "archived")),
            name="status_valid",
        ),
        CheckConstraint(_in("created_by", ("owner", "agent", "system")), name="created_by_valid"),
        Index("ix_assets_project_created_at", "project_id", "created_at"),
        Index("ix_assets_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'pending'"))
    original_filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    mime: Mapped[str | None] = mapped_column(Text, nullable=True)
    bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    created_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'owner'"))
    created_by_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="SET NULL"), nullable=True
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class MessageAttachment(Base):
    __tablename__ = "message_attachments"
    __table_args__ = (
        UniqueConstraint("message_id", "position", name="uq_message_attachments_message_position"),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Version(Base):
    __tablename__ = "versions"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_versions_project_number"),
        CheckConstraint(_in("status", ("draft", "verified", "failed")), name="status_valid"),
        CheckConstraint(
            _in(
                "source_type",
                ("chat", "issue", "restore", "system", "manual_edit"),
            ),
            name="source_type_valid",
        ),
        Index("ix_versions_project_number", "project_id", "number"),
        Index("ix_versions_project_branch", "project_id", "branch"),
        Index("ix_versions_project_deleted_at", "project_id", "deleted_at"),
        Index("ix_versions_project_pinned", "project_id", "pinned"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'draft'"))
    branch: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'main'"))
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="SET NULL"), nullable=True
    )
    restored_from_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="SET NULL"), nullable=True
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'chat'"))
    source_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    files: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    entry_file: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'index.html'")
    )
    pages: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    eval_score: Mapped[str | None] = mapped_column(Text, nullable=True)
    eval_detail: Mapped[Any] = mapped_column(JSONB, nullable=True)
    preview_slug: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    preview_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )
    preview_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pinned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class Build(Base):
    __tablename__ = "builds"
    __table_args__ = (
        CheckConstraint(
            _in("status", ("pending", "running", "passed", "failed")), name="status_valid"
        ),
        Index("ix_builds_version_id", "version_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'pending'"))
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[Any] = mapped_column(JSONB, nullable=True)
    log: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        Index("ix_artifacts_version_id", "version_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="CASCADE"), nullable=False
    )
    files: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    total_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    file_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    created_at: Mapped[datetime] = _created_at()


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        CheckConstraint(
            _in("status", ("queued", "running", "done", "failed", "cancelled")),
            name="status_valid",
        ),
        Index("ix_assignments_ticket_created_at", "ticket_id", "created_at"),
        Index("ix_assignments_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    agent_definition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="SET NULL"), nullable=True
    )
    worker: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'queued'"))
    attempt: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=sa_text("1")
    )
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ProjectEvent(Base):
    __tablename__ = "project_events"
    __table_args__ = (
        Index("ix_project_events_project_seq", "project_id", "seq"),
        Index("ix_project_events_created_at", "created_at"),
    )

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(Text, nullable=False)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    payload: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AppState(Base):
    __tablename__ = "app_state"
    __table_args__ = (
        UniqueConstraint("namespace", "client_id", "key", name="uq_app_state_namespace_client_key"),
        Index("ix_app_state_namespace", "namespace"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    namespace: Mapped[str] = mapped_column(Text, nullable=False)
    client_id: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class AssetJob(Base):
    __tablename__ = "asset_jobs"
    __table_args__ = (
        CheckConstraint(
            _in("kind", ("upload_process", "generate_image", "generate_video")),
            name="kind_valid",
        ),
        CheckConstraint(
            _in("status", ("queued", "running", "succeeded", "failed", "cancelled")),
            name="status_valid",
        ),
        Index("ix_asset_jobs_asset_id", "asset_id"),
        Index("ix_asset_jobs_project_created_at", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assets.id", ondelete="CASCADE"), nullable=False
    )
    provider_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("provider_configs.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    params: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'queued'"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    created_at: Mapped[datetime] = _created_at()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CanvasGroup(Base):
    __tablename__ = "canvas_groups"
    __table_args__ = (Index("ix_canvas_groups_project_id", "project_id"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    x: Mapped[float] = mapped_column(Double, nullable=False, default=0, server_default=sa_text("0"))
    y: Mapped[float] = mapped_column(Double, nullable=False, default=0, server_default=sa_text("0"))
    width: Mapped[float] = mapped_column(
        Double, nullable=False, default=300, server_default=sa_text("300")
    )
    height: Mapped[float] = mapped_column(
        Double, nullable=False, default=200, server_default=sa_text("200")
    )
    z_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class CanvasItem(Base):
    __tablename__ = "canvas_items"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "item_type", "ref_id", name="uq_canvas_items_project_type_ref"
        ),
        CheckConstraint(
            _in("item_type", ("version", "preview", "card", "bot", "signal", "asset")),
            name="item_type_valid",
        ),
        Index("ix_canvas_items_project_id", "project_id"),
        Index("ix_canvas_items_group_id", "group_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    item_type: Mapped[str] = mapped_column(Text, nullable=False)
    ref_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    x: Mapped[float] = mapped_column(Double, nullable=False, default=0, server_default=sa_text("0"))
    y: Mapped[float] = mapped_column(Double, nullable=False, default=0, server_default=sa_text("0"))
    width: Mapped[float] = mapped_column(
        Double, nullable=False, default=160, server_default=sa_text("160")
    )
    height: Mapped[float] = mapped_column(
        Double, nullable=False, default=100, server_default=sa_text("100")
    )
    z_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canvas_groups.id", ondelete="SET NULL"), nullable=True
    )
    data: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class VersionAsset(Base):
    __tablename__ = "version_assets"
    __table_args__ = (Index("ix_version_assets_asset_id", "asset_id"),)

    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assets.id", ondelete="RESTRICT"), primary_key=True
    )
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ConnectorAccount(Base):
    __tablename__ = "connector_accounts"
    __table_args__ = (
        CheckConstraint(
            _in("status", ("connected", "pending", "error", "disconnected")), name="status_valid"
        ),
        Index("ix_connector_accounts_owner_toolkit", "owner_token_hash", "toolkit"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=False
    )
    toolkit: Mapped[str] = mapped_column(Text, nullable=False)
    external_account_id: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'connected'"))
    scopes: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    metadata_json: Mapped[Any] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    is_mock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class AgentToolGrant(Base):
    __tablename__ = "agent_tool_grants"
    __table_args__ = (
        CheckConstraint(_in("kind", ("connector", "media")), name="kind_valid"),
        CheckConstraint(_in("write_policy", ("approval", "deny")), name="write_policy_valid"),
        CheckConstraint(
            "(kind = 'connector' AND connector_account_id IS NOT NULL AND "
            "provider_config_id IS NULL) OR "
            "(kind = 'media' AND provider_config_id IS NOT NULL AND "
            "connector_account_id IS NULL)",
            name="kind_target_consistency",
        ),
        Index("ix_agent_tool_grants_agent_id", "agent_definition_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    agent_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    connector_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("connector_accounts.id", ondelete="CASCADE"),
        nullable=True,
    )
    provider_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("provider_configs.id", ondelete="CASCADE"),
        nullable=True,
    )
    toolkit: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    tools: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    write_policy: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'approval'")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(
            "tool_kind IS NULL OR " + _in("tool_kind", ("read", "write")),
            name="tool_kind_valid",
        ),
        Index("ix_tool_calls_project_id", "project_id"),
        Index("ix_tool_calls_ticket_id", "ticket_id"),
        Index("ix_tool_calls_run_id", "run_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    assignment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_definition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="SET NULL"), nullable=True
    )
    connector_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connector_accounts.id", ondelete="SET NULL"), nullable=True
    )
    toolkit: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_name: Mapped[str] = mapped_column(Text, nullable=False)
    tool_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    mock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    arguments_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    ok: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _created_at()


class LlmCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (
        Index("ix_llm_calls_project_id", "project_id"),
        Index("ix_llm_calls_run_id", "run_id"),
        Index("ix_llm_calls_provider_config_id", "provider_config_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    assignment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("provider_configs.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    adapter: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    capabilities: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    required_capabilities: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    ok: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_in: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    tokens_out: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _created_at()


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (
        CheckConstraint(
            _in("target_type", ("version", "decision", "message", "card")), name="target_type_valid"
        ),
        CheckConstraint(
            _in("verdict", ("up", "down", "override", "resolved")), name="verdict_valid"
        ),
        Index("ix_feedback_project_created_at", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    correction: Mapped[Any] = mapped_column(JSONB, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _created_at()


class EvalRun(Base):
    __tablename__ = "eval_runs"
    __table_args__ = (
        CheckConstraint(
            _in("status", ("queued", "running", "succeeded", "failed", "cancelled")),
            name="status_valid",
        ),
        Index("ix_eval_runs_owner_created_at", "owner_token_hash", "created_at"),
        Index("ix_eval_runs_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    suite: Mapped[str] = mapped_column(Text, nullable=False)
    suite_kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'queued'"))
    provider_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("provider_configs.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="SET NULL"), nullable=True
    )
    sample_ids: Mapped[Any] = mapped_column(JSONB, nullable=True)
    metrics: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    case_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    passed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    failed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    uncertain: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    limitations: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    cases: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()


class EvalDisagreement(Base):
    __tablename__ = "eval_disagreements"
    __table_args__ = (
        CheckConstraint(_in("status", ("open", "resolved")), name="status_valid"),
        CheckConstraint(
            "resolved_label IS NULL OR " + _in("resolved_label", ("pass", "fail", "uncertain")),
            name="resolved_label_valid",
        ),
        Index("ix_eval_disagreements_owner_status", "owner_token_hash", "status"),
        Index("ix_eval_disagreements_eval_run_id", "eval_run_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=False
    )
    eval_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("eval_runs.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    suite: Mapped[str] = mapped_column(Text, nullable=False)
    case_id: Mapped[str] = mapped_column(Text, nullable=False)
    labels: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'open'"))
    resolved_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _created_at()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SkillCatalog(Base):
    __tablename__ = "skill_catalog"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_skill_catalog_slug"),
        CheckConstraint(_in("source_type", ("official", "community")), name="source_type_valid"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'general'"))
    icon: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'official'")
    )
    repo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    license: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class OwnerSkill(Base):
    __tablename__ = "owner_skills"
    __table_args__ = (
        UniqueConstraint("owner_token_hash", "slug", name="uq_owner_skills_owner_slug"),
        CheckConstraint(
            _in("source_type", ("builtin", "official", "community")), name="source_type_valid"
        ),
        Index("ix_owner_skills_owner_token_hash", "owner_token_hash"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=False
    )
    catalog_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("skill_catalog.id", ondelete="SET NULL"), nullable=True
    )
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("''"))
    source_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sa_text("'builtin'")
    )
    source: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    content_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    license: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    total_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    installed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = _updated_at()


class SkillFile(Base):
    __tablename__ = "skill_files"

    owner_skill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("owner_skills.id", ondelete="CASCADE"), primary_key=True
    )
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)


class AgentSkillBinding(Base):
    __tablename__ = "agent_skill_bindings"

    agent_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_definitions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    owner_skill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("owner_skills.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Schedule(Base):
    __tablename__ = "schedules"
    __table_args__ = (
        Index("ix_schedules_project_id", "project_id"),
        Index("ix_schedules_enabled_next_run_at", "enabled", "next_run_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    cron: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'UTC'"))
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_webhook_endpoints_token_hash"),
        Index("ix_webhook_endpoints_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    signing_secret_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )
    last_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class OutboxMessage(Base):
    __tablename__ = "outbox_messages"
    __table_args__ = (
        Index("ix_outbox_messages_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'ui'"))
    payload: Mapped[Any] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'pending'"))
    created_at: Mapped[datetime] = _created_at()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IdempotencyKey(Base):
    """Persisted idempotent response for side-effect POST requests (docs/api/12)."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (Index("ix_idempotency_keys_created_at", "created_at"),)

    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), primary_key=True
    )
    route: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class TokenUsageDaily(Base):
    """Daily token accounting per UTC day (W7-PLATFORM, docs/engineering/limits.md)."""

    __tablename__ = "token_usage_daily"
    __table_args__ = (
        CheckConstraint(_in("scope", ("global", "owner")), name="scope_valid"),
        CheckConstraint(
            "(scope = 'global' AND subject = '*') OR "
            "(scope = 'owner' AND subject <> '*')",
            name="subject_scope_consistency",
        ),
        CheckConstraint(
            "tokens_in >= 0 AND tokens_out >= 0 AND calls >= 0",
            name="counts_non_negative",
        ),
        Index("ix_token_usage_daily_scope_day", "scope", "day"),
    )

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    scope: Mapped[str] = mapped_column(Text, primary_key=True)
    subject: Mapped[str] = mapped_column(Text, primary_key=True)
    tokens_in: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    tokens_out: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    calls: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=sa_text("0")
    )
    updated_at: Mapped[datetime] = _updated_at()


class RuntimeInstance(Base):
    """L3/L4 runtime lifecycle row (CAP-10c; limits.md §11): one row per app = one replica."""

    __tablename__ = "runtime_instances"
    __table_args__ = (
        UniqueConstraint("project_id", name="uq_runtime_instances_project_id"),
        CheckConstraint(
            _in("state", ("sleeping", "waking", "running", "stopping", "failed", "wake_failed")),
            name="state_valid",
        ),
        CheckConstraint(_in("tier", ("L3", "L4")), name="tier_valid"),
        CheckConstraint(
            "wake_attempts >= 0 AND max_run_seconds > 0 AND cpu_seconds_used >= 0",
            name="usage_non_negative",
        ),
        Index("ix_runtime_instances_owner_state", "owner_token_hash", "state"),
        Index("ix_runtime_instances_state_idle_deadline", "state", "idle_deadline"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    owner_token_hash: Mapped[str] = mapped_column(
        Text, ForeignKey("owners.token_hash", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("versions.id", ondelete="SET NULL"), nullable=True
    )
    tier: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'L4'"))
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa_text("'sleeping'"))
    idle_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wake_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wake_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=sa_text("0")
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_run_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1800, server_default=sa_text("1800")
    )
    cpu_seconds_used: Mapped[float] = mapped_column(
        Double, nullable=False, default=0.0, server_default=sa_text("0")
    )
    usage_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
