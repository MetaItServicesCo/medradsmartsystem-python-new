"""A service request quotation line can be left untaxed

Revision ID: b4e8d2f6a9c1
Revises: a6c2e9f4d8b3
Create Date: 2026-12-23

Staff can take the tax off one line of a quotation, keeping it on the rest.
Adds one column, quotation_line_items.no_tax, false for every line already
quoted, so no quotation's tax changes. (A standalone quotation keeps its lines
as JSON and needs no column.)
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b4e8d2f6a9c1"
down_revision: Union[str, Sequence[str], None] = "a6c2e9f4d8b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("quotation_line_items")}
    if "no_tax" not in columns:
        op.add_column(
            "quotation_line_items",
            sa.Column("no_tax", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    op.drop_column("quotation_line_items", "no_tax")
