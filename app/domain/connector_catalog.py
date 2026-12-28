# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""Static connector toolkit catalog shared by domain APIs and the runtime.

Pure data + tiny helpers: no DB/Agno imports so both ``app.domain`` and
``app.agent_runtime`` can depend on it without violating import boundaries.
"""

from __future__ import annotations

TOOLKIT_DEFINITIONS: dict[str, dict[str, object]] = {
    "gmail": {
        "name": "Gmail",
        "description": "读取与搜索邮件（写操作按工具另行审批）",
        "auth_type": "oauth",
        "scopes": ["gmail.readonly"],
        "tools": [
            {
                "name": "GMAIL_FETCH_EMAILS",
                "kind": "read",
                "description": "搜索/读取邮件",
            },
            {
                "name": "GMAIL_SEND_EMAIL",
                "kind": "write",
                "description": "发送邮件（需审批）",
            },
        ],
    },
    "google_calendar": {
        "name": "Google Calendar",
        "description": "查看与创建日历事件（写操作按工具另行审批）",
        "auth_type": "oauth",
        "scopes": ["calendar.readonly"],
        "tools": [
            {
                "name": "GOOGLECALENDAR_EVENTS_LIST",
                "kind": "read",
                "description": "列出日历事件",
            },
            {
                "name": "GOOGLECALENDAR_EVENTS_INSERT",
                "kind": "write",
                "description": "创建日历事件（需审批）",
            },
        ],
    },
    "slack": {
        "name": "Slack",
        "description": "查看频道与发送消息（发送消息需审批）",
        "auth_type": "oauth",
        "scopes": ["channels:read", "chat:write"],
        "tools": [
            {
                "name": "SLACK_LIST_CHANNELS",
                "kind": "read",
                "description": "列出频道",
            },
            {
                "name": "SLACK_SEND_MESSAGE",
                "kind": "write",
                "description": "发送消息（需审批）",
            },
        ],
    },
}

MEDIA_TOOLS: list[dict[str, str]] = [
    {"name": "generate_image", "kind": "write", "description": "生成图片（需审批）"},
    {"name": "generate_video", "kind": "write", "description": "生成视频（需审批）"},
]

TOOL_CATALOG: dict[str, dict[str, dict[str, str]]] = {
    toolkit: {
        str(tool["name"]): {
            "kind": str(tool["kind"]),
            "description": str(tool["description"]),
        }
        for tool in definition["tools"]  # type: ignore[union-attr]
    }
    for toolkit, definition in TOOLKIT_DEFINITIONS.items()
}

TOOLKIT_ALIASES = {
    "googlecalendar": "google_calendar",
    "calendar": "google_calendar",
    "google-calendar": "google_calendar",
}


def normalize_toolkit(toolkit: str) -> str:
    value = str(toolkit or "").strip().lower().replace("-", "_")
    return TOOLKIT_ALIASES.get(value, value)


def tool_kind(toolkit: str, tool_name: str) -> str | None:
    entry = TOOL_CATALOG.get(normalize_toolkit(toolkit), {}).get(tool_name)
    return entry["kind"] if entry else None


def supported_tool_names(toolkit: str) -> list[str]:
    return list(TOOL_CATALOG.get(normalize_toolkit(toolkit), {}).keys())


def media_tool_names() -> set[str]:
    return {tool["name"] for tool in MEDIA_TOOLS}
