"""Version list/tree/detail, file, diff and restore endpoints (S1-09, docs/api/05)."""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_conversation_or_404,
    get_owner_token_hash,
    get_project_or_404,
    parse_uuid,
)
from app.api.schemas import (
    EditVersionFileRequest,
    ErrorEnvelope,
    RestoreVersionRequest,
    VersionDetailOut,
    VersionDiffOut,
    VersionEditResponse,
    VersionFileOut,
    VersionFilesOut,
    VersionListOut,
    VersionTreeOut,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.idempotency import (
    IdempotencyRequest,
    find_replayed_response,
    request_fingerprint,
    save_idempotent_response,
    validate_idempotency_key,
)
from app.domain.models import Project, Version
from app.domain.versions import (
    create_manual_edit_version,
    list_versions,
    restore_version,
    validate_manual_edit_content,
    validate_manual_edit_path,
    version_detail,
    version_diff,
    version_file_content,
    version_files_payload,
    version_summary,
    version_tree,
)

router = APIRouter(tags=["versions"])

_UNAUTH_RESPONSES = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
}


def _get_version_for_owner(
    session: Session, owner_token_hash: str, version_id: str
) -> Version:
    parsed = parse_uuid(version_id)
    if parsed is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    version = session.scalar(
        select(Version)
        .join(Project, Project.id == Version.project_id)
        .where(
            Version.id == parsed,
            Project.owner_token_hash == owner_token_hash,
            Version.deleted_at.is_(None),
        )
    )
    if version is None:
        raise AppError("version_not_found", "Version not found", status_code=404)
    return version


def _get_project_version_or_404(
    session: Session, project: Project, version_id: str
) -> Version:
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
    return version


@router.get(
    "/api/projects/{project_id}/versions",
    response_model=VersionListOut,
    responses=_UNAUTH_RESPONSES,
    summary="List project versions (number DESC, cursor paginated)",
)
def get_project_versions(
    project_id: str,
    status: str | None = Query(default=None),
    branch: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    versions, next_cursor = list_versions(
        session,
        project,
        status=status,
        branch=branch,
        limit=limit,
        cursor=cursor,
    )
    return {
        "items": [version_summary(version) for version in versions],
        "next_cursor": next_cursor,
    }


@router.get(
    "/api/projects/{project_id}/versions/tree",
    response_model=VersionTreeOut,
    responses=_UNAUTH_RESPONSES,
    summary="Logical version tree for a project",
)
def get_project_version_tree(
    project_id: str,
    branch: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    return version_tree(session, project, branch=branch)


@router.get(
    "/api/versions/{version_id}",
    response_model=VersionDetailOut,
    responses=_UNAUTH_RESPONSES,
    summary="Get version detail (summary + files/build/eval/restore fields)",
)
def get_version(
    version_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    version = _get_version_for_owner(session, owner_token_hash, version_id)
    return version_detail(session, version)


@router.get(
    "/api/versions/{version_id}/files",
    response_model=VersionFilesOut,
    responses=_UNAUTH_RESPONSES,
    summary="List the text source files snapshot of a version",
)
def get_version_files(
    version_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    version = _get_version_for_owner(session, owner_token_hash, version_id)
    return version_files_payload(version)


@router.get(
    "/api/versions/{version_id}/files/{path:path}",
    response_model=VersionFileOut,
    responses={**_UNAUTH_RESPONSES, 415: {"model": ErrorEnvelope}},
    summary="Read one text source file from a version",
)
def get_version_file(
    version_id: str,
    path: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    version = _get_version_for_owner(session, owner_token_hash, version_id)
    return version_file_content(version, path)


def _enqueue_manual_edit_version(version_id: str) -> None:
    from app.worker.tasks import enqueue_build_version

    enqueue_build_version(version_id=version_id)


@router.put(
    "/api/versions/{version_id}/files/{path:path}",
    response_model=VersionEditResponse,
    status_code=201,
    responses={
        **_UNAUTH_RESPONSES,
        409: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Save an edited source file as a new draft version and enqueue build+verify",
)
def put_version_file(
    version_id: str,
    path: str,
    payload: EditVersionFileRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    version = _get_version_for_owner(session, owner_token_hash, version_id)
    validate_manual_edit_path(version, path)
    content, encoded = validate_manual_edit_content(payload.content)
    project = session.get(Project, version.project_id)
    if project is None:
        raise AppError("version_not_found", "Version not found", status_code=404)

    key = validate_idempotency_key(idempotency_key)
    idempotency: IdempotencyRequest | None = None
    if key is not None:
        idempotency = IdempotencyRequest(
            owner_token_hash=owner_token_hash,
            route=f"PUT /api/versions/{version.id}/files/{path}",
            key=key,
            request_hash=request_fingerprint(
                {
                    "version_id": str(version.id),
                    "path": path,
                    "content_sha256": hashlib.sha256(encoded).hexdigest(),
                }
            ),
        )
        replayed = find_replayed_response(session, idempotency)
        if replayed is not None:
            return replayed[1]

    try:
        edited = create_manual_edit_version(
            session,
            project=project,
            source_version=version,
            path=path,
            content=content,
        )
        detail = version_detail(session, edited)
        response_body = {"version": detail, "build": None}
        if idempotency is not None:
            save_idempotent_response(
                session,
                idempotency,
                status_code=201,
                response_body=response_body,
            )
        session.commit()
    except AppError:
        session.rollback()
        raise
    _enqueue_manual_edit_version(str(edited.id))
    return response_body


@router.get(
    "/api/versions/{version_id}/diff",
    response_model=VersionDiffOut,
    responses=_UNAUTH_RESPONSES,
    summary="Unified diff of a version against its parent or another version",
)
def get_version_diff(
    version_id: str,
    against: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    version = _get_version_for_owner(session, owner_token_hash, version_id)
    return version_diff(session, version, against=against)


@router.post(
    "/api/projects/{project_id}/versions/{version_id}/restore",
    response_model=VersionDetailOut,
    status_code=201,
    responses={
        **_UNAUTH_RESPONSES,
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Restore a verified version as a new version (never auto-publishes)",
)
def restore_version_endpoint(
    project_id: str,
    version_id: str,
    payload: RestoreVersionRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    version = _get_project_version_or_404(session, project, version_id)
    raw_conversation_id = (
        payload.conversation_id if isinstance(payload.conversation_id, str) else ""
    )
    if not raw_conversation_id.strip():
        raise AppError(
            "validation_error",
            "conversation_id must not be empty",
            status_code=422,
            details={"field": "conversation_id"},
        )
    conversation = get_conversation_or_404(
        session, owner_token_hash, raw_conversation_id.strip()
    )
    if conversation.project_id != project.id:
        raise AppError(
            "conversation_not_found", "Conversation not found", status_code=404
        )

    idempotency: IdempotencyRequest | None = None
    key = validate_idempotency_key(idempotency_key)
    if key is not None:
        idempotency = IdempotencyRequest(
            owner_token_hash=owner_token_hash,
            route=f"POST /api/projects/{project.id}/versions/{version.id}/restore",
            key=key,
            request_hash=request_fingerprint(
                {
                    "conversation_id": str(conversation.id),
                    "version_id": str(version.id),
                }
            ),
        )
        replayed = find_replayed_response(session, idempotency)
        if replayed is not None:
            return replayed[1]

    try:
        restored = restore_version(
            session,
            project=project,
            version=version,
            conversation=conversation,
        )
        detail = version_detail(session, restored)
        if idempotency is not None:
            save_idempotent_response(
                session,
                idempotency,
                status_code=201,
                response_body=detail,
            )
        session.commit()
    except AppError:
        session.rollback()
        raise
    return detail
