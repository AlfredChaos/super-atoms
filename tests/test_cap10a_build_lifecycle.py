"""CAP-10a PR2 (#192): build quotas, preflight, timeout and log truncation."""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import execute, query
from test_pipeline_s1_05 import ScriptedSandbox, passed_outcome
from test_w8_manual_edit import EDITED_APP_TSX, _setup_project, valid_files

from app.core.config import reset_settings_cache
from app.main import create_app
from app.worker import version_pipeline as vp
from app.worker.sandbox import SandboxClient


def _limits(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    reset_settings_cache()


def _seed_draft(db_url: str, project_id: str) -> str:
    return query(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, source_type, summary, "
        "files, entry_file, pages) VALUES (%s, "
        "(SELECT COALESCE(MAX(number), 0) + 1 FROM versions WHERE project_id = %s), "
        "'draft', 'main', 'chat', 'draft', %s::jsonb, 'index.html', "
        "'[{\"path\": \"/\"}]'::jsonb) RETURNING id::text",
        (project_id, project_id, json.dumps(valid_files())),
    )[0][0]


def test_build_daily_active_and_queue_quotas(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        setup = _setup_project(client, provider_configured)
        headers, pid1, source_id = setup["headers"], setup["project_id"], setup["source_id"]
        sandbox = ScriptedSandbox()

        # Daily build quota: 1/day per owner; API precheck returns 429 + Retry-After.
        _limits(monkeypatch, QUOTA_DAILY_BUILDS_PER_OWNER=1)
        v1 = _seed_draft(provider_configured, pid1)
        first = vp.build_version(version_id=v1, client=sandbox)
        assert first.status == "passed", first
        assert len(sandbox.requests) == 1
        blocked_api = client.put(
            f"/api/versions/{source_id}/files/src/App.tsx",
            headers=headers,
            json={"content": EDITED_APP_TSX},
        )
        assert blocked_api.status_code == 429, blocked_api.text
        assert blocked_api.headers.get("retry-after")
        error = blocked_api.json()["error"]
        assert error["code"] == "build_quota_exceeded"
        assert error["details"]["scope"] == "daily_builds"
        assert error["details"]["limit"] == 1 and error["details"]["used"] == 1
        assert error["details"]["retryable"] is True

        v2 = _seed_draft(provider_configured, pid1)
        second = vp.build_version(version_id=v2, client=sandbox)
        assert second.status == "failed"
        assert second.error["code"] == "build_quota_exceeded"
        assert second.error["details"]["scope"] == "daily_builds"
        assert second.error["details"]["retryable"] is True
        assert len(sandbox.requests) == 1
        started = query(
            provider_configured,
            "SELECT count(*) FROM builds WHERE id = %s AND started_at IS NOT NULL",
            (second.build_id,),
        )[0][0]
        assert started == 0

        # Next UTC day (yesterday's build no longer counts) the same draft can build.
        execute(
            provider_configured,
            "UPDATE builds SET started_at = now() - interval '2 days' WHERE version_id = %s",
            (v1,),
        )
        retry = vp.build_version(version_id=v2, client=sandbox)
        assert retry.status == "passed", retry
        assert len(sandbox.requests) == 2

        # Active concurrency per owner: a fresh running build blocks owner A only.
        _limits(
            monkeypatch,
            QUOTA_DAILY_BUILDS_PER_OWNER=0,
            QUOTA_MAX_ACTIVE_BUILDS_PER_OWNER=1,
        )
        execute(
            provider_configured,
            "INSERT INTO builds(project_id, version_id, status, started_at) "
            "VALUES (%s, %s, 'running', now())",
            (pid1, v1),
        )
        v3 = _seed_draft(provider_configured, pid1)
        active_blocked = vp.build_version(version_id=v3, client=sandbox)
        assert active_blocked.status == "failed"
        assert active_blocked.error["code"] == "build_quota_exceeded"
        assert active_blocked.error["details"]["scope"] == "active_builds"
        assert active_blocked.error["details"]["retryable"] is True
        assert len(sandbox.requests) == 2

        _, cookie_b = bootstrap_cookie(client)
        headers_b = owner_headers(cookie_b)
        project_b = client.post("/api/projects", headers=headers_b, json={"name": "Owner B"})
        assert project_b.status_code == 201, project_b.text
        vb = _seed_draft(provider_configured, project_b.json()["id"])
        isolated = vp.build_version(version_id=vb, client=sandbox)
        assert isolated.status == "passed", isolated
        assert len(sandbox.requests) == 3

        # Queue limit: more draft versions than the queue cap rejects with queue_full.
        _, cookie_c = bootstrap_cookie(client)
        headers_c = owner_headers(cookie_c)
        project_c = client.post("/api/projects", headers=headers_c, json={"name": "Owner C"})
        assert project_c.status_code == 201, project_c.text
        pid_c = project_c.json()["id"]
        vc1 = _seed_draft(provider_configured, pid_c)
        _seed_draft(provider_configured, pid_c)
        _limits(
            monkeypatch,
            QUOTA_DAILY_BUILDS_PER_OWNER=0,
            QUOTA_MAX_ACTIVE_BUILDS_PER_OWNER=0,
            QUOTA_MAX_QUEUED_BUILDS_PER_OWNER=1,
        )
        queue_blocked = vp.build_version(version_id=vc1, client=sandbox)
        assert queue_blocked.status == "failed"
        assert queue_blocked.error["code"] == "build_quota_exceeded"
        assert queue_blocked.error["details"]["scope"] == "queue_full"
        assert queue_blocked.error["details"]["retryable"] is True
        assert len(sandbox.requests) == 3


def test_build_preflight_storage_timeout_and_log_truncation(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app()) as client:
        body, _cookie = bootstrap_cookie(client)
        project_id = body["default_project"]["id"]
        sandbox = ScriptedSandbox()

        # Source file-count preflight rejects before the sandbox is called.
        many_files = {f"src/f{i}.txt": "x" for i in range(201)}
        v_many = query(
            provider_configured,
            "INSERT INTO versions(project_id, number, status, branch, source_type, summary, "
            "files, entry_file, pages) VALUES (%s, 1, 'draft', 'main', 'chat', 'many', "
            "%s::jsonb, 'index.html', '[{\"path\": \"/\"}]'::jsonb) RETURNING id::text",
            (project_id, json.dumps(many_files)),
        )[0][0]
        rejected = vp.build_version(version_id=v_many, client=sandbox)
        assert rejected.status == "failed"
        assert rejected.error["code"] == "source_limits_exceeded"
        assert rejected.error["details"]["field"] == "max_files"
        assert rejected.error["details"]["phase"] == "source"
        assert rejected.error["details"]["limit"] == 200
        assert rejected.error["details"]["actual"] == 201
        assert len(sandbox.requests) == 0

        # Total source size preflight (each file <=2MiB, total >2MiB).
        big_files = {"a.txt": "x" * 1_100_000, "b.txt": "x" * 1_100_000}
        v_big = query(
            provider_configured,
            "INSERT INTO versions(project_id, number, status, branch, source_type, summary, "
            "files, entry_file, pages) VALUES (%s, 2, 'draft', 'main', 'chat', 'big', "
            "%s::jsonb, 'index.html', '[{\"path\": \"/\"}]'::jsonb) RETURNING id::text",
            (project_id, json.dumps(big_files)),
        )[0][0]
        rejected_big = vp.build_version(version_id=v_big, client=sandbox)
        assert rejected_big.status == "failed"
        assert rejected_big.error["code"] == "source_limits_exceeded"
        assert rejected_big.error["details"]["field"] == "max_source_bytes"
        assert rejected_big.error["details"]["actual"] == 2_200_000
        assert len(sandbox.requests) == 0

        # Storage preflight rejects before sandbox call (app quota tiny).
        v_storage = _seed_draft(provider_configured, project_id)
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=10)
        rejected_storage = vp.build_version(version_id=v_storage, client=sandbox)
        assert rejected_storage.status == "failed"
        assert rejected_storage.error["code"] == "storage_quota_exceeded"
        assert rejected_storage.error["details"]["scope"] == "app"
        assert rejected_storage.error["details"]["phase"] == "build_preflight"
        assert len(sandbox.requests) == 0
        started = query(
            provider_configured,
            "SELECT count(*) FROM builds WHERE id = %s AND started_at IS NOT NULL",
            (rejected_storage.build_id,),
        )[0][0]
        assert started == 0

        # Sandbox HTTP timeout maps to a retryable structured error.
        def _timeout(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout(
                "timed out", request=httpx.Request("POST", "http://sandbox.test")
            )

        timeout_client = SandboxClient(
            base_url="http://sandbox.test",
            transport=httpx.MockTransport(_timeout),
            retries=0,
        )
        timed_out = timeout_client.build_and_verify(
            {"version_id": "v", "build_id": "b", "files": {}, "limits": {}}
        )
        assert timed_out.error["code"] == "timeout"
        assert timed_out.error["details"]["retryable"] is True

        # Timeout cap from settings is propagated; oversized logs truncate to 20k chars.
        _limits(monkeypatch, QUOTA_APP_STORAGE_BYTES=0, QUOTA_BUILD_TIMEOUT_MS=1000)
        v_log = _seed_draft(provider_configured, project_id)
        log_sandbox = ScriptedSandbox()
        log_sandbox.default = lambda payload: replace(
            passed_outcome(payload), log="x" * 25000
        )
        built = vp.build_version(version_id=v_log, client=log_sandbox)
        assert built.status == "passed", built
        assert log_sandbox.requests[0]["limits"]["timeout_ms"] == 1000
        assert built.log is not None and len(built.log) == 20000
        stored = query(
            provider_configured,
            "SELECT char_length(log) FROM builds WHERE id = %s",
            (built.build_id,),
        )[0][0]
        assert stored == 20000
