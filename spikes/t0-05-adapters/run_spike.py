"""T0-05 spike evidence runner.

Produces `evidence/t0_05_evidence.json` from live runs against local mock
endpoints (no real API keys, no external network). Run:

    .venv/bin/python run_spike.py
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import importlib.metadata
import json
import os
import platform
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agno.agent import Agent
from agno.models.openai import OpenAILike

from t0_05.assets import ALLOWED_MIMES, AssetStoreError, LocalDirAssetStore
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
from t0_05.harness import start_mock_mcp_server
from t0_05.mock_llm import MockLLMServer
from t0_05.providers import (
    DEFAULT_REQUIRED_CAPABILITIES,
    AgentModelConfig,
    ProviderConfig,
    ProviderError,
    build_model,
    llm_call_record,
    resolve_provider,
    seed_provider_configs,
    test_connection,
)

SPIKE_DIR = Path(__file__).resolve().parent
EVIDENCE_PATH = SPIKE_DIR / "evidence" / "t0_05_evidence.json"

FULL_CAPS = {
    "tool_calling": True,
    "structured_output": True,
    "streaming": True,
    "vision": False,
}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
HTML = b"<!doctype html><html><body><script>alert(1)</script></body></html>"
SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"


def versions() -> dict[str, str]:
    result = {"python": platform.python_version()}
    for package in ("agno", "mcp", "fastmcp", "openai", "pydantic"):
        try:
            result[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            result[package] = "not-installed"
    return result


# ---------------------------------------------------------------------------
# Provider Registry evidence
# ---------------------------------------------------------------------------


def system_deepseek(**overrides: Any) -> ProviderConfig:
    data: dict[str, Any] = dict(
        id="sys_deepseek",
        kind="llm",
        scope="system",
        adapter="deepseek",
        label="DeepSeek (system default)",
        api_key_ref="DEEPSEEK_API_KEY",
        default_model="deepseek-chat",
        capabilities=FULL_CAPS,
        enabled=True,
        is_default=True,
    )
    data.update(overrides)
    return ProviderConfig(**data)


def owner_provider(*, owner: str = "owner_a", **overrides: Any) -> ProviderConfig:
    data: dict[str, Any] = dict(
        id="pc_owner_mock",
        kind="llm",
        scope="owner",
        owner_token_hash=owner,
        adapter="openai_like",
        label="Owner mock",
        base_url="http://127.0.0.1:1/v1",
        api_key_ref="MOCK_LLM_KEY",
        default_model="mock-model",
        capabilities=FULL_CAPS,
        enabled=True,
        is_default=True,
    )
    data.update(overrides)
    return ProviderConfig(**data)


def _matrix_case(
    case: str,
    providers: list[ProviderConfig],
    *,
    owner: str = "owner_a",
    model_config: AgentModelConfig | None = None,
    required: tuple[str, ...] = (),
    kind: str = "llm",
) -> dict[str, Any]:
    input_summary = {
        "owner_token_hash": owner,
        "kind": kind,
        "agent_model_config": model_config.model_dump() if model_config else None,
        "required_capabilities": list(required),
        "visible_provider_ids": [
            p.id
            for p in providers
            if p.scope == "system" or p.owner_token_hash == owner
        ],
        "system_defaults": [p.id for p in providers if p.kind == kind and p.scope == "system" and p.is_default],
        "owner_defaults": [
            p.id
            for p in providers
            if p.kind == kind and p.scope == "owner" and p.owner_token_hash == owner and p.is_default
        ],
    }
    try:
        resolved = resolve_provider(
            providers,
            owner_token_hash=owner,
            kind=kind,  # type: ignore[arg-type]
            model_config=model_config,
            required_capabilities=required,
        )
        result: dict[str, Any] = {"ok": True, "resolved": resolved.public_dict()}
    except ProviderError as exc:
        result = {"ok": False, "error": exc.to_dict()}
    return {"case": case, "input": input_summary, "output": result}


async def gather_provider_evidence() -> dict[str, Any]:
    seeds = seed_provider_configs()
    matrix: list[dict[str, Any]] = []

    matrix.append(
        _matrix_case(
            "agent_explicit_owner_provider",
            [system_deepseek(), owner_provider()],
            model_config=AgentModelConfig(
                provider_config_id="pc_owner_mock",
                model="agent-model",
                params={"temperature": 0.2},
            ),
            required=("tool_calling", "structured_output"),
        )
    )
    matrix.append(
        _matrix_case(
            "agent_explicit_system_provider_model_override",
            [system_deepseek(), owner_provider()],
            model_config=AgentModelConfig(provider_config_id="sys_deepseek", model="deepseek-v4-pro"),
        )
    )
    matrix.append(
        _matrix_case(
            "owner_default",
            [system_deepseek(), owner_provider()],
            model_config=AgentModelConfig(),
        )
    )
    matrix.append(
        _matrix_case(
            "system_default",
            [system_deepseek(), owner_provider(is_default=False)],
        )
    )
    matrix.append(_matrix_case("missing_all", []))
    matrix.append(
        _matrix_case(
            "missing_explicit_provider_id_no_fallback",
            [system_deepseek(), owner_provider()],
            model_config=AgentModelConfig(provider_config_id="pc_missing"),
        )
    )
    matrix.append(
        _matrix_case(
            "cross_owner_explicit_no_fallback",
            [system_deepseek(), owner_provider(owner="owner_b")],
            model_config=AgentModelConfig(provider_config_id="pc_owner_mock"),
        )
    )
    matrix.append(
        _matrix_case(
            "disabled_explicit_no_fallback",
            [system_deepseek(), owner_provider(), owner_provider(id="pc_disabled", enabled=False, is_default=False)],
            model_config=AgentModelConfig(provider_config_id="pc_disabled"),
        )
    )
    matrix.append(
        _matrix_case(
            "capability_missing_no_fallback",
            [
                system_deepseek(),
                owner_provider(
                    id="pc_no_structured",
                    capabilities={"tool_calling": True, "structured_output": False, "streaming": True},
                ),
            ],
            model_config=AgentModelConfig(provider_config_id="pc_no_structured"),
            required=("tool_calling", "structured_output"),
        )
    )
    matrix.append(
        _matrix_case(
            "missing_default_model",
            [owner_provider(default_model=None)],
        )
    )
    media_provider = ProviderConfig(
        id="pc_media",
        kind="media",
        scope="owner",
        owner_token_hash="owner_a",
        adapter="mock",
        label="media",
        api_key_ref="MOCK_MEDIA_API_KEY",
        default_model="mock-media-1",
    )
    matrix.append(
        _matrix_case(
            "wrong_kind_explicit",
            [system_deepseek(), media_provider],
            model_config=AgentModelConfig(provider_config_id="pc_media"),
        )
    )
    matrix.append(
        _matrix_case(
            "multiple_owner_defaults",
            [system_deepseek(), owner_provider(id="pc_a"), owner_provider(id="pc_b")],
        )
    )

    probes: dict[str, Any] = {}
    with MockLLMServer() as mock_llm:
        env = {"MOCK_LLM_KEY": "sk-mock-not-real", "DEEPSEEK_API_KEY": "sk-dummy-deepseek"}
        ol_resolved = resolve_provider(
            [owner_provider(base_url=mock_llm.base_url)],
            owner_token_hash="owner_a",
            required_capabilities=("tool_calling", "structured_output"),
        )
        ol_result = await test_connection(ol_resolved, env=env)
        probes["openai_like_mock_endpoint"] = {
            "endpoint": mock_llm.base_url,
            "is_mock": True,
            "result": ol_result,
            "observed_http": {
                "request_count": len(mock_llm.state.requests),
                "model": mock_llm.state.requests[-1]["model"] if mock_llm.state.requests else None,
                "has_auth_header": mock_llm.state.requests[-1]["has_auth_header"] if mock_llm.state.requests else None,
                "adapter_class": type(build_model(ol_resolved, env=env)).__name__,
            },
        }
        probes["llm_call_record"] = llm_call_record(
            ol_resolved,
            ok=bool(ol_result["ok"]),
            latency_ms=int(ol_result["latency_ms"]),
            run_id="run_t0_05_demo",
        )

        mock_llm.state.reset()
        ds_resolved = resolve_provider(
            [system_deepseek(base_url=mock_llm.base_url)],
            owner_token_hash="owner_a",
            required_capabilities=("tool_calling", "structured_output"),
        )
        ds_result = await test_connection(ds_resolved, env=env)
        ds_model = build_model(ds_resolved, env=env)
        probes["deepseek_native_against_mock_base_url"] = {
            "endpoint": mock_llm.base_url,
            "is_mock": True,
            "adapter_class": type(ds_model).__name__,
            "result": ds_result,
            "observed_http": {
                "request_count": len(mock_llm.state.requests),
                "model": mock_llm.state.requests[-1]["model"] if mock_llm.state.requests else None,
            },
        }

        # Real DeepSeek: no real key -> unverified; never store or echo key.
        real_key_present = bool(os.environ.get("DEEPSEEK_API_KEY"))
        if real_key_present:
            ds_real = resolve_provider([system_deepseek()], owner_token_hash="owner_a")
            real_result = await test_connection(ds_real)
            probes["deepseek_real_endpoint"] = {
                "status": "verified" if real_result["ok"] else "failed",
                "endpoint": "https://api.deepseek.com",
                "result": {**real_result, "response_preview": None},
            }
        else:
            probes["deepseek_real_endpoint"] = {
                "status": "unverified",
                "endpoint": "https://api.deepseek.com",
                "reason": "DEEPSEEK_API_KEY is not set in this environment; only mock base_url path was exercised.",
            }

        # Explicit error probes.
        def code_of(result: dict[str, Any]) -> dict[str, Any]:
            return {
                "ok": result["ok"],
                "adapter": result["adapter"],
                "model": result["model"],
                "error": result["error"],
            }

        probes["missing_key"] = code_of(
            await test_connection(
                resolve_provider([system_deepseek()], owner_token_hash="owner_a"),
                env={},
            )
        )
        probes["missing_dependency_anthropic"] = code_of(
            await test_connection(
                resolve_provider(
                    [
                        ProviderConfig(
                            id="pc_anthropic",
                            scope="owner",
                            owner_token_hash="owner_a",
                            adapter="anthropic",
                            label="Anthropic",
                            api_key_ref="ANTHROPIC_API_KEY",
                            default_model="claude-sonnet-4-5",
                            capabilities=FULL_CAPS,
                            is_default=True,
                        )
                    ],
                    owner_token_hash="owner_a",
                ),
                env={"ANTHROPIC_API_KEY": "dummy"},
            )
        )
        probes["openai_like_missing_base_url"] = code_of(
            await test_connection(
                resolve_provider([owner_provider(base_url=None)], owner_token_hash="owner_a"),
                env={"MOCK_LLM_KEY": "dummy"},
            )
        )
        probes["unsupported_adapter"] = code_of(
            await test_connection(
                resolve_provider([owner_provider(adapter="carrier_pigeon")], owner_token_hash="owner_a"),
                env={"MOCK_LLM_KEY": "dummy"},
            )
        )

        # Secret redaction: endpoint echoes the key back in a 401 body.
        mock_llm.state.reset()
        redaction_secret = "sk-t0-05-redaction-dummy-123456"
        mock_llm.state.fail_status = 401
        mock_llm.state.fail_message = f"invalid api key {redaction_secret} (Bearer {redaction_secret})"
        redacted_result = await test_connection(
            resolve_provider([owner_provider(base_url=mock_llm.base_url)], owner_token_hash="owner_a"),
            env={"MOCK_LLM_KEY": redaction_secret},
        )
        serialized = json.dumps(redacted_result)
        probes["secret_redaction"] = {
            "result": redacted_result,
            "secret_leaked_in_result": redaction_secret in serialized,
            "logger_suppressed_during_probe": True,
        }

    return {
        "seed_provider_configs": [p.model_dump() for p in seeds],
        "llm_capability_fields": list(DEFAULT_REQUIRED_CAPABILITIES) + ["vision"],
        "media_capability_fields": ["image", "video"],
        "resolution_matrix": matrix,
        "connection_probes": probes,
    }


# ---------------------------------------------------------------------------
# Mock MCP evidence
# ---------------------------------------------------------------------------


def _account(mcp_url: str, *, account_id: str = "ca_gmail_1", toolkit: str = "gmail", session_id: str = "mock-session-token") -> ConnectorAccount:
    return ConnectorAccount(
        id=account_id,
        owner_token_hash="owner_a",
        toolkit=toolkit,
        display_name=f"{toolkit}@mock.example.com",
        mcp_url=mcp_url,
        session_id=session_id,
        is_mock=True,
    )


def _grant(
    *,
    tools: list[str],
    toolkit: str = "gmail",
    account_id: str = "ca_gmail_1",
    write_policy: str = "approval",
    agent_id: str = "agent_milo",
) -> ToolGrant:
    return ToolGrant(
        id=f"g_{toolkit}_{account_id}",
        agent_definition_id=agent_id,
        connector_account_id=account_id,
        toolkit=toolkit,
        tools=tools,
        write_policy=write_policy,
    )


def _agent(mock_llm: MockLLMServer, tools: list[Any], hooks: list[Any]) -> Agent:
    model = OpenAILike(id="mock-model", api_key="sk-mock-not-real", base_url=mock_llm.base_url)
    return Agent(model=model, tools=tools, tool_hooks=hooks, telemetry=False, markdown=False, debug_mode=False)


async def gather_mcp_evidence() -> dict[str, Any]:
    mcp_server = start_mock_mcp_server("mock-session-token")
    mock_llm = MockLLMServer().start()
    evidence: dict[str, Any] = {}
    try:
        # 1. tools/list + include_tools whitelist + header_provider on connect.
        account = _account(mcp_server.url)
        grant = _grant(tools=["GMAIL_FETCH_EMAILS"])
        constructed = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[grant],
            accounts=[account],
            timeout_seconds=5,
        )
        connector = constructed[0]
        mcp_tools = connector.mcp_tools
        async with open_connectors(constructed):
            listed = await mcp_tools.session.list_tools()
            server_tools = sorted(
                tool.name for tool in (listed if isinstance(listed, list) else listed.tools)
            )
            visible_tools = sorted(mcp_tools.get_async_functions().keys())
            header_calls_connect = list(connector.header_calls)
        evidence["mock_server_tools_list"] = server_tools
        evidence["include_tools"] = {
            "requested": ["GMAIL_FETCH_EMAILS"],
            "agent_visible_tools": visible_tools,
            "hidden_server_tools": [t for t in server_tools if t not in visible_tools],
            "close_on_context_exit_initialized": mcp_tools.initialized,
        }
        evidence["header_provider"] = {
            "middleware_requires_header": "x-mock-session",
            "connect_call": header_calls_connect,
            "wrong_header_connect_result": None,
        }

        # Wrong header -> explicit connect failure through open_connectors.
        wrong_account = _account(mcp_server.url, session_id="wrong-session-token")
        wrong_built = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[_grant(tools=["GMAIL_FETCH_EMAILS"])],
            accounts=[wrong_account],
            timeout_seconds=5,
        )
        try:
            async with open_connectors(wrong_built):
                pass
            wrong_code = "no_error"
        except ConnectorError as exc:
            wrong_code = exc.code
        evidence["header_provider"]["wrong_header_connect_result"] = wrong_code

        # 2. Full Agno tool loop with audit + auto-close.
        recorder = AuditRecorder()
        grant = _grant(tools=["GMAIL_FETCH_EMAILS"], agent_id="agent_milo")
        constructed = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[grant],
            accounts=[_account(mcp_server.url)],
            timeout_seconds=5,
        )
        connector = constructed[0]
        mcp_tools = connector.mcp_tools
        hook = make_audit_hook(
            recorder,
            merge_ownership(constructed),
            agent_definition_id="agent_milo",
            ticket_id="t_1",
            approved_writes=[],
        )
        agent = _agent(mock_llm, [mcp_tools], [hook])
        mock_llm.state.reset()
        mock_llm.state.tool_call_name = "GMAIL_FETCH_EMAILS"
        mock_llm.state.tool_call_arguments = {"query": "invoice"}
        close_calls: list[str] = []
        original_close = mcp_tools.close

        async def spy_close() -> None:
            close_calls.append("closed")
            await original_close()

        mcp_tools.close = spy_close  # type: ignore[method-assign]
        response = await agent.arun("Find the invoice email in my Gmail")
        evidence["tool_call_and_audit"] = {
            "response_content": response.content,
            "llm_requests": copy.deepcopy(mock_llm.state.requests),
            "audit_records": copy.deepcopy(recorder.records),
            "audit_count": len(recorder.records),
            "close_called": len(close_calls),
            "initialized_after_run": mcp_tools.initialized,
            "header_calls": copy.deepcopy(connector.header_calls),
        }

        # 3. No grant -> no MCPTools constructed.
        factory_calls: list[dict[str, Any]] = []
        built_no_grant = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[],
            accounts=[_account(mcp_server.url)],
            mcp_factory=lambda **kw: factory_calls.append(kw),
        )
        built_disabled = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[_grant(tools=["GMAIL_FETCH_EMAILS"]).model_copy(update={"enabled": False})],
            accounts=[_account(mcp_server.url)],
            mcp_factory=lambda **kw: factory_calls.append(kw),
        )
        built_write_denied = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[_grant(tools=["GMAIL_SEND_EMAIL"], write_policy="deny")],
            accounts=[_account(mcp_server.url)],
            mcp_factory=lambda **kw: factory_calls.append(kw),
        )
        evidence["no_grant"] = {
            "no_grant_built_count": len(built_no_grant),
            "disabled_grant_built_count": len(built_disabled),
            "write_policy_deny_only_built_count": len(built_write_denied),
            "mcp_factory_calls": len(factory_calls),
        }

        # 4. Write tool approval gate and approved execution.
        slack_account = _account(mcp_server.url, account_id="ca_slack_1", toolkit="slack")
        slack_grant = _grant(
            tools=["SLACK_SEND_MESSAGE"],
            toolkit="slack",
            account_id="ca_slack_1",
            write_policy="approval",
            agent_id="agent_nova",
        )
        blocked_recorder = AuditRecorder()
        blocked_built = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[slack_grant],
            accounts=[slack_account],
            timeout_seconds=5,
        )
        blocked_hook = make_audit_hook(
            blocked_recorder,
            merge_ownership(blocked_built),
            agent_definition_id="agent_nova",
            approved_writes=[],
        )
        mock_llm.state.reset()
        mock_llm.state.tool_call_name = "SLACK_SEND_MESSAGE"
        mock_llm.state.tool_call_arguments = {"channel": "#general", "text": "secret body 123"}
        await _agent(mock_llm, [blocked_built[0].mcp_tools], [blocked_hook]).arun("Post to Slack")

        approved_recorder = AuditRecorder()
        approved_built = build_mcp_tools_for_agent(
            owner_token_hash="owner_a",
            grants=[slack_grant],
            accounts=[slack_account],
            timeout_seconds=5,
        )
        approved_hook = make_audit_hook(
            approved_recorder,
            merge_ownership(approved_built),
            agent_definition_id="agent_nova",
            approved_writes=["SLACK_SEND_MESSAGE"],
        )
        mock_llm.state.reset()
        mock_llm.state.tool_call_name = "SLACK_SEND_MESSAGE"
        mock_llm.state.tool_call_arguments = {"channel": "#general", "text": "secret body 123"}
        approved_mcp = approved_built[0].mcp_tools
        approved_closed: list[str] = []
        original_approved_close = approved_mcp.close

        async def approved_spy_close() -> None:
            approved_closed.append("closed")
            await original_approved_close()

        approved_mcp.close = approved_spy_close  # type: ignore[method-assign]
        async with open_connectors(approved_built):
            await _agent(mock_llm, [approved_mcp], [approved_hook]).arun("Post to Slack")
        evidence["write_policy"] = {
            "approval_required_record": copy.deepcopy(blocked_recorder.records),
            "approved_record": copy.deepcopy(approved_recorder.records),
            "approved_close_called": len(approved_closed),
            "approved_initialized_after_context": approved_mcp.initialized,
            "raw_secret_body_leaked_in_audit": any(
                "secret body 123" in json.dumps(r)
                for r in blocked_recorder.records + approved_recorder.records
            ),
        }

        # 5. Grant validation errors.
        def error_case(grants: list[ToolGrant], accounts: list[ConnectorAccount]) -> str:
            try:
                build_mcp_tools_for_agent(
                    owner_token_hash="owner_a",
                    grants=grants,
                    accounts=accounts,
                    mcp_factory=lambda **kw: object(),
                )
                return "no_error"
            except ConnectorError as exc:
                return exc.code

        gmail_account = _account(mcp_server.url)
        evidence["grant_validation_errors"] = {
            "missing_account": error_case(
                [_grant(tools=["GMAIL_FETCH_EMAILS"], account_id="ca_missing")], [gmail_account]
            ),
            "cross_owner_account": error_case(
                [_grant(tools=["GMAIL_FETCH_EMAILS"])],
                [_account(mcp_server.url).model_copy(update={"owner_token_hash": "owner_b"})],
            ),
            "not_connected": error_case(
                [_grant(tools=["GMAIL_FETCH_EMAILS"])],
                [gmail_account.model_copy(update={"status": "disconnected"})],
            ),
            "unknown_tool": error_case([_grant(tools=["NOT_A_TOOL"])], [gmail_account]),
            "wildcard_denied": error_case([_grant(tools=["*"])], [gmail_account]),
            "empty_tools": error_case([_grant(tools=[])], [gmail_account]),
            "toolkit_mismatch": error_case(
                [_grant(tools=["GMAIL_FETCH_EMAILS"], toolkit="slack")], [gmail_account]
            ),
        }

        evidence["mock_and_real_boundary"] = {
            "mock_mcp": {
                "verified": True,
                "is_mock": True,
                "server": "FastMCP streamable-http local subprocess",
                "toolkits": ["gmail", "google_calendar", "slack"],
                "tools": server_tools,
                "mock_cli_default_off_note": "DEMO_TOOLS_ENABLED gates mock accounts; production default false (ADR-0016)",
            },
            "composio_real": {
                "verified": False,
                "is_mock": False,
                "status": "unverified",
                "reason": "Real Composio API key/OAuth is not available and deferred to the acceptance stage; mock MCP uses the same protocol and tool names.",
            },
        }
    finally:
        mock_llm.stop()
        mcp_server.stop()
    return evidence


# ---------------------------------------------------------------------------
# LocalDirAssetStore evidence
# ---------------------------------------------------------------------------


def gather_asset_evidence() -> dict[str, Any]:
    evidence: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / "data"
        store = LocalDirAssetStore(data_dir)
        record = store.put("proj_a", "as_1", "photo.png", PNG, "image/png")
        disk = data_dir / "assets" / "proj_a" / "as_1" / "photo.png"
        evidence["contract"] = {
            "storage_key": record.storage_key,
            "mime": record.mime,
            "bytes": record.bytes,
            "sha256_matches": record.sha256 == hashlib.sha256(PNG).hexdigest(),
            "on_disk": disk.is_file(),
            "mode": oct(disk.stat().st_mode & 0o777),
            "exists": store.exists("proj_a", "as_1", "photo.png"),
            "get_matches": store.get("proj_a", "as_1", "photo.png") == PNG,
            "delete": store.delete("proj_a", "as_1", "photo.png"),
            "exists_after_delete": store.exists("proj_a", "as_1", "photo.png"),
        }
        try:
            store.get("proj_a", "as_1", "photo.png")
            get_deleted_code = "no_error"
        except AssetStoreError as exc:
            get_deleted_code = exc.code
        evidence["contract"]["get_after_delete_error"] = get_deleted_code

        store.put("proj_a", "as_1", "photo.png", PNG, "image/png")
        evidence["project_isolation"] = {
            "project_a_prefix": store.storage_key("proj_a", "as_1", "photo.png"),
            "project_b_exists": store.exists("proj_b", "as_1", "photo.png"),
            "project_b_get": None,
        }
        try:
            store.get("proj_b", "as_1", "photo.png")
            evidence["project_isolation"]["project_b_get"] = "no_error"
        except AssetStoreError as exc:
            evidence["project_isolation"]["project_b_get"] = exc.code

        traversal_cases: list[dict[str, Any]] = []
        for field, value in [
            ("project_id", "../proj"),
            ("project_id", "a/b"),
            ("project_id", ".."),
            ("project_id", ".hidden"),
            ("project_id", "proj%2e%2e"),
            ("asset_id", ".."),
            ("asset_id", "as/1"),
            ("asset_id", ".as"),
            ("filename", "../escape.png"),
            ("filename", "a/../../escape.png"),
            ("filename", "/etc/passwd"),
            ("filename", "..\\escape.png"),
            ("filename", "sub/file.png"),
            ("filename", ".hidden.png"),
            ("filename", "bad\x00.png"),
            ("filename", "a%2e%2e%2fescape.png"),
        ]:
            project, asset, filename = "proj_a", "as_1", "photo.png"
            if field == "project_id":
                project = value
            elif field == "asset_id":
                asset = value
            else:
                filename = value
            try:
                store.put(project, asset, filename, PNG, "image/png")
                code = "no_error"
            except AssetStoreError as exc:
                code = exc.code
            traversal_cases.append({"field": field, "value": value, "code": code})
        evidence["path_traversal"] = {
            "cases": traversal_cases,
            "all_rejected": all(case["code"] == "invalid_path" for case in traversal_cases),
            "escaped_files_found": [
                str(path)
                for path in Path(tmp).rglob("escape.png")
            ],
        }

        outside = Path(tmp) / "outside"
        outside.mkdir()
        assets_root = data_dir / "assets"
        project_dir = assets_root / "proj_a"
        project_dir.mkdir(parents=True, exist_ok=True)
        (project_dir / "as_link").symlink_to(outside, target_is_directory=True)
        try:
            store.put("proj_a", "as_link", "photo.png", PNG, "image/png")
            symlink_code = "no_error"
        except AssetStoreError as exc:
            symlink_code = exc.code
        evidence["symlink_escape"] = {
            "code": symlink_code,
            "outside_written": (outside / "photo.png").exists(),
        }

        mime_reject_cases: list[dict[str, Any]] = []
        for mime in [
            "image/svg+xml",
            "text/html",
            "application/xhtml+xml",
            "application/javascript",
            "text/javascript",
            "application/x-sh",
            "text/x-python",
            "application/x-httpd-php",
            "application/octet-stream",
            "",
        ]:
            try:
                store.put("proj_a", "as_mime", "file.bin", b"plain bytes", mime)
                code = "no_error"
            except AssetStoreError as exc:
                code = exc.code
            mime_reject_cases.append({"mime": mime, "code": code})
        evidence["mime_whitelist"] = {
            "allowed_mimes": sorted(ALLOWED_MIMES),
            "rejected_mimes": mime_reject_cases,
            "all_rejected_unsupported": all(
                case["code"] == "unsupported_media_type" for case in mime_reject_cases
            ),
        }

        accepted = []
        for filename, mime, data in [
            ("photo.png", "image/png", PNG),
            ("clip.mp4", "video/mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 16),
            ("song.mp3", "audio/mpeg", b"ID3" + b"\x00" * 16),
            ("notes.txt", "text/plain", b"hello\n"),
            ("notes.md", "text/markdown", b"# Title\n"),
        ]:
            try:
                rec = store.put("proj_a", "as_ok", filename, data, mime)
                accepted.append({"filename": filename, "mime": mime, "ok": True, "bytes": rec.bytes})
            except AssetStoreError as exc:
                accepted.append({"filename": filename, "mime": mime, "ok": False, "code": exc.code})
        evidence["mime_whitelist"]["accepted_samples"] = accepted

        sniff_cases: list[dict[str, Any]] = []
        for filename, mime, data in [
            ("fake.png", "image/png", SVG),
            ("evil.txt", "text/plain", HTML),
            ("evil.md", "text/markdown", b"# x\n<script>alert(1)</script>"),
            ("not_really.png", "image/png", b"plain text pretending to be png"),
            ("wrong.jpg", "image/jpeg", PNG),
        ]:
            try:
                store.put("proj_a", "as_sniff", filename, data, mime)
                code = "no_error"
            except AssetStoreError as exc:
                code = exc.code
            sniff_cases.append({"filename": filename, "declared_mime": mime, "code": code})
        evidence["content_sniffing"] = {
            "cases": sniff_cases,
            "all_rejected_unsupported": all(
                case["code"] == "unsupported_media_type" for case in sniff_cases
            ),
        }

        small_store = LocalDirAssetStore(Path(tmp) / "data_small", max_bytes=16)
        try:
            small_store.put("proj_a", "as_1", "photo.png", PNG, "image/png")
            size_code = "no_error"
            size_details: dict[str, Any] = {}
        except AssetStoreError as exc:
            size_code = exc.code
            size_details = exc.details
        evidence["size_limit"] = {"code": size_code, "details": size_details}
    return evidence


async def main() -> None:
    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "spike": "T0-05",
        "versions": versions(),
        "providers": await gather_provider_evidence(),
        "mcp": await gather_mcp_evidence(),
        "assets": gather_asset_evidence(),
    }
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")

    providers = evidence["providers"]
    matrix = providers["resolution_matrix"]
    mcp = evidence["mcp"]
    assets = evidence["assets"]
    print(f"wrote {EVIDENCE_PATH}")
    print(f"provider matrix cases: {len(matrix)}; ok={sum(1 for c in matrix if c['output']['ok'])}; errors={sum(1 for c in matrix if not c['output']['ok'])}")
    for case in matrix:
        out = case["output"]
        if out["ok"]:
            r = out["resolved"]
            print(f"  - {case['case']}: source={r['source']} provider={r['provider_id']} model={r['model']}")
        else:
            print(f"  - {case['case']}: error={out['error']['code']}")
    probes = providers["connection_probes"]
    print(
        "provider probes: openai_like="
        f"{probes['openai_like_mock_endpoint']['result']['ok']} "
        f"deepseek_mock={probes['deepseek_native_against_mock_base_url']['result']['ok']} "
        f"deepseek_real={probes['deepseek_real_endpoint']['status']} "
        f"secret_leaked={probes['secret_redaction']['secret_leaked_in_result']}"
    )
    print(
        "mcp: server_tools="
        f"{len(mcp['mock_server_tools_list'])} visible={mcp['include_tools']['agent_visible_tools']} "
        f"audit_records={mcp['tool_call_and_audit']['audit_count']} "
        f"close_called={mcp['tool_call_and_audit']['close_called']} "
        f"initialized_after={mcp['tool_call_and_audit']['initialized_after_run']}"
    )
    print(f"mcp no_grant: {mcp['no_grant']}")
    print(f"mcp wrong_header: {mcp['header_provider']['wrong_header_connect_result']}")
    print(
        "assets: traversal_all_rejected="
        f"{assets['path_traversal']['all_rejected']} "
        f"mime_all_rejected={assets['mime_whitelist']['all_rejected_unsupported']} "
        f"sniff_all_rejected={assets['content_sniffing']['all_rejected_unsupported']} "
        f"symlink_code={assets['symlink_escape']['code']} "
        f"size_code={assets['size_limit']['code']}"
    )


if __name__ == "__main__":
    asyncio.run(main())
