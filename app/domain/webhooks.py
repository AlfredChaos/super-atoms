
"""Webhook endpoint CRUD and inbound HMAC verification (docs/api/07 §4).

Signing secrets are never stored in plaintext: each endpoint stores a random
rotation nonce (``signing_secret_ref = v1:<nonce>``) and the server derives the
``whsec_`` secret with HMAC-SHA256 from a server master key. ``token_hash``
stores SHA-256(secret) for uniqueness/audit. Inbound requests are verified with
a constant-time comparison, limited to 64 KB, timestamp window ±300s, and
deduplicated by idempotency key (or raw body hash + timestamp bucket).
Webhook content is untrusted data.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domain.ids import parse_uuid
from app.domain.inbox import ensure_inbox_created_event
from app.domain.locks import lock_project
from app.domain.models import InboxEvent, Project, WebhookEndpoint
from app.domain.serialize import iso

MAX_WEBHOOK_LABEL = 120
MAX_WEBHOOK_BODY_BYTES = 64 * 1024
WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS = 300
MAX_WEBHOOK_TIMESTAMP_LENGTH = 20
MAX_IDEMPOTENCY_KEY_LENGTH = 128
WEBHOOK_TEXT_LIMIT = 4000


def _now_utf(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def _master_key(settings: Settings | None = None) -> bytes:
    active = settings or get_settings()
    configured = active.webhook_secret_key
    if configured is not None:
        raw = configured.get_secret_value()
        if raw:
            return raw.encode("utf-8")
    # Derive a process/DB-consistent fallback from the deployment DATABASE_URL.
    return hashlib.sha256(
        ("super-atoms:webhook-master:" + active.database_url).encode("utf-8")
    ).digest()


def derive_signing_secret(endpoint_id: uuid.UUID | str, nonce: str) -> str:
    digest = hmac.new(
        _master_key(),
        f"webhook-secret:{endpoint_id}:{nonce}".encode(),
        hashlib.sha256,
    ).digest()
    encoded = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return f"whsec_{encoded}"


def _secret_for_endpoint(endpoint: WebhookEndpoint) -> str:
    ref = endpoint.signing_secret_ref or ""
    nonce = ref.split(":", 1)[1] if ref.startswith("v1:") else ref
    return derive_signing_secret(endpoint.id, nonce)


def _token_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def webhook_dict(endpoint: WebhookEndpoint, settings: Settings | None = None) -> dict[str, Any]:
    active = settings or get_settings()
    base = (active.public_base_url or "").rstrip("/")
    return {
        "id": str(endpoint.id),
        "project_id": str(endpoint.project_id),
        "label": endpoint.label,
        "enabled": bool(endpoint.enabled),
        "url": f"{base}/api/webhooks/{endpoint.id}",
        "created_at": iso(endpoint.created_at),
        "last_received_at": iso(endpoint.last_received_at),
    }


def _validate_label(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AppError(
            "validation_error",
            "label must not be empty",
            status_code=422,
            details={"field": "label"},
        )
    label = raw.strip()
    if len(label) > MAX_WEBHOOK_LABEL:
        raise AppError(
            "validation_error",
            f"label must be at most {MAX_WEBHOOK_LABEL} characters",
            status_code=422,
            details={"field": "label"},
        )
    return label


def list_webhooks(session: Session, project_id: uuid.UUID) -> list[WebhookEndpoint]:
    return list(
        session.scalars(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.project_id == project_id)
            .order_by(WebhookEndpoint.created_at.desc(), WebhookEndpoint.id.desc())
        ).all()
    )


def get_webhook_or_404(
    session: Session, owner_token_hash: str, webhook_id: str
) -> WebhookEndpoint:
    parsed = parse_uuid(webhook_id)
    if parsed is None:
        raise AppError("webhook_not_found", "Webhook endpoint not found", status_code=404)
    endpoint = session.scalar(
        select(WebhookEndpoint)
        .join(Project, Project.id == WebhookEndpoint.project_id)
        .where(WebhookEndpoint.id == parsed, Project.owner_token_hash == owner_token_hash)
    )
    if endpoint is None:
        raise AppError("webhook_not_found", "Webhook endpoint not found", status_code=404)
    return endpoint


def create_webhook(
    session: Session,
    project: Project,
    *,
    label: str,
    enabled: bool = True,
) -> tuple[WebhookEndpoint, str]:
    clean_label = _validate_label(label)
    endpoint_id = uuid.uuid4()
    nonce = secrets.token_urlsafe(18)
    secret = derive_signing_secret(endpoint_id, nonce)
    now = datetime.now(UTC)
    endpoint = WebhookEndpoint(
        id=endpoint_id,
        project_id=project.id,
        label=clean_label,
        token_hash=_token_hash(secret),
        signing_secret_ref=f"v1:{nonce}",
        enabled=bool(enabled),
        created_at=now,
        updated_at=now,
    )
    session.add(endpoint)
    session.flush()
    return endpoint, secret


def update_webhook(
    session: Session,
    endpoint: WebhookEndpoint,
    *,
    label_set: bool = False,
    label: Any = None,
    enabled_set: bool = False,
    enabled: Any = None,
) -> WebhookEndpoint:
    changed = False
    if label_set:
        endpoint.label = _validate_label(label)
        changed = True
    if enabled_set:
        if not isinstance(enabled, bool):
            raise AppError(
                "validation_error",
                "enabled must be a boolean",
                status_code=422,
                details={"field": "enabled"},
            )
        endpoint.enabled = enabled
        changed = True
    if changed:
        endpoint.updated_at = datetime.now(UTC)
        session.flush()
    return endpoint


def rotate_webhook_secret(session: Session, endpoint: WebhookEndpoint) -> str:
    nonce = secrets.token_urlsafe(18)
    secret = derive_signing_secret(endpoint.id, nonce)
    endpoint.signing_secret_ref = f"v1:{nonce}"
    endpoint.token_hash = _token_hash(secret)
    endpoint.updated_at = datetime.now(UTC)
    session.flush()
    return secret


def delete_webhook(session: Session, endpoint: WebhookEndpoint) -> str:
    endpoint_id = str(endpoint.id)
    session.delete(endpoint)
    session.flush()
    return endpoint_id


def verify_signature(secret: str, timestamp: str, raw_body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("utf-8") + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def sign_payload(secret: str, timestamp: str, raw_body: bytes) -> str:
    """Helper exposed for tests/clients: compute the documented signature header."""
    return "sha256=" + hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("utf-8") + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()


@dataclass
class InboundOutcome:
    event: InboxEvent
    duplicate: bool


def _parse_json_body(raw_body: bytes) -> Any:
    try:
        text = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError("bad_request", "Invalid UTF-8 body", status_code=400) from exc
    try:
        return json.loads(text)
    except ValueError as exc:
        raise AppError("bad_request", "Invalid JSON body", status_code=400) from exc


def _extract_text(parsed: Any) -> str:
    if isinstance(parsed, str):
        return parsed[:WEBHOOK_TEXT_LIMIT]
    if isinstance(parsed, dict):
        for key in ("text", "message", "title", "summary"):
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:WEBHOOK_TEXT_LIMIT]
    dumped = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
    return dumped[:WEBHOOK_TEXT_LIMIT]


def receive_webhook(
    session: Session,
    endpoint: WebhookEndpoint,
    *,
    raw_body: bytes,
    timestamp_header: str | None,
    signature_header: str | None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> InboundOutcome:
    if not endpoint.enabled:
        raise AppError("forbidden", "Webhook endpoint is disabled", status_code=403)

    current = _now_utf(now)
    if not timestamp_header or not timestamp_header.strip():
        raise AppError(
            "webhook_timestamp_invalid",
            "Missing webhook timestamp",
            status_code=401,
        )
    raw_timestamp = timestamp_header.strip()
    if (
        not raw_timestamp.isascii()
        or not raw_timestamp.isdigit()
        or len(raw_timestamp) > MAX_WEBHOOK_TIMESTAMP_LENGTH
    ):
        raise AppError(
            "webhook_timestamp_invalid",
            "Invalid webhook timestamp",
            status_code=401,
        )
    try:
        timestamp_seconds = int(raw_timestamp)
    except (TypeError, ValueError):
        raise AppError(
            "webhook_timestamp_invalid",
            "Invalid webhook timestamp",
            status_code=401,
        ) from None
    if abs(int(current.timestamp()) - timestamp_seconds) > WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS:
        raise AppError(
            "webhook_timestamp_invalid",
            "Webhook timestamp outside the ±300s window",
            status_code=401,
        )

    secret = _secret_for_endpoint(endpoint)
    if not verify_signature(secret, raw_timestamp, raw_body, signature_header):
        raise AppError(
            "webhook_signature_invalid",
            "Webhook signature does not match",
            status_code=401,
        )

    parsed = _parse_json_body(raw_body)

    normal_key: str | None = None
    if idempotency_key is not None and idempotency_key.strip():
        normal_key = idempotency_key.strip()
        if len(normal_key) > MAX_IDEMPOTENCY_KEY_LENGTH:
            raise AppError(
                "validation_error",
                f"X-Idempotency-Key must be at most {MAX_IDEMPOTENCY_KEY_LENGTH} characters",
                status_code=422,
                details={"field": "X-Idempotency-Key"},
            )
    if normal_key is not None:
        dedupe_key = f"webhook:{endpoint.id}:{normal_key}"
    else:
        body_hash = hashlib.sha256(raw_body).hexdigest()
        bucket = int(timestamp_seconds) // WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS
        dedupe_key = f"webhook:{endpoint.id}:{body_hash}:{bucket}"

    lock_project(session, endpoint.project_id)
    existing = session.scalar(
        select(InboxEvent).where(
            InboxEvent.project_id == endpoint.project_id,
            InboxEvent.dedupe_key == dedupe_key,
        )
    )
    if existing is not None:
        return InboundOutcome(event=existing, duplicate=True)

    payload = {
        "webhook_id": str(endpoint.id),
        "label": endpoint.label,
        "untrusted": True,
        "body": parsed,
    }
    event = InboxEvent(
        project_id=endpoint.project_id,
        source="webhook",
        source_id=str(endpoint.id),
        external_id=normal_key,
        dedupe_key=dedupe_key,
        text=_extract_text(parsed),
        payload=payload,
        thread_key=None,
        status="received",
    )
    session.add(event)
    endpoint.last_received_at = current
    endpoint.updated_at = current
    session.flush()
    ensure_inbox_created_event(session, event)
    return InboundOutcome(event=event, duplicate=False)
