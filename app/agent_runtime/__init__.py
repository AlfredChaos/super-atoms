"""Agent runtime boundary (S1-03).

All Agno execution details live inside this package. Importing
``app.agent_runtime`` itself stays lightweight (no Agno import); submodules
import Agno lazily after ``app.core.config`` has forced
``AGNO_TELEMETRY=false``.

Primary entry points:
- ``app.agent_runtime.runtime.AgentRuntime`` / ``dispatch`` facade
- ``app.agent_runtime.models`` provider resolution + capability checks
- ``app.agent_runtime.factory.AgentFactory`` dynamic Agent cache
- ``app.agent_runtime.tools.FileToolbox`` sandboxed file tools
- ``app.agent_runtime.skills`` / ``materialize`` SafeSkills materialization
- ``app.agent_runtime.hitl`` requirements <-> requests/cards + idempotent resume
- ``app.agent_runtime.mcp`` grant-scoped MCPTools placeholder
- ``app.agent_runtime.prompts`` structured prompts/schemas
- ``app.agent_runtime.starter`` Nova Vite starter baseline
"""

from __future__ import annotations

__all__ = ["AgentRuntime", "get_runtime_class"]


def get_runtime_class() -> type:
    """Lazily import ``AgentRuntime`` so package import does not load Agno."""
    from app.agent_runtime.runtime import AgentRuntime

    return AgentRuntime


def __getattr__(name: str) -> object:
    if name == "AgentRuntime":
        return get_runtime_class()
    raise AttributeError(name)
