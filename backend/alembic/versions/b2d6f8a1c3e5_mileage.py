"""Mileage

Revision ID: b2d6f8a1c3e5
Revises: e9a1c3f5b7d2
Create Date: 2026-12-24

Miles driven, asked at every check-out and paid in payroll. Adds the miles on
a check-out (and an employee's change waiting for HR), the day's miles on a
timesheet row, a per-mile rate and a taxed flag on the wage, and the miles and
their pay on a payslip. All empty or 0 by default, so nothing changes in pay
until HR sets a rate.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b2d6f8a1c3e5"
down_revision: Union[str, Sequence[str], None] = "e9a1c3f5b7d2"
branch_labels = None
depends_on = None


def _new_columns() -> dict:
    return {
    "attendance_events": [
        sa.Column("miles", sa.Float(), nullable=True),
        sa.Column("miles_requested", sa.Float(), nullable=True),
        sa.Column("miles_requested_at", sa.DateTime(), nullable=True),
    ],
    "hr_timesheets": [
        sa.Column("miles", sa.Float(), server_default="0", nullable=False),
    ],
    "hr_payroll_configs": [
        sa.Column("mileage_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("mileage_taxed", sa.Boolean(), server_default=sa.false(), nullable=False),
    ],
    "hr_payslips": [
        sa.Column("mileage_miles", sa.Float(), server_default="0", nullable=False),
        sa.Column("mileage_pay", sa.Numeric(12, 2), server_default="0", nullable=False),
        sa.Column("mileage_taxed", sa.Boolean(), server_default=sa.false(), nullable=False),
    ],
    }


def _columns(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, columns in _new_columns().items():
        existing = _columns(table)
        with op.batch_alter_table(table) as batch:
            for column in columns:
                if column.name not in existing:
                    batch.add_column(column)


def downgrade() -> None:
    for table, columns in _new_columns().items():
        existing = _columns(table)
        with op.batch_alter_table(table) as batch:
            for column in columns:
                if column.name in existing:
                    batch.drop_column(column.name)
