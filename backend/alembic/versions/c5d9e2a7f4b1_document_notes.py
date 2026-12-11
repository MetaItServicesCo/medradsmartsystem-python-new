"""Notes on invoices and service quotations, for the customer

Revision ID: c5d9e2a7f4b1
Revises: a8d3f1c6e2b7
Create Date: 2026-12-12

Adds the Notes box text an invoice and a service quotation show their customer,
both empty. A sales invoice keeps showing its quotation's notes until Billing
writes its own. Nothing that exists changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c5d9e2a7f4b1"
down_revision: Union[str, Sequence[str], None] = "a8d3f1c6e2b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("invoices") as batch:
        batch.add_column(sa.Column("document_notes", sa.Text(), nullable=True))
    with op.batch_alter_table("service_request_quotations") as batch:
        batch.add_column(sa.Column("notes", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("service_request_quotations") as batch:
        batch.drop_column("notes")
    with op.batch_alter_table("invoices") as batch:
        batch.drop_column("document_notes")
