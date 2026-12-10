"""Customer quotations: no tax

Revision ID: e6f2b8d4a1c3
Revises: d5e1a7c3b9f2
Create Date: 2026-12-11

A service or inspection quotation can be made with no tax at all. Adds one
column, customer_quotations.no_tax, false for every quotation already made.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e6f2b8d4a1c3"
down_revision: Union[str, Sequence[str], None] = "d5e1a7c3b9f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("customer_quotations")}
    if "no_tax" not in columns:
        op.add_column(
            "customer_quotations",
            sa.Column("no_tax", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    op.drop_column("customer_quotations", "no_tax")
