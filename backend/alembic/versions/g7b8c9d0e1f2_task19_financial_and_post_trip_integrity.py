"""task19_financial_and_post_trip_integrity

Revision ID: g7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-14 12:20:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "g7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. trip_returns: damage review, approval, claimed evidence, and finalization audit columns
    op.add_column(
        "trip_returns",
        sa.Column(
            "claimed_damage_charge",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
            server_default="0.00",
        ),
    )
    op.add_column(
        "trip_returns",
        sa.Column(
            "damage_review_status",
            sa.String(length=30),
            nullable=False,
            server_default="NONE",
        ),
    )
    op.add_column(
        "trip_returns",
        sa.Column(
            "reviewed_by_user_id",
            sa.Integer(),
            nullable=True,
        ),
    )
    op.add_column(
        "trip_returns",
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "trip_returns",
        sa.Column(
            "review_notes",
            sa.String(length=500),
            nullable=True,
        ),
    )
    op.add_column(
        "trip_returns",
        sa.Column(
            "finalized_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_trip_returns_reviewed_by_user_id_users",
        "trip_returns",
        "users",
        ["reviewed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_trip_returns_damage_review_status",
        "trip_returns",
        ["damage_review_status"],
    )
    op.create_check_constraint(
        "chk_trip_returns_claimed_damage_pos",
        "trip_returns",
        "claimed_damage_charge >= 0",
    )
    op.create_check_constraint(
        "chk_trip_returns_damage_review_status",
        "trip_returns",
        "damage_review_status IN ('NONE', 'PENDING_REVIEW', 'APPROVED', 'REJECTED')",
    )

    # Non-destructive backfill for historical trip_returns without inventing events
    op.execute(
        sa.text(
            """
            UPDATE trip_returns tr
            SET claimed_damage_charge = tr.new_damage_charge,
                damage_review_status = CASE
                    WHEN tr.new_damage_charge > 0 THEN 'APPROVED'
                    ELSE 'NONE'
                END,
                finalized_at = CASE
                    WHEN EXISTS (
                        SELECT 1 FROM bookings b
                        WHERE b.id = tr.booking_id AND b.status = 'COMPLETED'
                    ) THEN tr.returned_at
                    ELSE NULL
                END
            """
        )
    )

    # 2. bookings: statutory tax tracking and independent security deposit held/captured/released balances
    op.add_column(
        "bookings",
        sa.Column(
            "tax_amount",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
            server_default="0.00",
        ),
    )
    op.add_column(
        "bookings",
        sa.Column(
            "deposit_status",
            sa.String(length=30),
            nullable=False,
            server_default="NONE",
        ),
    )
    op.add_column(
        "bookings",
        sa.Column(
            "security_deposit_held_amount",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
            server_default="0.00",
        ),
    )
    op.add_column(
        "bookings",
        sa.Column(
            "security_deposit_captured_amount",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
            server_default="0.00",
        ),
    )
    op.add_column(
        "bookings",
        sa.Column(
            "security_deposit_released_amount",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
            server_default="0.00",
        ),
    )

    # Backfill tax_amount conservatively from existing frozen pricing_snapshot JSONB only
    op.execute(
        sa.text(
            """
            UPDATE bookings
            SET tax_amount = LEAST(
                platform_fee,
                GREATEST(0.00, CAST(pricing_snapshot->>'tax_amount' AS NUMERIC(12, 2)))
            )
            WHERE pricing_snapshot IS NOT NULL
              AND jsonb_typeof(pricing_snapshot) = 'object'
              AND pricing_snapshot ? 'tax_amount'
              AND (pricing_snapshot->>'tax_amount') ~ '^[0-9]+(\\.[0-9]+)?$'
            """
        )
    )

    # Backfill deposit tracking strictly from existing LIABILITY_SECURITY_DEPOSIT ledger lines only
    op.execute(
        sa.text(
            """
            UPDATE bookings b
            SET security_deposit_held_amount = dep.total_credit,
                security_deposit_released_amount = LEAST(dep.total_credit, dep.total_debit),
                deposit_status = CASE
                    WHEN dep.total_credit > 0 AND dep.total_debit >= dep.total_credit THEN 'RELEASED'
                    WHEN dep.total_credit > 0 THEN 'HELD'
                    ELSE 'NONE'
                END
            FROM (
                SELECT
                    ft.booking_id,
                    COALESCE(SUM(ftl.credit), 0.00) AS total_credit,
                    COALESCE(SUM(ftl.debit), 0.00) AS total_debit
                FROM financial_transactions ft
                JOIN financial_transaction_lines ftl
                  ON ftl.transaction_id = ft.id
                WHERE ft.booking_id IS NOT NULL
                  AND ftl.account_code = 'LIABILITY_SECURITY_DEPOSIT'
                GROUP BY ft.booking_id
            ) AS dep
            WHERE b.id = dep.booking_id
            """
        )
    )

    op.create_check_constraint(
        "chk_bk_tax_non_neg",
        "bookings",
        "tax_amount >= 0.00",
    )
    op.create_check_constraint(
        "chk_bk_deposit_status",
        "bookings",
        "deposit_status IN ('NONE', 'HELD', 'PENDING_REVIEW', 'PARTIALLY_CAPTURED', 'CAPTURED', 'RELEASED')",
    )
    op.create_check_constraint(
        "chk_bk_deposit_amounts_non_neg",
        "bookings",
        "security_deposit_held_amount >= 0.00 AND security_deposit_captured_amount >= 0.00 AND security_deposit_released_amount >= 0.00",
    )
    op.create_check_constraint(
        "chk_bk_deposit_bound",
        "bookings",
        "security_deposit_captured_amount + security_deposit_released_amount <= security_deposit_held_amount",
    )

    # 3. financial_transactions: enforce database-level reference_id uniqueness
    op.create_index(
        "uq_financial_transactions_reference_id",
        "financial_transactions",
        ["reference_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_financial_transactions_reference_id", table_name="financial_transactions")

    op.drop_constraint("chk_bk_deposit_bound", "bookings", type_="check")
    op.drop_constraint("chk_bk_deposit_amounts_non_neg", "bookings", type_="check")
    op.drop_constraint("chk_bk_deposit_status", "bookings", type_="check")
    op.drop_constraint("chk_bk_tax_non_neg", "bookings", type_="check")
    op.drop_column("bookings", "security_deposit_released_amount")
    op.drop_column("bookings", "security_deposit_captured_amount")
    op.drop_column("bookings", "security_deposit_held_amount")
    op.drop_column("bookings", "deposit_status")
    op.drop_column("bookings", "tax_amount")

    op.drop_constraint("chk_trip_returns_damage_review_status", "trip_returns", type_="check")
    op.drop_constraint("chk_trip_returns_claimed_damage_pos", "trip_returns", type_="check")
    op.drop_index("ix_trip_returns_damage_review_status", table_name="trip_returns")
    op.drop_constraint("fk_trip_returns_reviewed_by_user_id_users", "trip_returns", type_="foreignkey")
    op.drop_column("trip_returns", "finalized_at")
    op.drop_column("trip_returns", "review_notes")
    op.drop_column("trip_returns", "reviewed_at")
    op.drop_column("trip_returns", "reviewed_by_user_id")
    op.drop_column("trip_returns", "damage_review_status")
    op.drop_column("trip_returns", "claimed_damage_charge")
