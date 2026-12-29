"""Asset, asset-job and mock AIGC endpoints (docs/api/06, 10)."""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Header, Query, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.assets import (
    asset_dict,
    asset_job_dict,
    cancel_active_asset_jobs,
    cancel_job,
    create_generation,
    create_uploaded_asset,
    delete_asset,
    get_asset_for_owner,
    get_asset_job_for_owner,
    list_asset_jobs,
    list_assets,
    max_asset_bytes,
    read_asset_content,
    read_asset_thumbnail,
    retry_asset,
    retry_job,
)
from app.domain.models import Project

router = APIRouter(tags=["assets"])

_ASSET_CONTENT_RESPONSES = {
    200: {
        "description": (
            "Asset bytes; Content-Type is the asset media_type "
            "(application/octet-stream fallback). Supports HEAD, "
            "If-None-Match (304) and Range (206/416)."
        ),
        "content": {"*/*": {"schema": {"type": "string", "format": "binary"}}},
        "headers": {
            "ETag": {
                "description": "Quoted SHA-256 of the asset bytes",
                "schema": {"type": "string"},
            },
            "Accept-Ranges": {
                "description": "bytes",
                "schema": {"type": "string"},
            },
            "Content-Length": {
                "description": "Byte length of the present response body",
                "schema": {"type": "string"},
            },
            "Content-Disposition": {
                "description": "attachment; filename=... when ?download=1",
                "schema": {"type": "string"},
            },
        },
    },
    206: {
        "description": "Partial content for a valid Range request (Content-Range set)",
        "content": {"*/*": {"schema": {"type": "string", "format": "binary"}}},
    },
    304: {"description": "Not modified (If-None-Match matches ETag)"},
    416: {
        "model": ErrorEnvelope,
        "description": "Range not satisfiable (range_not_satisfiable)",
    },
}

_ASSET_THUMBNAIL_RESPONSES = {
    200: {
        "description": "Thumbnail/poster bytes (WebP/JPEG/PNG; Content-Type = stored MIME)",
        "content": {"image/*": {"schema": {"type": "string", "format": "binary"}}},
        "headers": {
            "ETag": {
                "description": "Quoted SHA-256 of the thumbnail bytes",
                "schema": {"type": "string"},
            }
        },
    },
    304: {"description": "Not modified (If-None-Match matches ETag)"},
}


class GenerateAssetRequest(BaseModel):
    kind: Literal["image", "video"]
    prompt: str
    params: dict[str, Any] | None = None
    provider_config_id: str | None = None
    place_on_canvas: bool = True
    group_id: str | None = None


def _enqueue_asset_job(*, job_id: str) -> None:
    from app.worker.tasks import enqueue_asset_job

    enqueue_asset_job(job_id=job_id)


def _content_disposition(filename: str | None) -> str:
    safe = "".join(ch for ch in (filename or "asset") if ch.isalnum() or ch in "._- ").strip()
    safe = safe or "asset"
    return f'attachment; filename="{safe}"'


async def _read_upload_limited(upload: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise AppError(
                "file_too_large",
                f"File exceeds {limit} bytes",
                status_code=413,
                details={"max_bytes": limit},
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get(
    "/api/projects/{project_id}/assets",
    summary="List project assets (created_at DESC)",
)
def list_project_assets(
    project_id: str,
    kind: str | None = Query(default=None),
    source: str | None = Query(default=None),
    status: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = list_assets(
        session,
        project,
        kind=kind,
        source=source,
        status=status,
        include_archived=include_archived,
        limit=limit,
        cursor=cursor,
    )
    return {"items": [asset_dict(session, asset) for asset in items], "next_cursor": next_cursor}


@router.post(
    "/api/projects/{project_id}/assets",
    status_code=202,
    summary="Upload an asset (multipart), enqueue upload_process job",
)
async def upload_asset(
    project_id: str,
    file: UploadFile | None = File(default=None),
    place_on_canvas: bool = Form(default=True),
    group_id: str | None = Form(default=None),
    purpose: str = Form(default="canvas"),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    if file is None:
        raise AppError(
            "bad_request", "file is required", status_code=400, details={"field": "file"}
        )
    data = await _read_upload_limited(file, max_asset_bytes())
    try:
        asset, job = create_uploaded_asset(
            session,
            project,
            filename=file.filename,
            mime=file.content_type,
            data=data,
            place_on_canvas=bool(place_on_canvas),
            group_id=group_id,
            purpose=purpose,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    payload = {"asset": asset_dict(session, asset), "job_id": str(job.id)}
    _enqueue_asset_job(job_id=str(job.id))
    return payload


@router.post(
    "/api/projects/{project_id}/assets/generate",
    status_code=202,
    summary="Create an async AIGC asset job (mock media adapter in P0)",
)
def generate_asset(
    project_id: str,
    payload: GenerateAssetRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        asset, job = create_generation(
            session,
            project,
            owner_token_hash=owner_token_hash,
            kind=payload.kind,
            prompt=payload.prompt,
            params=payload.params,
            provider_config_id=payload.provider_config_id,
            place_on_canvas=bool(payload.place_on_canvas),
            group_id=payload.group_id,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    result = {"asset": asset_dict(session, asset), "job_id": str(job.id)}
    _enqueue_asset_job(job_id=str(job.id))
    return result


@router.get("/api/assets/{asset_id}", summary="Get one asset")
def get_asset(
    asset_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    asset = get_asset_for_owner(session, owner_token_hash, asset_id)
    return asset_dict(session, asset)


def _etag_for(data: bytes) -> str:
    return f'"{hashlib.sha256(data).hexdigest()}"'


def _parse_range(header: str, total: int) -> tuple[int, int] | None:
    """Return inclusive ``(start, end)`` or raise AppError 416."""
    if not header.startswith("bytes="):
        return None
    spec = header[len("bytes=") :].strip()
    if "," in spec or "-" not in spec or total <= 0:
        raise AppError(
            "range_not_satisfiable",
            "Requested range is not satisfiable",
            status_code=416,
            headers={"Content-Range": f"bytes */{total}"},
        )
    start_text, end_text = spec.split("-", 1)
    try:
        if start_text == "":
            suffix = int(end_text)
            if suffix <= 0:
                raise ValueError
            start = max(total - suffix, 0)
            end = total - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else total - 1
    except ValueError as exc:
        raise AppError(
            "range_not_satisfiable",
            "Requested range is not satisfiable",
            status_code=416,
            headers={"Content-Range": f"bytes */{total}"},
        ) from exc
    if start < 0 or start >= total or end < start:
        raise AppError(
            "range_not_satisfiable",
            "Requested range is not satisfiable",
            status_code=416,
            headers={"Content-Range": f"bytes */{total}"},
        )
    end = min(end, total - 1)
    return start, end


def _content_response(
    asset_id: str,
    *,
    head: bool,
    download: bool,
    range_header: str | None,
    if_none_match: str | None,
    owner_token_hash: str,
    session: Session,
) -> Response:
    asset = get_asset_for_owner(session, owner_token_hash, asset_id)
    data = read_asset_content(asset)
    etag = _etag_for(data)
    headers: dict[str, str] = {
        "ETag": etag,
        "Cache-Control": "private, max-age=3600",
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
    }
    if download:
        headers["Content-Disposition"] = _content_disposition(asset.original_filename)
    if if_none_match and (if_none_match.strip() == etag or if_none_match.strip() == "*"):
        return Response(status_code=304, headers=headers)
    media_type = asset.mime or "application/octet-stream"
    total = len(data)
    if range_header:
        span = _parse_range(range_header, total)
        if span is not None:
            start, end = span
            chunk = data[start : end + 1]
            headers["Content-Range"] = f"bytes {start}-{end}/{total}"
            headers["Content-Length"] = str(len(chunk))
            body = b"" if head else chunk
            return Response(
                content=body, status_code=206, media_type=media_type, headers=headers
            )
    headers["Content-Length"] = str(total)
    body = b"" if head else data
    return Response(content=body, status_code=200, media_type=media_type, headers=headers)


@router.get(
    "/api/assets/{asset_id}/content",
    response_class=Response,
    responses=_ASSET_CONTENT_RESPONSES,
    summary="Download asset content",
)
def get_asset_content(
    asset_id: str,
    download: bool = Query(default=False),
    range_header: str | None = Header(default=None, alias="Range"),
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> Response:
    return _content_response(
        asset_id,
        head=False,
        download=download,
        range_header=range_header,
        if_none_match=if_none_match,
        owner_token_hash=owner_token_hash,
        session=session,
    )


@router.head("/api/assets/{asset_id}/content", include_in_schema=False)
def head_asset_content(
    asset_id: str,
    download: bool = Query(default=False),
    range_header: str | None = Header(default=None, alias="Range"),
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> Response:
    return _content_response(
        asset_id,
        head=True,
        download=download,
        range_header=range_header,
        if_none_match=if_none_match,
        owner_token_hash=owner_token_hash,
        session=session,
    )


@router.get(
    "/api/assets/{asset_id}/thumbnail",
    response_class=Response,
    responses=_ASSET_THUMBNAIL_RESPONSES,
    summary="Get asset thumbnail/poster",
)
def get_asset_thumbnail(
    asset_id: str,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> Response:
    asset = get_asset_for_owner(session, owner_token_hash, asset_id)
    data, mime = read_asset_thumbnail(asset)
    etag = _etag_for(data)
    headers: dict[str, str] = {
        "ETag": etag,
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    if if_none_match and (if_none_match.strip() == etag or if_none_match.strip() == "*"):
        return Response(status_code=304, headers=headers)
    return Response(content=data, status_code=200, media_type=mime, headers=headers)


@router.post(
    "/api/assets/{asset_id}/retry",
    status_code=202,
    summary="Retry the latest failed/cancelled job for an asset",
)
def retry_asset_endpoint(
    asset_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    asset = get_asset_for_owner(session, owner_token_hash, asset_id)
    try:
        asset, job = retry_asset(session, asset)
        session.commit()
    except AppError:
        session.rollback()
        raise
    payload = {"asset": asset_dict(session, asset), "job_id": str(job.id)}
    _enqueue_asset_job(job_id=str(job.id))
    return payload


@router.post(
    "/api/assets/{asset_id}/cancel",
    status_code=202,
    summary="Cancel the active job for an asset (idempotent)",
)
def cancel_asset_endpoint(
    asset_id: str,
    response: Response,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    asset = get_asset_for_owner(session, owner_token_hash, asset_id)
    try:
        job = cancel_active_asset_jobs(session, asset)
        session.commit()
    except AppError:
        session.rollback()
        raise
    if job is None:
        response.status_code = 200
    return {"asset": asset_dict(session, asset)}


@router.delete(
    "/api/assets/{asset_id}",
    summary="Archive referenced asset or delete unreferenced asset",
)
def delete_asset_endpoint(
    asset_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    asset = get_asset_for_owner(session, owner_token_hash, asset_id)
    project = session.get(Project, asset.project_id)
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    try:
        status = delete_asset(session, project, asset)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return {"id": asset_id, "status": status}


@router.get(
    "/api/projects/{project_id}/asset-jobs",
    summary="List project asset jobs (created_at DESC)",
)
def list_project_asset_jobs(
    project_id: str,
    asset_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = list_asset_jobs(
        session, project, asset_id=asset_id, status=status, limit=limit, cursor=cursor
    )
    return {"items": [asset_job_dict(job) for job in items], "next_cursor": next_cursor}


@router.get("/api/asset-jobs/{job_id}", summary="Get one asset job")
def get_asset_job(
    job_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    job = get_asset_job_for_owner(session, owner_token_hash, job_id)
    return asset_job_dict(job)


@router.post(
    "/api/asset-jobs/{job_id}/retry",
    status_code=202,
    summary="Retry a failed/cancelled asset job as a new job",
)
def retry_asset_job_endpoint(
    job_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    job = get_asset_job_for_owner(session, owner_token_hash, job_id)
    try:
        new_job, asset = retry_job(session, job)
        session.commit()
    except AppError:
        session.rollback()
        raise
    payload = {"job": asset_job_dict(new_job), "asset": asset_dict(session, asset)}
    _enqueue_asset_job(job_id=str(new_job.id))
    return payload


@router.post(
    "/api/asset-jobs/{job_id}/cancel",
    status_code=200,
    summary="Cancel a queued/running asset job",
)
def cancel_asset_job_endpoint(
    job_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    job = get_asset_job_for_owner(session, owner_token_hash, job_id)
    try:
        job = cancel_job(session, job)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return asset_job_dict(job)
