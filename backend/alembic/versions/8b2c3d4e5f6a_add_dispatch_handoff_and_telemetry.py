"""add_dispatch_handoff_and_telemetry

Revision ID: 8b2c3d4e5f6a
Revises: 7a1b2c3d4e5f
Create Date: 2026-11-17 19:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '8b2c3d4e5f6a'
down_revision: Union[str, Sequence[str], None] = '7a1b2c3d4e5f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create dispatch_offers table
    op.create_table(
        'dispatch_offers',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('bookings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('driver_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='OFFERED', nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('response_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('OFFERED', 'ACCEPTED', 'REJECTED', 'EXPIRED', 'CANCELLED')",
            name='chk_dispatch_offers_status'
        ),
    )
    op.create_index('ix_dispatch_offers_booking_id', 'dispatch_offers', ['booking_id'])
    op.create_index('ix_dispatch_offers_driver_id', 'dispatch_offers', ['driver_id'])
    op.create_index('ix_dispatch_offers_status', 'dispatch_offers', ['status'])
    op.create_index('ix_dispatch_offers_expires_at', 'dispatch_offers', ['expires_at'])

    # 2. Create trip_handoffs table
    op.create_table(
        'trip_handoffs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('bookings.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cars.id', ondelete='CASCADE'), nullable=False),
        sa.Column('start_odometer', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('start_fuel_percentage', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('existing_damage', sa.Text(), nullable=True),
        sa.Column('inspection_checklist', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('photos', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('customer_acknowledged', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('responsible_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('start_odometer >= 0', name='chk_trip_handoffs_odometer_pos'),
        sa.CheckConstraint('start_fuel_percentage >= 0 AND start_fuel_percentage <= 100', name='chk_trip_handoffs_fuel_range'),
    )
    op.create_index('ix_trip_handoffs_booking_id', 'trip_handoffs', ['booking_id'])
    op.create_index('ix_trip_handoffs_car_id', 'trip_handoffs', ['car_id'])

    # 3. Create trip_returns table
    op.create_table(
        'trip_returns',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('bookings.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cars.id', ondelete='CASCADE'), nullable=False),
        sa.Column('end_odometer', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('end_fuel_percentage', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('return_condition', sa.String(length=50), server_default='GOOD', nullable=False),
        sa.Column('new_damage_observations', sa.Text(), nullable=True),
        sa.Column('new_damage_charge', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('total_distance_km', sa.Numeric(precision=10, scale=2), server_default='0.00', nullable=False),
        sa.Column('excess_distance_km', sa.Numeric(precision=10, scale=2), server_default='0.00', nullable=False),
        sa.Column('excess_mileage_charge', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('late_return_hours', sa.Numeric(precision=6, scale=2), server_default='0.00', nullable=False),
        sa.Column('late_return_charge', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('photos', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('customer_acknowledged', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('responsible_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('returned_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('end_odometer >= 0', name='chk_trip_returns_odometer_pos'),
        sa.CheckConstraint('end_fuel_percentage >= 0 AND end_fuel_percentage <= 100', name='chk_trip_returns_fuel_range'),
        sa.CheckConstraint('total_distance_km >= 0', name='chk_trip_returns_total_km_pos'),
        sa.CheckConstraint('excess_distance_km >= 0', name='chk_trip_returns_excess_km_pos'),
        sa.CheckConstraint('excess_mileage_charge >= 0', name='chk_trip_returns_mileage_charge_pos'),
        sa.CheckConstraint('late_return_hours >= 0', name='chk_trip_returns_late_hours_pos'),
        sa.CheckConstraint('late_return_charge >= 0', name='chk_trip_returns_late_charge_pos'),
        sa.CheckConstraint('new_damage_charge >= 0', name='chk_trip_returns_damage_charge_pos'),
    )
    op.create_index('ix_trip_returns_booking_id', 'trip_returns', ['booking_id'])
    op.create_index('ix_trip_returns_car_id', 'trip_returns', ['car_id'])

    # 4. Create trip_telemetry table
    op.create_table(
        'trip_telemetry',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('bookings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('recorded_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('current_odometer', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('latitude', sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column('longitude', sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column('event_type', sa.String(length=30), server_default='LOCATION_PING', nullable=False),
        sa.Column('notes', sa.String(length=255), nullable=True),
        sa.Column('recorded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    op.create_index('ix_trip_telemetry_booking_id', 'trip_telemetry', ['booking_id'])
    op.create_index('ix_trip_telemetry_recorded_at', 'trip_telemetry', ['recorded_at'])


def downgrade() -> None:
    op.drop_table('trip_telemetry')
    op.drop_table('trip_returns')
    op.drop_table('trip_handoffs')
    op.drop_table('dispatch_offers')
