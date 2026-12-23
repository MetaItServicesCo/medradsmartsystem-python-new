"""Paid versions of an invoice, kept when an Admin changes it after payment

Revision ID: e9a1c3f5b7d2
Revises: d7f2a9c4e1b6
Create Date: 2026-12-23

An invoice with a payment can now be changed by an Admin or Super Admin, with
a reason. Before each such change the invoice as it stood is kept here, whole,
so the version the customer paid can still be viewed and printed.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e9a1c3f5b7d2"
down_revision: Union[str, Sequence[str], None] = "d7f2a9c4e1b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invoice_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("total_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("amount_paid", sa.Numeric(10, 2), nullable=False),
        sa.Column("refunded_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("card_fee_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_id", "revision_number", name="uq_invoice_revisions_invoice_number"),
    )
    op.create_index("ix_invoice_revisions_id", "invoice_revisions", ["id"])
    op.create_index("ix_invoice_revisions_invoice_id", "invoice_revisions", ["invoice_id"])


def downgrade() -> None:
    op.drop_index("ix_invoice_revisions_invoice_id", table_name="invoice_revisions")
    op.drop_index("ix_invoice_revisions_id", table_name="invoice_revisions")
    op.drop_table("invoice_revisions")
