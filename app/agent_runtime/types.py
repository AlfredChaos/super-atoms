"""Plain dataclasses shared across the agent_runtime facade."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent_runtime.events import DomainEvent


@dataclass
class RequirementInfo:
    requirement_id: str
    kind: str  # approval | question | oauth
    pause_type: str | None
    tool_name: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    tool_call_id: str | None = None
    needs_confirmation: bool = False
    needs_user_input: bool = False
    questions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "kind": self.kind,
            "pause_type": self.pause_type,
            "tool_name": self.tool_name,
            "tool_args": dict(self.tool_args),
            "tool_call_id": self.tool_call_id,
            "needs_confirmation": self.needs_confirmation,
            "needs_user_input": self.needs_user_input,
            "questions": list(self.questions),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RequirementInfo:
        return cls(
            requirement_id=str(data.get("requirement_id") or data.get("id") or ""),
            kind=str(data.get("kind") or "approval"),
            pause_type=data.get("pause_type"),
            tool_name=data.get("tool_name"),
            tool_args=dict(data.get("tool_args") or {}),
            tool_call_id=data.get("tool_call_id"),
            needs_confirmation=bool(
                data.get("needs_confirmation", data.get("kind") == "approval")
            ),
            needs_user_input=bool(
                data.get("needs_user_input", data.get("kind") == "question")
            ),
            questions=list(data.get("questions") or []),
        )


@dataclass
class RunResult:
    run_id: str
    session_id: str
    user_id: str | None
    agent_key: str | None
    agent_definition_id: str | None
    status: str  # completed | paused | error | cancelled
    content: Any = None
    structured_output: Any = None
    requirements: list[RequirementInfo] = field(default_factory=list)
    events: list[DomainEvent] = field(default_factory=list)
    error: dict[str, Any] | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    cache_hit: bool = False
    raw_status: str | None = None
    model: dict[str, Any] | None = None
    root: str | None = None
    raw_run_output: Any = field(default=None, repr=False)

    def public_events(self) -> list[DomainEvent]:
        return [event for event in self.events if not event.internal]

    def to_dict(self, *, include_events: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "agent_key": self.agent_key,
            "agent_definition_id": self.agent_definition_id,
            "status": self.status,
            "content": self.content,
            "structured_output": (
                self.structured_output.model_dump()
                if hasattr(self.structured_output, "model_dump")
                else None
            ),
            "requirements": [req.to_dict() for req in self.requirements],
            "error": self.error,
            "usage": dict(self.usage),
            "cache_hit": self.cache_hit,
            "raw_status": self.raw_status,
            "model": self.model,
            "root": self.root,
        }
        if include_events:
            payload["events"] = [event.to_dict() for event in self.events]
        return payload


@dataclass
class ClaimResult:
    request_id: str
    claimed: bool
    idempotent: bool
    status: str
    run_id: str | None
    requirement_id: str | None
    session_id: str | None
    agent_key: str | None
    agent_definition_id: str | None
    project_id: str
    ticket_id: str | None
    kind: str
    action: str
    value: Any = None
    existing_action: str | None = None


@dataclass
class ResumeResult:
    accepted: bool
    idempotent: bool
    request_id: str
    status: str
    run_result: RunResult | None = None
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "idempotent": self.idempotent,
            "request_id": self.request_id,
            "status": self.status,
            "error": self.error,
            "run_result": self.run_result.to_dict() if self.run_result else None,
        }
