"""allow manual_edit version source_type

Revision ID: 0006_manual_edit_source_type
Revises: 0005_agent_soul
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_manual_edit_source_type"
down_revision: str | None = "0005_agent_soul"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_TYPES = "'chat', 'issue', 'restore', 'system'"
_NEW_TYPES = "'chat', 'issue', 'restore', 'system', 'manual_edit'"


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_versions_source_type_valid"), "versions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_versions_source_type_valid"),
        "versions",
        f"source_type IN ({_NEW_TYPES})",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_versions_source_type_valid"), "versions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_versions_source_type_valid"),
        "versions",
        f"source_type IN ({_OLD_TYPES})",
    )
