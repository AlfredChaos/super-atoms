"""agent soul persona field

Revision ID: 0005_agent_soul
Revises: 0004_platform_limits
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_agent_soul"
down_revision: str | None = "0004_platform_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_definitions",
        sa.Column("soul", sa.Text(), server_default=sa.text("''"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("agent_definitions", "soul")
