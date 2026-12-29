"""allow clarify decision outcome

Revision ID: 0007_milo_clarify_outcome
Revises: 0006_manual_edit_source_type
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007_milo_clarify_outcome"
down_revision: str | None = "0006_manual_edit_source_type"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_OUTCOMES = "'accept', 'ignore', 'stop', 'would_accept'"
_NEW_OUTCOMES = "'accept', 'ignore', 'stop', 'would_accept', 'clarify'"


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_decisions_outcome_valid"), "decisions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_decisions_outcome_valid"),
        "decisions",
        f"outcome IN ({_NEW_OUTCOMES})",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_decisions_outcome_valid"), "decisions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_decisions_outcome_valid"),
        "decisions",
        f"outcome IN ({_OLD_OUTCOMES})",
    )
