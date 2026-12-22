"""task10_pricing_demo_payments_auth_otp

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-02 17:15:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Dynamic pricing columns on pricing_configurations
    op.add_column("pricing_configurations", sa.Column("category", sa.String(length=30), nullable=True))
    op.add_column("pricing_configurations", sa.Column("weekly_rate", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "pricing_configurations",
        sa.Column("included_km_per_day", sa.Integer(), nullable=False, server_default="250"),
    )
    op.add_column(
        "pricing_configurations",
        sa.Column("included_km_per_hour", sa.Integer(), nullable=False, server_default="20"),
    )
    op.add_column(
        "pricing_configurations",
        sa.Column("extra_km_rate", sa.Numeric(10, 2), nullable=False, server_default="15.00"),
    )
    op.add_column(
        "pricing_configurations",
        sa.Column("tax_percentage", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
    )
    op.create_index("ix_pricing_configurations_category", "pricing_configurations", ["category"])

    # Replace single global unique index with separate global fallback vs category tier unique indexes
    op.drop_index("uq_pricing_config_global_active", table_name="pricing_configurations")
    op.create_index(
        "uq_pricing_config_global_active",
        "pricing_configurations",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("car_id IS NULL AND category IS NULL AND is_active = TRUE"),
    )
    op.create_index(
        "uq_pricing_config_category_active",
        "pricing_configurations",
        ["category"],
        unique=True,
        postgresql_where=sa.text("car_id IS NULL AND category IS NOT NULL AND is_active = TRUE"),
    )
    op.create_check_constraint(
        "chk_pricing_weekly_rate_non_neg",
        "pricing_configurations",
        "weekly_rate IS NULL OR weekly_rate >= 0.00",
    )
    op.create_check_constraint(
        "chk_pricing_included_km_day_non_neg",
        "pricing_configurations",
        "included_km_per_day >= 0",
    )
    op.create_check_constraint(
        "chk_pricing_included_km_hour_non_neg",
        "pricing_configurations",
        "included_km_per_hour >= 0",
    )
    op.create_check_constraint(
        "chk_pricing_extra_km_rate_non_neg",
        "pricing_configurations",
        "extra_km_rate >= 0.00",
    )
    op.create_check_constraint(
        "chk_pricing_tax_pct_range",
        "pricing_configurations",
        "tax_percentage >= 0.00 AND tax_percentage <= 50.00",
    )

    # 2. Frozen booking pricing snapshot
    op.add_column(
        "bookings",
        sa.Column("pricing_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    # 3. Demo payment method & failure reason fields
    op.add_column("payments", sa.Column("payment_method", sa.String(length=30), nullable=True))
    op.add_column("payments", sa.Column("failure_reason", sa.String(length=255), nullable=True))

    # 4. User email verification flag (backfill existing pre-Task10 accounts as verified)
    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.execute(sa.text("UPDATE users SET email_verified = true"))

    # 5. Auth email token / OTP challenge store
    op.create_table(
        "auth_email_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resend_available_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_auth_email_tokens_user_id", "auth_email_tokens", ["user_id"])
    op.create_index("ix_auth_email_tokens_email", "auth_email_tokens", ["email"])
    op.create_index("ix_auth_email_tokens_purpose", "auth_email_tokens", ["purpose"])
    op.create_index("ix_auth_email_tokens_token_hash", "auth_email_tokens", ["token_hash"])

    # 6. Local development email outbox inspection table
    op.create_table(
        "dev_email_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("sender_email", sa.String(length=255), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("text_body", sa.Text(), nullable=False),
        sa.Column("html_body", sa.Text(), nullable=False),
        sa.Column("delivery_mode", sa.String(length=20), nullable=False, server_default="MOCK"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="SENT"),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_dev_email_outbox_recipient_email", "dev_email_outbox", ["recipient_email"])
    op.create_index("ix_dev_email_outbox_purpose", "dev_email_outbox", ["purpose"])
    op.create_index("ix_dev_email_outbox_created_at", "dev_email_outbox", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_dev_email_outbox_created_at", table_name="dev_email_outbox")
    op.drop_index("ix_dev_email_outbox_purpose", table_name="dev_email_outbox")
    op.drop_index("ix_dev_email_outbox_recipient_email", table_name="dev_email_outbox")
    op.drop_table("dev_email_outbox")

    op.drop_index("ix_auth_email_tokens_token_hash", table_name="auth_email_tokens")
    op.drop_index("ix_auth_email_tokens_purpose", table_name="auth_email_tokens")
    op.drop_index("ix_auth_email_tokens_email", table_name="auth_email_tokens")
    op.drop_index("ix_auth_email_tokens_user_id", table_name="auth_email_tokens")
    op.drop_table("auth_email_tokens")

    op.drop_column("users", "email_verified")
    op.drop_column("payments", "failure_reason")
    op.drop_column("payments", "payment_method")
    op.drop_column("bookings", "pricing_snapshot")

    op.drop_constraint("chk_pricing_tax_pct_range", "pricing_configurations", type_="check")
    op.drop_constraint("chk_pricing_extra_km_rate_non_neg", "pricing_configurations", type_="check")
    op.drop_constraint("chk_pricing_included_km_hour_non_neg", "pricing_configurations", type_="check")
    op.drop_constraint("chk_pricing_included_km_day_non_neg", "pricing_configurations", type_="check")
    op.drop_constraint("chk_pricing_weekly_rate_non_neg", "pricing_configurations", type_="check")

    op.drop_index("uq_pricing_config_category_active", table_name="pricing_configurations")
    op.drop_index("uq_pricing_config_global_active", table_name="pricing_configurations")
    op.create_index(
        "uq_pricing_config_global_active",
        "pricing_configurations",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("car_id IS NULL AND is_active = TRUE"),
    )
    op.drop_index("ix_pricing_configurations_category", table_name="pricing_configurations")
    op.drop_column("pricing_configurations", "tax_percentage")
    op.drop_column("pricing_configurations", "extra_km_rate")
    op.drop_column("pricing_configurations", "included_km_per_hour")
    op.drop_column("pricing_configurations", "included_km_per_day")
    op.drop_column("pricing_configurations", "weekly_rate")
    op.drop_column("pricing_configurations", "category")
