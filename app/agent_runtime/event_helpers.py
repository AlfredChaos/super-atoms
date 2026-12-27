"""Small helpers for synthesizing domain events outside Agno RunEvents."""

from __future__ import annotations

from app.agent_runtime.events import DomainEvent, RunEventMapper


def failure_events(
    mapper: RunEventMapper,
    *,
    title: str,
    detail: str | None,
    status: str = "error",
) -> list[DomainEvent]:
    """Bot blocked + run.step failed pair for runtime-level failures."""
    bot_status = "idle" if status == "cancelled" else "blocked"
    bot = DomainEvent(
        type="bot.status",
        data={
            "agent_key": mapper.agent_key,
            "status": bot_status,
            "ticket_id": mapper.ticket_id,
        },
        run_id=mapper.run_id,
        session_id=mapper.session_id,
    )
    step = mapper._step(title=title, status="failed", detail=detail)
    return [bot, step]
