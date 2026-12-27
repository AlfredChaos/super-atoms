from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects import postgresql

metadata = MetaData()

spike_side_effects = Table(
    "spike_side_effects",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("dedupe_key", Text, nullable=False),
    Column("task_name", Text, nullable=False),
    Column(
        "payload",
        postgresql.JSONB(astext_type=Text()),
        nullable=False,
        server_default=text("'{}'::jsonb"),
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    ),
    UniqueConstraint("dedupe_key", name="uq_spike_side_effects_dedupe_key"),
)

spike_side_effect_events = Table(
    "spike_side_effect_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "side_effect_id",
        BigInteger,
        ForeignKey("spike_side_effects.id", name="fk_spike_side_effect_events_side_effect_id"),
        nullable=False,
    ),
    Column("dedupe_key", Text, nullable=False),
    Column("task_name", Text, nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    ),
)

spike_attempts = Table(
    "spike_attempts",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("task_name", Text, nullable=False),
    Column("dedupe_key", Text, nullable=True),
    Column("job_id", BigInteger, nullable=True),
    Column("attempt", Integer, nullable=False),
    Column("outcome", Text, nullable=False),
    Column(
        "at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    ),
)

spike_lock_runs = Table(
    "spike_lock_runs",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("resource", Text, nullable=False),
    Column("job_id", BigInteger, nullable=True),
    Column(
        "started_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp()"),
    ),
    Column("finished_at", DateTime(timezone=True), nullable=True),
)

spike_periodic_ticks = Table(
    "spike_periodic_ticks",
    metadata,
    Column("tick_ts", BigInteger, primary_key=True),
    Column(
        "fired_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    ),
    Column("job_id", BigInteger, nullable=True),
)
