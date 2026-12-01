"""Lead won modules

Revision ID: f3b8d1e6a4c9
Revises: b2d6f0a4c8e1
Create Date: 2026-12-02

A won lead says which modules it was won for: service, inspection, sales or
rental, one or more. Adds one column to leads, won_modules, empty for every
existing lead. Nothing else changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f3b8d1e6a4c9"
down_revision: Union[str, Sequence[str], None] = "b2d6f0a4c8e1"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("leads")}


def upgrade() -> None:
    if "won_modules" not in _columns():
        op.add_column("leads", sa.Column("won_modules", sa.JSON(), nullable=True))


def downgrade() -> None:
    if "won_modules" in _columns():
        op.drop_column("leads", "won_modules")
