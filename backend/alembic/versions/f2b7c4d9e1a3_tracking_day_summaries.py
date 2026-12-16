"""AI summaries of a person's desktop activity for a day

Revision ID: f2b7c4d9e1a3
Revises: e4f8a2c6b9d1
Create Date: 2026-12-16

Claude's plain account of one person-day of desktop activity, as Tracker wrote
it: what the activity shows, grouped into entries, and what it cannot see. The
activity blocks stay the record; this only describes them.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f2b7c4d9e1a3"
down_revision: Union[str, Sequence[str], None] = "e4f8a2c6b9d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tracking_day_summaries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("local_day", sa.Date(), nullable=False),
        sa.Column("summary", sa.String(length=2000), nullable=False),
        sa.Column("entries", sa.JSON(), nullable=False),
        sa.Column("not_captured", sa.JSON(), nullable=False),
        sa.Column("block_count", sa.Integer(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False),
        sa.Column("generated_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("user_id", "local_day", name="uq_tracking_day_summary"),
    )
    op.create_index("ix_tracking_day_summaries_id", "tracking_day_summaries", ["id"])


def downgrade() -> None:
    op.drop_index("ix_tracking_day_summaries_id", table_name="tracking_day_summaries")
    op.drop_table("tracking_day_summaries")
