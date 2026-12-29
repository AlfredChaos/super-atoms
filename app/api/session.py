"""Anonymous owner bootstrap and session endpoints (docs/api/01, ADR-0016)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import features_payload, get_owner_token_hash, limits_payload
from app.api.schemas import (
    ErrorEnvelope,
    SessionBootstrapResponse,
    SessionResponse,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.models import Owner, Project, ProviderConfig
from app.domain.providers import (
    has_system_llm_key,
    seed_agent_templates,
    system_provider_configured,
)
from app.domain.serialize import default_project_brief, project_brief
from app.domain.workspace import (
    OWNER_COOKIE_NAME,
    demo_shared_owner_token_hash,
    ensure_owner,
    ensure_owner_workspace,
    hash_owner_token,
    new_owner_token,
)

router = APIRouter(tags=["session"])


def _owner_cookie_header(token: str) -> str:
    # Explicit attributes per ADR-0016: host-only (no Domain), HttpOnly, Secure, SameSite=Lax.
    return f"{OWNER_COOKIE_NAME}={token}; HttpOnly; Secure; SameSite=Lax; Path=/"


@router.post(
    "/api/session/bootstrap",
    response_model=SessionBootstrapResponse,
    responses={503: {"model": ErrorEnvelope}},
    summary="Create or reuse anonymous owner workspace",
)
def bootstrap_session(
    request: Request,
    response: Response,
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    if system_provider_configured(session, settings) is None:
        raise AppError(
            "provider_not_configured",
            "system default provider missing",
            status_code=503,
        )

    owner_created = False
    new_token: str | None = None
    owner_token_hash: str | None = None

    if settings.demo_shared_owner:
        # ADR-0017: all visitors share one demo owner. Any per-device cookie is
        # ignored; the shared token is issued so the cookie stays host-only,
        # HttpOnly, Secure, SameSite=Lax like the default path.
        shared_token = settings.demo_shared_owner_token.get_secret_value()
        owner_token_hash = demo_shared_owner_token_hash(settings)
        _, owner_created = ensure_owner(session, owner_token_hash)
        if request.cookies.get(OWNER_COOKIE_NAME) != shared_token:
            new_token = shared_token
    else:
        existing_token = request.cookies.get(OWNER_COOKIE_NAME)
        if existing_token:
            candidate_hash = hash_owner_token(existing_token)
            if session.get(Owner, candidate_hash) is not None:
                owner_token_hash = candidate_hash

        if owner_token_hash is None:
            new_token = new_owner_token()
            owner_token_hash = hash_owner_token(new_token)
            ensure_owner(session, owner_token_hash)
            owner_created = True

    seed_agent_templates(session)
    workspace = ensure_owner_workspace(session, owner_token_hash, settings=settings)
    session.commit()

    projects = list(
        session.scalars(
            select(Project)
            .where(Project.owner_token_hash == owner_token_hash)
            .order_by(Project.is_default.desc(), Project.created_at.asc())
        ).all()
    )
    default_project = next((p for p in projects if p.id == workspace.id), workspace)
    if default_project not in projects:
        projects.insert(0, default_project)

    if new_token is not None:
        response.headers.append("set-cookie", _owner_cookie_header(new_token))

    return {
        "owner_created": owner_created,
        "authenticated": True,
        "default_project": default_project_brief(default_project),
        "projects": [project_brief(project) for project in projects],
        "system_provider_ok": True,
        "features": features_payload(settings),
        "limits": limits_payload(),
    }


@router.get(
    "/api/session",
    response_model=SessionResponse,
    responses={401: {"model": ErrorEnvelope}},
    summary="Current anonymous owner session",
)
def get_session(
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    project_count_sq = (
        select(func.count())
        .select_from(Project)
        .where(Project.owner_token_hash == owner_token_hash)
        .scalar_subquery()
    )
    provider_id_sq = (
        select(ProviderConfig.id)
        .where(
            ProviderConfig.scope == "system",
            ProviderConfig.kind == "llm",
            ProviderConfig.is_default.is_(True),
            ProviderConfig.enabled.is_(True),
        )
        .limit(1)
        .scalar_subquery()
    )
    row = session.execute(
        select(Project, project_count_sq, provider_id_sq).where(
            Project.owner_token_hash == owner_token_hash,
            Project.is_default.is_(True),
        )
    ).first()
    if row is None:
        default_project = ensure_owner_workspace(session, owner_token_hash, settings=settings)
        session.commit()
        project_count = int(
            session.scalar(
                select(func.count())
                .select_from(Project)
                .where(Project.owner_token_hash == owner_token_hash)
            )
            or 0
        )
        provider_ok = system_provider_configured(session, settings) is not None
    else:
        default_project, raw_count, provider_id = row
        project_count = int(raw_count or 0)
        provider_ok = has_system_llm_key(settings) and provider_id is not None
    return {
        "authenticated": True,
        "default_project_id": str(default_project.id),
        "project_count": project_count,
        "system_provider_ok": provider_ok,
        "features": features_payload(settings),
        "limits": limits_payload(),
    }
