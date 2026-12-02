"""移除本地规则包存储；知识库由外部 wgh-rag-system 维护。

Revision ID: 0003_drop_rule_pack
Revises: 0002_p2b_platform
Create Date: 2026-12-01
"""
from __future__ import annotations

from alembic import op

revision = "0003_drop_rule_pack"
down_revision = "0002_p2b_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rule_pack")


def downgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS rule_pack (
            id VARCHAR(64) PRIMARY KEY,
            name VARCHAR(128) NOT NULL,
            window_model VARCHAR(128) NOT NULL,
            window_id BIGINT,
            kb_ids JSON NOT NULL DEFAULT '[]',
            version VARCHAR(32) NOT NULL,
            prompt_version VARCHAR(64),
            citation_mode VARCHAR(16) NOT NULL DEFAULT 'SINGLE_PASS',
            judge_runs INTEGER NOT NULL DEFAULT 3,
            config_json JSON NOT NULL DEFAULT '{}',
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            effective_at TIMESTAMPTZ,
            status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_rule_pack_default ON rule_pack (status, is_default)")
