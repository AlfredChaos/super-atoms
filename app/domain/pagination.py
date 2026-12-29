"""Opaque cursor helpers shared by S1-02 list endpoints."""

from __future__ import annotations

import base64
import json
from typing import Any

from app.core.errors import AppError


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("cursor payload must be an object")
        return data
    except Exception as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc


def encode_offset(offset: int) -> str:
    return encode_cursor({"offset": offset})


def decode_offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    payload = decode_cursor(cursor)
    try:
        offset = int(payload["offset"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AppError("validation_error", "Invalid cursor", status_code=422) from exc
    if offset < 0:
        raise AppError("validation_error", "Invalid cursor", status_code=422)
    return offset
