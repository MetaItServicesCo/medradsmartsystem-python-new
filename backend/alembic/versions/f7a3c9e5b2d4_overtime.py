"""Overtime: recorded per day, approved by HR, paid in the policy's currency

Revision ID: f7a3c9e5b2d4
Revises: e6f2b8d4a1c3
Create Date: 2026-12-11

Adds columns only, each with a default, so nothing that exists changes:
an attendance policy's overtime currency (USD) and whether every hour on a
weekend or holiday is overtime (no); a timesheet day's overtime hours, pay,
currency and approval; a payslip's overtime pay, its currency and whether it
is in gross pay.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f7a3c9e5b2d4"
down_revision: Union[str, Sequence[str], None] = "e6f2b8d4a1c3"
branch_labels = None
depends_on = None

COLUMNS = {
    "hr_attendance_policies": [
        sa.Column("overtime_currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("off_day_overtime", sa.Boolean(), nullable=False, server_default=sa.false()),
    ],
    "hr_timesheets": [
        sa.Column("overtime_hours", sa.Float(), nullable=False, server_default="0"),
        sa.Column("overtime_pay", sa.Float(), nullable=True),
        sa.Column("overtime_currency", sa.String(3), nullable=True),
        sa.Column("overtime_status", sa.String(10), nullable=True),
    ],
    "hr_payslips": [
        sa.Column("overtime_pay", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("overtime_currency", sa.String(3), nullable=True),
        sa.Column("overtime_in_gross", sa.Boolean(), nullable=False, server_default=sa.false()),
    ],
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, columns in COLUMNS.items():
        have = {column["name"] for column in inspector.get_columns(table)}
        for column in columns:
            if column.name not in have:
                op.add_column(table, column)
    indexes = {index["name"] for index in inspector.get_indexes("hr_timesheets")}
    if "ix_hr_timesheets_overtime_status" not in indexes:
        op.create_index("ix_hr_timesheets_overtime_status", "hr_timesheets", ["overtime_status"])


def downgrade() -> None:
    op.drop_index("ix_hr_timesheets_overtime_status", table_name="hr_timesheets")
    for table, columns in COLUMNS.items():
        for column in columns:
            op.drop_column(table, column.name)
