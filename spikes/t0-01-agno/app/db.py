"""Domain tables for the spike (public schema) + Agno PostgresDb handle (separate schema).

Domain tables are created only by Alembic. Agno tables live in `settings.agno_schema`
(default `agno`; note Agno's own default when db_schema is omitted is `ai`).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    Engine,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB

from .config import settings

metadata = MetaData()

spike_runs = Table(
    "spike_runs",
    metadata,
    Column("run_id", Text, primary_key=True),
    Column("session_id", Text, nullable=False, index=True),
    Column("user_id", Text, nullable=False),
    Column("agent_key", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("content", Text, nullable=True),
    Column("requirement_id", Text, nullable=True),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

spike_requests = Table(
    "spike_requests",
    metadata,
    Column("id", Text, primary_key=True),
    Column("run_id", Text, nullable=False, index=True),
    Column("session_id", Text, nullable=False),
    Column("user_id", Text, nullable=False),
    Column("agent_key", Text, nullable=False),
    Column("tool_name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),  # pending | resuming | completed | failed | denied_completed
    Column("decision", Text, nullable=True),  # approve | deny
    Column("note", Text, nullable=True),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("answered_at", DateTime(timezone=True), nullable=True),
    Column("resumed_at", DateTime(timezone=True), nullable=True),
)

spike_events = Table(
    "spike_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("run_id", Text, nullable=False, index=True),
    Column("session_id", Text, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("event_type", Text, nullable=False),
    Column("payload", JSON().with_variant(JSONB, "postgresql"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("run_id", "seq", name="uq_spike_events_run_seq"),
)

spike_tool_calls = Table(
    "spike_tool_calls",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("run_id", Text, nullable=False, index=True),
    Column("tool_name", Text, nullable=False),
    Column("tool_args", JSON().with_variant(JSONB, "postgresql"), nullable=False),
    Column("executed_at", DateTime(timezone=True), nullable=False),
)

domain_engine: Engine = create_engine(settings.db_url, pool_pre_ping=True, future=True)


def now() -> datetime:
    return datetime.now(timezone.utc)


def insert_run(*, run_id: str, session_id: str, user_id: str, agent_key: str, status: str) -> None:
    ts = now()
    with domain_engine.begin() as conn:
        conn.execute(
            spike_runs.insert().values(
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                agent_key=agent_key,
                status=status,
                created_at=ts,
                updated_at=ts,
            )
        )


def update_run(run_id: str, **values) -> None:
    values["updated_at"] = now()
    with domain_engine.begin() as conn:
        conn.execute(update(spike_runs).where(spike_runs.c.run_id == run_id).values(**values))


def get_run(run_id: str) -> dict | None:
    with domain_engine.connect() as conn:
        row = conn.execute(select(spike_runs).where(spike_runs.c.run_id == run_id)).mappings().first()
        return dict(row) if row else None


def insert_events(run_id: str, session_id: str, events: list[tuple[str, dict]]) -> int:
    """Append events with per-run monotonic seq. Returns number inserted."""
    if not events:
        return 0
    with domain_engine.begin() as conn:
        current = conn.execute(
            text("SELECT COALESCE(MAX(seq), 0) FROM spike_events WHERE run_id = :run_id"),
            {"run_id": run_id},
        ).scalar_one()
        ts = now()
        rows = []
        for offset, (event_type, payload) in enumerate(events, start=1):
            rows.append(
                {
                    "run_id": run_id,
                    "session_id": session_id,
                    "seq": current + offset,
                    "event_type": event_type,
                    "payload": payload,
                    "created_at": ts,
                }
            )
        conn.execute(spike_events.insert(), rows)
        return len(rows)


def get_events(run_id: str, after_seq: int = 0) -> list[dict]:
    with domain_engine.connect() as conn:
        rows = conn.execute(
            select(spike_events)
            .where(spike_events.c.run_id == run_id, spike_events.c.seq > after_seq)
            .order_by(spike_events.c.seq)
        ).mappings().all()
        return [dict(r) for r in rows]


def insert_request(**values) -> None:
    values.setdefault("created_at", now())
    with domain_engine.begin() as conn:
        conn.execute(spike_requests.insert().values(**values))


def get_request(request_id: str) -> dict | None:
    with domain_engine.connect() as conn:
        row = conn.execute(select(spike_requests).where(spike_requests.c.id == request_id)).mappings().first()
        return dict(row) if row else None


def get_requests_for_run(run_id: str) -> list[dict]:
    with domain_engine.connect() as conn:
        rows = conn.execute(
            select(spike_requests).where(spike_requests.c.run_id == run_id).order_by(spike_requests.c.created_at)
        ).mappings().all()
        return [dict(r) for r in rows]


def claim_request(request_id: str, decision: str, note: str | None) -> dict | None:
    """Atomically move pending -> resuming. Returns the claimed row or None."""
    with domain_engine.begin() as conn:
        row = conn.execute(
            update(spike_requests)
            .where(spike_requests.c.id == request_id, spike_requests.c.status == "pending")
            .values(status="resuming", decision=decision, note=note, answered_at=now())
            .returning(spike_requests)
        ).mappings().first()
        return dict(row) if row else None


def finish_request(request_id: str, status: str, error: str | None = None) -> None:
    with domain_engine.begin() as conn:
        conn.execute(
            update(spike_requests)
            .where(spike_requests.c.id == request_id)
            .values(status=status, error=error, resumed_at=now())
        )


def record_tool_call(run_id: str, tool_name: str, tool_args: dict) -> None:
    with domain_engine.begin() as conn:
        conn.execute(
            spike_tool_calls.insert().values(
                run_id=run_id, tool_name=tool_name, tool_args=tool_args, executed_at=now()
            )
        )


def count_tool_calls(run_id: str) -> int:
    with domain_engine.connect() as conn:
        return conn.execute(
            text("SELECT COUNT(*) FROM spike_tool_calls WHERE run_id = :run_id"), {"run_id": run_id}
        ).scalar_one()


def list_tool_calls(run_id: str) -> list[dict]:
    with domain_engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, run_id, tool_name, tool_args, executed_at FROM spike_tool_calls WHERE run_id = :run_id ORDER BY id"),
            {"run_id": run_id},
        ).mappings().all()
        return [dict(r) for r in rows]


def ping() -> bool:
    with domain_engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
