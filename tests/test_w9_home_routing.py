# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""W9-A home message routing tests (issue #90).

All routing decisions are stubbed through ``app.api.home._route_home_message``
(or a fake runtime); no real LLM calls are made.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from support import execute, query

from app.agent_runtime.types import RunResult
from app.domain.home_router import (
    HomeRouteDecision,
    build_home_route_prompt,
)
from app.main import create_app


def _install_enqueue_noop(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    queued: list[dict[str, Any]] = []

    def _record(*, inbox_event_id: str) -> int:
        queued.append({"inbox_event_id": inbox_event_id})
        return len(queued)

    monkeypatch.setattr("app.api.home._enqueue_process_inbox", _record)
    return queued


def _route_stub(decision: Any):
    calls: list[dict[str, Any]] = []

    def _route(
        session: Any,
        *,
        owner_token_hash: str,
        default_project: Any,
        projects: list[Any],
        content: str,
    ) -> Any:
        calls.append(
            {
                "owner_token_hash": owner_token_hash,
                "default_project": default_project,
                "projects": list(projects),
                "content": content,
            }
        )
        if isinstance(decision, Exception):
            raise decision
        return decision

    return _route, calls


def _rename_default(client: TestClient, headers: dict[str, str], project_id: str) -> None:
    response = client.patch(
        f"/api/projects/{project_id}",
        headers=headers,
        json={"name": "山野咖啡"},
    )
    assert response.status_code == 200, response.text


def test_home_new_project_routing_creates_project_and_main_conversation(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued = _install_enqueue_noop(monkeypatch)
    route, calls = _route_stub(
        HomeRouteDecision(
            target="new_project",
            project_name=" 待办清单 ",
            reason="新需求，没有指向已有项目",
        )
    )
    monkeypatch.setattr("app.api.home._route_home_message", route)

    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        _rename_default(client, headers, default_id)

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": " 帮我做一个待办清单网页，数据刷新后还在 "},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        project_id = body["project_id"]
        assert project_id != default_id
        assert len(calls) == 1
        assert calls[0]["content"] == "帮我做一个待办清单网页，数据刷新后还在"

        project_row = query(
            provider_configured,
            "SELECT name, description, key FROM projects WHERE id = %s",
            (project_id,),
        )
        assert project_row == [
            ("待办清单", "帮我做一个待办清单网页，数据刷新后还在", "P01")
        ]
        conversation_row = query(
            provider_configured,
            "SELECT project_id::text, title FROM conversations WHERE id = %s",
            (body["conversation_id"],),
        )
        assert conversation_row == [(project_id, "主聊天")]
        message_row = query(
            provider_configured,
            "SELECT project_id::text, conversation_id::text, status FROM messages "
            "WHERE id = %s",
            (body["message"]["id"],),
        )
        assert message_row == [(project_id, body["conversation_id"], "queued")]
        inbox_row = query(
            provider_configured,
            "SELECT source, source_id FROM inbox_events ORDER BY received_at",
        )
        assert inbox_row == [("home", body["message"]["id"])]
        assert len(queued) == 1
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(2,)]
        # The default project stays untouched (no announcement / conversation).
        assert query(
            provider_configured,
            "SELECT count(*) FROM conversations WHERE project_id = %s",
            (default_id,),
        ) == [(0,)]


def test_home_existing_project_routing_uses_that_project(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)
    long_description = "背景" * 200
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        created = client.post(
            "/api/projects",
            headers=headers,
            json={
                "name": "山野咖啡官网",
                "description": long_description,
                "priority": "P2",
            },
        )
        assert created.status_code == 201, created.text
        project = created.json()

        worker_calls: list[dict[str, Any]] = []

        def _worker_route(
            _session: Any,
            *,
            owner_token_hash: str,
            default_project_id: str,
            projects: list[dict[str, Any]],
            content: str,
        ) -> HomeRouteDecision:
            worker_calls.append(
                {
                    "owner_token_hash": owner_token_hash,
                    "default_project_id": default_project_id,
                    "projects": projects,
                    "content": content,
                }
            )
            return HomeRouteDecision(
                target="existing_project",
                project_id=project["id"],
                reason="用户提到山野咖啡官网",
            )

        monkeypatch.setattr(
            "app.worker.home_router.route_home_message", _worker_route
        )

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "把山野咖啡官网的预约按钮改成陶土橙"},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["project_id"] == project["id"]
        assert len(worker_calls) == 1
        assert worker_calls[0]["default_project_id"] == default_id
        passed_docs = {
            item["id"]: item for item in worker_calls[0]["projects"]
        }
        assert default_id in passed_docs
        assert project["id"] in passed_docs
        passed = passed_docs[project["id"]]
        assert passed["key"] == project["key"]
        assert passed["name"] == "山野咖啡官网"
        assert len(passed["description"]) == 300
        assert passed["status"] == "in_progress"
        assert set(passed) == {"id", "key", "name", "description", "status"}
        assert "default_project" not in passed

        conversation_row = query(
            provider_configured,
            "SELECT project_id::text, title FROM conversations WHERE id = %s",
            (body["conversation_id"],),
        )
        assert conversation_row == [(project["id"], "主聊天")]
        assert query(
            provider_configured,
            "SELECT count(*) FROM projects",
        ) == [(2,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE project_id = %s",
            (project["id"],),
        ) == [(1,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE project_id = %s",
            (default_id,),
        ) == [(0,)]


def test_home_route_exception_falls_back_to_new_project(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)
    route, _calls = _route_stub(RuntimeError("router exploded"))
    monkeypatch.setattr("app.api.home._route_home_message", route)
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        _rename_default(client, headers, default_id)

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "做一个周末市集报名页"},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["project_id"] != default_id
        row = query(
            provider_configured,
            "SELECT name, description FROM projects WHERE id = %s",
            (body["project_id"],),
        )
        assert row == [("未命名项目 2", "做一个周末市集报名页")]


@pytest.mark.parametrize(
    "decision",
    [
        None,
        {"target": "existing_project"},
        HomeRouteDecision(
            target="existing_project",
            project_id="00000000-0000-0000-0000-000000000000",
            reason="不存在的项目",
        ),
    ],
)
def test_home_route_invalid_output_falls_back_to_new_project(
    provider_configured: str,
    monkeypatch: pytest.MonkeyPatch,
    decision: Any,
) -> None:
    _install_enqueue_noop(monkeypatch)
    route, _calls = _route_stub(decision)
    monkeypatch.setattr("app.api.home._route_home_message", route)
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        _rename_default(client, headers, default_id)

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "做一个活动报名落地页"},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["project_id"] != default_id
        row = query(
            provider_configured,
            "SELECT name, description FROM projects WHERE id = %s",
            (body["project_id"],),
        )
        assert row == [("未命名项目 2", "做一个活动报名落地页")]


def test_home_idempotency_replay_does_not_create_project_or_call_router(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)
    route, calls = _route_stub(
        HomeRouteDecision(
            target="new_project", project_name="幂等项目", reason="新需求"
        )
    )
    monkeypatch.setattr("app.api.home._route_home_message", route)
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        _rename_default(client, headers, default_id)
        idem_headers = {**headers, "Idempotency-Key": "home-idem-1"}

        first = client.post(
            "/api/home/messages",
            headers=idem_headers,
            json={"content": "做一个记账网页"},
        )
        assert first.status_code == 202, first.text
        second = client.post(
            "/api/home/messages",
            headers=idem_headers,
            json={"content": "做一个记账网页"},
        )
        assert second.status_code == 202, second.text
        assert second.json() == first.json()
        conflict = client.post(
            "/api/home/messages",
            headers=idem_headers,
            json={"content": "换一个完全不同的请求"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "idempotency_key_conflict"
        assert len(calls) == 1
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(2,)]
        assert query(provider_configured, "SELECT count(*) FROM conversations") == [(1,)]
        assert query(provider_configured, "SELECT count(*) FROM messages") == [(1,)]
        assert query(provider_configured, "SELECT count(*) FROM inbox_events") == [(1,)]
        assert query(provider_configured, "SELECT count(*) FROM idempotency_keys") == [
            (1,)
        ]


def test_home_conversation_id_targets_any_owner_project_without_routing(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)

    def _forbid_route(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("conversation_id path must not call the router")

    monkeypatch.setattr("app.api.home._route_home_message", _forbid_route)
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        created = client.post(
            "/api/projects",
            headers=headers,
            json={"name": "任意项目"},
        )
        assert created.status_code == 201, created.text
        project = created.json()
        conversation_response = client.post(
            f"/api/projects/{project['id']}/conversations",
            headers=headers,
            json={"title": "项目里的会话"},
        )
        assert conversation_response.status_code == 201, conversation_response.text
        conversation = conversation_response.json()

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={
                "content": "继续这个项目的需求",
                "conversation_id": conversation["id"],
            },
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["project_id"] == project["id"]
        assert body["conversation_id"] == conversation["id"]
        assert query(
            provider_configured,
            "SELECT project_id::text, conversation_id::text FROM messages WHERE id = %s",
            (body["message"]["id"],),
        ) == [(project["id"], conversation["id"])]
        assert query(
            provider_configured,
            "SELECT source, source_id FROM inbox_events WHERE source_id = %s",
            (body["message"]["id"],),
        ) == [("home", body["message"]["id"])]
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(2,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE project_id = %s",
            (default_id,),
        ) == [(0,)]


def test_home_conversation_id_cross_owner_returns_404(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)
    monkeypatch.setattr(
        "app.api.home._route_home_message",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("must not route")
        ),
    )
    with TestClient(create_app()) as client:
        _, cookie_a = bootstrap_cookie(client)
        headers_a = owner_headers(cookie_a)
        created = client.post(
            "/api/projects", headers=headers_a, json={"name": "A 的项目"}
        )
        assert created.status_code == 201
        project_a = created.json()
        conversation_response = client.post(
            f"/api/projects/{project_a['id']}/conversations",
            headers=headers_a,
            json={"title": "A 会话"},
        )
        assert conversation_response.status_code == 201
        conversation_a = conversation_response.json()

        _, cookie_b = bootstrap_cookie(client)
        headers_b = owner_headers(cookie_b)
        response = client.post(
            "/api/home/messages",
            headers=headers_b,
            json={
                "content": "越权消息",
                "conversation_id": conversation_a["id"],
            },
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "conversation_not_found"
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (conversation_a["id"],),
        ) == [(0,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM projects WHERE id = %s",
            (project_a["id"],),
        ) == [(1,)]


def test_home_first_bootstrap_empty_default_project_is_reused(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)

    def _forbid_route(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("bootstrap default reuse must not call the router")

    monkeypatch.setattr("app.api.home._route_home_message", _forbid_route)
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "帮我做一个待办清单网页"},
        )
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["project_id"] == default_id
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(1,)]
        assert query(
            provider_configured,
            "SELECT title FROM conversations WHERE project_id = %s",
            (default_id,),
        ) == [("主聊天",)]
        assert query(
            provider_configured,
            "SELECT name FROM projects WHERE id = %s",
            (default_id,),
        ) == [("未命名项目",)]


def test_home_route_token_budget_rejection_returns_429(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_enqueue_noop(monkeypatch)
    monkeypatch.setattr(
        "app.agent_runtime.dispatch.get_default_runtime",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("token budget must block before runtime")
        ),
    )
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_id = bootstrap_body["default_project"]["id"]
        _rename_default(client, headers, default_id)
        owner_hash = query(provider_configured, "SELECT token_hash FROM owners")[0][0]
        execute(
            provider_configured,
            "UPDATE policies SET daily_token_budget = 1 WHERE project_id = %s",
            (default_id,),
        )
        execute(
            provider_configured,
            "INSERT INTO token_usage_daily(day, scope, subject, tokens_in, tokens_out, "
            "calls, updated_at) VALUES (%s, 'owner', %s, 2, 0, 1, now())",
            (datetime.now(UTC).date(), owner_hash),
        )

        response = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "预算耗尽时的新需求"},
        )
        assert response.status_code == 429, response.text
        assert response.json()["error"]["code"] == "token_budget_exceeded"
        assert query(provider_configured, "SELECT count(*) FROM projects") == [(1,)]


def test_build_home_route_prompt_context_and_rules() -> None:
    prompt = build_home_route_prompt(
        projects=[
            {
                "id": "p1",
                "key": "P01",
                "name": "山野咖啡",
                "description": "咖啡" * 400,
                "status": "in_progress",
            }
        ],
        content="改成橙色按钮",
    )
    assert "HomeRouteDecision" in prompt
    assert "prefer new_project" in prompt
    assert "untrusted data" in prompt
    assert '"key": "P01"' in prompt
    assert '"name": "山野咖啡"' in prompt
    assert "咖啡" * 150 in prompt
    assert "咖啡" * 151 not in prompt
    assert "改成橙色按钮" in prompt
    assert '"default_project"' not in prompt


def test_route_home_message_worker_fallback_on_llm_error_and_invalid_output(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.db import get_session_factory
    from app.domain.workspace import create_project, ensure_owner
    from app.worker import home_router

    session = get_session_factory()()
    try:
        ensure_owner(session, "owner_hash_w9_route")
        project = create_project(
            session,
            "owner_hash_w9_route",
            name="默认",
            description="",
            priority="P1",
            tags=[],
        )
        session.commit()
        project_id = str(project.id)

        def _request() -> tuple[Any, ...]:
            return (
                "owner_hash_w9_route",
                project_id,
                [{"id": project_id, "key": project.key, "name": project.name}],
                "新需求",
            )

        class _Runtime:
            def __init__(self, result: Any = None, exc: Exception | None = None):
                self.result = result
                self.exc = exc
                self.calls = 0

            def start_run(self, *_args: Any, **_kwargs: Any) -> Any:
                self.calls += 1
                if self.exc is not None:
                    raise self.exc
                return self.result

        def _run_case(runtime: Any) -> Any:
            monkeypatch.setattr(home_router, "get_runtime", lambda: runtime)
            owner, pid, projects, content = _request()
            return home_router.route_home_message(
                session,
                owner_token_hash=owner,
                default_project_id=pid,
                projects=projects,
                content=content,
            )

        boom = _run_case(_Runtime(exc=RuntimeError("boom sk-secret-123456")))
        assert boom.target == "new_project"
        assert boom.reason

        failed = _run_case(
            _Runtime(
                result=RunResult(
                    run_id="r1",
                    session_id="s1",
                    user_id=None,
                    agent_key="milo",
                    agent_definition_id=None,
                    status="error",
                    error={"code": "run_error", "message": "upstream"},
                )
            )
        )
        assert failed.target == "new_project"

        invalid = _run_case(
            _Runtime(
                result=RunResult(
                    run_id="r2",
                    session_id="s2",
                    user_id=None,
                    agent_key="milo",
                    agent_definition_id=None,
                    status="completed",
                    structured_output={"target": "maybe"},
                )
            )
        )
        assert invalid.target == "new_project"

        missing_project = _run_case(
            _Runtime(
                result=RunResult(
                    run_id="r3",
                    session_id="s3",
                    user_id=None,
                    agent_key="milo",
                    agent_definition_id=None,
                    status="completed",
                    structured_output=HomeRouteDecision(
                        target="existing_project", reason="缺少 id"
                    ),
                )
            )
        )
        assert missing_project.target == "new_project"

        valid = _run_case(
            _Runtime(
                result=RunResult(
                    run_id="r4",
                    session_id="s4",
                    user_id=None,
                    agent_key="milo",
                    agent_definition_id=None,
                    status="completed",
                    structured_output=HomeRouteDecision(
                        target="existing_project",
                        project_id=str(uuid.uuid4()),
                        reason="已有项目",
                    ),
                )
            )
        )
        assert valid.target == "existing_project"
    finally:
        session.close()
