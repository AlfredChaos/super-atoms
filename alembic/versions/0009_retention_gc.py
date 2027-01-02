"""version retention, trash and preview TTL columns (CAP-10b)

Revision ID: 0009_retention_gc
Revises: 0008_decision_capability_route
Create Date: 2027-01-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_retention_gc"
down_revision: str | None = "0008_decision_capability_route"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "versions",
        sa.Column("pinned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "versions",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "versions",
        sa.Column("preview_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_versions_project_deleted_at",
        "versions",
        ["project_id", "deleted_at"],
        unique=False,
    )
    op.create_index(
        "ix_versions_project_pinned",
        "versions",
        ["project_id", "pinned"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_versions_project_pinned", table_name="versions")
    op.drop_index("ix_versions_project_deleted_at", table_name="versions")
    op.drop_column("versions", "preview_expires_at")
    op.drop_column("versions", "deleted_at")
    op.drop_column("versions", "pinned")
