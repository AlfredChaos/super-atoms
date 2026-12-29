"""W10-5 regression tests: webhook inbound hardening (W2-S2/S3, docs/api/07).

These pin the exact boundaries that the historical webhook fixes rely on:

* only ``POST /api/webhooks/{id}`` is Origin-exempt (no path-suffix bypass);
* the inbound body limit is 64 KiB inclusive (streaming, no Content-Length);
* the timestamp tolerance is ±300s inclusive.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from s1_02_helpers import bootstrap_owner, create_project

from app.domain.webhooks import (
    MAX_WEBHOOK_BODY_BYTES,
    WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS,
    sign_payload,
)
from app.main import create_app

FIXED_NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=UTC)


def _create_endpoint(
    client: TestClient, db_url: str
) -> tuple[dict[str, str], dict[str, str], str]:
    headers = bootstrap_owner(client)
    project, _agents = create_project(client, headers, db_url, name="W10 Webhook 测试")
    created = client.post(
        f"/api/projects/{project['id']}/webhooks",
        headers=headers,
        json={"label": "W10 regression"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    return headers, body["webhook"], body["secret"]


def _signed_headers(
    secret: str,
    raw: bytes,
    *,
    timestamp: int | None = None,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    ts = str(int(time.time()) if timestamp is None else timestamp)
    headers = {
        "Content-Type": "application/json",
        "X-Super-Atoms-Timestamp": ts,
        "X-Super-Atoms-Signature": sign_payload(secret, ts, raw),
    }
    if idempotency_key is not None:
        headers["X-Idempotency-Key"] = idempotency_key
    return headers


def _json_body_of_size(size: int) -> bytes:
    prefix = b'{"text":"'
    suffix = b'"}'
    padding = size - len(prefix) - len(suffix)
    assert padding > 0
    raw = prefix + b"a" * padding + suffix
    assert len(raw) == size
    return raw


def test_inbound_body_exact_64kb_boundary(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setattr("app.api.webhooks._enqueue_process_inbox", lambda **_: 1)
    assert MAX_WEBHOOK_BODY_BYTES == 64 * 1024

    with TestClient(create_app()) as client:
        _headers, webhook, secret = _create_endpoint(client, db_url)
        url = f"/api/webhooks/{webhook['id']}"

        # Exactly at the limit: accepted (the check is strictly greater-than).
        at_limit = _json_body_of_size(MAX_WEBHOOK_BODY_BYTES)
        accepted = client.post(
            url,
            content=at_limit,
            headers=_signed_headers(secret, at_limit, idempotency_key="exact-64k"),
        )
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["duplicate"] is False

        # One byte over: rejected with 413 before signature/JSON processing.
        over_limit = _json_body_of_size(MAX_WEBHOOK_BODY_BYTES + 1)
        rejected = client.post(
            url,
            content=over_limit,
            headers=_signed_headers(secret, over_limit, idempotency_key="over-64k"),
        )
        assert rejected.status_code == 413
        assert rejected.json()["error"]["code"] == "payload_too_large"


def test_inbound_timestamp_window_exact_300s_boundary(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setattr("app.api.webhooks._enqueue_process_inbox", lambda **_: 1)
    from app.domain import webhooks as webhooks_domain

    # Freeze the server clock so the ±300s boundary is deterministic.
    monkeypatch.setattr(webhooks_domain, "normalize_utc", lambda _value=None: FIXED_NOW)
    assert WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS == 300
    fixed_epoch = int(FIXED_NOW.timestamp())

    with TestClient(create_app()) as client:
        _headers, webhook, secret = _create_endpoint(client, db_url)
        url = f"/api/webhooks/{webhook['id']}"
        raw = json.dumps({"text": "window"}).encode()

        for index, offset in enumerate((-300, 300)):
            response = client.post(
                url,
                content=raw,
                headers=_signed_headers(
                    secret,
                    raw,
                    timestamp=fixed_epoch + offset,
                    idempotency_key=f"inside-{index}",
                ),
            )
            assert response.status_code == 202, (offset, response.text)
            assert response.json()["duplicate"] is False

        for index, offset in enumerate((-301, 301)):
            response = client.post(
                url,
                content=raw,
                headers=_signed_headers(
                    secret,
                    raw,
                    timestamp=fixed_epoch + offset,
                    idempotency_key=f"outside-{index}",
                ),
            )
            assert response.status_code == 401, (offset, response.text)
            assert response.json()["error"]["code"] == "webhook_timestamp_invalid"


def test_origin_exemption_is_only_inbound_post(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setattr("app.api.webhooks._enqueue_process_inbox", lambda **_: 1)

    with TestClient(create_app()) as client:
        headers, webhook, secret = _create_endpoint(client, db_url)
        url = f"/api/webhooks/{webhook['id']}"
        raw = json.dumps({"text": "origin"}).encode()
        signed = _signed_headers(secret, raw, idempotency_key="origin-in")

        # Inbound POST is public: no Origin header still verifies.
        inbound = client.post(url, content=raw, headers=signed)
        assert inbound.status_code == 202, inbound.text

        # Query strings do not change the routed path; still only the receiver.
        query_signed = _signed_headers(secret, raw, idempotency_key="origin-query")
        with_query = client.post(
            f"{url}?source=ci", content=raw, headers=query_signed
        )
        assert with_query.status_code == 202, with_query.text

        # Path variants that do not match the exact receiver are not exempt:
        # a trailing slash must still go through the Origin check.
        trailing_slash = client.post(
            f"{url}/",
            content=raw,
            headers=_signed_headers(secret, raw, idempotency_key="origin-slash"),
            follow_redirects=False,
        )
        assert trailing_slash.status_code == 403, trailing_slash.text
        assert trailing_slash.json()["error"]["code"] == "invalid_origin"

        # Management writes never become Origin-exempt.
        rotate = client.post(f"{url}/rotate-secret", content=raw, headers={})
        assert rotate.status_code == 403
        assert rotate.json()["error"]["code"] == "invalid_origin"

        # With the owner Origin header, management still works.
        ok_headers = {**headers}
        rotated = client.post(f"{url}/rotate-secret", headers=ok_headers)
        assert rotated.status_code == 200, rotated.text
        new_secret = rotated.json()["secret"]
        assert new_secret != secret
        # The old secret stops verifying immediately after rotation.
        stale = client.post(
            url,
            content=raw,
            headers=_signed_headers(secret, raw, idempotency_key="stale-secret"),
        )
        assert stale.status_code == 401
        assert stale.json()["error"]["code"] == "webhook_signature_invalid"


def _hmac_sha256(secret: str, message: bytes) -> str:
    # Kept as a sanity check that sign_payload is HMAC-SHA256(secret, ts + "." + body).
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def test_sign_payload_is_hmac_sha256_over_timestamp_prefix() -> None:
    secret = "whsec_test_secret"
    raw = b'{"hello":"world"}'
    ts = "1700000000"
    expected = _hmac_sha256(secret, ts.encode() + b"." + raw)
    assert sign_payload(secret, ts, raw) == f"sha256={expected}"
