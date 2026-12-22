"""add_pricing_configurations_table

Revision ID: 3861c89d5686
Revises: 5d9e628bc084
Create Date: 2026-10-07 22:28:32.610584

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '3861c89d5686'
down_revision: Union[str, Sequence[str], None] = '5d9e628bc084'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dedicated vehicle pricing configuration table."""
    op.create_table(
        'pricing_configurations',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cars.id', ondelete='CASCADE'), nullable=True),
        sa.Column('hourly_rate', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('daily_rate', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('driver_hourly_rate', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('driver_daily_rate', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('security_deposit', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('platform_fee_percentage', sa.Numeric(precision=5, scale=2), nullable=False, server_default='10.00'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('hourly_rate >= 0.00', name='chk_pricing_hourly_rate_non_neg'),
        sa.CheckConstraint('daily_rate >= 0.00', name='chk_pricing_daily_rate_non_neg'),
        sa.CheckConstraint('driver_hourly_rate >= 0.00', name='chk_pricing_driver_hourly_rate_non_neg'),
        sa.CheckConstraint('driver_daily_rate >= 0.00', name='chk_pricing_driver_daily_rate_non_neg'),
        sa.CheckConstraint('security_deposit >= 0.00', name='chk_pricing_security_deposit_non_neg'),
        sa.CheckConstraint('platform_fee_percentage >= 0.00 AND platform_fee_percentage <= 100.00', name='chk_pricing_platform_fee_pct_range'),
    )
    op.create_index(op.f('ix_pricing_configurations_car_id'), 'pricing_configurations', ['car_id'], unique=False)


def downgrade() -> None:
    """Drop pricing configurations table."""
    op.drop_index(op.f('ix_pricing_configurations_car_id'), table_name='pricing_configurations')
    op.drop_table('pricing_configurations')
