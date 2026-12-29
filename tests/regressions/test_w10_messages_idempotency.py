"""W10-5 regression tests: message limit + Idempotency-Key boundaries (W7/W9).

Pins two historical assumptions that are easy to regress silently:

* the 32,000 message limit is counted in Unicode code points, not UTF-8 bytes;
* Idempotency-Key TTL is exactly 24h (strictly greater-than) and key validation
  trims surrounding whitespace and bounds length at 128.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from s1_02_helpers import bootstrap_owner, create_conversation, create_project

from app.core.errors import AppError
from app.domain.idempotency import (
    IDEMPOTENCY_TTL_HOURS,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    is_fresh,
    validate_idempotency_key,
)
from app.main import create_app


def test_message_limit_counts_characters_not_utf8_bytes(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.messages._enqueue_process_inbox", lambda **_: 1)

    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        url = f"/api/conversations/{conversation['id']}/messages"

        # 32,000 CJK characters = 96,000 UTF-8 bytes; must still be accepted.
        cjk_at_limit = "汉" * 32000
        assert len(cjk_at_limit.encode("utf-8")) == 96000
        at_limit = client.post(url, headers=headers, json={"content": cjk_at_limit})
        assert at_limit.status_code == 202, at_limit.text
        assert len(at_limit.json()["content"]) == 32000

        # One code point over the limit is rejected, regardless of byte size.
        too_long = client.post(url, headers=headers, json={"content": cjk_at_limit + "x"})
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "message_too_long"

        # Emoji (non-BMP code points) are counted the same way: 32,000 accepted.
        emoji_at_limit = "😀" * 32000
        assert len(emoji_at_limit.encode("utf-8")) == 128000
        emoji_ok = client.post(url, headers=headers, json={"content": emoji_at_limit})
        assert emoji_ok.status_code == 202, emoji_ok.text
        assert len(emoji_ok.json()["content"]) == 32000


def test_idempotency_ttl_boundary_and_naive_timestamps() -> None:
    now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=UTC)
    assert IDEMPOTENCY_TTL_HOURS == 24

    # Exactly 24h old is already stale (strict greater-than, not >=).
    assert is_fresh(now - timedelta(hours=24), now) is False
    assert is_fresh(now - timedelta(hours=24) + timedelta(seconds=1), now) is True
    assert is_fresh(now - timedelta(hours=23, minutes=59), now) is True
    # Future timestamps (clock skew) stay inside TTL rather than breaking replay.
    assert is_fresh(now + timedelta(seconds=5), now) is True

    # Naive created_at values are interpreted as UTC (Postgres TIMESTAMPTZ can
    # hand back naive datetimes in some drivers), never compared as local time.
    naive_fresh = (now - timedelta(hours=23)).replace(tzinfo=None)
    naive_stale = (now - timedelta(hours=25)).replace(tzinfo=None)
    assert is_fresh(naive_fresh, now) is True
    assert is_fresh(naive_stale, now) is False


def test_idempotency_key_validation_trims_and_bounds_length() -> None:
    assert MAX_IDEMPOTENCY_KEY_LENGTH == 128
    assert validate_idempotency_key(None) is None
    assert validate_idempotency_key("") is None
    assert validate_idempotency_key("   ") is None
    assert validate_idempotency_key("  key-1  ") == "key-1"
    # Exactly 128 characters is accepted (limit is inclusive).
    at_limit = "k" * 128
    assert validate_idempotency_key(at_limit) == at_limit

    with pytest.raises(AppError) as excinfo:
        validate_idempotency_key("k" * 129)
    assert excinfo.value.code == "validation_error"
    assert excinfo.value.status_code == 422
    assert (excinfo.value.details or {}).get("field") == "Idempotency-Key"
