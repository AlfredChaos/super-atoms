"""runtime lifecycle state machine and usage (CAP-10c)

Revision ID: 0010_runtime_lifecycle
Revises: 0009_retention_gc
Create Date: 2027-01-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_runtime_lifecycle"
down_revision: str | None = "0009_retention_gc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    now, uuid_default = sa.text("now()"), sa.text("gen_random_uuid()")
    op.create_table(
        "runtime_instances",
        sa.Column("id", sa.UUID(), server_default=uuid_default, nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("owner_token_hash", sa.Text(), nullable=False),
        sa.Column("version_id", sa.UUID(), nullable=True),
        sa.Column("tier", sa.Text(), server_default=sa.text("'L4'"), nullable=False),
        sa.Column("state", sa.Text(), server_default=sa.text("'sleeping'"), nullable=False),
        sa.Column("idle_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("wake_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("wake_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("max_run_seconds", sa.Integer(), server_default=sa.text("1800"), nullable=False),
        sa.Column("cpu_seconds_used", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column("usage_day", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.CheckConstraint(
            "state IN ('sleeping', 'waking', 'running', 'stopping', 'failed', 'wake_failed')",
            name=op.f("ck_runtime_instances_state_valid"),
        ),
        sa.CheckConstraint("tier IN ('L3', 'L4')", name=op.f("ck_runtime_instances_tier_valid")),
        sa.CheckConstraint(
            "wake_attempts >= 0 AND max_run_seconds > 0 AND cpu_seconds_used >= 0",
            name=op.f("ck_runtime_instances_usage_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_token_hash"], ["owners.token_hash"], ondelete="CASCADE",
            name=op.f("fk_runtime_instances_owner_token_hash_owners"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], ondelete="CASCADE",
            name=op.f("fk_runtime_instances_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["versions.id"], ondelete="SET NULL",
            name=op.f("fk_runtime_instances_version_id_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runtime_instances")),
        sa.UniqueConstraint("project_id", name="uq_runtime_instances_project_id"),
    )
    op.create_index(
        "ix_runtime_instances_owner_state", "runtime_instances",
        ["owner_token_hash", "state"], unique=False,
    )
    op.create_index(
        "ix_runtime_instances_state_idle_deadline", "runtime_instances",
        ["state", "idle_deadline"], unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_runtime_instances_state_idle_deadline", table_name="runtime_instances")
    op.drop_index("ix_runtime_instances_owner_state", table_name="runtime_instances")
    op.drop_table("runtime_instances")
