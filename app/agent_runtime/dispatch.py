"""Thin dispatch facade for worker pipelines (S1-04/S1-05).

Holds one process-local ``AgentRuntime`` so the Agent cache and cancellation
flags survive across tasks. Workers can also construct their own
``AgentRuntime`` instance; ``reset_default_runtime`` is used by tests.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.agent_runtime.events import DomainEvent
from app.agent_runtime.runtime import AgentRuntime
from app.agent_runtime.types import RunResult

_runtime_lock = threading.Lock()
_default_runtime: AgentRuntime | None = None


def get_default_runtime(**kwargs: Any) -> AgentRuntime:
    global _default_runtime
    with _runtime_lock:
        if _default_runtime is None:
            _default_runtime = AgentRuntime(**kwargs)
        return _default_runtime


def reset_default_runtime() -> None:
    global _default_runtime
    with _runtime_lock:
        _default_runtime = None


def start_run(agent_ref: Any, input: Any, **kwargs: Any) -> RunResult:
    return get_default_runtime().start_run(agent_ref, input, **kwargs)


def continue_run(agent_ref: Any, **kwargs: Any) -> RunResult:
    return get_default_runtime().continue_run(agent_ref, **kwargs)


def cancel(run_id: str, *, session_id: str | None = None) -> dict[str, Any]:
    return get_default_runtime().cancel(run_id, session_id=session_id)


def run(
    agent_ref: Any,
    input: Any,
    *,
    session_id: str | None = None,
    run_id: str | None = None,
    user_id: str | None = None,
    project_id: Any | None = None,
    ticket_id: Any | None = None,
    assignment_id: Any | None = None,
    root: str | Path | None = None,
    output_schema: Any | None = None,
    use_json_mode: bool | None = None,
    event_callback: Callable[[DomainEvent], Any] | None = None,
    event_sink: Callable[[DomainEvent], Any] | None = None,
    **kwargs: Any,
) -> RunResult:
    """Architecture 5.2.2 name: ``dispatch.run``."""
    return get_default_runtime().start_run(
        agent_ref,
        input,
        session_id=session_id,
        run_id=run_id,
        user_id=user_id,
        project_id=project_id,
        ticket_id=ticket_id,
        assignment_id=assignment_id,
        root=root,
        output_schema=output_schema,
        use_json_mode=use_json_mode,
        event_callback=event_callback or event_sink,
        **kwargs,
    )


def resume(
    agent_ref: Any,
    *,
    run_id: str,
    session_id: str,
    requirements: Sequence[Any],
    event_callback: Callable[[DomainEvent], Any] | None = None,
    event_sink: Callable[[DomainEvent], Any] | None = None,
    **kwargs: Any,
) -> RunResult:
    """Architecture 5.2.2 name: ``dispatch.continue_run``."""
    return get_default_runtime().continue_run(
        agent_ref,
        run_id=run_id,
        session_id=session_id,
        requirements=requirements,
        event_callback=event_callback or event_sink,
        **kwargs,
    )


def resolve_effective_model(
    session: Any, *, owner_token_hash: str | None, model_config: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """Effective model summary for API display (never raises; returns None on gap)."""
    from app.agent_runtime.errors import ProviderResolutionError
    from app.agent_runtime.models import resolve_provider

    try:
        resolved = resolve_provider(
            session,
            owner_token_hash=owner_token_hash,
            model_config=model_config,
            required_capabilities=(),
        )
    except ProviderResolutionError:
        return None
    return {
        "provider_id": resolved.provider_id,
        "adapter": resolved.adapter,
        "model": resolved.model,
        "source": resolved.source,
    }
