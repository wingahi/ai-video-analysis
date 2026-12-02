"""speaker turns, scoring calibration and evaluation platform

Revision ID: 0002_p2b_platform
Revises: 0001_initial
Create Date: 2026-11-30
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import inspect

from app.storage.models import Base

revision = "0002_p2b_platform"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "speaker_turn",
    "scoring_sample",
    "calibration_run",
    "eval_dataset",
    "eval_sample",
    "eval_run",
)


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(inspect(bind).get_table_names())
    for name in _NEW_TABLES:
        if name not in existing:
            Base.metadata.tables[name].create(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    existing = set(inspect(bind).get_table_names())
    for name in reversed(_NEW_TABLES):
        if name in existing:
            Base.metadata.tables[name].drop(bind, checkfirst=True)
