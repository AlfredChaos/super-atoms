"""Shared worker helpers: runtime access, redaction and runtime event persistence."""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from app.agent_runtime.events import DomainEvent
from app.core.db import session_scope
from app.domain.events import append_event

logger = logging.getLogger("super_atoms.worker.pipeline")

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+[A-Za-z0-9._\-]+|"
    r"(?:api[_-]?key|token|secret)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_PUBLIC_RUNTIME_EVENTS = ("run.step", "bot.status")


def get_runtime() -> Any:
    """Resolve the process runtime at call time (tests monkeypatch dispatch)."""
    from app.agent_runtime import dispatch

    return dispatch.get_default_runtime()


def redact_text(value: Any, limit: int = 1000) -> str:
    text = str(value or "")
    text = _SECRET_PATTERN.sub("[redacted]", text)
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def error_pair(
    code: str | None, message: Any, *, fallback_code: str = "run_failed"
) -> tuple[str, str]:
    safe_code = (code or fallback_code).strip()[:64] or fallback_code
    return safe_code, redact_text(message) or "运行失败"


def error_from_result(result: Any) -> tuple[str, str]:
    error = getattr(result, "error", None)
    if isinstance(error, dict):
        return error_pair(
            error.get("code"),
            error.get("message") or error.get("detail") or "运行失败",
        )
    if error:
        return error_pair(None, error)
    return error_pair(None, "运行未返回有效结果", fallback_code="run_failed")


class EventPersister:
    """Persist public runtime events and synthesize missing terminal steps.

    Agno/runtime callbacks fire during the run; fake runtimes in tests may only
    return ``RunResult.events`` or emit nothing. Dedupe by event signature so
    callback + result replay does not write duplicate rows.
    """

    def __init__(
        self,
        *,
        project_id: uuid.UUID | str,
        conversation_id: uuid.UUID | str | None,
        ticket_id: uuid.UUID | str | None,
        assignment_id: uuid.UUID | str | None,
        agent_key: str = "nova",
        message_id: uuid.UUID | str | None = None,
    ) -> None:
        self.project_id = project_id
        self.conversation_id = conversation_id
        self.ticket_id = str(ticket_id) if ticket_id is not None else None
        self.assignment_id = str(assignment_id) if assignment_id is not None else None
        self.agent_key = agent_key
        self.message_id = str(message_id) if message_id is not None else None
        self.raw_events: list[DomainEvent] = []
        self._seen: set[str] = set()
        self.bot_statuses: set[str] = set()
        self.step_statuses: set[str] = set()
        self.max_step_index = 0

    def _data_for(self, event: DomainEvent) -> dict[str, Any]:
        data = dict(event.data or {})
        if event.type == "run.step":
            data.setdefault("ticket_id", self.ticket_id)
            data.setdefault("assignment_id", self.assignment_id)
            data.setdefault("agent_key", data.get("agent_key") or self.agent_key)
            data.setdefault("step_index", self.max_step_index + 1)
            data.setdefault("title", "运行步骤")
            data.setdefault("status", "working")
            try:
                index = int(data.get("step_index") or 0)
            except (TypeError, ValueError):
                index = self.max_step_index + 1
            self.max_step_index = max(self.max_step_index, index)
        elif event.type == "bot.status":
            data.setdefault("agent_key", data.get("agent_key") or self.agent_key)
            data.setdefault("status", "working")
            data.setdefault("ticket_id", self.ticket_id)
        return data

    def __call__(self, event: DomainEvent) -> None:
        if getattr(event, "internal", False):
            self.raw_events.append(event)
            return
        if event.type not in _PUBLIC_RUNTIME_EVENTS:
            self.raw_events.append(event)
            return
        data = self._data_for(event)
        signature = event.type + ":" + json.dumps(data, sort_keys=True, default=str)
        if signature in self._seen:
            return
        self._seen.add(signature)
        if event.type == "bot.status":
            self.bot_statuses.add(str(data.get("status") or ""))
        if event.type == "run.step":
            self.step_statuses.add(str(data.get("status") or ""))
        with session_scope() as session:
            append_event(
                session,
                self.project_id,
                event.type,
                conversation_id=self.conversation_id,
                ticket_id=self.ticket_id,
                data=data,
            )
        self.raw_events.append(event)

    def persist_result_events(self, result: Any) -> None:
        for event in getattr(result, "events", None) or []:
            if isinstance(event, DomainEvent):
                self(event)

    def ensure_terminal_events(
        self,
        status: str,
        *,
        detail: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        mapping = {
            "completed": ("done", "done", "运行完成"),
            "paused": ("waiting", "waiting", "等待用户确认或输入"),
            "error": ("blocked", "failed", "运行失败"),
            "cancelled": ("idle", "failed", "运行已取消"),
        }
        bot_status, step_status, title = mapping.get(
            status, ("blocked", "failed", "运行失败")
        )
        if bot_status not in self.bot_statuses:
            self(
                DomainEvent(
                    type="bot.status",
                    data={
                        "agent_key": self.agent_key,
                        "status": bot_status,
                        "ticket_id": self.ticket_id,
                    },
                    internal=False,
                )
            )
        if step_status not in self.step_statuses:
            data: dict[str, Any] = {
                "ticket_id": self.ticket_id,
                "assignment_id": self.assignment_id,
                "agent_key": self.agent_key,
                "step_index": self.max_step_index + 1,
                "title": title,
                "status": step_status,
                "detail": detail,
            }
            if extra:
                data.update(extra)
            self(
                DomainEvent(
                    type="run.step",
                    data=data,
                    internal=False,
                )
            )
