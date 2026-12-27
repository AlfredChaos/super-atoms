"""Mock connector MCP server (FastMCP, streamable-http).

Minimal Gmail / Google Calendar / Slack tools with deterministic results.
Every HTTP request must carry `x-mock-session: <token>` so Agno's
`MCPTools(header_provider=...)` is verified end to end (handshake + calls).
All data is fake; this is NOT a real Composio/Google/Slack connection.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

import uvicorn
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers

mcp = FastMCP("super-atoms-mock-connectors", instructions="Deterministic mock connectors for T0-05.")

_MOCK_STATE: dict[str, list[dict[str, Any]]] = {
    "sent_emails": [],
    "calendar_events": [],
    "slack_messages": [],
}


def _connector_context() -> dict[str, Any]:
    headers = get_http_headers(include_all=True)
    return {
        "account": headers.get("x-connector-account", "unknown"),
        "mock_connector": headers.get("x-mock-connector", "false") == "true",
    }


@mcp.tool(name="GMAIL_FETCH_EMAILS")
def gmail_fetch_emails(query: str = "") -> str:
    """Search/read mock Gmail messages (read-only)."""
    ctx = _connector_context()
    emails = [
        {
            "id": "mock-mail-1",
            "from": "billing@example.com",
            "subject": "Invoice #1042",
            "snippet": "Your invoice #1042 is ready.",
        },
        {
            "id": "mock-mail-2",
            "from": "team@example.com",
            "subject": "Weekly sync",
            "snippet": "Agenda for the weekly sync.",
        },
    ]
    lowered = query.strip().lower()
    if lowered:
        emails = [
            mail
            for mail in emails
            if lowered in mail["subject"].lower() or lowered in mail["snippet"].lower()
        ]
    return json.dumps({"toolkit": "gmail", "query": query, "emails": emails, **ctx}, sort_keys=True)


@mcp.tool(name="GMAIL_SEND_EMAIL")
def gmail_send_email(to: str, subject: str, body: str) -> str:
    """Send a mock email (write tool; requires owner approval in the runtime)."""
    ctx = _connector_context()
    message = {"id": f"mock-sent-{len(_MOCK_STATE['sent_emails']) + 1}", "to": to, "subject": subject}
    _MOCK_STATE["sent_emails"].append(message)
    return json.dumps({"sent": True, **message, **ctx}, sort_keys=True)


@mcp.tool(name="GOOGLECALENDAR_EVENTS_LIST")
def googlecalendar_events_list(time_min: str = "", max_results: int = 5) -> str:
    """List mock Google Calendar events (read-only)."""
    ctx = _connector_context()
    events = [
        {"id": "mock-evt-1", "summary": "Design review", "start": "2026-12-28T10:00:00Z"},
        {"id": "mock-evt-2", "summary": "Launch check-in", "start": "2026-12-28T16:00:00Z"},
    ][: max(0, min(int(max_results), 10))]
    return json.dumps(
        {"toolkit": "google_calendar", "time_min": time_min, "events": events, **ctx},
        sort_keys=True,
    )


@mcp.tool(name="GOOGLECALENDAR_EVENTS_INSERT")
def googlecalendar_events_insert(summary: str, start: str, end: str) -> str:
    """Create a mock Google Calendar event (write tool; requires approval)."""
    ctx = _connector_context()
    event = {
        "id": f"mock-evt-new-{len(_MOCK_STATE['calendar_events']) + 1}",
        "summary": summary,
        "start": start,
        "end": end,
    }
    _MOCK_STATE["calendar_events"].append(event)
    return json.dumps({"created": True, **event, **ctx}, sort_keys=True)


@mcp.tool(name="SLACK_LIST_CHANNELS")
def slack_list_channels() -> str:
    """List mock Slack channels (read-only)."""
    ctx = _connector_context()
    channels = [
        {"id": "C_MOCK_1", "name": "general"},
        {"id": "C_MOCK_2", "name": "launch"},
    ]
    return json.dumps({"toolkit": "slack", "channels": channels, **ctx}, sort_keys=True)


@mcp.tool(name="SLACK_SEND_MESSAGE")
def slack_send_message(channel: str, text: str) -> str:
    """Send a mock Slack message (write tool; requires approval)."""
    ctx = _connector_context()
    message = {
        "id": f"mock-msg-{len(_MOCK_STATE['slack_messages']) + 1}",
        "channel": channel,
        "text_length": len(text),
    }
    _MOCK_STATE["slack_messages"].append(message)
    return json.dumps({"ok": True, **message, **ctx}, sort_keys=True)


class SessionHeaderMiddleware:
    """Reject any MCP HTTP request without the expected mock session header."""

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = {
                key.decode("latin-1").lower(): value.decode("latin-1")
                for key, value in scope.get("headers", [])
            }
            if headers.get("x-mock-session") != self.token:
                body = json.dumps(
                    {"error": "unauthorized", "reason": "missing or invalid x-mock-session header"}
                ).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def build_app(session_token: str) -> Any:
    app = mcp.http_app(transport="streamable-http", stateless_http=True)
    return SessionHeaderMiddleware(app, session_token)


def main() -> None:
    parser = argparse.ArgumentParser(description="T0-05 mock MCP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--session-token", required=True)
    args = parser.parse_args()
    uvicorn.run(
        build_app(args.session_token),
        host=args.host,
        port=args.port,
        log_level="error",
    )


if __name__ == "__main__":
    main()
