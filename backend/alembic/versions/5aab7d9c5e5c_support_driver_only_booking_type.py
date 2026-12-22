"""support_driver_only_booking_type

Revision ID: 5aab7d9c5e5c
Revises: 395246744bb8
Create Date: 2026-10-08 22:24:59.532736

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '5aab7d9c5e5c'
down_revision: Union[str, Sequence[str], None] = '395246744bb8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema to safely support DRIVER_ONLY booking type alongside SELF_DRIVE and WITH_DRIVER."""
    # 1. Allow car_id and owner_of_record_id to be NULL for DRIVER_ONLY bookings
    op.alter_column('bookings', 'car_id', existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.alter_column('bookings', 'owner_of_record_id', existing_type=sa.Integer(), nullable=True)

    # 2. Drop legacy self-drive check constraint
    op.drop_constraint('chk_bookings_self_drive_driver', 'bookings', type_='check')

    # 3. Create authoritative product-level check constraints
    op.create_check_constraint(
        'chk_bookings_self_drive_driver',
        'bookings',
        "booking_type != 'SELF_DRIVE' OR (car_id IS NOT NULL AND driver_id IS NULL AND driver_charge = 0.00)",
    )
    op.create_check_constraint(
        'chk_bookings_driver_only',
        'bookings',
        "booking_type != 'DRIVER_ONLY' OR (car_id IS NULL AND owner_of_record_id IS NULL AND base_rental_amount = 0.00)",
    )
    op.create_check_constraint(
        'chk_bookings_with_driver',
        'bookings',
        "booking_type != 'WITH_DRIVER' OR (car_id IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('chk_bookings_with_driver', 'bookings', type_='check')
    op.drop_constraint('chk_bookings_driver_only', 'bookings', type_='check')
    op.drop_constraint('chk_bookings_self_drive_driver', 'bookings', type_='check')

    # Delete records that lack car/owner before restoring NOT NULL
    op.execute("DELETE FROM bookings WHERE owner_of_record_id IS NULL OR car_id IS NULL")

    op.create_check_constraint(
        'chk_bookings_self_drive_driver',
        'bookings',
        "booking_type != 'SELF_DRIVE' OR (driver_id IS NULL AND driver_charge = 0.00)",
    )

    op.alter_column('bookings', 'owner_of_record_id', existing_type=sa.Integer(), nullable=False)
    op.alter_column('bookings', 'car_id', existing_type=postgresql.UUID(as_uuid=True), nullable=False)
