"""initial_schema_stage_3_1d

Revision ID: 5d9e628bc084
Revises: 
Create Date: 2026-09-29 14:43:53.273923

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '5d9e628bc084'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -------------------------------------------------------------------------
    # Group 0: Existing Identity Model (users)
    # -------------------------------------------------------------------------
    # Create users table if not already present
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('first_name', sa.String(length=100), nullable=False),
        sa.Column('last_name', sa.String(length=100), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('role', sa.String(length=20), nullable=False, server_default=sa.text("'CUSTOMER'")),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email'),
        sa.UniqueConstraint('phone')
    )
    op.create_index(op.f('ix_users_id'), 'users', ['id'], unique=False)
    op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)

    # -------------------------------------------------------------------------
    # Group 1: Standalone Infrastructure & Master Tables
    # -------------------------------------------------------------------------
    # 1. chart_of_accounts
    op.create_table(
        'chart_of_accounts',
        sa.Column('account_code', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('account_type', sa.String(length=20), nullable=False),
        sa.Column('normal_balance', sa.String(length=10), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('account_code')
    )

    # Seed the 10 approved system accounts
    now_utc = datetime.now(timezone.utc)
    chart_of_accounts_table = sa.table(
        'chart_of_accounts',
        sa.column('account_code', sa.String),
        sa.column('name', sa.String),
        sa.column('account_type', sa.String),
        sa.column('normal_balance', sa.String),
        sa.column('description', sa.String),
        sa.column('is_active', sa.Boolean),
        sa.column('created_at', sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        chart_of_accounts_table,
        [
            {
                'account_code': 'ASSET_CASH_GATEWAY',
                'name': 'Gateway Cash Escrow',
                'account_type': 'ASSET',
                'normal_balance': 'DEBIT',
                'description': 'Quarantined customer funds captured and held by external payment gateways awaiting bank payout.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'ASSET_AR_DRIVER',
                'name': 'Driver Accounts Receivable',
                'account_type': 'ASSET',
                'normal_balance': 'DEBIT',
                'description': 'Platform commission receivable from driver partners resulting from direct offline cash collections.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'ASSET_AR_OWNER',
                'name': 'Owner Accounts Receivable',
                'account_type': 'ASSET',
                'normal_balance': 'DEBIT',
                'description': 'Recoveries, traffic challans, and damage debts owed to GoCars by vehicle partners.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'LIABILITY_CUSTOMER_HOLD',
                'name': 'Customer Advance Funds',
                'account_type': 'LIABILITY',
                'normal_balance': 'CREDIT',
                'description': 'Unearned advance funds held prior to trip start / revenue recognition.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'LIABILITY_SECURITY_DEPOSIT',
                'name': 'Customer Security Deposit',
                'account_type': 'LIABILITY',
                'normal_balance': 'CREDIT',
                'description': 'Fiduciary refundable customer security deposits held in trust.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'LIABILITY_TAX_PAYABLE',
                'name': 'Statutory Tax Payable',
                'account_type': 'LIABILITY',
                'normal_balance': 'CREDIT',
                'description': 'Statutory GST collected, held for statutory remittance.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'LIABILITY_OWNER_PAYABLE',
                'name': 'Vehicle Partner Payable',
                'account_type': 'LIABILITY',
                'normal_balance': 'CREDIT',
                'description': 'Accrued net vehicle rental earnings payable to car owners upon monthly settlement.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'LIABILITY_DRIVER_PAYABLE',
                'name': 'Driver Partner Payable',
                'account_type': 'LIABILITY',
                'normal_balance': 'CREDIT',
                'description': 'Accrued net driving service earnings payable to drivers upon weekly settlement.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'REVENUE_PLATFORM_COMMISSION',
                'name': 'Platform Commission Revenue',
                'account_type': 'REVENUE',
                'normal_balance': 'CREDIT',
                'description': 'Earned GoCars platform fees and service commissions.',
                'is_active': True,
                'created_at': now_utc,
            },
            {
                'account_code': 'EXPENSE_PROMOTIONAL_SUBSIDY',
                'name': 'Promotional Discount Expense',
                'account_type': 'EXPENSE',
                'normal_balance': 'DEBIT',
                'description': 'Platform-funded promotional discounts and partner earnings subsidies.',
                'is_active': True,
                'created_at': now_utc,
            },
        ]
    )

    # 2. processed_webhook_events
    op.create_table(
        'processed_webhook_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('gateway', sa.String(length=50), nullable=False),
        sa.Column('event_id', sa.String(length=100), nullable=False),
        sa.Column('event_type', sa.String(length=100), nullable=False),
        sa.Column('payload_hash', sa.String(length=64), nullable=False),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('gateway', 'event_id', name='uq_webhook_gateway_event')
    )

    # 3. cancellation_policies (Zero policy rows seeded)
    op.create_table(
        'cancellation_policies',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('policy_code', sa.String(length=50), nullable=False),
        sa.Column('booking_type', sa.String(length=30), nullable=False),
        sa.Column('min_hours_before_start', sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column('refund_percentage', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('cancellation_fee_percentage', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('is_tax_refundable', sa.Boolean(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('priority', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('policy_code'),
        sa.UniqueConstraint('booking_type', 'min_hours_before_start', name='uq_cancellation_policy_type_hours'),
        sa.CheckConstraint('refund_percentage >= 0.00 AND refund_percentage <= 100.00', name='chk_canc_refund_pct'),
        sa.CheckConstraint('cancellation_fee_percentage >= 0.00 AND cancellation_fee_percentage <= 100.00', name='chk_canc_fee_pct'),
        sa.CheckConstraint('refund_percentage + cancellation_fee_percentage <= 100.00', name='chk_canc_total_pct_lte_100')
    )
    op.create_index(op.f('ix_cancellation_policies_policy_code'), 'cancellation_policies', ['policy_code'], unique=True)

    # 4. idempotency_records
    op.create_table(
        'idempotency_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=255), nullable=False),
        sa.Column('endpoint', sa.String(length=255), nullable=False),
        sa.Column('request_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='STARTED'),
        sa.Column('response_code', sa.Integer(), nullable=True),
        sa.Column('response_body', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'key', name='uq_idempotency_user_key')
    )
    op.create_index(op.f('ix_idempotency_records_user_id'), 'idempotency_records', ['user_id'], unique=False)

    # -------------------------------------------------------------------------
    # Group 2: Baseline Domain Profiles
    # -------------------------------------------------------------------------
    # 5. cars
    op.create_table(
        'cars',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('owner_id', sa.Integer(), nullable=False),
        sa.Column('make', sa.String(length=50), nullable=False),
        sa.Column('model', sa.String(length=50), nullable=False),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('license_plate', sa.String(length=20), nullable=False),
        sa.Column('vin', sa.String(length=50), nullable=True),
        sa.Column('color', sa.String(length=30), nullable=True),
        sa.Column('seating_capacity', sa.Integer(), nullable=False),
        sa.Column('fuel_type', sa.String(length=20), nullable=False),
        sa.Column('transmission', sa.String(length=20), nullable=False),
        sa.Column('location_city', sa.String(length=100), nullable=False),
        sa.Column('current_latitude', sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column('current_longitude', sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('is_available', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('license_plate'),
        sa.UniqueConstraint('vin'),
        sa.CheckConstraint('year >= 1990', name='chk_cars_year'),
        sa.CheckConstraint('seating_capacity > 0', name='chk_cars_seating_capacity')
    )
    op.create_index(op.f('ix_cars_owner_id'), 'cars', ['owner_id'], unique=False)
    op.create_index(op.f('ix_cars_license_plate'), 'cars', ['license_plate'], unique=True)

    # 6. driver_profiles
    op.create_table(
        'driver_profiles',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('license_number', sa.String(length=50), nullable=False),
        sa.Column('license_expiry_date', sa.Date(), nullable=False),
        sa.Column('experience_years', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('rating', sa.Numeric(precision=3, scale=2), nullable=False, server_default=sa.text('5.00')),
        sa.Column('is_available', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('is_verified', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('license_number'),
        sa.UniqueConstraint('user_id'),
        sa.CheckConstraint('experience_years >= 0', name='chk_drivers_experience_years'),
        sa.CheckConstraint('rating >= 1.00 AND rating <= 5.00', name='chk_drivers_rating_range')
    )
    op.create_index(op.f('ix_driver_profiles_user_id'), 'driver_profiles', ['user_id'], unique=True)
    op.create_index(op.f('ix_driver_profiles_license_number'), 'driver_profiles', ['license_number'], unique=True)

    # -------------------------------------------------------------------------
    # Group 3: Unified Booking Domain & Financial Schema
    # -------------------------------------------------------------------------
    # 7. bookings
    op.create_table(
        'bookings',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('driver_id', sa.Integer(), nullable=True),
        sa.Column('owner_of_record_id', sa.Integer(), nullable=False),
        sa.Column('cancellation_policy_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('booking_type', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='PENDING'),
        sa.Column('start_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('end_time', sa.DateTime(timezone=True), nullable=False),
        sa.Column('pickup_location', sa.String(length=255), nullable=False),
        sa.Column('dropoff_location', sa.String(length=255), nullable=False),
        sa.Column('driver_reporting_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('payment_stage', sa.String(length=30), nullable=False, server_default='UNPAID'),
        sa.Column('payment_option', sa.String(length=20), nullable=False),
        sa.Column('base_rental_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('driver_charge', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('promotional_discount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('platform_fee', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('security_deposit_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('customer_obligation_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('amount_collected_by_gocars', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('amount_collected_by_driver', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('amount_paid', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('amount_due', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('amount_refunded', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('net_paid', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('cancellation_reason', sa.String(length=255), nullable=True),
        sa.Column('cancellation_fee', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('refund_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['customer_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['car_id'], ['cars.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['driver_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['owner_of_record_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['cancellation_policy_id'], ['cancellation_policies.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint("booking_type != 'SELF_DRIVE' OR (driver_id IS NULL AND driver_charge = 0.00)", name='chk_bookings_self_drive_driver'),
        sa.CheckConstraint('customer_obligation_amount >= 0.00', name='chk_bk_cust_ob_non_neg'),
        sa.CheckConstraint('amount_paid >= 0.00 AND amount_due >= 0.00 AND amount_refunded >= 0.00 AND net_paid >= 0.00 AND amount_collected_by_gocars >= 0.00 AND amount_collected_by_driver >= 0.00', name='chk_bk_amounts_non_neg'),
        sa.CheckConstraint('amount_paid <= customer_obligation_amount', name='chk_bk_paid_lte_obligation'),
        sa.CheckConstraint('amount_refunded <= amount_paid', name='chk_bk_refund_lte_paid')
    )
    op.create_index(op.f('ix_bookings_customer_id'), 'bookings', ['customer_id'], unique=False)
    op.create_index(op.f('ix_bookings_car_id'), 'bookings', ['car_id'], unique=False)
    op.create_index(op.f('ix_bookings_driver_id'), 'bookings', ['driver_id'], unique=False)
    op.create_index(op.f('ix_bookings_owner_of_record_id'), 'bookings', ['owner_of_record_id'], unique=False)

    # -------------------------------------------------------------------------
    # Group 4: Payments and Refunds Architecture
    # -------------------------------------------------------------------------
    # 8. payments
    op.create_table(
        'payments',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='INR'),
        sa.Column('payment_stage', sa.String(length=30), nullable=False),
        sa.Column('payment_gateway', sa.String(length=50), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='PENDING'),
        sa.Column('gateway_order_id', sa.String(length=100), nullable=True),
        sa.Column('gateway_payment_id', sa.String(length=100), nullable=True),
        sa.Column('idempotency_key', sa.String(length=128), nullable=False),
        sa.Column('gateway_response', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('gateway_payment_id'),
        sa.CheckConstraint('amount > 0.00', name='chk_payments_amount_pos')
    )
    op.create_index(op.f('ix_payments_booking_id'), 'payments', ['booking_id'], unique=False)
    op.create_index(op.f('ix_payments_user_id'), 'payments', ['user_id'], unique=False)
    op.create_index(op.f('ix_payments_gateway_payment_id'), 'payments', ['gateway_payment_id'], unique=True)

    # 9. refunds
    op.create_table(
        'refunds',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='INR'),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='PENDING'),
        sa.Column('gateway_refund_id', sa.String(length=100), nullable=True),
        sa.Column('idempotency_key', sa.String(length=128), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('gateway_refund_id'),
        sa.CheckConstraint('amount > 0.00', name='chk_refunds_amount_pos')
    )
    op.create_index(op.f('ix_refunds_booking_id'), 'refunds', ['booking_id'], unique=False)
    op.create_index(op.f('ix_refunds_gateway_refund_id'), 'refunds', ['gateway_refund_id'], unique=True)

    # 10. refund_allocations
    op.create_table(
        'refund_allocations',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('refund_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('payment_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('allocated_amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['refund_id'], ['refunds.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('refund_id', 'payment_id', name='uq_refund_alloc_pair'),
        sa.CheckConstraint('allocated_amount > 0.00', name='chk_refund_alloc_amount_pos')
    )
    op.create_index(op.f('ix_refund_allocations_payment_id'), 'refund_allocations', ['payment_id'], unique=False)
    op.create_index(op.f('ix_refund_allocations_refund_id'), 'refund_allocations', ['refund_id'], unique=False)

    # -------------------------------------------------------------------------
    # Group 5: Double-Entry General Ledger Core
    # -------------------------------------------------------------------------
    # 11. financial_transactions
    op.create_table(
        'financial_transactions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('transaction_type', sa.String(length=50), nullable=False),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('payment_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('refund_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('reference_id', sa.String(length=100), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='INR'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['refund_id'], ['refunds.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_financial_transactions_booking_id'), 'financial_transactions', ['booking_id'], unique=False)
    op.create_index(op.f('ix_financial_transactions_payment_id'), 'financial_transactions', ['payment_id'], unique=False)
    op.create_index(op.f('ix_financial_transactions_refund_id'), 'financial_transactions', ['refund_id'], unique=False)

    # 12. financial_transaction_lines
    op.create_table(
        'financial_transaction_lines',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('transaction_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('account_code', sa.String(length=50), nullable=False),
        sa.Column('party_type', sa.String(length=20), nullable=True),
        sa.Column('party_id', sa.Integer(), nullable=True),
        sa.Column('debit', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('credit', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='INR'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['account_code'], ['chart_of_accounts.account_code'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['transaction_id'], ['financial_transactions.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint('debit >= 0.00 AND credit >= 0.00', name='chk_ftl_amounts_non_neg'),
        sa.CheckConstraint('((debit > 0.00 AND credit = 0.00) OR (credit > 0.00 AND debit = 0.00))', name='chk_ftl_single_polarity')
    )
    op.create_index(op.f('ix_financial_transaction_lines_account_code'), 'financial_transaction_lines', ['account_code'], unique=False)
    op.create_index(op.f('ix_financial_transaction_lines_party_id'), 'financial_transaction_lines', ['party_id'], unique=False)
    op.create_index(op.f('ix_financial_transaction_lines_transaction_id'), 'financial_transaction_lines', ['transaction_id'], unique=False)

    # -------------------------------------------------------------------------
    # Group 6: Partner Settlement Engine
    # -------------------------------------------------------------------------
    # 13. settlements
    op.create_table(
        'settlements',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('recipient_id', sa.Integer(), nullable=False),
        sa.Column('recipient_type', sa.String(length=20), nullable=False),
        sa.Column('period_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('period_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('gross_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('deductions_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('net_amount', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='INR'),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='DRAFT'),
        sa.Column('payout_reference', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['recipient_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint('gross_amount >= 0.00', name='chk_settlements_gross_pos'),
        sa.CheckConstraint('deductions_amount >= 0.00', name='chk_settlements_deductions_pos')
    )
    op.create_index(op.f('ix_settlements_recipient_id'), 'settlements', ['recipient_id'], unique=False)

    # 14. settlement_items
    op.create_table(
        'settlement_items',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('settlement_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('obligation_line_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('booking_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('item_type', sa.String(length=30), nullable=False),
        sa.Column('allocated_amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['obligation_line_id'], ['financial_transaction_lines.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['settlements.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('settlement_id', 'obligation_line_id', name='uq_settlement_items_run_line'),
        sa.CheckConstraint('allocated_amount > 0.00', name='chk_settlement_items_amount_pos')
    )
    op.create_index(op.f('ix_settlement_items_booking_id'), 'settlement_items', ['booking_id'], unique=False)
    op.create_index(op.f('ix_settlement_items_obligation_line_id'), 'settlement_items', ['obligation_line_id'], unique=False)
    op.create_index(op.f('ix_settlement_items_settlement_id'), 'settlement_items', ['settlement_id'], unique=False)

    # 15. settlement_adjustments
    op.create_table(
        'settlement_adjustments',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('recipient_id', sa.Integer(), nullable=False),
        sa.Column('settlement_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('financial_transaction_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('recipient_type', sa.String(length=20), nullable=False),
        sa.Column('adjustment_type', sa.String(length=50), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('payout_effect', sa.String(length=15), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.Column('reference_id', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['financial_transaction_id'], ['financial_transactions.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['recipient_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['settlements.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint('amount > 0.00', name='chk_settlement_adjustments_amount_pos')
    )
    op.create_index(op.f('ix_settlement_adjustments_financial_transaction_id'), 'settlement_adjustments', ['financial_transaction_id'], unique=False)
    op.create_index(op.f('ix_settlement_adjustments_recipient_id'), 'settlement_adjustments', ['recipient_id'], unique=False)
    op.create_index(op.f('ix_settlement_adjustments_settlement_id'), 'settlement_adjustments', ['settlement_id'], unique=False)


def downgrade() -> None:
    # Reverse DAG order
    op.drop_table('settlement_adjustments')
    op.drop_table('settlement_items')
    op.drop_table('settlements')
    op.drop_table('financial_transaction_lines')
    op.drop_table('financial_transactions')
    op.drop_table('refund_allocations')
    op.drop_table('refunds')
    op.drop_table('payments')
    op.drop_table('bookings')
    op.drop_table('driver_profiles')
    op.drop_table('cars')
    op.drop_table('idempotency_records')
    op.drop_table('cancellation_policies')
    op.drop_table('processed_webhook_events')
    op.drop_table('chart_of_accounts')
    op.drop_table('users')
