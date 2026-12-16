"""AI verdict on whether a tracked day looked productive

Revision ID: a6c2e9f4d8b3
Revises: f2b7c4d9e1a3
Create Date: 2026-12-17

Each day's AI summary also says whether the laptop activity looked productive
(productive, partly_productive, not_productive or cant_tell) and why. Both are
empty on summaries written before this; regenerating one fills them.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a6c2e9f4d8b3"
down_revision: Union[str, Sequence[str], None] = "f2b7c4d9e1a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tracking_day_summaries", sa.Column("productivity", sa.String(length=20), nullable=True))
    op.add_column("tracking_day_summaries", sa.Column("productivity_note", sa.String(length=1000), nullable=True))


def downgrade() -> None:
    op.drop_column("tracking_day_summaries", "productivity_note")
    op.drop_column("tracking_day_summaries", "productivity")
