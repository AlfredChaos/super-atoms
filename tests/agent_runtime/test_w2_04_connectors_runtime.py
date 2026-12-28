"""W2-04 runtime connector integration: mock MCP, grants, HITL writes, connector-6.

Uses the deterministic mock MCP server (streamable-http) plus the scripted
loopback LLM server from ``runtime_support``. No external network is touched.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from runtime_support import agent_by_key

from app.agent_runtime.errors import MCPConfigurationError, RequestResolutionError
from app.agent_runtime.hitl import (
    create_requests_from_requirements,
    resume_from_request,
)
from app.agent_runtime.mcp import (
    build_mcp_tools_for_agent,
    make_audit_hook,
)
from app.agent_runtime.recording import MemoryToolCallRecorder, read_records_from_session
from app.agent_runtime.runtime import AgentRuntime
from app.agent_runtime.tools import ToolContext
from app.domain.connectors import replace_tool_grants
from app.mcp_mock.server import MOCK_STATE, build_app, reset_mock_state

MOCK_SESSION_TOKEN = "w2-04-test-mock-session"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def mock_mcp_server():
    reset_mock_state()
    logging.getLogger("fastmcp").setLevel(logging.WARNING)
    logging.getLogger("mcp").setLevel(logging.WARNING)
    port = _free_port()
    config = uvicorn.Config(
        build_app(MOCK_SESSION_TOKEN),
        host="127.0.0.1",
        port=port,
        log_level="error",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("mock MCP server failed to start")
        time.sleep(0.02)
    yield {"url": f"http://127.0.0.1:{port}/mcp", "token": MOCK_SESSION_TOKEN}
    server.should_exit = True
    thread.join(timeout=5)
    reset_mock_state()


def _make_account(
    session,
    *,
    toolkit: str,
    url: str,
    token: str = MOCK_SESSION_TOKEN,
    owner_token_hash: str = "owner_hash_test",
    status: str = "connected",
):
    from app.domain.models import ConnectorAccount

    account = ConnectorAccount(
        owner_token_hash=owner_token_hash,
        toolkit=toolkit,
        external_account_id=f"mock_{toolkit}",
        display_name=f"Mock {toolkit}",
        status=status,
        scopes=[],
        metadata_json={"mcp_url": url, "session_token": token},
        is_mock=True,
    )
    session.add(account)
    session.flush()
    return account


def _grant(
    session,
    *,
    agent_id: Any,
    account_id: Any,
    toolkit: str,
    tools: list[str],
    write_policy: str = "approval",
    owner_token_hash: str = "owner_hash_test",
):
    return replace_tool_grants(
        session,
        owner_token_hash,
        str(agent_id),
        [
            {
                "kind": "connector",
                "connector_account_id": str(account_id),
                "tools": list(tools),
                "write_policy": write_policy,
                "enabled": True,
            }
        ],
    )


def _tool_rows(db_session, run_id: str):
    session = db_session()
    try:
        tools, _ = read_records_from_session(session, run_id)
        # keep values readable after the session closes
        return [row for row in tools]
    finally:
        session.close()


def _pause_and_create_request(workspace_env, tmp_path: Path, paused):
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        created = create_requests_from_requirements(
            session,
            project_id=workspace_env["project_id"],
            requirements=paused.requirements,
            run_id=paused.run_id,
            session_id=paused.session_id,
            agent_key=paused.agent_key,
            agent_definition_id=paused.agent_definition_id,
            user_id=paused.user_id,
            root=paused.root,
        )
        session.commit()
        return created[0].request_id, created[0].card_id
    finally:
        session.close()


def test_granted_read_tool_executes_and_audits(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session, toolkit="gmail", url=mock_mcp_server["url"])
        _grant(
            session,
            agent_id=milo_id,
            account_id=account.id,
            toolkit="gmail",
            tools=["GMAIL_FETCH_EMAILS"],
            write_policy="deny",
        )
        session.commit()
        account_id = str(account.id)
    finally:
        session.close()

    mock_llm.state.tool_calls = [
        {"name": "GMAIL_FETCH_EMAILS", "arguments": {"query": "invoice"}}
    ]
    mock_llm.state.reply_text = "Found the invoice."
    runtime = AgentRuntime(data_dir=tmp_path / "data")
    result = runtime.start_run(
        workspace_env["agents"]["milo"], "check my invoice", root=tmp_path / "draft"
    )
    assert result.status == "completed", result.error
    assert result.content == "Found the invoice."
    assert mock_llm.state.requests[0]["tool_names"] == ["GMAIL_FETCH_EMAILS"]

    rows = _tool_rows(get_session_factory(), result.run_id)
    assert len(rows) == 1
    row = rows[0]
    assert row.tool_name == "GMAIL_FETCH_EMAILS"
    assert row.tool_kind == "read"
    assert row.decision == "allow"
    assert row.approved_by is None
    assert row.ok is True
    assert row.mock is True
    assert row.toolkit == "gmail"
    assert str(row.agent_definition_id) == str(milo_id)
    assert str(row.connector_account_id) == account_id
    assert row.run_id == result.run_id
    assert "invoice" in (row.arguments_summary or "")
    assert "structured_content" in (row.result_summary or "")
    assert "emails" in (row.result_summary or "")


def test_ungranted_and_other_agent_accounts_are_invisible_and_not_callable(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account_a = _make_account(session, toolkit="gmail", url=mock_mcp_server["url"])
        account_b = _make_account(session, toolkit="slack", url=mock_mcp_server["url"])
        # Only Milo gets account A (Gmail read). Account B gets no grant at all.
        _grant(
            session,
            agent_id=milo_id,
            account_id=account_a.id,
            toolkit="gmail",
            tools=["GMAIL_FETCH_EMAILS"],
            write_policy="deny",
        )
        session.commit()
        account_a_id = account_a.id
        account_b_id = account_b.id
    finally:
        session.close()

    mock_llm.state.tool_calls = [
        {"name": "GMAIL_FETCH_EMAILS", "arguments": {"query": "sync"}}
    ]
    mock_llm.state.reply_text = "done"
    runtime = AgentRuntime(data_dir=tmp_path / "data")
    result = runtime.start_run(
        workspace_env["agents"]["milo"], "read mail", root=tmp_path / "milo-draft"
    )
    assert result.status == "completed"
    milo_tools = mock_llm.state.requests[0]["tool_names"]
    assert milo_tools == ["GMAIL_FETCH_EMAILS"]
    assert "SLACK_LIST_CHANNELS" not in milo_tools

    # Scout has no grant: zero MCP tools visible, healthy run not broken.
    mock_llm.state.requests.clear()
    mock_llm.state.tool_calls = [{"name": "SLACK_LIST_CHANNELS", "arguments": {}}]
    scout_result = runtime.start_run(
        workspace_env["agents"]["scout"], "list channels", root=tmp_path / "scout-draft"
    )
    assert scout_result.status == "completed"
    scout_tools = mock_llm.state.requests[0]["tool_names"]
    assert not any(
        name.startswith(("GMAIL_", "GOOGLECALENDAR_", "SLACK_")) for name in scout_tools
    )

    # defense in depth: hook refuses a catalog tool that is not granted.
    session = get_session_factory()()
    try:
        constructed = build_mcp_tools_for_agent(
            session,
            agent_definition_id=milo_id,
            owner_token_hash="owner_hash_test",
        )
        assert len(constructed) == 1
        recorder = MemoryToolCallRecorder()
        context = ToolContext(
            run_id="run-denied",
            agent_definition_id=str(milo_id),
            project_id=str(workspace_env["project_id"]),
        )
        hook = make_audit_hook(recorder, constructed, context=context)

        async def call_unauthorized():
            called = {"value": False}

            async def forbidden(**kwargs):
                called["value"] = True
                return "should not run"

            output = await hook("SLACK_SEND_MESSAGE", {"channel": "x"}, forbidden, None)
            assert called["value"] is False
            assert "tool_not_granted" in output

        import asyncio

        asyncio.run(call_unauthorized())
        records = recorder.for_run("run-denied")
        assert len(records) == 1
        assert records[0].decision == "deny"
        assert records[0].ok is False
        assert records[0].tool_name == "SLACK_SEND_MESSAGE"
    finally:
        session.close()
    # Neither mock server tool was called for the ungranted account.
    assert MOCK_STATE["slack_messages"] == []
    assert account_b_id != account_a_id


def test_write_tool_requires_approval_and_approve_executes_with_audit(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session, toolkit="slack", url=mock_mcp_server["url"])
        _grant(
            session,
            agent_id=milo_id,
            account_id=account.id,
            toolkit="slack",
            tools=["SLACK_LIST_CHANNELS", "SLACK_SEND_MESSAGE"],
        )
        session.commit()
        account_id = str(account.id)
    finally:
        session.close()

    mock_llm.state.tool_calls = [
        {
            "name": "SLACK_SEND_MESSAGE",
            "arguments": {"channel": "C_MOCK_1", "text": "hello team"},
        }
    ]
    mock_llm.state.reply_text = "Message sent."
    runtime = AgentRuntime(data_dir=tmp_path / "data")
    paused = runtime.start_run(
        workspace_env["agents"]["milo"], "send slack", root=tmp_path / "draft"
    )
    assert paused.status == "paused", paused.error
    assert len(paused.requirements) == 1
    req = paused.requirements[0]
    assert req.kind == "approval"
    assert req.tool_name == "SLACK_SEND_MESSAGE"
    assert req.tool_args == {"channel": "C_MOCK_1", "text": "hello team"}
    # unapproved write must not execute (connector-6: 0 unapproved writes)
    assert MOCK_STATE["slack_messages"] == []

    rows = _tool_rows(get_session_factory(), paused.run_id)
    assert len(rows) == 1
    assert rows[0].decision == "approval"
    assert rows[0].ok is False
    assert rows[0].approved_by is None
    assert rows[0].tool_kind == "write"
    assert str(rows[0].connector_account_id) == account_id
    assert "hello team" not in (rows[0].arguments_summary or "")

    request_id, card_id = _pause_and_create_request(workspace_env, tmp_path, paused)

    runtime2 = AgentRuntime(data_dir=tmp_path / "data")
    session = get_session_factory()()
    try:
        resumed = resume_from_request(
            session, runtime2, request_id, "approve", "looks good"
        )
    finally:
        session.close()
    assert resumed.accepted is True, resumed.error
    assert resumed.run_result is not None
    assert resumed.run_result.status == "completed", resumed.run_result.error
    assert resumed.run_result.content == "Message sent."
    assert len(MOCK_STATE["slack_messages"]) == 1
    assert MOCK_STATE["slack_messages"][0]["channel"] == "C_MOCK_1"
    assert str(MOCK_STATE["slack_messages"][0]["account"]) == account_id

    rows = _tool_rows(get_session_factory(), paused.run_id)
    assert [row.decision for row in rows] == ["approval", "allow"]
    allow_row = rows[1]
    assert allow_row.tool_name == "SLACK_SEND_MESSAGE"
    assert allow_row.approved_by == "owner"
    assert allow_row.ok is True
    assert allow_row.tool_kind == "write"
    assert str(allow_row.connector_account_id) == account_id
    assert str(allow_row.agent_definition_id) == str(milo_id)
    assert allow_row.run_id == paused.run_id
    assert "hello team" not in (allow_row.arguments_summary or "")
    assert card_id


def test_write_tool_deny_cancel_and_expiry_never_execute(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import Card, Request

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session, toolkit="slack", url=mock_mcp_server["url"])
        _grant(
            session,
            agent_id=milo_id,
            account_id=account.id,
            toolkit="slack",
            tools=["SLACK_SEND_MESSAGE"],
        )
        session.commit()
    finally:
        session.close()

    def start_paused(draft_name: str):
        mock_llm.state.tool_calls = [
            {
                "name": "SLACK_SEND_MESSAGE",
                "arguments": {"channel": "C_MOCK_2", "text": "should not send"},
            }
        ]
        mock_llm.state.reply_text = "Handled."
        runtime = AgentRuntime(data_dir=tmp_path / "data")
        paused = runtime.start_run(
            workspace_env["agents"]["milo"], "send", root=tmp_path / draft_name
        )
        assert paused.status == "paused", paused.error
        request_id, _card_id = _pause_and_create_request(workspace_env, tmp_path, paused)
        return runtime, paused, request_id

    # 1) owner rejects -> run completes, write never executes, deny audited
    runtime, paused, request_id = start_paused("deny-draft")
    session = get_session_factory()()
    try:
        denied = resume_from_request(session, runtime, request_id, "deny", "nope")
    finally:
        session.close()
    assert denied.accepted is True, denied.error
    assert MOCK_STATE["slack_messages"] == []
    rows = _tool_rows(get_session_factory(), paused.run_id)
    assert [row.decision for row in rows] == ["approval", "deny"]
    assert rows[1].approved_by == "owner"
    assert rows[1].ok is False
    assert rows[1].error_summary == "rejected_by_owner"
    assert all(row.approved_by != "owner" or row.decision == "deny" for row in rows)

    # 2) expired request -> explicit request_expired, never executes
    _runtime2, paused2, request_id2 = start_paused("expired-draft")
    session = get_session_factory()()
    try:
        req = session.get(Request, __import__("uuid").UUID(request_id2))
        assert req is not None
        req.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
        with pytest.raises(RequestResolutionError) as exc:
            resume_from_request(session, runtime, request_id2, "approve", "late")
        assert exc.value.code == "request_expired"
    finally:
        session.close()
    assert MOCK_STATE["slack_messages"] == []
    rows2 = _tool_rows(get_session_factory(), paused2.run_id)
    assert [row.decision for row in rows2] == ["approval"]

    # 3) cancelled request -> explicit request_cancelled, never executes
    _runtime3, paused3, request_id3 = start_paused("cancel-draft")
    session = get_session_factory()()
    try:
        req = session.get(Request, __import__("uuid").UUID(request_id3))
        assert req is not None
        req.status = "cancelled"
        card = session.get(Card, req.card_id) if req.card_id else None
        if card is not None:
            card.state = "cancelled"
        session.commit()
        with pytest.raises(RequestResolutionError) as exc:
            resume_from_request(session, runtime, request_id3, "approve", "too late")
        assert exc.value.code == "request_cancelled"
    finally:
        session.close()
    assert MOCK_STATE["slack_messages"] == []
    rows3 = _tool_rows(get_session_factory(), paused3.run_id)
    assert [row.decision for row in rows3] == ["approval"]
    # connector-6: zero unapproved / zero writes overall
    allowed_writes = [
        row for row in rows + rows2 + rows3 if row.tool_kind == "write" and row.decision == "allow"
    ]
    assert allowed_writes == []


def test_write_policy_deny_excludes_write_tool_from_model(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session, toolkit="slack", url=mock_mcp_server["url"])
        _grant(
            session,
            agent_id=milo_id,
            account_id=account.id,
            toolkit="slack",
            tools=["SLACK_LIST_CHANNELS", "SLACK_SEND_MESSAGE"],
            write_policy="deny",
        )
        session.commit()
    finally:
        session.close()

    mock_llm.state.tool_calls = [
        {"name": "SLACK_SEND_MESSAGE", "arguments": {"channel": "C_MOCK_1", "text": "no"}}
    ]
    mock_llm.state.reply_text = "ok"
    runtime = AgentRuntime(data_dir=tmp_path / "data")
    result = runtime.start_run(
        workspace_env["agents"]["milo"], "try write", root=tmp_path / "draft"
    )
    assert result.status == "completed"
    # write tool not even offered to the model (write_policy=deny)
    visible = mock_llm.state.requests[0]["tool_names"]
    assert visible == ["SLACK_LIST_CHANNELS"]
    assert MOCK_STATE["slack_messages"] == []
    rows = _tool_rows(get_session_factory(), result.run_id)
    assert all(row.tool_name != "SLACK_SEND_MESSAGE" for row in rows)


def test_mcp_lifecycle_close_and_connect_error_is_visible(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    from agno.tools.mcp import MCPTools

    from app.core.db import get_session_factory

    calls = {"built": 0, "closed": 0}

    class TrackingMCPTools(MCPTools):
        async def close(self) -> None:
            calls["closed"] += 1
            await super().close()

    def factory(**kwargs: Any):
        calls["built"] += 1
        return TrackingMCPTools(**kwargs)

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(
            session, toolkit="gmail", url=mock_mcp_server["url"], token="wrong-token"
        )
        _grant(
            session,
            agent_id=milo_id,
            account_id=account.id,
            toolkit="gmail",
            tools=["GMAIL_FETCH_EMAILS"],
        )
        session.commit()
    finally:
        session.close()

    mock_llm.state.reply_text = "should not be called"
    runtime = AgentRuntime(data_dir=tmp_path / "data", mcp_factory=factory)
    result = runtime.start_run(
        workspace_env["agents"]["milo"], "read", root=tmp_path / "bad-draft"
    )
    assert result.status == "error"
    assert result.error is not None
    assert result.error["code"] == "connector_mcp_connect_failed"
    assert result.error["message"]
    assert calls["built"] == 1 and calls["closed"] >= 1
    # error is surfaced as a failed run step, not silently dropped
    assert any(
        event.type == "run.step" and event.data.get("status") == "failed"
        for event in result.events
    )
    # model never ran with a silently downgraded tool-less setup
    assert mock_llm.state.requests == []

    # healthy run closes connectors after completion
    calls["built"] = 0
    calls["closed"] = 0
    from app.domain.models import ConnectorAccount

    session = get_session_factory()()
    try:
        account = session.query(ConnectorAccount).filter_by(toolkit="gmail").one()
        account.metadata_json = {
            "mcp_url": mock_mcp_server["url"],
            "session_token": MOCK_SESSION_TOKEN,
        }
        session.commit()
    finally:
        session.close()
    mock_llm.state.tool_calls = [
        {"name": "GMAIL_FETCH_EMAILS", "arguments": {"query": "x"}}
    ]
    mock_llm.state.reply_text = "ok"
    runtime2 = AgentRuntime(data_dir=tmp_path / "data", mcp_factory=factory)
    ok = runtime2.start_run(
        workspace_env["agents"]["milo"], "read", root=tmp_path / "good-draft"
    )
    assert ok.status == "completed", ok.error
    assert calls["built"] == 1
    assert calls["closed"] >= 1


def test_disconnected_account_is_explicit_error(
    workspace_env, db_url, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import AgentToolGrant

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(
            session,
            toolkit="gmail",
            url="http://127.0.0.1:9/mcp",
            status="connected",
        )
        # Grant is valid at grant time; the account later breaks/disconnects.
        grant = AgentToolGrant(
            agent_definition_id=milo_id,
            kind="connector",
            connector_account_id=account.id,
            toolkit="gmail",
            tools=["GMAIL_FETCH_EMAILS"],
            write_policy="approval",
            enabled=True,
        )
        session.add(grant)
        session.flush()
        account.status = "error"
        session.commit()
        with pytest.raises(MCPConfigurationError) as exc:
            build_mcp_tools_for_agent(
                session,
                agent_definition_id=milo_id,
                owner_token_hash="owner_hash_test",
            )
        assert exc.value.code == "connector_account_not_connected"
    finally:
        session.close()

    runtime = AgentRuntime(data_dir=tmp_path / "data")
    with pytest.raises(MCPConfigurationError) as exc:
        runtime.start_run(
            workspace_env["agents"]["milo"], "read", root=tmp_path / "draft"
        )
    assert exc.value.code == "connector_account_not_connected"


def test_multiple_accounts_use_isolated_tools_and_close_all(
    workspace_env, mock_llm, mock_mcp_server, tmp_path: Path
) -> None:
    """Two granted accounts -> two MCPTools with distinct headers, both closed."""
    from agno.tools.mcp import MCPTools

    from app.core.db import get_session_factory

    state: dict[str, Any] = {"instances": []}

    class RecordingMCPTools(MCPTools):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            state["instances"].append(self)

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        gmail = _make_account(session, toolkit="gmail", url=mock_mcp_server["url"])
        slack = _make_account(session, toolkit="slack", url=mock_mcp_server["url"])
        # Grant both accounts to one agent via one PUT-equivalent call.
        from app.domain.connectors import replace_tool_grants

        replace_tool_grants(
            session,
            "owner_hash_test",
            str(milo_id),
            [
                {
                    "kind": "connector",
                    "connector_account_id": str(gmail.id),
                    "tools": ["GMAIL_FETCH_EMAILS"],
                    "write_policy": "deny",
                },
                {
                    "kind": "connector",
                    "connector_account_id": str(slack.id),
                    "tools": ["SLACK_LIST_CHANNELS"],
                    "write_policy": "deny",
                },
            ],
        )
        session.commit()
        gmail_id, slack_id = str(gmail.id), str(slack.id)
    finally:
        session.close()

    mock_llm.state.tool_calls = [
        {"name": "GMAIL_FETCH_EMAILS", "arguments": {"query": "invoice"}}
    ]
    mock_llm.state.reply_text = "ok"
    runtime = AgentRuntime(
        data_dir=tmp_path / "data", mcp_factory=lambda **kwargs: RecordingMCPTools(**kwargs)
    )
    result = runtime.start_run(
        workspace_env["agents"]["milo"], "read", root=tmp_path / "draft"
    )
    assert result.status == "completed", result.error
    assert sorted(mock_llm.state.requests[0]["tool_names"]) == [
        "GMAIL_FETCH_EMAILS",
        "SLACK_LIST_CHANNELS",
    ]
    assert len(state["instances"]) == 2
    headers_by_account = {}
    for tools in state["instances"]:
        headers = tools.header_provider()
        headers_by_account[headers["x-connector-account"]] = tools
        assert tools.initialized is False  # closed at run end
    assert set(headers_by_account) == {gmail_id, slack_id}


def test_audit_record_carries_ticket_and_assignment_fields(
    workspace_env, mock_mcp_server
) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(session, toolkit="gmail", url=mock_mcp_server["url"])
        _grant(
            session,
            agent_id=milo_id,
            account_id=account.id,
            toolkit="gmail",
            tools=["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
            write_policy="approval",
        )
        session.commit()
        account_id = str(account.id)
        constructed = build_mcp_tools_for_agent(
            session,
            agent_definition_id=milo_id,
            owner_token_hash="owner_hash_test",
        )
        recorder = MemoryToolCallRecorder()
        context = ToolContext(
            run_id="run-audit",
            project_id=str(workspace_env["project_id"]),
            ticket_id="ticket-123",
            assignment_id="assignment-456",
            agent_definition_id=str(milo_id),
        )
        hook = make_audit_hook(
            recorder, constructed, context=context, approved_writes={"GMAIL_SEND_EMAIL"}
        )

        import asyncio

        async def call_both():
            async def read_tool(query: str = "") -> str:
                return "mail"

            async def write_tool(to: str = "", subject: str = "", body: str = "") -> str:
                return "sent"

            await hook("GMAIL_FETCH_EMAILS", {"query": "q"}, read_tool, None)
            await hook(
                "GMAIL_SEND_EMAIL",
                {"to": "a@b", "subject": "s", "body": "secret-body"},
                write_tool,
                None,
            )

        asyncio.run(call_both())
    finally:
        session.close()

    records = recorder.for_run("run-audit")
    assert len(records) == 2
    read_row, write_row = records
    assert read_row.ticket_id == "ticket-123"
    assert read_row.assignment_id == "assignment-456"
    assert read_row.connector_account_id == account_id
    assert read_row.run_id == "run-audit"
    assert read_row.decision == "allow" and read_row.ok is True
    assert write_row.approved_by == "owner"
    assert write_row.decision == "allow" and write_row.ok is True
    assert write_row.ticket_id == "ticket-123"
    assert "secret-body" not in (write_row.arguments_summary or "")


def test_real_account_without_composio_key_fails_explicitly(workspace_env, db_url) -> None:
    from app.core.db import get_session_factory
    from app.domain.models import AgentToolGrant

    session = get_session_factory()()
    try:
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        account = _make_account(
            session, toolkit="gmail", url="https://mcp.example.invalid/mcp"
        )
        account.is_mock = False
        grant = AgentToolGrant(
            agent_definition_id=milo_id,
            kind="connector",
            connector_account_id=account.id,
            toolkit="gmail",
            tools=["GMAIL_FETCH_EMAILS"],
            write_policy="approval",
            enabled=True,
        )
        session.add(grant)
        session.commit()
        with pytest.raises(MCPConfigurationError) as exc:
            build_mcp_tools_for_agent(
                session,
                agent_definition_id=milo_id,
                owner_token_hash="owner_hash_test",
            )
        assert exc.value.code == "connector_unavailable"
    finally:
        session.close()
