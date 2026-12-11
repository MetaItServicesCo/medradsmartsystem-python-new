"""Service quotations: a link to view and pay one, as an invoice has

Revision ID: a8d3f1c6e2b7
Revises: f7a3c9e5b2d4
Create Date: 2026-12-12

Adds a service quotation's link columns, all empty, as an invoice has them;
and lets a quotation payment have no signed-in user, for one paid through its
link by whoever holds it. Nothing that exists changes.

Downgrading fails while any quotation payment was made through a link (it has
no user); those must be dealt with first.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a8d3f1c6e2b7"
down_revision: Union[str, Sequence[str], None] = "f7a3c9e5b2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("service_request_quotations") as batch:
        batch.add_column(sa.Column("public_link_nonce", sa.String(64), nullable=True))
        batch.add_column(sa.Column("public_link_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("public_link_expires_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("public_link_sent_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("public_link_email", sa.String(320), nullable=True))
        batch.create_index("ix_service_request_quotations_public_link_hash", ["public_link_hash"], unique=True)
    with op.batch_alter_table("quotation_payments") as batch:
        batch.alter_column("created_by_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("quotation_payments") as batch:
        batch.alter_column("created_by_id", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("service_request_quotations") as batch:
        batch.drop_index("ix_service_request_quotations_public_link_hash")
        batch.drop_column("public_link_email")
        batch.drop_column("public_link_sent_at")
        batch.drop_column("public_link_expires_at")
        batch.drop_column("public_link_hash")
        batch.drop_column("public_link_nonce")
