"""Skill catalog, snapshot installation and owner skill library APIs (docs/api/04)."""

from __future__ import annotations

import base64
import json

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash
from app.api.schemas import ErrorEnvelope
from app.api.schemas_skills import (
    OwnerSkillDeleteResponse,
    OwnerSkillListResponse,
    OwnerSkillOut,
    SkillCatalogItemDetailOut,
    SkillCatalogListResponse,
    SkillFileContentOut,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.models import SkillCatalog
from app.domain.skills import (
    default_skill_fetcher,
    delete_owner_skill,
    get_catalog_detail,
    get_owner_skill_file,
    get_owner_skill_or_404,
    install_catalog_skill,
    list_catalog_items,
    list_owner_skills,
    owner_skill_dict,
    seed_skill_catalog,
)

router = APIRouter(tags=["skills"])


def get_skill_fetcher():
    """Fetch a remote skill snapshot; overridable in tests to avoid network."""
    return default_skill_fetcher


def _encode_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        payload = json.loads(raw)
        offset = int(payload["offset"])
        if offset < 0:
            raise ValueError
        return offset
    except Exception as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc


@router.get(
    "/api/skills/catalog",
    response_model=SkillCatalogListResponse,
    responses={401: {"model": ErrorEnvelope}, 422: {"model": ErrorEnvelope}},
    summary="List skill catalog entries (built-in + community GitHub links)",
)
def list_skill_catalog(
    category: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    bounded_limit = min(max(limit, 1), 200)
    offset = _decode_cursor(cursor)
    items, has_more = list_catalog_items(
        session,
        owner_token_hash,
        category=category,
        q=q,
        limit=bounded_limit,
        offset=offset,
    )
    session.commit()
    return {
        "items": items,
        "next_cursor": _encode_cursor(offset + bounded_limit) if has_more else None,
    }


@router.get(
    "/api/skills/catalog/{skill_id}",
    response_model=SkillCatalogItemDetailOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get a catalog entry with installed-file metadata preview",
)
def get_skill_catalog_item(
    skill_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    detail = get_catalog_detail(session, owner_token_hash, skill_id)
    session.commit()
    return detail


@router.post(
    "/api/skills/catalog/{skill_id}/install",
    status_code=201,
    responses={
        200: {"description": "Already installed (idempotent)"},
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
        502: {"model": ErrorEnvelope},
    },
    summary="Install a skill snapshot from its source into the owner library",
)
def install_skill(
    skill_id: str,
    response: Response,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    fetcher=Depends(get_skill_fetcher),
) -> dict:
    seed_skill_catalog(session)
    catalog = session.get(SkillCatalog, skill_id)
    if catalog is None:
        raise AppError("skill_not_found", "Skill not found", status_code=404)
    owner_skill, already_installed = install_catalog_skill(
        session, owner_token_hash, catalog, fetcher=fetcher
    )
    session.commit()
    payload = owner_skill_dict(session, owner_skill)
    payload["already_installed"] = already_installed
    if already_installed:
        response.status_code = 200
    return payload


@router.get(
    "/api/skills/installed",
    response_model=OwnerSkillListResponse,
    responses={401: {"model": ErrorEnvelope}},
    summary="List the current owner's installed skills",
)
def list_installed_skills(
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    return {"items": list_owner_skills(session, owner_token_hash)}


@router.get(
    "/api/skills/installed/{owner_skill_id}",
    response_model=OwnerSkillOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get an installed skill snapshot (optional file content)",
)
def get_installed_skill(
    owner_skill_id: str,
    include_content: bool = Query(default=False),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    owner_skill = get_owner_skill_or_404(session, owner_token_hash, owner_skill_id)
    return owner_skill_dict(session, owner_skill, include_content=include_content)


@router.get(
    "/api/skills/installed/{owner_skill_id}/files/{path:path}",
    response_model=SkillFileContentOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Read one snapshot text file by path",
)
def get_installed_skill_file(
    owner_skill_id: str,
    path: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    owner_skill = get_owner_skill_or_404(session, owner_token_hash, owner_skill_id)
    return get_owner_skill_file(session, owner_skill, path)


@router.delete(
    "/api/skills/installed/{owner_skill_id}",
    response_model=OwnerSkillDeleteResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Uninstall a skill, cascading bindings and reporting affected agents",
)
def delete_installed_skill(
    owner_skill_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    result = delete_owner_skill(session, owner_token_hash, owner_skill_id)
    session.commit()
    return result
