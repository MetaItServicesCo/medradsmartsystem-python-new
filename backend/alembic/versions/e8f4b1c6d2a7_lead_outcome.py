"""Lead outcome

Revision ID: e8f4b1c6d2a7
Revises: d7e3a9c5b2f1
Create Date: 2026-11-30

A won lead says what was asked for, what was won and its value; a lost lead
says why. Adds to leads: won_enquiry, won_item, won_value, lost_reason,
lost_note and closed_at, all empty for every existing lead. Nothing else
changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e8f4b1c6d2a7"
down_revision: Union[str, Sequence[str], None] = "d7e3a9c5b2f1"
branch_labels = None
depends_on = None

COLUMNS = (
    ("won_enquiry", sa.Text()),
    ("won_item", sa.Text()),
    ("won_value", sa.Numeric(12, 2)),
    ("lost_reason", sa.String(length=40)),
    ("lost_note", sa.Text()),
    ("closed_at", sa.DateTime()),
)


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("leads")}


def upgrade() -> None:
    existing = _columns()
    for name, kind in COLUMNS:
        if name not in existing:
            op.add_column("leads", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    existing = _columns()
    for name, _kind in reversed(COLUMNS):
        if name in existing:
            op.drop_column("leads", name)
