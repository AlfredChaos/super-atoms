"""PostgreSQL transaction-scoped advisory locks for shared serialization.

Lock keys are namespaced 61-bit values:
- conversation loop (S1-02 message enqueue/edit/cancel/stop; S1-04 worker): namespace ``1``
- idempotency key (same owner + route + Idempotency-Key): namespace ``2``

Callers must always take the idempotency lock (when used) before the
conversation lock to keep a single global order and avoid deadlocks.
"""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

_NAMESPACE_CONVERSATION = 1 << 61
_NAMESPACE_IDEMPOTENCY = 2 << 61
_NAMESPACE_PROJECT = 3 << 61
_NAMESPACE_RUN_ADMISSION = 4 << 61
_HASH_MASK = (1 << 61) - 1


def _hash61(value: str) -> int:
    digest = hashlib.sha256(value.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & _HASH_MASK


def conversation_lock_key(conversation_id: uuid.UUID | str) -> int:
    return _NAMESPACE_CONVERSATION | _hash61(f"conversation:{conversation_id}")


def idempotency_lock_key(owner_token_hash: str, route: str, key: str) -> int:
    return _NAMESPACE_IDEMPOTENCY | _hash61(f"idempotency:{owner_token_hash}:{route}:{key}")


def project_lock_key(project_id: uuid.UUID | str) -> int:
    return _NAMESPACE_PROJECT | _hash61(f"project:{project_id}")


def _acquire(session: Session, key: int) -> None:
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def lock_conversation(session: Session, conversation_id: uuid.UUID | str) -> None:
    """Serialize queue/stop mutations for one conversation inside the transaction."""
    _acquire(session, conversation_lock_key(conversation_id))


def lock_idempotency(
    session: Session, owner_token_hash: str, route: str, key: str
) -> None:
    """Serialize concurrent requests sharing one Idempotency-Key."""
    _acquire(session, idempotency_lock_key(owner_token_hash, route, key))


def lock_project(session: Session, project_id: uuid.UUID | str) -> None:
    """Serialize one-time project agent healing without deadlocking row updates."""
    _acquire(session, project_lock_key(project_id))


def run_admission_lock_key() -> int:
    return _NAMESPACE_RUN_ADMISSION | _hash61("run_admission")


def lock_run_admission(session: Session) -> None:
    """Reserved for multi-replica DB-backed active-run admission (docs/engineering/limits.md)."""
    _acquire(session, run_admission_lock_key())
