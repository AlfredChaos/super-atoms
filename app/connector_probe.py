"""Lightweight real-connector health probe (MCP ``tools/list``).

Kept outside ``app/domain`` and ``app/api`` so both import-boundary rules hold:
Agno/MCP imports happen lazily inside the function only.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any


async def _probe(url: str, headers: dict[str, str], timeout_seconds: int) -> None:
    from agno.tools.mcp import MCPTools

    tools = MCPTools(
        name="connector_verify",
        url=url,
        transport="streamable-http",
        include_tools=None,
        header_provider=lambda **_kwargs: dict(headers),
        timeout_seconds=timeout_seconds,
    )
    try:
        connected = await tools.connect()
        if not connected or not getattr(tools, "initialized", False):
            raise RuntimeError("MCP tools/list handshake failed")
        functions = getattr(tools, "functions", None)
        if not functions:
            raise RuntimeError("MCP server exposed no tools")
    finally:
        with contextlib.suppress(Exception):
            await tools.close()


def probe_mcp_endpoint(
    url: str, headers: dict[str, Any], *, timeout_seconds: int = 8
) -> tuple[bool, str | None]:
    """Return ``(ok, error_message)`` for a streamable-http MCP endpoint."""
    safe_headers = {str(key): str(value) for key, value in headers.items()}
    try:
        asyncio.run(_probe(url, safe_headers, timeout_seconds))
    except Exception as exc:
        message = str(exc) or exc.__class__.__name__
        # Never echo secret header values back into API responses.
        for value in safe_headers.values():
            if value and len(value) > 4:
                message = message.replace(value, "***")
        return False, message[:300]
    return True, None
