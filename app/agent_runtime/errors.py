"""Structured errors for the agent runtime boundary.

Every failure that crosses the ``app.agent_runtime`` facade carries a stable
machine code and a human readable message. Messages never contain provider
secrets; callers can serialize errors with ``to_dict()``.
"""

from __future__ import annotations

from typing import Any


class AgentRuntimeError(Exception):
    """Base error with a stable code and optional structured details."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = {key: value for key, value in details.items() if value is not None}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = dict(self.details)
        return payload


class ProviderResolutionError(AgentRuntimeError):
    """Provider lookup / capability / adapter construction failure."""


class StructuredOutputError(AgentRuntimeError):
    """A run completed without schema-valid structured output."""

    def __init__(self, message: str, *, run_id: str | None = None, **details: Any) -> None:
        super().__init__("structured_output_invalid", message, run_id=run_id, **details)


class ToolNotWhitelistedError(AgentRuntimeError):
    """An agent definition referenced a tool outside the runtime whitelist."""


class FileToolError(AgentRuntimeError):
    """File tool validation or limit failure (returned to the model as JSON)."""


class SkillMaterializationError(AgentRuntimeError):
    """A bound skill snapshot could not be materialized safely."""


class SkillExecutionDisabledError(AgentRuntimeError):
    """Script execution was requested for a materialized skill."""


class MCPConfigurationError(AgentRuntimeError):
    """Connector grants/config or MCP lifecycle failure."""


class RuntimeExecutionError(AgentRuntimeError):
    """Unexpected failure while executing or continuing a run."""


class RequestResolutionError(AgentRuntimeError):
    """HITL request claim / answer conflict / expiry error."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        existing_action: str | None = None,
        requested_action: str | None = None,
        **details: Any,
    ) -> None:
        super().__init__(
            code,
            message,
            existing_action=existing_action,
            requested_action=requested_action,
            **details,
        )
