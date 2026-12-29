"""Shared worker helpers: runtime access, redaction and runtime event persistence."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from app.agent_runtime.events import DomainEvent
from app.core.db import session_scope
from app.domain.events import append_event

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+[A-Za-z0-9._\-]+|"
    r"(?:api[_-]?key|token|secret)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_PUBLIC_RUNTIME_EVENTS = ("run.step", "bot.status")


def context_job_id(context: Any) -> int | None:
    job = getattr(context, "job", None)
    return getattr(job, "id", None)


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
        run_id: uuid.UUID | str | None = None,
        round_index: int | None = None,
    ) -> None:
        self.project_id = project_id
        self.conversation_id = conversation_id
        self.ticket_id = str(ticket_id) if ticket_id is not None else None
        self.assignment_id = str(assignment_id) if assignment_id is not None else None
        self.agent_key = agent_key
        self.message_id = str(message_id) if message_id is not None else None
        self.run_id = str(run_id) if run_id is not None else None
        self.round_index = round_index
        self.raw_events: list[DomainEvent] = []
        self._seen: set[str] = set()
        self.bot_statuses: set[str] = set()
        self.step_statuses: set[str] = set()
        self.max_step_index = 0
        self._external_step_indices: dict[tuple[str | None, int], int] = {}

    def _next_step_index(self) -> int:
        self.max_step_index += 1
        return self.max_step_index

    def emit_step(
        self,
        *,
        title: str,
        status: str = "working",
        detail: str | None = None,
        step_index: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> int:
        """Emit a pipeline-authored step and return its allocated step_index.

        Pass the returned ``step_index`` back to update the same logical step
        (working -> done/failed). Runtime-mapped step indices are translated in
        ``_data_for`` so repeated rounds/agents never collide.
        """
        if step_index is None:
            index = self._next_step_index()
        else:
            index = step_index
            self.max_step_index = max(self.max_step_index, index)
        data: dict[str, Any] = {
            "ticket_id": self.ticket_id,
            "assignment_id": self.assignment_id,
            "agent_key": self.agent_key,
            "step_index": index,
            "title": title,
            "status": status,
        }
        if self.run_id is not None:
            data["run_id"] = self.run_id
        if self.round_index is not None:
            data["round_index"] = self.round_index
        if detail is not None:
            data["detail"] = detail
        if extra:
            data.update(extra)
        data["step_index"] = index
        self._append_public("run.step", data)
        return index

    def _data_for(self, event: DomainEvent) -> dict[str, Any]:
        data = dict(event.data or {})
        if event.type == "run.step":
            data.setdefault("ticket_id", self.ticket_id)
            data.setdefault("assignment_id", self.assignment_id)
            data.setdefault("agent_key", data.get("agent_key") or self.agent_key)
            run_id = data.get("run_id") or event.run_id or self.run_id
            if run_id is not None:
                data.setdefault("run_id", str(run_id))
            if self.round_index is not None:
                data.setdefault("round_index", self.round_index)
            raw_index = data.get("step_index")
            try:
                incoming_index = int(raw_index) if raw_index is not None else None
            except (TypeError, ValueError):
                incoming_index = None
            if incoming_index is None:
                step_index = self._next_step_index()
            else:
                run_key = data.get("run_id")
                key = (str(run_key) if run_key is not None else None, incoming_index)
                mapped = self._external_step_indices.get(key)
                if mapped is None:
                    mapped = self._next_step_index()
                    self._external_step_indices[key] = mapped
                step_index = mapped
            data["step_index"] = step_index
            data.setdefault("title", "运行步骤")
            data.setdefault("status", "working")
        elif event.type == "bot.status":
            data.setdefault("agent_key", data.get("agent_key") or self.agent_key)
            data.setdefault("status", "working")
            data.setdefault("ticket_id", self.ticket_id)
        return data

    def _append_public(self, event_type: str, data: dict[str, Any]) -> None:
        signature = event_type + ":" + json.dumps(data, sort_keys=True, default=str)
        if signature in self._seen:
            return
        self._seen.add(signature)
        if event_type == "bot.status":
            self.bot_statuses.add(str(data.get("status") or ""))
        if event_type == "run.step":
            self.step_statuses.add(str(data.get("status") or ""))
        with session_scope() as session:
            append_event(
                session,
                self.project_id,
                event_type,
                conversation_id=self.conversation_id,
                ticket_id=self.ticket_id,
                data=data,
            )

    def __call__(self, event: DomainEvent) -> None:
        if getattr(event, "internal", False):
            self.raw_events.append(event)
            return
        if event.type not in _PUBLIC_RUNTIME_EVENTS:
            self.raw_events.append(event)
            return
        data = self._data_for(event)
        self._append_public(event.type, data)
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
            self.emit_step(
                title=title,
                status=step_status,
                detail=detail,
                extra=extra,
            )
