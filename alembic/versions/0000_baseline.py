"""baseline: empty S0-01 migration (business schema is owned by S1-01)

Revision ID: 0000_baseline
Revises:
Create Date: 2026-12-28

"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0000_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Intentionally empty: this migration only creates alembic_version so
    # readiness can distinguish "migrated" from "unmigrated". S1-01 owns all
    # business tables/constraints.
    pass


def downgrade() -> None:
    pass
