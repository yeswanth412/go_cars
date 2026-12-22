"""add_customer_verifications_table

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-11-18 21:35:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_verifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("legal_name", sa.String(length=150), nullable=False),
        sa.Column("identity_doc_type", sa.String(length=50), nullable=False),
        sa.Column("license_number", sa.String(length=100), nullable=False),
        sa.Column("license_expiry_date", sa.Date(), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="SUBMITTED"),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_customer_verifications_user_id", "customer_verifications", ["user_id"], unique=True)
    op.create_index("ix_customer_verifications_license_number", "customer_verifications", ["license_number"])
    op.create_index("ix_customer_verifications_status", "customer_verifications", ["status"])
    op.create_index(
        "idx_customer_verifications_status_submitted",
        "customer_verifications",
        ["status", "submitted_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_customer_verifications_status_submitted", table_name="customer_verifications")
    op.drop_index("ix_customer_verifications_status", table_name="customer_verifications")
    op.drop_index("ix_customer_verifications_license_number", table_name="customer_verifications")
    op.drop_index("ix_customer_verifications_user_id", table_name="customer_verifications")
    op.drop_table("customer_verifications")
