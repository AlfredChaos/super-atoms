"""atomsdb backend state services (S1-06, docs/api/09 §2).

All reads/writes are scoped by ``(namespace, client_id)``; namespace is derived
from the app Host and validated by the API layer before calling these helpers.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.models import AppState
from app.domain.serialize import iso

CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
MAX_VALUE_BYTES = 64 * 1024
MAX_KEYS_PER_CLIENT = 256
MAX_BATCH_OPERATIONS = 50


def validate_client_id(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise AppError("invalid_client_id", "client_id is required", status_code=400)
    if not CLIENT_ID_RE.fullmatch(value):
        raise AppError("invalid_client_id", "Invalid client_id", status_code=400)
    return value


def validate_key(value: Any) -> str:
    if not isinstance(value, str) or not KEY_RE.fullmatch(value):
        raise AppError("invalid_key", "Invalid key", status_code=400)
    return value


def serialized_size(value: Any) -> int:
    try:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise AppError(
            "validation_error", "Value is not JSON serializable", status_code=422
        ) from exc
    return len(raw.encode("utf-8"))


def validate_value_size(value: Any) -> None:
    if serialized_size(value) > MAX_VALUE_BYTES:
        raise AppError(
            "payload_too_large", "Value exceeds 64KB limit", status_code=413
        )


def _lock_client(session: Session, namespace: str, client_id: str) -> None:
    # Serializes quota checks and batch writes for one (namespace, client_id).
    session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtext('super_atoms_app_state'), hashtext(:lock_key))"
        ),
        {"lock_key": f"{namespace}:{client_id}"},
    )


def _item(row: AppState) -> dict[str, Any]:
    return {
        "key": row.key,
        "value": row.value,
        "updated_at": iso(row.updated_at),
    }


def list_state(
    session: Session,
    namespace: str,
    client_id: str,
    *,
    prefix: str = "",
    limit: int = 200,
) -> dict[str, Any]:
    filters = [AppState.namespace == namespace, AppState.client_id == client_id]
    if prefix:
        filters.append(AppState.key.startswith(prefix, autoescape=True))
    total = int(
        session.scalar(select(func.count()).select_from(AppState).where(*filters)) or 0
    )
    bounded_limit = max(1, min(int(limit), 1000))
    rows = list(
        session.scalars(
            select(AppState)
            .where(*filters)
            .order_by(AppState.key.asc())
            .limit(bounded_limit)
        ).all()
    )
    return {
        "namespace": namespace,
        "client_id": client_id,
        "items": [_item(row) for row in rows],
        "total": total,
    }


def get_state(
    session: Session, namespace: str, client_id: str, key: str
) -> dict[str, Any]:
    row = session.scalar(
        select(AppState).where(
            AppState.namespace == namespace,
            AppState.client_id == client_id,
            AppState.key == key,
        )
    )
    if row is None:
        raise AppError("state_not_found", "State key not found", status_code=404)
    return _item(row)


def put_state(
    session: Session,
    namespace: str,
    client_id: str,
    key: str,
    value: Any,
) -> dict[str, Any]:
    validate_value_size(value)
    _lock_client(session, namespace, client_id)
    now = datetime.now(UTC)
    row = session.scalar(
        select(AppState).where(
            AppState.namespace == namespace,
            AppState.client_id == client_id,
            AppState.key == key,
        )
    )
    if row is None:
        count = int(
            session.scalar(
                select(func.count())
                .select_from(AppState)
                .where(
                    AppState.namespace == namespace,
                    AppState.client_id == client_id,
                )
            )
            or 0
        )
        if count >= MAX_KEYS_PER_CLIENT:
            raise AppError(
                "app_state_quota_exceeded",
                "App state key limit exceeded",
                status_code=413,
            )
        row = AppState(
            namespace=namespace,
            client_id=client_id,
            key=key,
            value=value,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
    else:
        row.value = value
        row.updated_at = now
    session.flush()
    return _item(row)


def delete_state(
    session: Session, namespace: str, client_id: str, key: str
) -> dict[str, Any]:
    result = session.execute(
        delete(AppState).where(
            AppState.namespace == namespace,
            AppState.client_id == client_id,
            AppState.key == key,
        )
    )
    session.flush()
    return {"key": key, "deleted": bool(result.rowcount and result.rowcount > 0)}


def apply_batch(
    session: Session,
    namespace: str,
    client_id: str,
    operations: Any,
) -> dict[str, Any]:
    if not isinstance(operations, list):
        raise AppError(
            "validation_error", "operations must be a list", status_code=422
        )
    if len(operations) > MAX_BATCH_OPERATIONS:
        raise AppError(
            "payload_too_large", "Batch exceeds 50 operations", status_code=413
        )
    normalized: list[dict[str, Any]] = []
    for item in operations:
        if not isinstance(item, dict):
            raise AppError(
                "validation_error", "Operation must be an object", status_code=422
            )
        op = item.get("op")
        if op not in ("put", "delete"):
            raise AppError(
                "validation_error", "Operation op must be put or delete", status_code=422
            )
        key = validate_key(item.get("key"))
        if op == "put":
            if "value" not in item:
                raise AppError(
                    "validation_error",
                    "put operation requires value",
                    status_code=422,
                )
            validate_value_size(item["value"])
            normalized.append({"op": "put", "key": key, "value": item["value"]})
        else:
            normalized.append({"op": "delete", "key": key})

    if not normalized:
        return {"applied": 0, "results": []}

    _lock_client(session, namespace, client_id)
    existing_keys = set(
        session.scalars(
            select(AppState.key).where(
                AppState.namespace == namespace,
                AppState.client_id == client_id,
            )
        ).all()
    )
    final_keys = set(existing_keys)
    for op in normalized:
        if op["op"] == "put":
            final_keys.add(op["key"])
        else:
            final_keys.discard(op["key"])
    if len(final_keys) > MAX_KEYS_PER_CLIENT:
        raise AppError(
            "app_state_quota_exceeded",
            "App state key limit exceeded",
            status_code=413,
        )

    now = datetime.now(UTC)
    results: list[dict[str, str]] = []
    for op in normalized:
        key = op["key"]
        if op["op"] == "put":
            row = session.scalar(
                select(AppState).where(
                    AppState.namespace == namespace,
                    AppState.client_id == client_id,
                    AppState.key == key,
                )
            )
            if row is None:
                session.add(
                    AppState(
                        namespace=namespace,
                        client_id=client_id,
                        key=key,
                        value=op["value"],
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
            else:
                row.value = op["value"]
                row.updated_at = now
                session.flush()
        else:
            session.execute(
                delete(AppState).where(
                    AppState.namespace == namespace,
                    AppState.client_id == client_id,
                    AppState.key == key,
                )
            )
            session.flush()
        results.append({"op": op["op"], "key": key})
    return {"applied": len(results), "results": results}
