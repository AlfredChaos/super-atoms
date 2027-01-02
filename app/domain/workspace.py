"""Owner workspace bootstrap: owners, default project, policies, skills, projects."""

from __future__ import annotations

import hashlib
import secrets
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.domain.ids import parse_uuid
from app.domain.models import (
    AgentDefinition,
    ConnectorAccount,
    Owner,
    Policy,
    Project,
)
from app.domain.quotas import ensure_project_quota, lock_owner_quota
from app.domain.skills import install_builtin_skills
from app.domain.templates import (
    AGENT_TEMPLATES,
    DEFAULT_ACCEPT_MODE,
    DEFAULT_ALLOWED_SOURCES,
    DEFAULT_BRANCH,
    DEFAULT_PROJECT_KEY,
    DEFAULT_PROJECT_NAME,
)

OWNER_COOKIE_NAME = "sa_owner"
DEMO_CONNECTOR_TOOLKITS: tuple[str, ...] = ("gmail", "google_calendar", "slack")


def new_owner_token() -> str:
    """256-bit URL-safe random session token."""
    return secrets.token_urlsafe(32)


def hash_owner_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def demo_shared_owner_token_hash(settings: Settings) -> str:
    """Owner hash for the shared demo owner (ADR-0017); token never logged."""
    return hash_owner_token(settings.demo_shared_owner_token.get_secret_value())


def lock_owner(session: Session, owner_token_hash: str) -> Owner | None:
    """Lock the owners row after the owner quota advisory (global order)."""
    lock_owner_quota(session, owner_token_hash)
    return session.scalar(
        select(Owner).where(Owner.token_hash == owner_token_hash).with_for_update()
    )


def ensure_owner(session: Session, owner_token_hash: str) -> tuple[Owner, bool]:
    # Conflict-safe insert so concurrent first bootstraps (same cookie or the
    # shared demo owner) create exactly one owner row.
    inserted = session.scalar(
        pg_insert(Owner)
        .values(token_hash=owner_token_hash)
        .on_conflict_do_nothing(index_elements=[Owner.token_hash])
        .returning(Owner.token_hash)
    )
    created = inserted is not None
    owner = lock_owner(session, owner_token_hash)
    assert owner is not None
    return owner, created


def ensure_policy(session: Session, project: Project) -> Policy:
    policy = session.scalar(select(Policy).where(Policy.project_id == project.id))
    if policy is not None:
        return policy
    return create_default_policy(session, project)


def create_default_policy(session: Session, project: Project) -> Policy:
    policy = session.scalar(select(Policy).where(Policy.project_id == project.id))
    if policy is not None:
        return policy
    policy = Policy(
        project_id=project.id,
        accept_mode=DEFAULT_ACCEPT_MODE,
        allowed_sources=list(DEFAULT_ALLOWED_SOURCES),
        paused=False,
        rules=[],
        daily_token_budget=None,
        quota_enforcement="enforced",
    )
    session.add(policy)
    session.flush()
    return policy


def clone_project_agents(session: Session, project: Project) -> list[AgentDefinition]:
    agents: list[AgentDefinition] = []
    for tpl in AGENT_TEMPLATES:
        agent = AgentDefinition(
            owner_token_hash=project.owner_token_hash,
            project_id=project.id,
            is_template=False,
            template_key=tpl["key"],
            key=tpl["key"],
            name=tpl["name"],
            role=tpl["role"],
            description=tpl["description"],
            avatar=tpl["avatar"],
            instructions=tpl["instructions"],
            model_config=deepcopy(tpl["model_config"]),
            tools_whitelist=list(tpl["tools_whitelist"]),
            triggers=list(tpl["triggers"]),
            revision=int(tpl["revision"]),
        )
        session.add(agent)
        agents.append(agent)
    session.flush()
    return agents


def _next_project_key(session: Session, owner_token_hash: str) -> str:
    existing = set(
        session.scalars(
            select(Project.key).where(Project.owner_token_hash == owner_token_hash)
        ).all()
    )
    for number in range(1, 10000):
        candidate = f"P{number:02d}" if number < 100 else f"P{number}"
        if candidate not in existing:
            return candidate
    while True:
        candidate = f"P{secrets.token_hex(2).upper()}"
        if candidate not in existing:
            return candidate


def ensure_default_project(session: Session, owner_token_hash: str) -> Project:
    project = session.scalar(
        select(Project).where(
            Project.owner_token_hash == owner_token_hash,
            Project.is_default.is_(True),
        )
    )
    if project is None:
        # Repair path: reuse an existing SA project before creating a new default.
        project = session.scalar(
            select(Project).where(
                Project.owner_token_hash == owner_token_hash,
                Project.key == DEFAULT_PROJECT_KEY,
            )
        )
        if project is None:
            project = Project(
                owner_token_hash=owner_token_hash,
                key=DEFAULT_PROJECT_KEY,
                name=DEFAULT_PROJECT_NAME,
                description="",
                status="in_progress",
                priority="P1",
                tags=[],
                is_default=True,
                default_branch=DEFAULT_BRANCH,
                slug=None,
            )
            session.add(project)
            session.flush()
        else:
            project.is_default = True
            session.flush()
    create_default_policy(session, project)
    return project


def ensure_demo_connectors(
    session: Session, owner_token_hash: str, *, settings: Settings | None = None
) -> list[ConnectorAccount]:
    accounts: list[ConnectorAccount] = []
    labels = {
        "gmail": "mock.gmail@example.com",
        "google_calendar": "mock.calendar@example.com",
        "slack": "mock.slack@example.com",
    }
    mock_metadata: dict[str, str] = {}
    if settings is not None:
        mock_metadata = {
            "mcp_url": settings.mock_mcp_url,
            "session_token": settings.mock_mcp_session_token,
        }
    for toolkit in DEMO_CONNECTOR_TOOLKITS:
        existing = session.scalar(
            select(ConnectorAccount).where(
                ConnectorAccount.owner_token_hash == owner_token_hash,
                ConnectorAccount.toolkit == toolkit,
                ConnectorAccount.is_mock.is_(True),
            )
        )
        if existing is not None:
            if mock_metadata and not (existing.metadata_json or {}).get("mcp_url"):
                existing.metadata_json = {**(existing.metadata_json or {}), **mock_metadata}
                session.flush()
            accounts.append(existing)
            continue
        account = ConnectorAccount(
            owner_token_hash=owner_token_hash,
            toolkit=toolkit,
            external_account_id=f"mock_{toolkit}",
            display_name=f"{labels.get(toolkit, toolkit)} (mock)",
            status="connected",
            scopes=[],
            metadata_json=dict(mock_metadata),
            is_mock=True,
        )
        session.add(account)
        accounts.append(account)
    session.flush()
    return accounts


def ensure_owner_workspace(
    session: Session,
    owner_token_hash: str,
    *,
    settings: Settings | None = None,
    builtin_dir: Path | None = None,
) -> Project:
    """Idempotent ``ensure_owner_workspace`` (ADR-0016)."""
    lock_owner(session, owner_token_hash)
    project = ensure_default_project(session, owner_token_hash)
    create_default_policy(session, project)
    install_builtin_skills(session, owner_token_hash, root=builtin_dir)
    if settings is not None and settings.demo_tools_enabled:
        ensure_demo_connectors(session, owner_token_hash, settings=settings)
    session.flush()
    return project


def create_project(
    session: Session,
    owner_token_hash: str,
    *,
    name: str | None,
    description: str,
    priority: str,
    tags: list[str],
) -> Project:
    # Owner advisory first: no owners row lock here (parent-row KEY SHARE from
    # restore/manual-edit idempotency inserts must not block or cycle). The
    # advisory serializes project count/key allocation and all owner quota writes.
    lock_owner_quota(session, owner_token_hash)
    ensure_project_quota(session, owner_token_hash)
    project_name = (name or "").strip()
    if not project_name:
        count = session.scalar(
            select(func.count()).select_from(Project).where(
                Project.owner_token_hash == owner_token_hash
            )
        )
        project_name = f"{DEFAULT_PROJECT_NAME} {(count or 0) + 1}"
    project = Project(
        owner_token_hash=owner_token_hash,
        key=_next_project_key(session, owner_token_hash),
        name=project_name,
        description=description,
        status="in_progress",
        priority=priority,
        tags=list(tags),
        is_default=False,
        default_branch=DEFAULT_BRANCH,
        slug=None,
    )
    session.add(project)
    session.flush()
    create_default_policy(session, project)
    agents = clone_project_agents(session, project)
    session.flush()
    from app.domain.canvas import ensure_bot_nodes

    ensure_bot_nodes(session, project, agents)
    session.flush()
    return project


def get_project_for_owner(session: Session, owner_token_hash: str, project_id: str) -> Project:
    parsed = parse_uuid(project_id)
    if parsed is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    project = session.scalar(
        select(Project).where(
            Project.id == parsed,
            Project.owner_token_hash == owner_token_hash,
        )
    )
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project


def set_default_project(session: Session, owner_token_hash: str, project: Project) -> Project:
    # Global order: owner advisory before multi-row projects updates. Do not
    # lock the owners row here: restore/manual-edit hold the same advisory and
    # insert idempotency_keys (FK => KEY SHARE on owners), which must not wait
    # behind a transaction that is itself waiting for this advisory.
    lock_owner_quota(session, owner_token_hash)
    # Deterministic row-lock order: lock the current default and the target in
    # Project.id ASC order (never "old default then target" by arbitrary id),
    # so concurrent single-row writers (e.g. per-project GC transactions)
    # cannot form a projects row-lock cycle.
    rows = list(
        session.scalars(
            select(Project)
            .where(
                Project.owner_token_hash == owner_token_hash,
                or_(Project.is_default.is_(True), Project.id == project.id),
            )
            .order_by(Project.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    target = next((row for row in rows if row.id == project.id), None)
    if target is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    if target.is_default:
        return target
    now = datetime.now(UTC)
    previous_defaults = [
        row for row in rows if row.id != target.id and row.is_default
    ]
    for row in previous_defaults:
        row.is_default = False
        row.updated_at = now
    if previous_defaults:
        # Clear the old default before setting the new one: the partial unique
        # index uq_projects_owner_default only allows one default per owner.
        session.flush()
    target.is_default = True
    target.updated_at = now
    session.flush()
    return target
