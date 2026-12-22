"""A customer can accept a quotation, or ask for changes, through its link

Revision ID: d7f2a9c4e1b6
Revises: b4e8d2f6a9c1
Create Date: 2026-12-23

Adds the customer's answer to customer_quotations: accepted or changes
requested, the name and email given, the message and when. All empty for the
quotations already made, which have had no answer.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d7f2a9c4e1b6"
down_revision: Union[str, Sequence[str], None] = "b4e8d2f6a9c1"
branch_labels = None
depends_on = None

COLUMNS = (
    ("response_status", sa.String(length=24)),
    ("response_name", sa.String(length=200)),
    ("response_email", sa.String(length=320)),
    ("response_message", sa.Text()),
    ("responded_at", sa.DateTime()),
)


def upgrade() -> None:
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("customer_quotations")}
    for name, column_type in COLUMNS:
        if name not in existing:
            op.add_column("customer_quotations", sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("customer_quotations", name)
