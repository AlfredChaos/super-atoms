"""Idempotency-Key hashing and validation (docs/api/12)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.locks import lock_idempotency
from app.domain.models import IdempotencyKey

IDEMPOTENCY_TTL_HOURS = 24
MAX_IDEMPOTENCY_KEY_LENGTH = 128


@dataclass(frozen=True)
class IdempotencyRequest:
    owner_token_hash: str
    route: str
    key: str
    request_hash: str


def validate_idempotency_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    key = raw.strip()
    if not key:
        return None
    if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise AppError(
            "validation_error",
            f"Idempotency-Key must be at most {MAX_IDEMPOTENCY_KEY_LENGTH} characters",
            status_code=422,
            details={"field": "Idempotency-Key"},
        )
    return key


def request_fingerprint(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_fresh(created_at: datetime, now: datetime) -> bool:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return created_at > now - timedelta(hours=IDEMPOTENCY_TTL_HOURS)


def ensure_idempotency_match(
    existing: IdempotencyKey, idempotency: IdempotencyRequest
) -> None:
    """Reject reusing one key for a different payload within the TTL."""
    if existing.request_hash and existing.request_hash != idempotency.request_hash:
        raise AppError(
            "idempotency_key_conflict",
            "Idempotency-Key was already used with a different request payload",
            status_code=409,
        )


def find_replayed_response(
    session: Session, idempotency: IdempotencyRequest
) -> tuple[int, dict[str, Any]] | None:
    """Serialize on the key and return the first stored response within TTL."""
    lock_idempotency(
        session,
        idempotency.owner_token_hash,
        idempotency.route,
        idempotency.key,
    )
    existing = session.scalar(
        select(IdempotencyKey)
        .where(
            IdempotencyKey.owner_token_hash == idempotency.owner_token_hash,
            IdempotencyKey.route == idempotency.route,
            IdempotencyKey.key == idempotency.key,
        )
        .with_for_update()
    )
    if existing is not None and is_fresh(existing.created_at, datetime.now(UTC)):
        ensure_idempotency_match(existing, idempotency)
        body = (
            dict(existing.response_body)
            if isinstance(existing.response_body, dict)
            else {}
        )
        return int(existing.status_code), body
    return None


def save_idempotent_response(
    session: Session,
    idempotency: IdempotencyRequest,
    *,
    status_code: int,
    response_body: dict[str, Any],
) -> None:
    """Persist (or refresh a stale) idempotent response inside the transaction."""
    now = datetime.now(UTC)
    existing = session.scalar(
        select(IdempotencyKey)
        .where(
            IdempotencyKey.owner_token_hash == idempotency.owner_token_hash,
            IdempotencyKey.route == idempotency.route,
            IdempotencyKey.key == idempotency.key,
        )
        .with_for_update()
    )
    if existing is not None:
        existing.request_hash = idempotency.request_hash
        existing.status_code = status_code
        existing.response_body = response_body
        existing.created_at = now
    else:
        session.add(
            IdempotencyKey(
                owner_token_hash=idempotency.owner_token_hash,
                route=idempotency.route,
                key=idempotency.key,
                request_hash=idempotency.request_hash,
                status_code=status_code,
                response_body=response_body,
                created_at=now,
            )
        )
    session.flush()
