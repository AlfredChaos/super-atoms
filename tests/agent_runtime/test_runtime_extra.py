from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from runtime_support import agent_by_key

from app.agent_runtime.errors import MCPConfigurationError
from app.agent_runtime.mcp import (
    build_mcp_tools_for_agent,
    make_audit_hook,
    open_connectors,
)
from app.agent_runtime.recording import MemoryToolCallRecorder
from app.agent_runtime.runtime import AgentRuntime


class FakeMCPTools:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.name = kwargs.get("name")
        self.url = kwargs.get("url")
        self.include_tools = kwargs.get("include_tools")
        self.header_provider = kwargs.get("header_provider")
        self.initialized = False
        self.connected = 0
        self.closed = 0
        self.functions = {tool: object() for tool in (self.include_tools or [])}
        self.fail_connect = False

    async def connect(self) -> bool:
        self.connected += 1
        if self.fail_connect:
            return False
        self.initialized = True
        return True

    async def close(self) -> None:
        self.closed += 1
        self.initialized = False


def _make_account(session, owner_token_hash: str = "owner_hash_test", **overrides):
    from app.domain.models import ConnectorAccount

    defaults = {
        "owner_token_hash": owner_token_hash,
        "toolkit": "gmail",
        "external_account_id": "mock_gmail",
        "display_name": "Mock Gmail",
        "status": "connected",
        "scopes": [],
        "metadata_json": {
            "mcp_url": "http://127.0.0.1:9/mcp",
            "session_token": "mock-session-token",
        },
        "is_mock": True,
    }
    defaults.update(overrides)
    account = ConnectorAccount(id=uuid.uuid4(), **defaults)
    session.add(account)
    session.flush()
    return account


def _make_grant(
    session, *, agent_definition_id, account_id, tools, write_policy="deny", **overrides
):
    from app.domain.models import AgentToolGrant

    values = {
        "agent_definition_id": agent_definition_id,
        "kind": "connector",
        "connector_account_id": account_id,
        "provider_config_id": None,
        "toolkit": "gmail",
        "tools": list(tools),
        "write_policy": write_policy,
        "enabled": True,
    }
    values.update(overrides)
    grant = AgentToolGrant(id=uuid.uuid4(), **values)
    session.add(grant)
    session.flush()
    return grant


def test_no_grant_constructs_zero_mcp_tools(workspace_env, db_url) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    called = []
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        constructed = build_mcp_tools_for_agent(
            session,
            agent_definition_id=milo_id,
            owner_token_hash="owner_hash_test",
            mcp_factory=lambda **kwargs: called.append(kwargs),
        )
        assert constructed == []
        assert called == []
    finally:
        session.close()


def test_grant_whitelist_write_policy_headers_connect_close(workspace_env, db_url) -> None:
    import asyncio

    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session)
        grant = _make_grant(
            session,
            agent_definition_id=milo_id,
            account_id=account.id,
            tools=["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
            write_policy="deny",
        )
        session.commit()
        factory_calls = []

        def factory(**kwargs):
            factory_calls.append(kwargs)
            return FakeMCPTools(**kwargs)

        constructed = build_mcp_tools_for_agent(
            session,
            agent_definition_id=milo_id,
            owner_token_hash="owner_hash_test",
            mcp_factory=factory,
        )
        assert len(constructed) == 1
        item = constructed[0]
        # deny policy strips write tools
        assert item.effective_tools == ["GMAIL_FETCH_EMAILS"]
        assert item.blocked_write_tools == ["GMAIL_SEND_EMAIL"]
        assert item.is_mock is True
        assert factory_calls[0]["url"] == "http://127.0.0.1:9/mcp"
        assert factory_calls[0]["transport"] == "streamable-http"
        assert factory_calls[0]["include_tools"] == ["GMAIL_FETCH_EMAILS"]
        headers = item.mcp_tools.header_provider()
        assert headers == {
            "x-connector-account": str(account.id),
            "x-mock-connector": "true",
            "x-mock-session": "mock-session-token",
        }

        async def run_open():
            async with open_connectors(constructed) as opened:
                assert opened == [item]
                assert item.mcp_tools.connected == 1
                assert item.mcp_tools.initialized is True
            assert item.mcp_tools.closed == 1
            assert item.mcp_tools.initialized is False

        asyncio.run(run_open())

        # Failures are explicit (Agno would swallow them)
        item_fail = build_mcp_tools_for_agent(
            session,
            agent_definition_id=milo_id,
            owner_token_hash="owner_hash_test",
            mcp_factory=lambda **kwargs: FakeMCPTools(**kwargs),
        )[0]
        item_fail.mcp_tools.fail_connect = True

        async def run_fail():
            async with open_connectors([item_fail]):
                raise AssertionError("should have raised connect failure")

        with pytest.raises(MCPConfigurationError) as exc:
            asyncio.run(run_fail())
        assert exc.value.code == "connector_mcp_connect_failed"
        assert item_fail.mcp_tools.closed == 1
        assert grant.id is not None
    finally:
        session.close()


def test_grant_validation_errors_and_audit_hook(workspace_env, db_url) -> None:
    import asyncio

    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session)
        session.commit()

        def build_with(tools, *, policy="deny"):
            _make_grant(
                session,
                agent_definition_id=milo_id,
                account_id=account.id,
                tools=tools,
                write_policy=policy,
            )
            session.flush()
            return build_mcp_tools_for_agent(
                session,
                agent_definition_id=milo_id,
                owner_token_hash="owner_hash_test",
                mcp_factory=lambda **kwargs: FakeMCPTools(**kwargs),
            )

        with pytest.raises(MCPConfigurationError) as exc:
            build_with(["*"])
        assert exc.value.code == "connector_grant_invalid"
        session.rollback()

        # recreate account/grant after rollback
        account = _make_account(session)
        _make_grant(
            session,
            agent_definition_id=milo_id,
            account_id=account.id,
            tools=["UNKNOWN_TOOL"],
        )
        session.commit()
        with pytest.raises(MCPConfigurationError) as exc:
            build_mcp_tools_for_agent(
                session,
                agent_definition_id=milo_id,
                owner_token_hash="owner_hash_test",
                mcp_factory=lambda **kwargs: FakeMCPTools(**kwargs),
            )
        assert exc.value.code == "connector_tool_unknown"

        # only write tool + deny -> zero MCPTools
        from app.domain.models import AgentToolGrant

        for row in session.query(AgentToolGrant).all():
            session.delete(row)
        session.flush()
        called = []
        _make_grant(
            session,
            agent_definition_id=milo_id,
            account_id=account.id,
            tools=["GMAIL_SEND_EMAIL"],
            write_policy="deny",
        )
        session.commit()
        assert (
            build_mcp_tools_for_agent(
                session,
                agent_definition_id=milo_id,
                owner_token_hash="owner_hash_test",
                mcp_factory=lambda **kwargs: called.append(kwargs),
            )
            == []
        )
        assert called == []

        # disconnected account / cross-owner account / missing url
        account_other = _make_account(session, owner_token_hash="other_owner")
        disconnected = _make_account(session, status="pending")
        no_url = _make_account(session, metadata_json={"session_token": "t"})
        session.commit()
        for bad_account, expected_code in (
            (account_other, "connector_account_unavailable"),
            (disconnected, "connector_account_not_connected"),
            (no_url, "connector_account_unavailable"),
        ):
            for row in session.query(AgentToolGrant).all():
                session.delete(row)
            session.flush()
            _make_grant(
                session,
                agent_definition_id=milo_id,
                account_id=bad_account.id,
                tools=["GMAIL_FETCH_EMAILS"],
            )
            session.commit()
            with pytest.raises(MCPConfigurationError) as exc:
                build_mcp_tools_for_agent(
                    session,
                    agent_definition_id=milo_id,
                    owner_token_hash="owner_hash_test",
                    mcp_factory=lambda **kwargs: FakeMCPTools(**kwargs),
                )
            assert exc.value.code == expected_code

        # audit hook allow read + gate write approval
        for row in session.query(AgentToolGrant).all():
            session.delete(row)
        session.flush()
        _make_grant(
            session,
            agent_definition_id=milo_id,
            account_id=account.id,
            tools=["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
            write_policy="approval",
        )
        session.commit()
        constructed = build_mcp_tools_for_agent(
            session,
            agent_definition_id=milo_id,
            owner_token_hash="owner_hash_test",
            mcp_factory=lambda **kwargs: FakeMCPTools(**kwargs),
        )
        recorder = MemoryToolCallRecorder()
        from app.agent_runtime.tools import ToolContext

        context = ToolContext(
            run_id="run-mcp",
            agent_definition_id=str(milo_id),
            project_id=str(workspace_env["project_id"]),
        )
        hook = make_audit_hook(recorder, constructed, context=context)

        async def execute():
            async def read_tool(query: str = "") -> str:
                return f"emails:{query}"

            async def write_tool(to: str, body: str) -> str:
                raise AssertionError("write must not execute without approval")

            read_result = await hook(
                "GMAIL_FETCH_EMAILS", {"query": "invoice"}, read_tool, None
            )
            assert "emails:invoice" in read_result
            blocked = await hook(
                "GMAIL_SEND_EMAIL", {"to": "a@b", "body": "secret"}, write_tool, None
            )
            assert "approval_required" in blocked

        asyncio.run(execute())
        records = recorder.for_run("run-mcp")
        assert [record.tool_name for record in records] == [
            "GMAIL_FETCH_EMAILS",
            "GMAIL_SEND_EMAIL",
        ]
        assert records[0].ok is True and records[0].mock is True
        assert records[1].decision == "approval" and records[1].ok is False
        assert "secret" not in (records[1].arguments_summary or "")
    finally:
        session.close()


def test_mcp_dependency_missing_is_explicit(workspace_env, db_url, monkeypatch) -> None:
    import sys

    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session)
        _make_grant(
            session,
            agent_definition_id=milo_id,
            account_id=account.id,
            tools=["GMAIL_FETCH_EMAILS"],
        )
        session.commit()
        monkeypatch.setitem(sys.modules, "agno.tools.mcp", None)
        with pytest.raises(MCPConfigurationError) as exc:
            build_mcp_tools_for_agent(
                session,
                agent_definition_id=milo_id,
                owner_token_hash="owner_hash_test",
            )
        assert exc.value.code == "mcp_dependency_missing"
    finally:
        session.close()


def test_runtime_agent_without_grants_has_no_mcp(workspace_env, mock_llm, tmp_path: Path) -> None:
    mock_llm.state.reply_text = "ok"
    runtime = AgentRuntime(data_dir=tmp_path)
    result = runtime.start_run(workspace_env["agents"]["milo"], "hello", root=tmp_path / "draft")
    assert result.status == "completed"
    # mock saw only no extra tools (milo whitelist empty)
    assert mock_llm.state.requests[0]["tool_names"] == []


def test_cancel_is_cooperative_and_structured(workspace_env, mock_llm, tmp_path: Path) -> None:
    mock_llm.state.reply_text = "should not finish"
    runtime = AgentRuntime(data_dir=tmp_path)
    calls = {"count": 0}

    def cancel_check() -> bool:
        calls["count"] += 1
        return calls["count"] >= 2

    result = runtime.start_run(
        workspace_env["agents"]["milo"],
        "long task",
        root=tmp_path / "draft",
        cancel_check=cancel_check,
    )
    assert result.status == "cancelled"
    assert result.error is not None
    assert result.error["code"] == "run_cancelled"
    assert any(
        event.type == "run.step" and event.data["status"] == "failed"
        for event in result.events
    )
    cancel_payload = runtime.cancel("some-run")
    assert cancel_payload["cancelled"] is True
    assert cancel_payload["run_id"] == "some-run"
