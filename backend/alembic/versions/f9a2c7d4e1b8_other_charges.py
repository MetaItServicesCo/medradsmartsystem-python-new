"""Other charges on Sales quotation lines and rental items

Revision ID: f9a2c7d4e1b8
Revises: e8f4b1c6d2a7
Create Date: 2026-12-01

A Sales quotation line and a rental item can carry named other charges
beside Shipping & Packing, Delivery & Setup and Labor. Adds one optional
JSON column, other_charges, to sales_quotation_line_items and to
rental_items; it is empty for every existing line and item, so no
existing price, invoice or total changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f9a2c7d4e1b8"
down_revision: Union[str, Sequence[str], None] = "e8f4b1c6d2a7"
branch_labels = None
depends_on = None

TABLES = ("sales_quotation_line_items", "rental_items")


def _has_column(table: str) -> bool:
    return "other_charges" in {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in TABLES:
        if not _has_column(table):
            op.add_column(table, sa.Column("other_charges", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in reversed(TABLES):
        if _has_column(table):
            op.drop_column(table, "other_charges")
