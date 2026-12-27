"""Agno RunEvent -> domain event mapping (run.step / bot.status / internal).

Mapped events are plain dataclasses; the runtime hands them to an optional
callback (S1-02/S1-04 persist SSE events). ``internal=True`` events are
run-local signals (content deltas, model usage) that are not part of the
public SSE catalogue.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.agent_runtime.recording import summarize_payload


@dataclass
class DomainEvent:
    type: str
    data: dict[str, Any] = field(default_factory=dict)
    run_id: str | None = None
    session_id: str | None = None
    internal: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"type": self.type, "data": self.data}
        if self.run_id is not None:
            payload["run_id"] = self.run_id
        if self.session_id is not None:
            payload["session_id"] = self.session_id
        if self.internal:
            payload["internal"] = True
        return payload


def event_type_of(event: Any) -> str:
    value = getattr(event, "event", None)
    if value is None:
        return type(event).__name__
    if hasattr(value, "value"):
        value = value.value
    return str(value)


def _json_safe(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return str(value)[:200]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item, depth + 1) for item in list(value)[:30]]
    if hasattr(value, "value"):
        return _json_safe(value.value, depth + 1)
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(), depth + 1)
    return str(value)[:300]


def summarize_requirements(requirements: Any) -> list[dict[str, Any]]:
    """Compact requirement metadata for paused events / API results."""
    summaries: list[dict[str, Any]] = []
    for req in requirements or []:
        tool = getattr(req, "tool_execution", None)
        pause_type = getattr(req, "pause_type", None)
        pause_value = getattr(pause_type, "value", pause_type)
        needs_confirmation = bool(getattr(req, "needs_confirmation", False))
        needs_user_input = bool(getattr(req, "needs_user_input", False))
        kind = "approval" if needs_confirmation else "question"
        if pause_value not in {"confirmation", "user_input", "user_feedback", "url_action"}:
            kind = "question" if needs_user_input else "approval"
        questions: list[dict[str, Any]] = []
        schema = getattr(req, "user_input_schema", None) or getattr(tool, "user_input_schema", None)
        for item in schema or []:
            questions.append(
                {
                    "name": getattr(item, "name", None),
                    "type": getattr(item, "type", None) or "string",
                    "description": getattr(item, "description", None),
                    "required": bool(getattr(item, "required", False)),
                }
            )
        summaries.append(
            {
                "requirement_id": str(getattr(req, "id", "")),
                "kind": kind,
                "pause_type": str(pause_value) if pause_value is not None else None,
                "tool_name": getattr(tool, "tool_name", None),
                "tool_call_id": getattr(tool, "tool_call_id", None),
                "tool_args": _json_safe(getattr(tool, "tool_args", None) or {}),
                "needs_confirmation": needs_confirmation,
                "needs_user_input": needs_user_input,
                "questions": questions,
            }
        )
    return summaries


class RunEventMapper:
    """Stateful mapper maintaining a monotonic step index per run."""

    def __init__(
        self,
        *,
        run_id: str,
        session_id: str,
        agent_key: str,
        ticket_id: str | None = None,
        assignment_id: str | None = None,
        redactor: Callable[[str], str] | None = None,
    ) -> None:
        self.run_id = run_id
        self.session_id = session_id
        self.agent_key = agent_key
        self.ticket_id = ticket_id
        self.assignment_id = assignment_id
        self.redactor = redactor or (lambda text: text)
        self.step_index = 0
        self._tool_steps: dict[str, int] = {}

    def _event(self, type_: str, data: dict[str, Any], *, internal: bool = False) -> DomainEvent:
        return DomainEvent(
            type=type_,
            data=data,
            run_id=self.run_id,
            session_id=self.session_id,
            internal=internal,
        )

    def _bot(self, status: str) -> DomainEvent:
        return self._event(
            "bot.status",
            {
                "agent_key": self.agent_key,
                "status": status,
                "ticket_id": self.ticket_id,
            },
        )

    def _step(
        self,
        *,
        title: str,
        status: str,
        detail: str | None = None,
        step_index: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> DomainEvent:
        if step_index is None:
            self.step_index += 1
            step_index = self.step_index
        data: dict[str, Any] = {
            "ticket_id": self.ticket_id,
            "assignment_id": self.assignment_id,
            "agent_key": self.agent_key,
            "step_index": step_index,
            "title": title,
            "status": status,
        }
        if detail:
            data["detail"] = detail[:500]
        if extra:
            data.update(extra)
        return self._event("run.step", data)

    def _safe(self, value: Any, limit: int = 300) -> str | None:
        if value is None:
            return None
        text = str(value)
        return self.redactor(text)[:limit]

    def map(self, event: Any) -> list[DomainEvent]:
        etype = event_type_of(event)
        out: list[DomainEvent] = []
        if etype == "RunStarted":
            out.append(self._bot("thinking"))
            out.append(self._event("run.started", {"agent_key": self.agent_key}, internal=True))
        elif etype in {"ModelRequestStarted"}:
            out.append(self._bot("thinking"))
        elif etype in {"RunContent", "IntermediateRunContent", "RunContentDelta"}:
            content = getattr(event, "content", None)
            if content is not None:
                out.append(
                    self._event(
                        "run.content",
                        {"agent_key": self.agent_key, "text": str(content)},
                        internal=True,
                    )
                )
        elif etype == "ToolCallStarted":
            tool = getattr(event, "tool", None)
            name = getattr(tool, "tool_name", None) or getattr(tool, "tool_call_id", "tool")
            call_id = getattr(tool, "tool_call_id", None) or str(name)
            self.step_index += 1
            index = self.step_index
            self._tool_steps[call_id] = index
            out.append(
                self._step(
                    title=f"调用工具 {name}",
                    status="working",
                    detail=str(getattr(tool, "tool_args", "") or ""),
                    step_index=index,
                )
            )
            out.append(self._bot("working"))
        elif etype == "ToolCallCompleted":
            tool = getattr(event, "tool", None)
            name = getattr(tool, "tool_name", None) or "tool"
            call_id = getattr(tool, "tool_call_id", None) or str(name)
            index = self._tool_steps.pop(call_id, None)
            error = getattr(tool, "tool_call_error", None)
            result = getattr(tool, "result", None)
            failed = bool(error)
            out.append(
                self._step(
                    title=f"完成工具 {name}",
                    status="failed" if failed else "done",
                    detail=self._safe(error if failed else result),
                    step_index=index,
                )
            )
            out.append(self._bot("working" if not failed else "blocked"))
        elif etype in {"RunPaused", "RunPausedEvent"}:
            requirements = summarize_requirements(
                getattr(event, "requirements", None) or getattr(event, "tools", None)
            )
            out.append(self._bot("waiting"))
            out.append(
                self._step(
                    title="等待用户确认或输入",
                    status="waiting",
                    detail=", ".join(
                        str(item.get("tool_name") or item.get("kind")) for item in requirements
                    )
                    or None,
                    extra={"requirements": requirements},
                )
            )
            out.append(
                self._event(
                    "run.requirements",
                    {"agent_key": self.agent_key, "requirements": requirements},
                    internal=True,
                )
            )
        elif etype == "RunContinued":
            out.append(self._event("run.continued", {"agent_key": self.agent_key}, internal=True))
            out.append(self._bot("working"))
        elif etype in {"RunCompleted", "RunCompletedEvent"}:
            out.append(self._bot("done"))
            out.append(self._step(title="运行完成", status="done"))
        elif etype == "RunCancelled":
            out.append(self._bot("idle"))
            out.append(self._step(title="运行已取消", status="failed", detail="cancelled"))
        elif etype in {"RunError", "RunErrorEvent"}:
            error_text = getattr(event, "content", None) or getattr(event, "error", None)
            detail = self._safe(error_text)
            out.append(self._bot("blocked"))
            out.append(self._step(title="运行失败", status="failed", detail=detail))
        return out


def summarize_tool_for_audit(tool: Any) -> dict[str, Any]:
    """Small tool summary used by tests / diagnostics."""
    return {
        "tool_name": getattr(tool, "tool_name", None),
        "tool_call_id": getattr(tool, "tool_call_id", None),
        "requires_confirmation": getattr(tool, "requires_confirmation", None),
        "confirmed": getattr(tool, "confirmed", None),
        "result_summary": summarize_payload(getattr(tool, "result", None))
        if getattr(tool, "result", None) is not None
        else None,
        "tool_call_error": getattr(tool, "tool_call_error", None),
    }
