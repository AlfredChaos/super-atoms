from __future__ import annotations

import json

import pytest
from agno.agent import Agent
from agno.models.openai import OpenAILike
from agno.tools.mcp import MCPTools

from t0_05.connectors import (
    AuditRecorder,
    ConnectorAccount,
    ConnectorError,
    ToolGrant,
    build_mcp_tools_for_agent,
    make_audit_hook,
    merge_ownership,
    open_connectors,
)


def make_account(
    *,
    account_id: str = "ca_gmail_1",
    toolkit: str = "gmail",
    mcp_url: str,
    owner: str = "owner_a",
    session_id: str = "mock-session-token",
    status: str = "connected",
) -> ConnectorAccount:
    return ConnectorAccount(
        id=account_id,
        owner_token_hash=owner,
        toolkit=toolkit,
        display_name=f"{toolkit}@mock.example.com",
        mcp_url=mcp_url,
        session_id=session_id,
        status=status,
        is_mock=True,
    )


def make_grant(
    *,
    tools: list[str],
    toolkit: str = "gmail",
    account_id: str = "ca_gmail_1",
    write_policy: str = "approval",
    enabled: bool = True,
    grant_id: str = "g_1",
    agent_id: str = "agent_milo",
) -> ToolGrant:
    return ToolGrant(
        id=grant_id,
        agent_definition_id=agent_id,
        connector_account_id=account_id,
        toolkit=toolkit,
        tools=tools,
        write_policy=write_policy,
        enabled=enabled,
    )


def make_agent(mock_llm, tools, hooks):
    model = OpenAILike(id="mock-model", api_key="sk-mock-not-real", base_url=mock_llm.base_url)
    return Agent(
        model=model,
        tools=tools,
        tool_hooks=hooks,
        telemetry=False,
        markdown=False,
        debug_mode=False,
    )


# ---------------------------------------------------------------------------
# Server protocol / tools list / include_tools / header_provider
# ---------------------------------------------------------------------------


async def test_mock_server_tools_list_and_include_tools_whitelist(mock_mcp_server, audit_recorder):
    account = make_account(mcp_url=mock_mcp_server.url)
    grant = make_grant(tools=["GMAIL_FETCH_EMAILS"])
    constructed = build_mcp_tools_for_agent(
        owner_token_hash="owner_a",
        grants=[grant],
        accounts=[account],
        timeout_seconds=5,
    )
    assert len(constructed) == 1
    connector = constructed[0]
    mcp_tools = connector.mcp_tools

    connected = await mcp_tools.connect()
    assert connected is True
    assert mcp_tools.initialized is True

    # Full tools/list on the server exposes all six mock tools.
    listed = await mcp_tools.session.list_tools()
    server_tools = sorted(tool.name for tool in (listed if isinstance(listed, list) else listed.tools))
    assert server_tools == [
        "GMAIL_FETCH_EMAILS",
        "GMAIL_SEND_EMAIL",
        "GOOGLECALENDAR_EVENTS_INSERT",
        "GOOGLECALENDAR_EVENTS_LIST",
        "SLACK_LIST_CHANNELS",
        "SLACK_SEND_MESSAGE",
    ]

    # Agent-visible toolkit functions are restricted by include_tools.
    assert sorted(mcp_tools.get_async_functions().keys()) == ["GMAIL_FETCH_EMAILS"]
    assert "GMAIL_SEND_EMAIL" not in mcp_tools.get_async_functions()
    assert "SLACK_SEND_MESSAGE" not in mcp_tools.get_async_functions()

    # header_provider ran during connect.
    assert connector.header_calls
    assert connector.header_calls[0]["run_id"] is None
    assert connector.header_calls[0]["header_keys"] == [
        "x-connector-account",
        "x-mock-connector",
        "x-mock-session",
    ]

    await mcp_tools.close()
    assert mcp_tools.initialized is False


async def test_missing_or_wrong_header_cannot_connect(mock_mcp_server):
    # Wrong session header: server middleware rejects the handshake.
    wrong = MCPTools(
        name="wrong-header",
        url=mock_mcp_server.url,
        transport="streamable-http",
        include_tools=["GMAIL_FETCH_EMAILS"],
        header_provider=lambda **_: {"x-mock-session": "wrong-token"},
        timeout_seconds=5,
    )
    connected = await wrong.connect()
    assert not connected
    assert wrong.initialized is False
    await wrong.close()

    # Missing handshake header entirely.
    missing = MCPTools(
        name="missing-header",
        url=mock_mcp_server.url,
        transport="streamable-http",
        include_tools=["GMAIL_FETCH_EMAILS"],
        timeout_seconds=5,
    )
    assert await missing.connect() is False
    assert missing.initialized is False


async def test_open_connectors_surfaces_connect_failure(mock_mcp_server):
    account = make_account(mcp_url=mock_mcp_server.url, session_id="wrong-session-token")
    grant = make_grant(tools=["GMAIL_FETCH_EMAILS"])
    constructed = build_mcp_tools_for_agent(
        owner_token_hash="owner_a",
        grants=[grant],
        accounts=[account],
        timeout_seconds=5,
    )
    with pytest.raises(ConnectorError) as exc_info:
        async with open_connectors(constructed):
            pass
    assert exc_info.value.code == "connector_mcp_connect_failed"


# ---------------------------------------------------------------------------
# Agent tool loop, audit hook, close()
# ---------------------------------------------------------------------------


async def test_agent_tools_call_audit_and_auto_close(mock_mcp_server, mock_llm, audit_recorder):
    account = make_account(mcp_url=mock_mcp_server.url)
    grant = make_grant(tools=["GMAIL_FETCH_EMAILS"], agent_id="agent_milo")
    constructed = build_mcp_tools_for_agent(
        owner_token_hash="owner_a",
        grants=[grant],
        accounts=[account],
        timeout_seconds=5,
    )
    connector = constructed[0]
    mcp_tools = connector.mcp_tools
    ownership = merge_ownership(constructed)
    hook = make_audit_hook(
        audit_recorder,
        ownership,
        agent_definition_id="agent_milo",
        ticket_id="t_1",
        approved_writes=[],
    )
    agent = make_agent(mock_llm, [mcp_tools], [hook])

    mock_llm.state.tool_call_name = "GMAIL_FETCH_EMAILS"
    mock_llm.state.tool_call_arguments = {"query": "invoice"}

    # Agno connects MCPTools at run start and closes the ones it connected.
    closed: list[str] = []
    original_close = mcp_tools.close

    async def spy_close():
        closed.append("closed")
        await original_close()

    mcp_tools.close = spy_close  # type: ignore[method-assign]

    response = await agent.arun("Find the invoice email in my Gmail")
    assert response.content == "pong"

    # Model saw only the whitelisted tool on the first leg, then a tool result.
    assert len(mock_llm.state.requests) == 2
    assert mock_llm.state.requests[0]["tool_names"] == ["GMAIL_FETCH_EMAILS"]
    assert "tool" in mock_llm.state.requests[1]["message_roles"]

    # close() ran at run end.
    assert closed == ["closed"]
    assert mcp_tools.initialized is False

    # header_provider called for connect and for the run.
    assert len(connector.header_calls) >= 2
    assert connector.header_calls[0]["run_id"] is None
    assert any(call["run_id"] == str(response.run_id) for call in connector.header_calls[1:])

    # Audit record shape matches ADR-0008 tool_calls fields.
    assert len(audit_recorder.records) == 1
    record = audit_recorder.records[0]
    assert record["run_id"] == str(response.run_id)
    assert record["session_id"] == str(response.session_id)
    assert record["ticket_id"] == "t_1"
    assert record["agent_definition_id"] == "agent_milo"
    assert record["connector_account_id"] == "ca_gmail_1"
    assert record["toolkit"] == "gmail"
    assert record["tool_name"] == "GMAIL_FETCH_EMAILS"
    assert record["tool_kind"] == "read"
    assert record["mock"] is True
    assert record["decision"] == "allow"
    assert record["approved_by"] is None
    assert record["ok"] is True
    assert "invoice" in record["arguments_summary"]
    assert "billing@example.com" in record["result_summary"]
    assert record["error_summary"] is None
    # Never leak session headers/token into audit rows.
    assert "mock-session-token" not in json.dumps(record)


async def test_open_connectors_closes_preconnected_tools(mock_mcp_server, mock_llm, audit_recorder):
    account = make_account(account_id="ca_slack_1", toolkit="slack", mcp_url=mock_mcp_server.url)
    grant = make_grant(
        tools=["SLACK_SEND_MESSAGE"],
        toolkit="slack",
        account_id="ca_slack_1",
        write_policy="approval",
        agent_id="agent_nova",
    )
    constructed = build_mcp_tools_for_agent(
        owner_token_hash="owner_a",
        grants=[grant],
        accounts=[account],
        timeout_seconds=5,
    )
    connector = constructed[0]
    mcp_tools = connector.mcp_tools
    hook = make_audit_hook(
        audit_recorder,
        merge_ownership(constructed),
        agent_definition_id="agent_nova",
        approved_writes=["SLACK_SEND_MESSAGE"],
    )
    agent = make_agent(mock_llm, [mcp_tools], [hook])
    mock_llm.state.tool_call_name = "SLACK_SEND_MESSAGE"
    mock_llm.state.tool_call_arguments = {"channel": "#general", "text": "secret message body 123"}

    closed: list[str] = []
    original_close = mcp_tools.close

    async def spy_close():
        closed.append("closed")
        await original_close()

    mcp_tools.close = spy_close  # type: ignore[method-assign]

    async with open_connectors(constructed):
        assert mcp_tools.initialized is True
        assert len(connector.header_calls) == 1
        response = await agent.arun("Send the update to Slack")
        assert response.content == "pong"
        # Pre-connected tools are NOT auto-closed by Agno; our context manager owns close().
        assert closed == []
        assert mcp_tools.initialized is True

    assert closed == ["closed"]
    assert mcp_tools.initialized is False

    assert len(audit_recorder.records) == 1
    record = audit_recorder.records[0]
    assert record["tool_name"] == "SLACK_SEND_MESSAGE"
    assert record["tool_kind"] == "write"
    assert record["decision"] == "allow"
    assert record["approved_by"] == "owner"
    assert record["ok"] is True
    # Sensitive argument value is redacted in the audit summary.
    assert "secret message body 123" not in record["arguments_summary"]
    assert "<redacted>" in record["arguments_summary"]
    assert "mock-msg-" in record["result_summary"]


async def test_write_tool_requires_approval_by_default(mock_mcp_server, mock_llm, audit_recorder):
    account = make_account(account_id="ca_slack_1", toolkit="slack", mcp_url=mock_mcp_server.url)
    grant = make_grant(
        tools=["SLACK_SEND_MESSAGE"],
        toolkit="slack",
        account_id="ca_slack_1",
        write_policy="approval",
        agent_id="agent_nova",
    )
    constructed = build_mcp_tools_for_agent(
        owner_token_hash="owner_a",
        grants=[grant],
        accounts=[account],
        timeout_seconds=5,
    )
    hook = make_audit_hook(
        audit_recorder,
        merge_ownership(constructed),
        agent_definition_id="agent_nova",
        approved_writes=[],
    )
    agent = make_agent(mock_llm, [constructed[0].mcp_tools], [hook])
    mock_llm.state.tool_call_name = "SLACK_SEND_MESSAGE"
    mock_llm.state.tool_call_arguments = {"channel": "#general", "text": "never send without approval"}

    await agent.arun("Post to Slack")

    assert len(audit_recorder.records) == 1
    record = audit_recorder.records[0]
    assert record["tool_kind"] == "write"
    assert record["decision"] == "approval"
    assert record["approved_by"] is None
    assert record["ok"] is False
    assert record["error_summary"] == "approval_required"
    assert record["result_summary"] is None
    assert "never send without approval" not in record["arguments_summary"]


# ---------------------------------------------------------------------------
# No grant / grant validation / write_policy=deny
# ---------------------------------------------------------------------------


def test_no_grant_builds_no_mcp_tools(mock_mcp_server):
    calls: list[dict] = []

    def factory(**kwargs):
        calls.append(kwargs)
        return object()

    account = make_account(mcp_url=mock_mcp_server.url)

    assert (
        build_mcp_tools_for_agent(
            owner_token_hash="owner_a", grants=[], accounts=[account], mcp_factory=factory
        )
        == []
    )
    assert (
        build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[make_grant(tools=["GMAIL_FETCH_EMAILS"], enabled=False)],
            accounts=[account],
            mcp_factory=factory,
        )
        == []
    )
    # A write only grant under write_policy=deny is fully denied: no MCPTools.
    assert (
        build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[make_grant(tools=["GMAIL_SEND_EMAIL"], write_policy="deny")],
            accounts=[account],
            mcp_factory=factory,
        )
        == []
    )
    assert calls == []


def test_grant_validation_errors(mock_mcp_server):
    account = make_account(mcp_url=mock_mcp_server.url)
    connected = make_account(account_id="ca_gmail_2", mcp_url=mock_mcp_server.url)

    def build(grants, accounts):
        return build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=grants,
            accounts=accounts,
            mcp_factory=lambda **kw: object(),
        )

    def code(grants, accounts) -> str:
        with pytest.raises(ConnectorError) as exc_info:
            build(grants, accounts)
        return exc_info.value.code

    assert code([make_grant(tools=["GMAIL_FETCH_EMAILS"], account_id="ca_missing")], [account]) == (
        "connector_account_unavailable"
    )
    assert code(
        [make_grant(tools=["GMAIL_FETCH_EMAILS"])],
        [make_account(mcp_url=mock_mcp_server.url, owner="owner_b")],
    ) == "connector_account_unavailable"
    assert code(
        [make_grant(tools=["GMAIL_FETCH_EMAILS"])],
        [make_account(mcp_url=mock_mcp_server.url, status="disconnected")],
    ) == "connector_account_not_connected"
    assert code(
        [make_grant(tools=["NOT_A_TOOL"])],
        [account],
    ) == "connector_tool_unknown"
    assert code([make_grant(tools=["*"])], [account]) == "connector_grant_invalid"
    assert code([make_grant(tools=[])], [account]) == "connector_grant_invalid"
    assert code(
        [make_grant(tools=["GMAIL_FETCH_EMAILS"], toolkit="slack", account_id="ca_gmail_1")],
        [account],
    ) == "connector_account_unavailable"
    assert connected  # second account exists for clarity


def test_write_policy_deny_excludes_write_tools_but_keeps_reads(mock_mcp_server):
    account = make_account(mcp_url=mock_mcp_server.url)
    grant = make_grant(
        tools=["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"],
        write_policy="deny",
    )
    captured: dict = {}

    def factory(**kwargs):
        captured.update(kwargs)
        return object()

    constructed = build_mcp_tools_for_agent(
        owner_token_hash="owner_a",
        grants=[grant],
        accounts=[account],
        mcp_factory=factory,
    )
    assert len(constructed) == 1
    assert captured["include_tools"] == ["GMAIL_FETCH_EMAILS"]
    assert constructed[0].effective_tools == ["GMAIL_FETCH_EMAILS"]
    assert constructed[0].blocked_write_tools == ["GMAIL_SEND_EMAIL"]


def test_audit_recorder_jsonl(tmp_path):
    recorder = AuditRecorder()
    recorder.record(run_id="r1", tool_name="GMAIL_FETCH_EMAILS", decision="allow", ok=True)
    recorder.record(run_id="r2", tool_name="SLACK_SEND_MESSAGE", decision="approval", ok=False)
    target = tmp_path / "audit.jsonl"
    recorder.write_jsonl(target)
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["run_id"] for line in lines] == ["r1", "r2"]
