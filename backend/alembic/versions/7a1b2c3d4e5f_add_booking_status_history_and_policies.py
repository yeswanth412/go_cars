"""add_booking_status_history_and_policies

Revision ID: 7a1b2c3d4e5f
Revises: 6bca8e71f92a
Create Date: 2026-11-17 12:20:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '7a1b2c3d4e5f'
down_revision: Union[str, Sequence[str], None] = '6bca8e71f92a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create booking_status_history table
    op.create_table(
        'booking_status_history',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('bookings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('from_status', sa.String(length=30), nullable=True),
        sa.Column('to_status', sa.String(length=30), nullable=False),
        sa.Column('changed_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('reason', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )

    op.create_index('ix_booking_status_history_booking_id', 'booking_status_history', ['booking_id'])
    op.create_index('ix_booking_status_history_created_at', 'booking_status_history', ['created_at'])

    # 2. Seed standard default cancellation policies for all 3 booking types
    # Tiers:
    # - >24h (min 24h): 10% cancellation fee, 90% refund (Early)
    # - 6h-24h (min 6h): 25% cancellation fee, 75% refund (Standard)
    # - 0h-6h (min 0h): 50% cancellation fee, 50% refund (Late)
    cancellation_policies_table = sa.table(
        'cancellation_policies',
        sa.column('id', postgresql.UUID(as_uuid=True)),
        sa.column('policy_code', sa.String),
        sa.column('booking_type', sa.String),
        sa.column('min_hours_before_start', sa.Numeric),
        sa.column('refund_percentage', sa.Numeric),
        sa.column('cancellation_fee_percentage', sa.Numeric),
        sa.column('is_tax_refundable', sa.Boolean),
        sa.column('is_active', sa.Boolean),
        sa.column('priority', sa.Integer),
        sa.column('created_at', sa.DateTime(timezone=True)),
        sa.column('updated_at', sa.DateTime(timezone=True)),
    )

    seed_policies = [
        # SELF_DRIVE
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_SELF_DRIVE_EARLY',
            'booking_type': 'SELF_DRIVE',
            'min_hours_before_start': 24.00,
            'refund_percentage': 90.00,
            'cancellation_fee_percentage': 10.00,
            'is_tax_refundable': True,
            'is_active': True,
            'priority': 10,
        },
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_SELF_DRIVE_STANDARD',
            'booking_type': 'SELF_DRIVE',
            'min_hours_before_start': 6.00,
            'refund_percentage': 75.00,
            'cancellation_fee_percentage': 25.00,
            'is_tax_refundable': True,
            'is_active': True,
            'priority': 20,
        },
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_SELF_DRIVE_LATE',
            'booking_type': 'SELF_DRIVE',
            'min_hours_before_start': 0.00,
            'refund_percentage': 50.00,
            'cancellation_fee_percentage': 50.00,
            'is_tax_refundable': False,
            'is_active': True,
            'priority': 30,
        },
        # WITH_DRIVER
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_WITH_DRIVER_EARLY',
            'booking_type': 'WITH_DRIVER',
            'min_hours_before_start': 24.00,
            'refund_percentage': 90.00,
            'cancellation_fee_percentage': 10.00,
            'is_tax_refundable': True,
            'is_active': True,
            'priority': 10,
        },
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_WITH_DRIVER_STANDARD',
            'booking_type': 'WITH_DRIVER',
            'min_hours_before_start': 6.00,
            'refund_percentage': 75.00,
            'cancellation_fee_percentage': 25.00,
            'is_tax_refundable': True,
            'is_active': True,
            'priority': 20,
        },
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_WITH_DRIVER_LATE',
            'booking_type': 'WITH_DRIVER',
            'min_hours_before_start': 0.00,
            'refund_percentage': 50.00,
            'cancellation_fee_percentage': 50.00,
            'is_tax_refundable': False,
            'is_active': True,
            'priority': 30,
        },
        # DRIVER_ONLY
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_DRIVER_ONLY_EARLY',
            'booking_type': 'DRIVER_ONLY',
            'min_hours_before_start': 24.00,
            'refund_percentage': 90.00,
            'cancellation_fee_percentage': 10.00,
            'is_tax_refundable': True,
            'is_active': True,
            'priority': 10,
        },
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_DRIVER_ONLY_STANDARD',
            'booking_type': 'DRIVER_ONLY',
            'min_hours_before_start': 6.00,
            'refund_percentage': 75.00,
            'cancellation_fee_percentage': 25.00,
            'is_tax_refundable': True,
            'is_active': True,
            'priority': 20,
        },
        {
            'id': uuid.uuid4(),
            'policy_code': 'CANC_DRIVER_ONLY_LATE',
            'booking_type': 'DRIVER_ONLY',
            'min_hours_before_start': 0.00,
            'refund_percentage': 50.00,
            'cancellation_fee_percentage': 50.00,
            'is_tax_refundable': False,
            'is_active': True,
            'priority': 30,
        },
    ]

    now = datetime.now(timezone.utc)
    for p in seed_policies:
        p['created_at'] = now
        p['updated_at'] = now

    op.bulk_insert(cancellation_policies_table, seed_policies)


def downgrade() -> None:
    # 1. Remove seeded policies
    op.execute("DELETE FROM cancellation_policies WHERE policy_code LIKE 'CANC_%'")

    # 2. Drop booking_status_history table
    op.drop_index('ix_booking_status_history_created_at', table_name='booking_status_history')
    op.drop_index('ix_booking_status_history_booking_id', table_name='booking_status_history')
    op.drop_table('booking_status_history')
