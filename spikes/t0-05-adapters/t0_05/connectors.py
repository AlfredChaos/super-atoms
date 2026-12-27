"""Grant-aware MCPTools construction, header injection, and tool audit hook.

Implements the ADR-0008 boundary for the spike:
- owner-level connector accounts + per-agent grants (default deny)
- no grant -> no MCPTools constructed
- one MCPTools per granted (account, toolkit) with include_tools = effective grant tools
- header_provider injects the account session headers
- tool hook records tool_calls-shaped audit rows and gates write tools
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Literal

from pydantic import BaseModel, Field

TOOLKIT_ALIASES = {"googlecalendar": "google_calendar"}

TOOL_CATALOG: dict[str, dict[str, dict[str, str]]] = {
    "gmail": {
        "GMAIL_FETCH_EMAILS": {"kind": "read", "description": "Search/read emails"},
        "GMAIL_SEND_EMAIL": {"kind": "write", "description": "Send email (requires approval)"},
    },
    "google_calendar": {
        "GOOGLECALENDAR_EVENTS_LIST": {"kind": "read", "description": "List calendar events"},
        "GOOGLECALENDAR_EVENTS_INSERT": {"kind": "write", "description": "Create calendar event"},
    },
    "slack": {
        "SLACK_LIST_CHANNELS": {"kind": "read", "description": "List Slack channels"},
        "SLACK_SEND_MESSAGE": {"kind": "write", "description": "Send Slack message (requires approval)"},
    },
}

SENSITIVE_ARG_KEYS = frozenset(
    {
        "body",
        "text",
        "content",
        "message",
        "token",
        "api_key",
        "password",
        "authorization",
        "secret",
        "session_id",
    }
)


class ConnectorError(Exception):
    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = {k: v for k, v in details.items() if v is not None}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


def normalize_toolkit(toolkit: str) -> str:
    normalized = toolkit.strip().lower().replace("-", "_")
    return TOOLKIT_ALIASES.get(normalized, normalized)


def tool_kind(toolkit: str, tool_name: str) -> str | None:
    spec = TOOL_CATALOG.get(normalize_toolkit(toolkit), {}).get(tool_name)
    return spec["kind"] if spec else None


class ConnectorAccount(BaseModel):
    id: str
    owner_token_hash: str
    toolkit: str
    display_name: str
    mcp_url: str
    session_id: str
    status: Literal["connected", "pending", "error", "disconnected"] = "connected"
    scopes: list[str] = Field(default_factory=list)
    is_mock: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)

    def public_dict(self) -> dict[str, Any]:
        # session_id/headers are never exposed through API-shaped output.
        return self.model_dump(exclude={"session_id"})


class ToolGrant(BaseModel):
    id: str
    agent_definition_id: str
    connector_account_id: str
    toolkit: str
    tools: list[str]
    write_policy: Literal["approval", "deny"] = "approval"
    enabled: bool = True


@dataclass
class ToolOwnership:
    connector_account_id: str
    toolkit: str
    tool_name: str
    original_tool_name: str
    kind: str
    write_policy: str
    is_mock: bool


@dataclass
class ConstructedConnector:
    grant: ToolGrant
    account: ConnectorAccount
    mcp_tools: Any
    effective_tools: list[str]
    blocked_write_tools: list[str]
    ownership: dict[str, ToolOwnership]
    header_calls: list[dict[str, Any]] = field(default_factory=list)


class AuditRecorder:
    """In-memory `tool_calls` stand-in for the spike (DB is out of scope)."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def record(self, **fields: Any) -> dict[str, Any]:
        entry = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            **fields,
        }
        self.records.append(entry)
        return entry

    def write_jsonl(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            for entry in self.records:
                handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")


def _redact(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "<truncated>"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if key_str.lower() in SENSITIVE_ARG_KEYS:
                out[key_str] = "<redacted>"
            else:
                out[key_str] = _redact(item, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_redact(item, depth=depth + 1) for item in value[:20]]
    if isinstance(value, str):
        return value if len(value) <= 80 else value[:80] + "…"
    return value


def summarize_payload(value: Any, *, max_len: int = 200) -> str:
    """Short, redacted audit summary: no full sensitive params/results."""

    if not isinstance(value, (dict, list, str, int, float, bool, type(None))):
        content = getattr(value, "content", None)
        if isinstance(content, str):
            try:
                value = json.loads(content)
            except json.JSONDecodeError:
                value = content
        elif content is not None:
            value = content
    try:
        safe = _redact(value)
        text = json.dumps(safe, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 - summaries must never break a tool call
        text = str(value)
    if len(text) > max_len:
        return text[:max_len] + "…"
    return text


def _make_header_provider(account: ConnectorAccount, calls_log: list[dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    def header_provider(run_context: Any = None, **_: Any) -> dict[str, Any]:
        headers = {
            "x-mock-session": account.session_id,
            "x-connector-account": account.id,
            "x-mock-connector": "true" if account.is_mock else "false",
        }
        calls_log.append(
            {
                "run_id": getattr(run_context, "run_id", None),
                "account_id": account.id,
                "header_keys": sorted(headers),
            }
        )
        return headers

    return header_provider


def build_mcp_tools_for_agent(
    *,
    owner_token_hash: str,
    grants: Iterable[ToolGrant],
    accounts: Iterable[ConnectorAccount],
    mcp_factory: Callable[..., Any] | None = None,
    timeout_seconds: int = 15,
) -> list[ConstructedConnector]:
    """Construct MCPTools strictly from enabled grants. No grant -> empty list."""

    enabled_grants = [grant for grant in grants if grant.enabled]
    if not enabled_grants:
        return []

    account_map = {account.id: account for account in accounts}
    if mcp_factory is None:
        from agno.tools.mcp import MCPTools

        mcp_factory = MCPTools

    constructed: list[ConstructedConnector] = []
    for grant in enabled_grants:
        toolkit = normalize_toolkit(grant.toolkit)
        account = account_map.get(grant.connector_account_id)
        if (
            account is None
            or account.owner_token_hash != owner_token_hash
            or normalize_toolkit(account.toolkit) != toolkit
        ):
            raise ConnectorError(
                "connector_account_unavailable",
                f"Connector account {grant.connector_account_id} is unavailable for this owner/toolkit.",
                connector_account_id=grant.connector_account_id,
                toolkit=toolkit,
            )
        if account.status != "connected":
            raise ConnectorError(
                "connector_account_not_connected",
                f"Connector account {account.id} status is {account.status}.",
                connector_account_id=account.id,
                status=account.status,
            )

        catalog = TOOL_CATALOG.get(toolkit, {})
        requested = list(dict.fromkeys(grant.tools))
        if not requested or any("*" in str(tool) for tool in requested):
            raise ConnectorError(
                "connector_grant_invalid",
                "Grant tools must be a non-empty explicit list (no wildcards).",
                grant_id=grant.id,
            )
        unknown = [tool for tool in requested if tool not in catalog]
        if unknown:
            raise ConnectorError(
                "connector_tool_unknown",
                f"Tools not in toolkit {toolkit} catalog: {', '.join(unknown)}",
                grant_id=grant.id,
                unknown=unknown,
            )

        blocked_write_tools = [
            tool
            for tool in requested
            if catalog[tool]["kind"] == "write" and grant.write_policy == "deny"
        ]
        effective_tools = [tool for tool in requested if tool not in blocked_write_tools]
        if not effective_tools:
            # Every requested tool was denied by write_policy=deny: construct nothing.
            continue

        header_calls: list[dict[str, Any]] = []
        mcp_tools = mcp_factory(
            name=f"connector_{toolkit}_{account.id}",
            url=account.mcp_url,
            transport="streamable-http",
            include_tools=effective_tools,
            header_provider=_make_header_provider(account, header_calls),
            timeout_seconds=timeout_seconds,
        )
        ownership = {
            tool: ToolOwnership(
                connector_account_id=account.id,
                toolkit=toolkit,
                tool_name=tool,
                original_tool_name=tool,
                kind=catalog[tool]["kind"],
                write_policy=grant.write_policy,
                is_mock=account.is_mock,
            )
            for tool in effective_tools
        }
        constructed.append(
            ConstructedConnector(
                grant=grant,
                account=account,
                mcp_tools=mcp_tools,
                effective_tools=effective_tools,
                blocked_write_tools=blocked_write_tools,
                ownership=ownership,
                header_calls=header_calls,
            )
        )
    return constructed


@asynccontextmanager
async def open_connectors(constructed: Iterable[ConstructedConnector]):
    """Connect MCPTools explicitly and guarantee close() on exit.

    Agno's MCPTools.connect() swallows initialize/filter failures and returns
    False without raising, and Agno only auto-closes tools it connected itself.
    The runtime wrapper therefore checks initialized + expected tool names and
    always closes what it opened.
    """

    items = list(constructed)
    opened: list[Any] = []
    try:
        for item in items:
            mcp_tools = item.mcp_tools
            connected = await mcp_tools.connect()
            if not connected or not getattr(mcp_tools, "initialized", False):
                raise ConnectorError(
                    "connector_mcp_connect_failed",
                    f"Failed to connect MCPTools for account {item.account.id} ({item.account.toolkit}).",
                    connector_account_id=item.account.id,
                    toolkit=item.account.toolkit,
                )
            opened.append(mcp_tools)
            available = set(mcp_tools.get_async_functions().keys()) | set(mcp_tools.get_functions().keys())
            missing = [tool for tool in item.effective_tools if tool not in available]
            if missing:
                raise ConnectorError(
                    "connector_tool_missing",
                    f"MCP server for account {item.account.id} did not expose: {', '.join(missing)}",
                    connector_account_id=item.account.id,
                    missing=missing,
                )
        yield items
    finally:
        for mcp_tools in reversed(opened):
            try:
                await mcp_tools.close()
            except Exception:  # noqa: BLE001 - close must not mask the run result
                pass


def merge_ownership(constructed: Iterable[ConstructedConnector]) -> dict[str, ToolOwnership]:
    ownership: dict[str, ToolOwnership] = {}
    for item in constructed:
        for name, owner in item.ownership.items():
            if name in ownership:
                raise ConnectorError(
                    "connector_tool_collision",
                    f"Tool name {name} is granted from multiple accounts; use tool_name_prefix per account.",
                    tool_name=name,
                )
            ownership[name] = owner
    return ownership


def make_audit_hook(
    recorder: AuditRecorder,
    ownership: dict[str, ToolOwnership],
    *,
    agent_definition_id: str,
    ticket_id: str | None = None,
    approved_writes: Iterable[str] = (),
) -> Callable[..., Any]:
    """Agno `tool_hooks` callable: audits every tool call, gates write tools.

    Write tools under `write_policy=approval` are *not* executed unless listed in
    `approved_writes` (the real runtime replaces this with requires_confirmation +
    HITL continue_run; this spike proves the default-deny gate and audit fields).
    """

    approved = {name for name in approved_writes}

    async def audit_hook(
        function_name: str,
        arguments: dict[str, Any],
        function_call: Callable[..., Any],
        run_context: Any = None,
    ) -> Any:
        owner = ownership.get(function_name)
        run_id = getattr(run_context, "run_id", None)
        base = {
            "run_id": run_id,
            "session_id": getattr(run_context, "session_id", None),
            "ticket_id": ticket_id,
            "agent_definition_id": agent_definition_id,
            "connector_account_id": owner.connector_account_id if owner else None,
            "toolkit": owner.toolkit if owner else None,
            "tool_name": function_name,
            "tool_kind": owner.kind if owner else "unknown",
            "mock": owner.is_mock if owner else None,
            "arguments_summary": summarize_payload(arguments),
        }
        if owner is not None and owner.kind == "write" and owner.write_policy == "approval" and function_name not in approved:
            recorder.record(
                **base,
                decision="approval",
                approved_by=None,
                ok=False,
                error_summary="approval_required",
                result_summary=None,
            )
            return json.dumps({"error": "approval_required", "tool": function_name}, sort_keys=True)

        try:
            result = await function_call(**arguments)
        except Exception as exc:  # noqa: BLE001 - audit then re-raise
            recorder.record(
                **base,
                decision="allow",
                approved_by="owner" if owner and owner.kind == "write" else None,
                ok=False,
                error_summary=summarize_payload(str(exc)),
                result_summary=None,
            )
            raise
        recorder.record(
            **base,
            decision="allow",
            approved_by="owner" if owner and owner.kind == "write" else None,
            ok=True,
            error_summary=None,
            result_summary=summarize_payload(result),
        )
        return result

    return audit_hook
