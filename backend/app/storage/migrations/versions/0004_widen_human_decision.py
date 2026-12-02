"""放宽人工复核结论字段：CONFIRMED/OVERTURNED/UNCERTAIN 超过 8 字符。

Revision ID: 0004_widen_human_decision
Revises: 0003_drop_rule_pack
Create Date: 2026-12-02
"""
from __future__ import annotations

from alembic import op

revision = "0004_widen_human_decision"
down_revision = "0003_drop_rule_pack"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE finding ALTER COLUMN human_decision TYPE VARCHAR(16)")


def downgrade() -> None:
    op.execute("UPDATE finding SET human_decision = NULL WHERE length(human_decision) > 8")
    op.execute("ALTER TABLE finding ALTER COLUMN human_decision TYPE VARCHAR(8)")
