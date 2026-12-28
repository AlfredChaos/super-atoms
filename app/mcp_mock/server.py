"""Mock connector MCP server (official MCP Python SDK, streamable-http).

Serves deterministic Gmail / Google Calendar / Slack tools with the same
streamable-http protocol used by real Composio Session MCP endpoints. No
network calls are made and every response is clearly marked ``mock: true``.

Every HTTP request must carry ``x-mock-session: <token>``; this proves the
runtime injects per-account headers via Agno ``MCPTools(header_provider=...)``
during the handshake and on every tool call. Run standalone::

    python -m app.mcp_mock.server --port 8765 --session-token dev-mock-session
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

MOCK_SERVER_NAME = "super-atoms-mock-connectors"

MOCK_STATE: dict[str, list[dict[str, Any]]] = {
    "sent_emails": [],
    "calendar_events": [],
    "slack_messages": [],
}


def reset_mock_state() -> None:
    for bucket in MOCK_STATE.values():
        bucket.clear()


def _connector_context(ctx: Context | None) -> dict[str, Any]:
    headers: Mapping[str, str] | None = ctx.headers if ctx is not None else None
    if headers is None:
        return {"account": "unknown", "mock_connector": False, "mock": True}
    lowered = {str(key).lower(): str(value) for key, value in headers.items()}
    return {
        "account": lowered.get("x-connector-account", "unknown"),
        "mock_connector": lowered.get("x-mock-connector", "false") == "true",
        "mock": True,
    }


def _reset_mock_server() -> MCPServer:
    mcp = MCPServer(
        name=MOCK_SERVER_NAME,
        instructions="Deterministic mock Gmail/Calendar/Slack tools for local tests.",
    )

    @mcp.tool(name="GMAIL_FETCH_EMAILS", description="Search/read mock Gmail messages (read).")
    def gmail_fetch_emails(query: str = "", ctx: Context = None) -> str:  # type: ignore[assignment]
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
        return json.dumps(
            {"toolkit": "gmail", "query": query, "emails": emails, **_connector_context(ctx)},
            sort_keys=True,
        )

    @mcp.tool(name="GMAIL_SEND_EMAIL", description="Send a mock email (write; requires approval).")
    def gmail_send_email(
        to: str, subject: str, body: str, ctx: Context = None  # type: ignore[assignment]
    ) -> str:
        message = {
            "id": f"mock-sent-{len(MOCK_STATE['sent_emails']) + 1}",
            "to": to,
            "subject": subject,
            "body_length": len(body),
            "account": _connector_context(ctx)["account"],
        }
        MOCK_STATE["sent_emails"].append(message)
        return json.dumps({"sent": True, **message, **_connector_context(ctx)}, sort_keys=True)

    @mcp.tool(
        name="GOOGLECALENDAR_EVENTS_LIST", description="List mock Google Calendar events (read)."
    )
    def googlecalendar_events_list(
        time_min: str = "", max_results: int = 5, ctx: Context = None  # type: ignore[assignment]
    ) -> str:
        events = [
            {"id": "mock-evt-1", "summary": "Design review", "start": "2026-12-28T10:00:00Z"},
            {"id": "mock-evt-2", "summary": "Launch check-in", "start": "2026-12-28T16:00:00Z"},
        ][: max(0, min(int(max_results), 10))]
        return json.dumps(
            {
                "toolkit": "google_calendar",
                "time_min": time_min,
                "events": events,
                **_connector_context(ctx),
            },
            sort_keys=True,
        )

    @mcp.tool(
        name="GOOGLECALENDAR_EVENTS_INSERT",
        description="Create a mock Google Calendar event (write; requires approval).",
    )
    def googlecalendar_events_insert(
        summary: str,
        start: str,
        end: str,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> str:
        event = {
            "id": f"mock-evt-new-{len(MOCK_STATE['calendar_events']) + 1}",
            "summary": summary,
            "start": start,
            "end": end,
        }
        MOCK_STATE["calendar_events"].append(event)
        return json.dumps({"created": True, **event, **_connector_context(ctx)}, sort_keys=True)

    @mcp.tool(name="SLACK_LIST_CHANNELS", description="List mock Slack channels (read).")
    def slack_list_channels(ctx: Context = None) -> str:  # type: ignore[assignment]
        channels = [
            {"id": "C_MOCK_1", "name": "general"},
            {"id": "C_MOCK_2", "name": "launch"},
        ]
        return json.dumps(
            {"toolkit": "slack", "channels": channels, **_connector_context(ctx)}, sort_keys=True
        )

    @mcp.tool(
        name="SLACK_SEND_MESSAGE", description="Send a mock Slack message (write; approval)."
    )
    def slack_send_message(
        channel: str, text: str, ctx: Context = None  # type: ignore[assignment]
    ) -> str:
        message = {
            "id": f"mock-msg-{len(MOCK_STATE['slack_messages']) + 1}",
            "channel": channel,
            "text_length": len(text),
            "account": _connector_context(ctx)["account"],
        }
        MOCK_STATE["slack_messages"].append(message)
        return json.dumps({"ok": True, **message, **_connector_context(ctx)}, sort_keys=True)

    return mcp


class SessionHeaderMiddleware:
    """Reject MCP HTTP requests without the expected mock session header."""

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
                    {
                        "error": "unauthorized",
                        "reason": "missing or invalid x-mock-session header",
                    }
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
    """Build the streamable-http ASGI app gated by ``session_token``."""
    mcp = _reset_mock_server()
    app = mcp.streamable_http_app(stateless_http=True, json_response=True)
    return SessionHeaderMiddleware(app, session_token)


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Super Atoms mock connector MCP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--session-token", default="dev-mock-session")
    args = parser.parse_args()
    uvicorn.run(
        build_app(args.session_token),
        host=args.host,
        port=args.port,
        log_level="error",
    )


if __name__ == "__main__":
    main()
