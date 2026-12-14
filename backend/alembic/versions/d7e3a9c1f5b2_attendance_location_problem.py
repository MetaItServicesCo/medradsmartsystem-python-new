"""Why an attendance mark has no location

Revision ID: d7e3a9c1f5b2
Revises: c5d9e2a7f4b1
Create Date: 2026-12-14

A self check-in with no location now says why the browser gave none (not a
secure site, blocked, not found, timed out, not supported), so HR sees the
cause instead of a bare "No location recorded". Existing marks stay empty.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d7e3a9c1f5b2"
down_revision: Union[str, Sequence[str], None] = "c5d9e2a7f4b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("attendance_events") as batch:
        batch.add_column(sa.Column("location_problem", sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("attendance_events") as batch:
        batch.drop_column("location_problem")
