"""Attendance corrections

Revision ID: c4e8a2f6b9d1
Revises: f3b8d1e6a4c9
Create Date: 2026-12-04

HR can correct the time of a scan, keeping the time it was first recorded at,
and a scan remembers who reviewed it and when, which is what locks the
employee's note once HR has decided. Adds four empty columns to
attendance_events (the fourth, break_minutes, is the break an employee says
they took when checking out) and break_minutes to hr_attendance_policies,
0 by default so no policy changes until HR sets it.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c4e8a2f6b9d1"
down_revision: Union[str, Sequence[str], None] = "f3b8d1e6a4c9"
branch_labels = None
depends_on = None


def _columns(table: str = "attendance_events") -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _columns()
    with op.batch_alter_table("attendance_events") as batch:
        if "original_event_time" not in existing:
            batch.add_column(sa.Column("original_event_time", sa.DateTime(), nullable=True))
        if "reviewed_by_id" not in existing:
            batch.add_column(sa.Column("reviewed_by_id", sa.Integer(),
                                       sa.ForeignKey("users.id", ondelete="SET NULL",
                                                     name="fk_attendance_events_reviewed_by_id"),
                                       nullable=True))
        if "reviewed_at" not in existing:
            batch.add_column(sa.Column("reviewed_at", sa.DateTime(), nullable=True))
        if "break_minutes" not in existing:
            batch.add_column(sa.Column("break_minutes", sa.Integer(), nullable=True))
    if "break_minutes" not in _columns("hr_attendance_policies"):
        with op.batch_alter_table("hr_attendance_policies") as batch:
            batch.add_column(sa.Column("break_minutes", sa.Integer(), server_default="0", nullable=False))


def downgrade() -> None:
    if "break_minutes" in _columns("hr_attendance_policies"):
        with op.batch_alter_table("hr_attendance_policies") as batch:
            batch.drop_column("break_minutes")
    existing = _columns()
    with op.batch_alter_table("attendance_events") as batch:
        for name in ("break_minutes", "reviewed_at", "reviewed_by_id", "original_event_time"):
            if name in existing:
                batch.drop_column(name)
