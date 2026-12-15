"""One-time codes that connect a desktop app without a password

Revision ID: e4f8a2c6b9d1
Revises: d7e3a9c1f5b2
Create Date: 2026-12-16

"Connect this laptop" in MedRad shows a short code for a couple of minutes;
the MedRad Agent trades it for a device token, so no password is typed into
the app. Kept only as a hash and used once.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e4f8a2c6b9d1"
down_revision: Union[str, Sequence[str], None] = "d7e3a9c1f5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tracking_pairing_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("tracking_devices.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_tracking_pairing_codes_id", "tracking_pairing_codes", ["id"])
    op.create_index("ix_tracking_pairing_codes_user_id", "tracking_pairing_codes", ["user_id"])
    op.create_index("ix_tracking_pairing_codes_code_hash", "tracking_pairing_codes", ["code_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_tracking_pairing_codes_code_hash", table_name="tracking_pairing_codes")
    op.drop_index("ix_tracking_pairing_codes_user_id", table_name="tracking_pairing_codes")
    op.drop_index("ix_tracking_pairing_codes_id", table_name="tracking_pairing_codes")
    op.drop_table("tracking_pairing_codes")
