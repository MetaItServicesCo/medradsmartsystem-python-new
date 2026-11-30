"""Timesheet rows that wait for HR approval

Revision ID: a1c5e9f3b7d2
Revises: f9a2c7d4e1b8
Create Date: 2026-12-01

Work recorded on a weekend or holiday now counts its hours, and is paid only
once HR approves the row. Adds hr_timesheets.needs_approval, false for every
existing row, so nothing already generated changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a1c5e9f3b7d2"
down_revision: Union[str, Sequence[str], None] = "f9a2c7d4e1b8"
branch_labels = None
depends_on = None


def _has_column() -> bool:
    return "needs_approval" in {column["name"] for column in sa.inspect(op.get_bind()).get_columns("hr_timesheets")}


def upgrade() -> None:
    if not _has_column():
        op.add_column("hr_timesheets", sa.Column("needs_approval", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    if _has_column():
        op.drop_column("hr_timesheets", "needs_approval")
