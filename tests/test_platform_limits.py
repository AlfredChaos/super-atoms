"""W7-PLATFORM: rate limiting, daily token budgets and atomic accounting."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation, create_project
from support import execute, query

from app.core.config import reset_settings_cache
from app.core.ratelimit import (
    RUN_GLOBAL_KEY,
    RateLimitConfig,
    RateLimiter,
    run_owner_key,
)
from app.main import create_app


def _install_noop_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.messages._enqueue_process_inbox", lambda **_: 1)
    monkeypatch.setattr("app.api.home._enqueue_process_inbox", lambda **_: 1)


def _owner_hash(db_url: str) -> str:
    return str(query(db_url, "SELECT token_hash FROM owners ORDER BY created_at LIMIT 1")[0][0])


def _seed_usage(
    db_url: str,
    *,
    day: str,
    owner_hash: str | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
) -> None:
    execute(
        db_url,
        "INSERT INTO token_usage_daily(day, scope, subject, tokens_in, tokens_out, calls) "
        "VALUES (%s::date, 'global', '*', %s, %s, 1) "
        "ON CONFLICT (day, scope, subject) DO UPDATE SET "
        "tokens_in = EXCLUDED.tokens_in, tokens_out = EXCLUDED.tokens_out",
        (day, tokens_in, tokens_out),
    )
    if owner_hash is not None:
        execute(
            db_url,
            "INSERT INTO token_usage_daily(day, scope, subject, tokens_in, tokens_out, calls) "
            "VALUES (%s::date, 'owner', %s, %s, %s, 1) "
            "ON CONFLICT (day, scope, subject) DO UPDATE SET "
            "tokens_in = EXCLUDED.tokens_in, tokens_out = EXCLUDED.tokens_out",
            (day, owner_hash, tokens_in, tokens_out),
        )


def _today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


# --------------------------------------------------------------------------- #
# Unit tests: limiter primitives (no DB)
# --------------------------------------------------------------------------- #
def test_sliding_window_rate_limiter_and_sse_concurrency() -> None:
    now = [1000.0]
    config = RateLimitConfig(
        enabled=True,
        api_requests=2,
        api_ip_requests=2,
        api_window_seconds=60,
        sse_connections_per_owner=1,
    )
    limiter = RateLimiter(config, clock=lambda: now[0])

    first = limiter.check_general_api(owner_key="owner-a", ip="1.2.3.4")
    assert all(item.allowed for item in first)
    second = limiter.check_general_api(owner_key="owner-a", ip="1.2.3.4")
    assert all(item.allowed for item in second)
    denied = limiter.check_general_api(owner_key="owner-a", ip="1.2.3.4")
    assert any(not item.allowed for item in denied)
    owner_denied = next(item for item in denied if item.scope == "api_owner")
    assert not owner_denied.allowed
    assert owner_denied.retry_after_int == 60
    assert owner_denied.remaining == 0

    # A different owner still uses the shared IP bucket (also exhausted by now).
    other = limiter.check_general_api(owner_key="owner-b", ip="1.2.3.4")
    assert any(not item.allowed for item in other)

    # After the window slides, the same owner is allowed again.
    now[0] += 60.0
    recovered = limiter.check_general_api(owner_key="owner-a", ip="1.2.3.4")
    assert all(item.allowed for item in recovered)

    allowed, release = limiter.acquire_sse("owner_hash_1")
    assert allowed.allowed and release is not None
    denied_sse, no_release = limiter.acquire_sse("owner_hash_1")
    assert not denied_sse.allowed and no_release is None
    assert denied_sse.scope == "sse_connections"
    release()
    release()  # idempotent
    allowed_again, release_again = limiter.acquire_sse("owner_hash_1")
    assert allowed_again.allowed
    assert release_again is not None
    release_again()


def test_run_admission_slot_limiter_owner_and_global() -> None:
    limiter = RateLimiter(
        RateLimitConfig(enabled=True, max_active_runs_per_owner=1, max_active_runs_global=1)
    )
    decision, release = limiter.acquire_run_slots("owner-a")
    assert decision.allowed and release is not None
    second, none_release = limiter.acquire_run_slots("owner-a")
    assert not second.allowed and second.scope == "runs_owner" and none_release is None
    other_owner, _other_release = limiter.acquire_run_slots("owner-b")
    assert not other_owner.allowed and other_owner.scope == "runs_global"
    release()
    again, again_release = limiter.acquire_run_slots("owner-b")
    assert again.allowed and again_release is not None
    again_release()


# --------------------------------------------------------------------------- #
# HTTP rate limiting (middleware)
# --------------------------------------------------------------------------- #
def test_api_rate_limit_returns_429_with_retry_after_and_headers(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_API_IP_REQUESTS", "2")
    monkeypatch.setenv("RATE_LIMIT_API_REQUESTS", "100")
    monkeypatch.setenv("RATE_LIMIT_API_WINDOW_SECONDS", "60")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        first = client.get("/api/session")
        second = client.get("/api/session")
        third = client.get("/api/session")
        assert first.status_code == 401
        assert first.headers["X-RateLimit-Limit"] == "2"
        assert first.headers["X-RateLimit-Remaining"] == "1"
        assert second.status_code == 401
        assert third.status_code == 429, third.text
        body = third.json()
        assert body["error"]["code"] == "rate_limited"
        assert body["error"]["details"]["scope"] == "api_ip"
        assert body["error"]["details"]["limit"] == 2
        assert body["error"]["details"]["window_seconds"] == 60
        assert body["error"]["details"]["retry_after_seconds"] >= 1
        assert int(third.headers["Retry-After"]) >= 1
        assert third.headers["X-RateLimit-Limit"] == "2"
        assert third.headers["X-RateLimit-Remaining"] == "0"
        assert body["request_id"] == third.headers["X-Request-Id"]

        # /health is not rate limited.
        for _ in range(4):
            assert client.get("/health/live").status_code == 200


def test_message_rate_limit_per_conversation(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    _install_noop_enqueue(monkeypatch)
    monkeypatch.setenv("RATE_LIMIT_API_REQUESTS", "0")
    monkeypatch.setenv("RATE_LIMIT_API_IP_REQUESTS", "0")
    monkeypatch.setenv("RATE_LIMIT_MESSAGES_PER_OWNER", "100")
    monkeypatch.setenv("RATE_LIMIT_MESSAGES_PER_CONVERSATION", "2")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
        conversation = create_conversation(client, headers, project["id"])
        url = f"/api/conversations/{conversation['id']}/messages"
        for index in range(2):
            response = client.post(url, headers=headers, json={"content": f"消息 {index}"})
            assert response.status_code == 202, response.text
        rejected = client.post(url, headers=headers, json={"content": "第三条"})
        assert rejected.status_code == 429, rejected.text
        body = rejected.json()
        assert body["error"]["code"] == "rate_limited"
        assert body["error"]["details"]["scope"] == "messages_conversation"
        assert body["error"]["details"]["limit"] == 2
        assert int(rejected.headers["Retry-After"]) >= 1


def test_message_rate_limit_per_owner_across_conversations(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    _install_noop_enqueue(monkeypatch)
    monkeypatch.setenv("RATE_LIMIT_API_REQUESTS", "0")
    monkeypatch.setenv("RATE_LIMIT_API_IP_REQUESTS", "0")
    monkeypatch.setenv("RATE_LIMIT_MESSAGES_PER_OWNER", "1")
    monkeypatch.setenv("RATE_LIMIT_MESSAGES_PER_CONVERSATION", "100")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
        conv_a = create_conversation(client, headers, project["id"], title="A")
        conv_b = create_conversation(client, headers, project["id"], title="B")
        first = client.post(
            f"/api/conversations/{conv_a['id']}/messages",
            headers=headers,
            json={"content": "第一条"},
        )
        assert first.status_code == 202, first.text
        rejected = client.post(
            f"/api/conversations/{conv_b['id']}/messages",
            headers=headers,
            json={"content": "第二条"},
        )
        assert rejected.status_code == 429, rejected.text
        assert rejected.json()["error"]["details"]["scope"] == "messages_owner"


def test_inbound_webhook_rate_limit(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_WEBHOOK_REQUESTS", "1")
    monkeypatch.setenv("RATE_LIMIT_WEBHOOK_IP_REQUESTS", "100")
    monkeypatch.setenv("RATE_LIMIT_API_REQUESTS", "0")
    monkeypatch.setenv("RATE_LIMIT_API_IP_REQUESTS", "0")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        url = f"/api/webhooks/{uuid.uuid4()}"
        first = client.post(
            url,
            content=b"{}",
            headers={"Content-Type": "application/json"},
        )
        # Passes the limiter (then 404 webhook_not_found); second is throttled first.
        assert first.status_code == 404, first.text
        second = client.post(
            url,
            content=b"{}",
            headers={"Content-Type": "application/json"},
        )
        assert second.status_code == 429, second.text
        body = second.json()
        assert body["error"]["code"] == "rate_limited"
        assert body["error"]["details"]["scope"] == "webhook_endpoint"


# --------------------------------------------------------------------------- #
# Worker run concurrency admission
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("owner_limit", "global_limit", "scope", "held_key"),
    [
        (1, 0, "runs_owner", "owner"),
        (0, 1, "runs_global", "global"),
    ],
)
def test_run_concurrency_limit_defers_and_requeues(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
    owner_limit: int,
    global_limit: int,
    scope: str,
    held_key: str,
) -> None:
    from app.worker import attempt, tasks

    db_url = provider_configured
    monkeypatch.setenv("RATE_LIMIT_MAX_ACTIVE_RUNS_PER_OWNER", str(owner_limit))
    monkeypatch.setenv("RATE_LIMIT_MAX_ACTIVE_RUNS_GLOBAL", str(global_limit))
    monkeypatch.setenv("RATE_LIMIT_ACTIVE_RUN_RETRY_DELAY_SECONDS", "7")
    reset_settings_cache()
    attempt._WORKER_RUN_LIMITER.reset()

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
    owner_hash = _owner_hash(db_url)
    ticket_id = query(
        db_url,
        "INSERT INTO tickets(id, project_id, source_type, stage) "
        "VALUES (gen_random_uuid(), %s, 'chat', 'queued') RETURNING id::text",
        (project["id"],),
    )[0][0]
    assignment_id = query(
        db_url,
        "INSERT INTO assignments(id, project_id, ticket_id, worker, status, attempt) "
        "VALUES (gen_random_uuid(), %s, %s, 'nova', 'queued', 1) RETURNING id::text",
        (project["id"], ticket_id),
    )[0][0]

    if held_key == "owner":
        held, release = attempt._WORKER_RUN_LIMITER.acquire(
            run_owner_key(owner_hash), limit=1
        )
    else:
        held, release = attempt._WORKER_RUN_LIMITER.acquire(RUN_GLOBAL_KEY, limit=1)
    assert held and release is not None

    deferred: list[dict[str, object]] = []
    monkeypatch.setattr(
        tasks,
        "enqueue_run_ticket_attempt",
        lambda **kwargs: deferred.append(kwargs) or 1,
    )
    try:
        outcome = attempt.run_ticket_attempt(ticket_id, assignment_id)
        assert outcome == f"deferred:{scope}"
        assert deferred == [
            {
                "ticket_id": ticket_id,
                "assignment_id": assignment_id,
                "delay_seconds": 7,
            }
        ]
        # Ticket stays queued; no failure card/message is produced.
        stage = query(db_url, "SELECT stage FROM tickets WHERE id = %s", (ticket_id,))[0][0]
        assert stage == "queued"
    finally:
        release()
        attempt._WORKER_RUN_LIMITER.reset()


# --------------------------------------------------------------------------- #
# Token budgets
# --------------------------------------------------------------------------- #
def test_owner_daily_token_budget_rejected_at_message_api(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    _install_noop_enqueue(monkeypatch)
    monkeypatch.setenv("DEMO_DAILY_TOKEN_BUDGET", "100")
    monkeypatch.setenv("DEMO_GLOBAL_DAILY_TOKEN_BUDGET", "1000000")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
        conversation = create_conversation(client, headers, project["id"])
        owner_hash = _owner_hash(db_url)
        _seed_usage(
            db_url,
            day=_today_utc(),
            owner_hash=owner_hash,
            tokens_in=60,
            tokens_out=40,
        )
        response = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "超额消息"},
        )
        assert response.status_code == 429, response.text
        body = response.json()
        assert body["error"]["code"] == "token_budget_exceeded"
        details = body["error"]["details"]
        assert details["scope"] == "owner_daily_tokens"
        assert details["limit"] == 100
        assert details["used"] == 100
        assert details["budget_source"] == "env_default"
        assert details["retry_after_seconds"] >= 1
        assert int(response.headers["Retry-After"]) >= 1
        assert body["request_id"] == response.headers["X-Request-Id"]
        count = query(
            db_url,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (conversation["id"],),
        )[0][0]
        assert count == 0


def test_global_daily_token_budget_rejected(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    _install_noop_enqueue(monkeypatch)
    monkeypatch.setenv("DEMO_DAILY_TOKEN_BUDGET", "1000000")
    monkeypatch.setenv("DEMO_GLOBAL_DAILY_TOKEN_BUDGET", "100")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
        conversation = create_conversation(client, headers, project["id"])
        _seed_usage(db_url, day=_today_utc(), tokens_in=80, tokens_out=20)
        response = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "全站超额"},
        )
        assert response.status_code == 429, response.text
        body = response.json()
        assert body["error"]["code"] == "global_token_budget_exceeded"
        assert body["error"]["details"]["scope"] == "global_daily_tokens"
        assert body["error"]["details"]["limit"] == 100
        assert body["error"]["details"]["used"] == 100


def test_policy_daily_token_budget_overrides_env_and_patch_validates(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    _install_noop_enqueue(monkeypatch)
    monkeypatch.setenv("DEMO_DAILY_TOKEN_BUDGET", "1000000")
    monkeypatch.setenv("DEMO_GLOBAL_DAILY_TOKEN_BUDGET", "0")
    reset_settings_cache()

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
        conversation = create_conversation(client, headers, project["id"])
        owner_hash = _owner_hash(db_url)
        policy_url = f"/api/projects/{project['id']}/policy"

        patched = client.patch(
            policy_url, headers=headers, json={"daily_token_budget": 50}
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["daily_token_budget"] == 50
        assert patched.json()["quota_enforcement"] == "enforced"

        bad = client.patch(policy_url, headers=headers, json={"daily_token_budget": -1})
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_error"

        _seed_usage(
            db_url,
            day=_today_utc(),
            owner_hash=owner_hash,
            tokens_in=25,
            tokens_out=25,
        )
        rejected = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "超过 policy 预算"},
        )
        assert rejected.status_code == 429, rejected.text
        body = rejected.json()
        assert body["error"]["code"] == "token_budget_exceeded"
        assert body["error"]["details"]["budget_source"] == "policy"
        assert body["error"]["details"]["limit"] == 50

        cleared = client.patch(policy_url, headers=headers, json={"daily_token_budget": None})
        assert cleared.status_code == 200
        assert cleared.json()["daily_token_budget"] is None


def test_day_rollover_resets_daily_budget(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import text

    from app.core.db import session_scope
    from app.domain.token_usage import (
        TokenBudgetExceeded,
        check_token_budget,
        record_token_usage,
        utc_day,
    )

    monkeypatch.setenv("DEMO_DAILY_TOKEN_BUDGET", "100")
    monkeypatch.setenv("DEMO_GLOBAL_DAILY_TOKEN_BUDGET", "0")
    reset_settings_cache()

    day_one = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    day_two = datetime(2026, 1, 2, 0, 0, 5, tzinfo=UTC)
    owner_hash = "owner_hash_rollover"
    with session_scope() as session:
        record_token_usage(
            session,
            owner_token_hash=owner_hash,
            tokens_in=90,
            tokens_out=60,
            now=day_one,
        )
        # Same day: rejected.
        with pytest.raises(TokenBudgetExceeded) as excinfo:
            check_token_budget(
                session,
                owner_token_hash=owner_hash,
                project_id=None,
                now=day_one,
            )
        assert excinfo.value.code == "token_budget_exceeded"
        assert excinfo.value.details["day"] == "2026-01-01"

        # Next UTC day starts from zero and passes the check again.
        check_token_budget(
            session,
            owner_token_hash=owner_hash,
            project_id=None,
            now=day_two,
        )
        record_token_usage(
            session,
            owner_token_hash=owner_hash,
            tokens_in=100,
            tokens_out=0,
            now=day_two,
        )
        with pytest.raises(TokenBudgetExceeded):
            check_token_budget(
                session,
                owner_token_hash=owner_hash,
                project_id=None,
                now=day_two,
            )
        rows = session.execute(
            text(
                "SELECT day::text, tokens_in, tokens_out FROM token_usage_daily "
                "WHERE scope = 'owner' AND subject = :owner ORDER BY day"
            ),
            {"owner": owner_hash},
        ).all()
        assert [(row[0], row[1], row[2]) for row in rows] == [
            ("2026-01-01", 90, 60),
            ("2026-01-02", 100, 0),
        ]
        assert utc_day(day_one) != utc_day(day_two)


def test_concurrent_token_accounting_is_atomic(migrated_db: str) -> None:
    from app.core.db import session_scope
    from app.domain.token_usage import record_token_usage

    owner_hash = "owner_hash_concurrent"
    day = datetime(2026, 3, 15, 10, 0, tzinfo=UTC)
    workers = 8
    repeats = 5

    def _record() -> None:
        for _ in range(repeats):
            with session_scope() as session:
                record_token_usage(
                    session,
                    owner_token_hash=owner_hash,
                    tokens_in=10,
                    tokens_out=5,
                    now=day,
                )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda _index: _record(), range(workers)))

    expected_calls = workers * repeats
    rows = {(row[0], row[1]): (row[2], row[3], row[4]) for row in query(
        migrated_db,
        "SELECT scope, subject, tokens_in, tokens_out, calls FROM token_usage_daily "
        "WHERE day = '2026-03-15'",
    )}
    assert rows[("owner", owner_hash)] == (
        expected_calls * 10,
        expected_calls * 5,
        expected_calls,
    )
    assert rows[("global", "*")] == (
        expected_calls * 10,
        expected_calls * 5,
        expected_calls,
    )


def test_llm_call_recorder_accumulates_daily_usage(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setenv("DEMO_DAILY_TOKEN_BUDGET", "1000000")
    monkeypatch.setenv("DEMO_GLOBAL_DAILY_TOKEN_BUDGET", "1000000")
    reset_settings_cache()
    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
    owner_hash = _owner_hash(db_url)

    from app.agent_runtime.recording import DbLlmCallRecorder
    from app.core.db import get_session_factory, session_scope
    from app.domain.token_usage import check_token_budget

    with session_scope() as session:
        check_token_budget(
            session,
            owner_token_hash=owner_hash,
            project_id=project["id"],
        )

    recorder = DbLlmCallRecorder(get_session_factory())
    recorder.record(
        {
            "project_id": project["id"],
            "run_id": "run_usage_test",
            "provider": "system",
            "adapter": "openai_like",
            "model": "fake-model",
            "source": "system_default",
            "tokens_in": 12,
            "tokens_out": 5,
            "ok": True,
        }
    )

    rows = {
        (row[0], row[1]): (row[2], row[3], row[4])
        for row in query(
            db_url,
            "SELECT scope, subject, tokens_in, tokens_out, calls FROM token_usage_daily "
            "WHERE day = %s::date",
            (_today_utc(),),
        )
    }
    assert rows[("owner", owner_hash)] == (12, 5, 1)
    assert rows[("global", "*")] == (12, 5, 1)
    assert query(
        db_url,
        "SELECT count(*) FROM llm_calls WHERE run_id = 'run_usage_test'",
    ) == [(1,)]


def test_milo_worker_rejects_run_when_budget_exhausted(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = provider_configured
    monkeypatch.setenv("DEMO_DAILY_TOKEN_BUDGET", "1")
    monkeypatch.setenv("DEMO_GLOBAL_DAILY_TOKEN_BUDGET", "1000000")
    reset_settings_cache()

    def _forbid_llm(*args, **kwargs):
        raise AssertionError("LLM runtime must not be called when budget is exhausted")

    monkeypatch.setattr("app.agent_runtime.dispatch.get_default_runtime", _forbid_llm)

    with TestClient(create_app()) as client:
        headers = owner_headers(bootstrap_cookie(client)[1])
        project, _agents = create_project(client, headers, db_url)
        conversation = create_conversation(client, headers, project["id"])
    owner_hash = _owner_hash(db_url)

    from app.core.db import get_session_factory
    from app.domain.messages import enqueue_message
    from app.domain.models import Conversation
    from app.worker import tasks

    session = get_session_factory()()
    try:
        conversation_row = session.get(Conversation, uuid.UUID(conversation["id"]))
        assert conversation_row is not None
        outcome = enqueue_message(
            session,
            conversation_row,
            content_raw="预算耗尽时发送",
            attachment_ids=[],
            source="chat",
            response_builder=lambda _message, payload: payload,
        )
        session.commit()
        event_id = outcome.inbox_event_id
    finally:
        session.close()
    assert event_id is not None
    _seed_usage(db_url, day=_today_utc(), owner_hash=owner_hash, tokens_in=1)

    worker_outcome = tasks.process_inbox(None, event_id)
    assert str(worker_outcome).endswith("failed")
    row = query(
        db_url,
        "SELECT status, error FROM messages WHERE content = '预算耗尽时发送'",
    )[0]
    assert row[0] == "failed"
    assert row[1]["code"] == "token_budget_exceeded"
