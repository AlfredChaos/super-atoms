"""Preview-link, publish and unpublish endpoints (S1-06, docs/api/05)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404, parse_uuid
from app.api.schemas import (
    ErrorEnvelope,
    PreviewLinkDisabledOut,
    PreviewLinkOut,
    PreviewLinkRequest,
    PublishRequest,
    PublishStatusOut,
    UnpublishRequest,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.host import app_url
from app.domain.models import Version
from app.domain.publishing import (
    disable_preview_link,
    enable_preview_link,
    publish_project,
    publish_status,
    unpublish_project,
)
from app.domain.serialize import iso

router = APIRouter(tags=["publish"])

_UNAUTH_RESPONSES = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
}


def _get_project_version_or_404(
    session: Session, owner_token_hash: str, project_id: str, version_id: str
):
    project = get_project_or_404(session, owner_token_hash, project_id)
    parsed = parse_uuid(version_id)
    if parsed is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    version = session.scalar(
        select(Version).where(
            Version.id == parsed,
            Version.project_id == project.id,
            Version.deleted_at.is_(None),
        )
    )
    if version is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    return project, version


@router.post(
    "/api/projects/{project_id}/versions/{version_id}/preview-link",
    response_model=PreviewLinkOut,
    responses={**_UNAUTH_RESPONSES, 409: {"model": ErrorEnvelope},
               422: {"model": ErrorEnvelope}},
    summary="Create, re-enable or rotate a preview link for a verified version",
)
def create_preview_link(
    project_id: str,
    version_id: str,
    payload: PreviewLinkRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    _project, version = _get_project_version_or_404(
        session, owner_token_hash, project_id, version_id
    )
    try:
        version = enable_preview_link(
            session,
            version,
            rotate=bool(payload.rotate) if payload is not None else False,
            settings=settings,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise AppError(
            "conflict", "Preview slug collision, please retry", status_code=409
        ) from exc
    return {
        "version_id": str(version.id),
        "preview_slug": version.preview_slug,
        "preview_url": app_url(settings, f"pv-{version.preview_slug}"),
        "preview_enabled": bool(version.preview_enabled),
        "preview_expires_at": iso(version.preview_expires_at),
    }


@router.delete(
    "/api/projects/{project_id}/versions/{version_id}/preview-link",
    response_model=PreviewLinkDisabledOut,
    responses={**_UNAUTH_RESPONSES},
    summary="Disable the preview link for a version (idempotent)",
)
def delete_preview_link(
    project_id: str,
    version_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    _project, version = _get_project_version_or_404(
        session, owner_token_hash, project_id, version_id
    )
    try:
        version = disable_preview_link(session, version, settings=settings)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return {"version_id": str(version.id), "preview_enabled": False}


@router.get(
    "/api/projects/{project_id}/publish",
    response_model=PublishStatusOut,
    responses=_UNAUTH_RESPONSES,
    summary="Get publish status for a project",
)
def get_publish_status(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    return publish_status(session, project, get_settings())


@router.post(
    "/api/projects/{project_id}/publish",
    response_model=PublishStatusOut,
    responses={
        **_UNAUTH_RESPONSES,
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Publish or update the live app for a verified version",
)
def publish_project_endpoint(
    project_id: str,
    payload: PublishRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    project = get_project_or_404(session, owner_token_hash, project_id)
    data = payload or PublishRequest()
    try:
        result = publish_project(
            session,
            project,
            version_id=data.version_id,
            entry_route=data.entry_route,
            slug=data.slug,
            settings=settings,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise AppError(
            "slug_taken", "Project slug is already taken", status_code=409
        ) from exc
    return result


@router.post(
    "/api/projects/{project_id}/unpublish",
    response_model=PublishStatusOut,
    responses=_UNAUTH_RESPONSES,
    summary="Take the published app offline (idempotent)",
)
def unpublish_project_endpoint(
    project_id: str,
    payload: UnpublishRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        result = unpublish_project(
            session,
            project,
            slug=payload.slug if payload is not None else None,
            settings=settings,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    return result
