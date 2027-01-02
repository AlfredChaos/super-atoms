"""PostgreSQL transaction-scoped advisory locks for shared serialization.

Lock keys are namespaced 61-bit values:
- conversation loop (S1-02 message enqueue/edit/cancel/stop; S1-04 worker): namespace ``1``
- idempotency key (same owner + route + Idempotency-Key): namespace ``2``
- project serialization (agent healing, canvas/version creation, quota writes): namespace ``3``
- quota owner serialization (CAP-10a): namespace ``0`` (namespace ``4`` stays reserved)

Global advisory order (never invert): idempotency -> conversation -> project ->
quota owner. On paths that wait for the owner advisory, no row lock and no
owner-FK child write/FK check (projects, idempotency_keys, tickets, ...) may
happen first; ``owners`` row locks also take the owner advisory before
``owners FOR UPDATE`` (create_project/set_default_project use the advisory
without locking the ``owners`` row). Row locks then follow the consistent
conversation -> version -> project order, then project children
(canvas_items/assets) only after the project row. Asset child writers
(upload/generate/use_asset/delete/retry/cancel and message attachment
enqueue/edit) take the project advisory before asset/message row locks, FK
checks and events; GC runs one short transaction per project and
set_default_project locks its two projects rows by Project.id ASC. Home
message resolution reads an existing main conversation without taking the
project advisory; only main-conversation creation takes the project advisory,
and a creation race rolls back the read-only advisory (or raises for the
route to retry) before enqueue acquires conversation -> project. See
docs/engineering/limits.md §9.
"""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

_NAMESPACE_CONVERSATION = 1 << 61
_NAMESPACE_IDEMPOTENCY = 2 << 61
_NAMESPACE_PROJECT = 3 << 61
_NAMESPACE_QUOTA_OWNER = 0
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


def quota_owner_lock_key(owner_token_hash: str) -> int:
    return _NAMESPACE_QUOTA_OWNER | _hash61(f"quota-owner:{owner_token_hash}")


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
    """Serialize project-scoped writes without taking parent-row locks."""
    _acquire(session, project_lock_key(project_id))


def lock_quota_owner(session: Session, owner_token_hash: str) -> None:
    """Serialize owner-scoped quota writes across projects.

    Must be acquired after the project advisory lock (when used) and before
    any ``owners``/``projects`` row lock or owner-FK/project-child write/FK
    check; never take it after locking rows.
    """
    _acquire(session, quota_owner_lock_key(owner_token_hash))
