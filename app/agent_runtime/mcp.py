"""Connector MCP tools constructed strictly from owner grants.

- No enabled connector grant -> zero ``MCPTools`` (the MCP dependency is not
  even imported).
- Grants are validated (account ownership/status, toolkit, explicit tool
  whitelist, write policy); failures are explicit, never silently downgraded.
- Write tools granted with ``write_policy=approval`` are constructed with
  Agno ``requires_confirmation_tools`` so a run pauses into a HITL approval
  request; only approved calls execute and are audited with ``approved_by``.
- Callers explicitly ``connect()`` (via ``open_connectors``), verify the
  expected tools are visible, and always ``close()`` in ``finally``.
"""

from __future__ import annotations

import contextlib
import inspect
import json
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.errors import MCPConfigurationError
from app.agent_runtime.recording import ToolCallRecord, summarize_payload
from app.domain.connector_catalog import TOOL_CATALOG, normalize_toolkit, tool_kind

__all__ = [
    "TOOL_CATALOG",
    "ConstructedConnector",
    "ToolOwnership",
    "build_mcp_tools_for_agent",
    "close_connectors",
    "make_audit_hook",
    "mcp_ownership_index",
    "normalize_toolkit",
    "open_connectors",
    "tool_kind",
]

_ALL_CATALOG_TOOL_NAMES = frozenset(
    name for tools in TOOL_CATALOG.values() for name in tools
)


@dataclass
class ToolOwnership:
    connector_account_id: str
    toolkit: str
    tool_name: str
    kind: str
    write_policy: str
    is_mock: bool


@dataclass
class ConstructedConnector:
    grant_id: str
    connector_account_id: str
    toolkit: str
    is_mock: bool
    mcp_tools: Any
    effective_tools: list[str]
    blocked_write_tools: list[str] = field(default_factory=list)
    ownership: dict[str, ToolOwnership] = field(default_factory=dict)
    header_calls: list[dict[str, Any]] = field(default_factory=list)


def _make_header_provider(account: Any) -> Callable[..., dict[str, str]]:
    metadata = account.metadata_json if isinstance(account.metadata_json, dict) else {}
    session_token = metadata.get("session_token")
    extra_headers = metadata.get("headers") if isinstance(metadata.get("headers"), dict) else {}

    def header_provider(**_kwargs: Any) -> dict[str, str]:
        headers = {
            "x-connector-account": str(account.id),
            "x-mock-connector": "true" if account.is_mock else "false",
        }
        if session_token:
            headers["x-mock-session"] = str(session_token)
        if not account.is_mock:
            # Real connector credentials are read from runtime env at call time,
            # never persisted in DB metadata or exposed via API responses.
            try:
                from app.core.config import get_settings

                settings = get_settings()
                if settings.connector_provider == "composio" and settings.composio_api_key:
                    key = settings.composio_api_key.get_secret_value().strip()
                    if key:
                        headers["x-api-key"] = key
            except Exception:
                pass
        for key, value in extra_headers.items():
            headers[str(key)] = str(value)
        return headers

    return header_provider


def _default_mcp_factory() -> Callable[..., Any]:
    try:
        from agno.tools.mcp import MCPTools
    except ImportError as exc:
        raise MCPConfigurationError(
            "mcp_dependency_missing",
            "Connector grants are configured but the Agno MCP extra (`mcp`) is not installed.",
        ) from exc
    return MCPTools


def mcp_ownership_index(
    constructed: Iterable[ConstructedConnector],
) -> dict[str, tuple[ConstructedConnector, ToolOwnership]]:
    """Map visible tool name -> (connector, ownership)."""
    index: dict[str, tuple[ConstructedConnector, ToolOwnership]] = {}
    for item in constructed:
        for name, owner in item.ownership.items():
            index[name] = (item, owner)
    return index


def build_mcp_tools_for_agent(
    session: Session,
    *,
    agent_definition_id: Any,
    owner_token_hash: str | None,
    mcp_factory: Callable[..., Any] | None = None,
    timeout_seconds: int = 15,
    tool_name_prefix: str | None = None,
) -> list[ConstructedConnector]:
    """Construct MCPTools for enabled connector grants; [] when none exist."""
    from app.domain.models import AgentToolGrant, ConnectorAccount

    if owner_token_hash is None:
        return []
    grants = list(
        session.scalars(
            select(AgentToolGrant).where(
                AgentToolGrant.agent_definition_id == agent_definition_id,
                AgentToolGrant.enabled.is_(True),
                AgentToolGrant.kind == "connector",
            )
        ).all()
    )
    if not grants:
        return []

    account_ids = [grant.connector_account_id for grant in grants if grant.connector_account_id]
    accounts = {
        account.id: account
        for account in session.scalars(
            select(ConnectorAccount).where(ConnectorAccount.id.in_(account_ids))
        ).all()
    }

    factory = mcp_factory
    constructed: list[ConstructedConnector] = []
    seen_tools: set[str] = set()
    for grant in grants:
        toolkit = normalize_toolkit(grant.toolkit)
        account = accounts.get(grant.connector_account_id) if grant.connector_account_id else None
        if (
            account is None
            or account.owner_token_hash != owner_token_hash
            or normalize_toolkit(account.toolkit) != toolkit
        ):
            raise MCPConfigurationError(
                "connector_account_unavailable",
                "Connector account is unavailable for this owner/toolkit.",
                grant_id=str(grant.id),
                toolkit=toolkit,
            )
        if account.status != "connected":
            raise MCPConfigurationError(
                "connector_account_not_connected",
                f"Connector account status is {account.status}.",
                connector_account_id=str(account.id),
            )
        if not account.is_mock:
            from app.core.config import get_settings

            settings = get_settings()
            if not (
                settings.connector_provider == "composio"
                and settings.composio_api_key is not None
                and settings.composio_api_key.get_secret_value().strip()
            ):
                raise MCPConfigurationError(
                    "connector_unavailable",
                    "Real Composio connectors are not configured on this deployment.",
                    connector_account_id=str(account.id),
                    toolkit=toolkit,
                )
        metadata = account.metadata_json if isinstance(account.metadata_json, dict) else {}
        mcp_url = metadata.get("mcp_url")
        if not mcp_url:
            raise MCPConfigurationError(
                "connector_account_unavailable",
                "Connector account has no MCP endpoint configured.",
                connector_account_id=str(account.id),
            )

        catalog = TOOL_CATALOG.get(toolkit, {})
        requested = list(dict.fromkeys(str(tool) for tool in (grant.tools or [])))
        if not requested or any("*" in tool for tool in requested):
            raise MCPConfigurationError(
                "connector_grant_invalid",
                "Grant tools must be a non-empty explicit list (no wildcards).",
                grant_id=str(grant.id),
            )
        unknown = [tool for tool in requested if tool not in catalog]
        if unknown:
            raise MCPConfigurationError(
                "connector_tool_unknown",
                f"Tools not in toolkit {toolkit} catalog: {', '.join(unknown)}",
                grant_id=str(grant.id),
                unknown=unknown,
            )
        blocked = [
            tool
            for tool in requested
            if catalog[tool]["kind"] == "write" and grant.write_policy == "deny"
        ]
        effective = [tool for tool in requested if tool not in blocked]
        if not effective:
            # Every requested tool denied by write_policy=deny -> nothing to construct.
            continue
        confirmation_tools = [
            tool
            for tool in effective
            if catalog[tool]["kind"] == "write" and grant.write_policy == "approval"
        ]

        if factory is None:
            factory = _default_mcp_factory()
        prefix = tool_name_prefix
        mcp_tools = factory(
            name=f"connector_{toolkit}_{account.id}",
            url=str(mcp_url),
            transport="streamable-http",
            include_tools=effective,
            requires_confirmation_tools=confirmation_tools,
            header_provider=_make_header_provider(account),
            timeout_seconds=timeout_seconds,
            tool_name_prefix=prefix,
        )
        ownership = {
            (f"{prefix}_{tool}" if prefix else tool): ToolOwnership(
                connector_account_id=str(account.id),
                toolkit=toolkit,
                tool_name=(f"{prefix}_{tool}" if prefix else tool),
                kind=catalog[tool]["kind"],
                write_policy=str(grant.write_policy),
                is_mock=bool(account.is_mock),
            )
            for tool in effective
        }
        collisions = sorted(seen_tools & set(ownership))
        if collisions:
            raise MCPConfigurationError(
                "connector_tool_collision",
                "Tool name granted from multiple accounts; use tool_name_prefix per account: "
                + ", ".join(collisions),
                tools=collisions,
            )
        seen_tools.update(ownership)
        constructed.append(
            ConstructedConnector(
                grant_id=str(grant.id),
                connector_account_id=str(account.id),
                toolkit=toolkit,
                is_mock=bool(account.is_mock),
                mcp_tools=mcp_tools,
                effective_tools=effective,
                blocked_write_tools=blocked,
                ownership=ownership,
            )
        )
    return constructed


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _visible_tool_names(mcp_tools: Any) -> set[str] | None:
    functions = getattr(mcp_tools, "functions", None)
    if isinstance(functions, Mapping):
        return {str(name) for name in functions}
    getter = getattr(mcp_tools, "get_tools", None)
    if callable(getter):
        try:
            tools = getter()
        except Exception:
            return None
        names: set[str] = set()
        for tool in tools or []:
            name = getattr(tool, "name", None) or getattr(tool, "tool_name", None)
            if name:
                names.add(str(name))
        return names
    return None


@asynccontextmanager
async def open_connectors(
    constructed: Iterable[ConstructedConnector],
) -> AsyncIterator[list[ConstructedConnector]]:
    """Explicitly connect MCPTools, verify visibility, and always close."""
    items = list(constructed)
    try:
        for item in items:
            mcp_tools = item.mcp_tools
            connected = await _maybe_await(mcp_tools.connect())
            initialized = getattr(mcp_tools, "initialized", True)
            if connected is False or initialized is False:
                raise MCPConfigurationError(
                    "connector_mcp_connect_failed",
                    "MCP connection failed or returned uninitialized state.",
                    toolkit=item.toolkit,
                    connector_account_id=item.connector_account_id,
                )
            visible = _visible_tool_names(mcp_tools)
            if visible is not None:
                missing = [tool for tool in item.ownership if tool not in visible]
                if missing:
                    raise MCPConfigurationError(
                        "connector_mcp_tools_missing",
                        f"Expected MCP tools were not visible after connect: {', '.join(missing)}",
                        toolkit=item.toolkit,
                        missing=missing,
                    )
        yield items
    finally:
        for item in items:
            with contextlib.suppress(Exception):
                await _maybe_await(item.mcp_tools.close())


async def close_connectors(constructed: Iterable[ConstructedConnector]) -> None:
    for item in constructed:
        with contextlib.suppress(Exception):
            await _maybe_await(item.mcp_tools.close())


def make_audit_hook(
    recorder: Any,
    constructed: Iterable[ConstructedConnector],
    *,
    context: Any,
    approved_writes: Iterable[str] = (),
) -> Callable[..., Any]:
    """Agno ``tool_hooks`` callable auditing MCP calls and gating write approvals."""
    ownership = mcp_ownership_index(constructed)
    # Keep the caller's mutable set so runtime resume decisions take effect.
    approved = approved_writes if isinstance(approved_writes, set) else set(approved_writes)

    async def audit_hook(
        function_name: str,
        arguments: dict[str, Any],
        function_call: Callable[..., Any],
        run_context: Any = None,
    ) -> Any:
        entry = ownership.get(function_name)
        run_id = getattr(run_context, "run_id", None) or context.run_id
        if entry is None:
            if function_name in _ALL_CATALOG_TOOL_NAMES:
                record = ToolCallRecord(
                    run_id=run_id,
                    agent_definition_id=context.agent_definition_id,
                    project_id=context.project_id,
                    ticket_id=context.ticket_id,
                    assignment_id=context.assignment_id,
                    tool_name=function_name,
                    arguments_summary=summarize_payload(arguments),
                )
                record.decision = "deny"
                record.ok = False
                record.error_summary = "tool_not_granted"
                recorder.record(record)
                return json.dumps(
                    {"error": "tool_not_granted", "tool": function_name}, sort_keys=True
                )
            return await _maybe_await(function_call(**arguments))

        base = ToolCallRecord(
            run_id=run_id,
            agent_definition_id=context.agent_definition_id,
            project_id=context.project_id,
            ticket_id=context.ticket_id,
            assignment_id=context.assignment_id,
            connector_account_id=entry[0].connector_account_id,
            toolkit=entry[0].toolkit,
            tool_name=function_name,
            tool_kind=entry[1].kind,
            mock=bool(entry[0].is_mock),
            arguments_summary=summarize_payload(arguments),
        )
        is_approved_write = (
            entry[1].kind == "write"
            and entry[1].write_policy == "approval"
            and function_name in approved
        )
        if (
            entry[1].kind == "write"
            and entry[1].write_policy == "approval"
            and function_name not in approved
        ):
            base.decision = "approval"
            base.approved_by = None
            base.ok = False
            base.error_summary = "approval_required"
            recorder.record(base)
            return json.dumps(
                {"error": "approval_required", "tool": function_name}, sort_keys=True
            )
        try:
            result = await _maybe_await(function_call(**arguments))
        except Exception as exc:
            base.decision = "allow"
            base.approved_by = "owner" if is_approved_write else None
            base.ok = False
            base.error_summary = summarize_payload(str(exc))
            recorder.record(base)
            raise
        base.decision = "allow"
        base.approved_by = "owner" if is_approved_write else None
        base.ok = True
        base.result_summary = summarize_payload(result)
        recorder.record(base)
        return result

    return audit_hook
