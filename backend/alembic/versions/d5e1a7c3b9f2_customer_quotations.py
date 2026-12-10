"""Customer quotations

Revision ID: d5e1a7c3b9f2
Revises: c4e8a2f6b9d1
Create Date: 2026-12-10

Quotations for service and inspection work made before there is any request,
sent to the customer by email or link. Adds one new table,
customer_quotations. Nothing that exists changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d5e1a7c3b9f2"
down_revision: Union[str, Sequence[str], None] = "c4e8a2f6b9d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "customer_quotations" in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        "customer_quotations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("quotation_number", sa.String(length=32), nullable=False),
        sa.Column("facility_id", sa.Integer(), nullable=True),
        sa.Column("customer_name", sa.String(length=200), nullable=False),
        sa.Column("customer_email", sa.String(length=320), nullable=True),
        sa.Column("customer_phone", sa.String(length=40), nullable=True),
        sa.Column("customer_address", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("line_items", sa.JSON(), nullable=False),
        sa.Column("subtotal", sa.Numeric(10, 2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("public_link_nonce", sa.String(length=64), nullable=True),
        sa.Column("public_link_hash", sa.String(length=64), nullable=True),
        sa.Column("public_link_expires_at", sa.DateTime(), nullable=True),
        sa.Column("public_link_sent_at", sa.DateTime(), nullable=True),
        sa.Column("public_link_email", sa.String(length=320), nullable=True),
        sa.ForeignKeyConstraint(["facility_id"], ["facilities.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_customer_quotations_id", "customer_quotations", ["id"])
    op.create_index("ix_customer_quotations_kind", "customer_quotations", ["kind"])
    op.create_index("ix_customer_quotations_quotation_number", "customer_quotations", ["quotation_number"], unique=True)
    op.create_index("ix_customer_quotations_facility_id", "customer_quotations", ["facility_id"])
    op.create_index("ix_customer_quotations_public_link_hash", "customer_quotations", ["public_link_hash"], unique=True)


def downgrade() -> None:
    if "customer_quotations" not in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    for name in ("public_link_hash", "facility_id", "quotation_number", "kind", "id"):
        op.drop_index(f"ix_customer_quotations_{name}", table_name="customer_quotations")
    op.drop_table("customer_quotations")
