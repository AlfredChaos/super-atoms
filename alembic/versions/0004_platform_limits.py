"""platform limits: daily token usage table and enforced policy marker

Revision ID: 0004_platform_limits
Revises: 0002_idempotency_keys
Create Date: 2026-12-28

NOTE: if ``0003_perf_indexes`` lands on the same base, rebase this migration's
``down_revision`` onto it so Alembic keeps a single head.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_platform_limits"
down_revision: str | None = "0002_idempotency_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "token_usage_daily",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("tokens_in", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("tokens_out", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("calls", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "scope IN ('global', 'owner')",
            name=op.f("ck_token_usage_daily_scope_valid"),
        ),
        sa.CheckConstraint(
            "(scope = 'global' AND subject = '*') OR "
            "(scope = 'owner' AND subject <> '*')",
            name=op.f("ck_token_usage_daily_subject_scope_consistency"),
        ),
        sa.CheckConstraint(
            "tokens_in >= 0 AND tokens_out >= 0 AND calls >= 0",
            name=op.f("ck_token_usage_daily_counts_non_negative"),
        ),
        sa.PrimaryKeyConstraint("day", "scope", "subject", name=op.f("pk_token_usage_daily")),
    )
    op.create_index(
        "ix_token_usage_daily_scope_day",
        "token_usage_daily",
        ["scope", "day"],
        unique=False,
    )
    op.alter_column(
        "policies",
        "quota_enforcement",
        existing_type=sa.Text(),
        server_default=sa.text("'enforced'"),
        existing_nullable=False,
    )
    op.execute(
        "UPDATE policies SET quota_enforcement = 'enforced' "
        "WHERE quota_enforcement = 'placeholder'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE policies SET quota_enforcement = 'placeholder' "
        "WHERE quota_enforcement = 'enforced'"
    )
    op.alter_column(
        "policies",
        "quota_enforcement",
        existing_type=sa.Text(),
        server_default=sa.text("'placeholder'"),
        existing_nullable=False,
    )
    op.drop_index("ix_token_usage_daily_scope_day", table_name="token_usage_daily")
    op.drop_table("token_usage_daily")
