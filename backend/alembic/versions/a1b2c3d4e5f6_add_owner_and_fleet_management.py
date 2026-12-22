"""add_owner_and_fleet_management

Revision ID: a1b2c3d4e5f6
Revises: 9c3d4e5f6a7b
Create Date: 2026-11-17 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '9c3d4e5f6a7b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add fleet and verification columns to cars table
    op.add_column('cars', sa.Column('category', sa.String(length=30), server_default='SEDAN', nullable=False))
    op.add_column('cars', sa.Column('odometer_km', sa.Integer(), server_default='0', nullable=False))
    op.add_column('cars', sa.Column('service_area', sa.String(length=100), nullable=True))
    op.add_column('cars', sa.Column('verification_status', sa.String(length=30), server_default='APPROVED', nullable=False))
    op.add_column('cars', sa.Column('rejection_reason', sa.Text(), nullable=True))
    op.add_column('cars', sa.Column('rc_number', sa.String(length=50), nullable=True))
    op.add_column('cars', sa.Column('rc_expiry', sa.Date(), nullable=True))
    op.add_column('cars', sa.Column('insurance_policy_number', sa.String(length=100), nullable=True))
    op.add_column('cars', sa.Column('insurance_expiry', sa.Date(), nullable=True))
    op.add_column('cars', sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('cars', sa.Column('verified_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True))
    op.add_column('cars', sa.Column('suspended_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('cars', sa.Column('suspension_reason', sa.Text(), nullable=True))

    op.create_index('ix_cars_verification_status', 'cars', ['verification_status'])

    # 2. Create owner_profiles table
    op.create_table(
        'owner_profiles',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), unique=True, nullable=False),
        sa.Column('business_name', sa.String(length=150), nullable=True),
        sa.Column('business_type', sa.String(length=50), server_default='INDIVIDUAL', nullable=False),
        sa.Column('contact_email', sa.String(length=255), nullable=True),
        sa.Column('contact_phone', sa.String(length=20), nullable=True),
        sa.Column('address_line1', sa.String(length=255), nullable=True),
        sa.Column('address_line2', sa.String(length=255), nullable=True),
        sa.Column('city', sa.String(length=100), nullable=True),
        sa.Column('state', sa.String(length=100), nullable=True),
        sa.Column('postal_code', sa.String(length=20), nullable=True),
        sa.Column('pan_number', sa.String(length=20), nullable=True),
        sa.Column('gst_number', sa.String(length=20), nullable=True),
        sa.Column('id_proof_doc_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('address_proof_doc_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('verification_status', sa.String(length=30), server_default='NOT_STARTED', nullable=False),
        sa.Column('rejection_reason', sa.Text(), nullable=True),
        sa.Column('is_verified', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    op.create_index('ix_owner_profiles_user_id', 'owner_profiles', ['user_id'])
    op.create_index('ix_owner_profiles_verification_status', 'owner_profiles', ['verification_status'])

    # 3. Create car_documents table
    op.create_table(
        'car_documents',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cars.id', ondelete='CASCADE'), nullable=False),
        sa.Column('doc_type', sa.String(length=50), nullable=False),
        sa.Column('document_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('document_number', sa.String(length=100), nullable=True),
        sa.Column('expiry_date', sa.Date(), nullable=True),
        sa.Column('verification_status', sa.String(length=30), server_default='PENDING', nullable=False),
        sa.Column('rejection_reason', sa.Text(), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    op.create_index('ix_car_documents_car_id', 'car_documents', ['car_id'])
    op.create_index('ix_car_documents_doc_type', 'car_documents', ['doc_type'])
    op.create_index('ix_car_documents_verification_status', 'car_documents', ['verification_status'])

    # 4. Create car_maintenance_blocks table
    op.create_table(
        'car_maintenance_blocks',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cars.id', ondelete='CASCADE'), nullable=False),
        sa.Column('start_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('end_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reason', sa.String(length=100), nullable=False),
        sa.Column('status', sa.String(length=30), server_default='SCHEDULED', nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('end_time > start_time', name='chk_car_maintenance_time_window'),
    )
    op.create_index('ix_car_maintenance_blocks_car_id', 'car_maintenance_blocks', ['car_id'])
    op.create_index('ix_car_maintenance_blocks_status', 'car_maintenance_blocks', ['status'])


def downgrade() -> None:
    op.drop_table('car_maintenance_blocks')
    op.drop_table('car_documents')
    op.drop_table('owner_profiles')

    op.drop_index('ix_cars_verification_status', table_name='cars')
    op.drop_column('cars', 'suspension_reason')
    op.drop_column('cars', 'suspended_at')
    op.drop_column('cars', 'verified_by_user_id')
    op.drop_column('cars', 'verified_at')
    op.drop_column('cars', 'insurance_expiry')
    op.drop_column('cars', 'insurance_policy_number')
    op.drop_column('cars', 'rc_expiry')
    op.drop_column('cars', 'rc_number')
    op.drop_column('cars', 'rejection_reason')
    op.drop_column('cars', 'verification_status')
    op.drop_column('cars', 'service_area')
    op.drop_column('cars', 'odometer_km')
    op.drop_column('cars', 'category')
