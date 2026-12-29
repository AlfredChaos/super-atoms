"""Webhook endpoint management and public inbound receiver (docs/api/07 §4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.api.schemas_always_on import (
    WebhookCreateRequest,
    WebhookDeleteResponse,
    WebhookInboundResponse,
    WebhookListResponse,
    WebhookOut,
    WebhookPatchRequest,
    WebhookSecretResponse,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.webhooks import (
    MAX_WEBHOOK_BODY_BYTES,
    create_webhook,
    delete_webhook,
    get_webhook_or_404,
    list_webhooks,
    receive_webhook,
    rotate_webhook_secret,
    update_webhook,
    webhook_dict,
)

router = APIRouter(tags=["webhooks"])


def _enqueue_process_inbox(*, inbox_event_id: str) -> None:
    from app.worker.tasks import enqueue_process_inbox

    enqueue_process_inbox(inbox_event_id=inbox_event_id)


@router.get(
    "/api/projects/{project_id}/webhooks",
    response_model=WebhookListResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="List project webhook endpoints (secrets never returned)",
)
def get_project_webhooks(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items = list_webhooks(session, project.id)
    return {"items": [webhook_dict(item) for item in items]}


@router.post(
    "/api/projects/{project_id}/webhooks",
    response_model=WebhookSecretResponse,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create a webhook endpoint (secret shown once)",
)
def post_project_webhook(
    project_id: str,
    payload: WebhookCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    endpoint, secret = create_webhook(
        session, project, label=payload.label, enabled=payload.enabled
    )
    session.commit()
    return {"webhook": webhook_dict(endpoint), "secret": secret}


@router.patch(
    "/api/webhooks/{webhook_id}",
    response_model=WebhookOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update webhook label/enabled",
)
def patch_webhook(
    webhook_id: str,
    payload: WebhookPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    endpoint = get_webhook_or_404(session, owner_token_hash, webhook_id)
    fields = payload.model_fields_set
    update_webhook(
        session,
        endpoint,
        label_set="label" in fields,
        label=payload.label,
        enabled_set="enabled" in fields,
        enabled=payload.enabled,
    )
    session.commit()
    return webhook_dict(endpoint)


@router.post(
    "/api/webhooks/{webhook_id}/rotate-secret",
    response_model=WebhookSecretResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Rotate webhook signing secret (new secret shown once)",
)
def rotate_webhook(
    webhook_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    endpoint = get_webhook_or_404(session, owner_token_hash, webhook_id)
    secret = rotate_webhook_secret(session, endpoint)
    session.commit()
    return {"webhook": webhook_dict(endpoint), "secret": secret}


@router.delete(
    "/api/webhooks/{webhook_id}",
    response_model=WebhookDeleteResponse,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Delete a webhook endpoint",
)
def delete_webhook_endpoint(
    webhook_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    endpoint = get_webhook_or_404(session, owner_token_hash, webhook_id)
    deleted_id = delete_webhook(session, endpoint)
    session.commit()
    return {"deleted": True, "id": deleted_id}


def _payload_too_large() -> AppError:
    return AppError(
        "payload_too_large",
        f"Webhook body exceeds {MAX_WEBHOOK_BODY_BYTES} bytes",
        status_code=413,
        details={"max_bytes": MAX_WEBHOOK_BODY_BYTES},
    )


async def _read_limited_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            declared_bytes = int(declared)
        except ValueError:
            declared_bytes = 0
        if declared_bytes > MAX_WEBHOOK_BODY_BYTES:
            raise _payload_too_large()
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_WEBHOOK_BODY_BYTES:
            raise _payload_too_large()
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/api/webhooks/{webhook_id}",
    response_model=WebhookInboundResponse,
    responses={
        202: {
            "model": WebhookInboundResponse,
            "description": "Accepted: new inbox event queued (duplicate=false)",
        },
        400: {"model": ErrorEnvelope},
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        415: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Inbound webhook (public, HMAC + timestamp + idempotency)",
)
async def inbound_webhook(
    webhook_id: str,
    request: Request,
    response: Response,
    session: Session = Depends(get_db),
) -> dict:
    raw_body = await _read_limited_body(request)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise AppError(
            "unsupported_media_type",
            "Content-Type must be application/json",
            status_code=415,
        )
    endpoint = get_webhook_or_404_public(session, webhook_id)
    outcome = receive_webhook(
        session,
        endpoint,
        raw_body=raw_body,
        timestamp_header=request.headers.get("x-super-atoms-timestamp"),
        signature_header=request.headers.get("x-super-atoms-signature"),
        idempotency_key=request.headers.get("x-idempotency-key"),
    )
    session.commit()
    response.status_code = 200 if outcome.duplicate else 202
    if not outcome.duplicate:
        _enqueue_process_inbox(inbox_event_id=str(outcome.event.id))
    return {"event_id": str(outcome.event.id), "duplicate": outcome.duplicate}


def get_webhook_or_404_public(session: Session, webhook_id: str):
    from app.domain.ids import parse_uuid
    from app.domain.models import WebhookEndpoint

    parsed = parse_uuid(webhook_id)
    if parsed is None:
        raise AppError("webhook_not_found", "Webhook endpoint not found", status_code=404)
    endpoint = session.get(WebhookEndpoint, parsed)
    if endpoint is None:
        raise AppError("webhook_not_found", "Webhook endpoint not found", status_code=404)
    return endpoint
