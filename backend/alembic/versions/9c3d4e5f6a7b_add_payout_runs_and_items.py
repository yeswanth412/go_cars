"""add_payout_runs_and_items

Revision ID: 9c3d4e5f6a7b
Revises: 8b2c3d4e5f6a
Create Date: 2026-11-17 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '9c3d4e5f6a7b'
down_revision: Union[str, Sequence[str], None] = '8b2c3d4e5f6a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create payout_runs table
    op.create_table(
        'payout_runs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('batch_reference', sa.String(length=100), nullable=False, unique=True),
        sa.Column('period_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('period_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('total_partners', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_gross_amount', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('total_deductions_amount', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('total_net_amount', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column('status', sa.String(length=30), server_default='DRAFT', nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('approved_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('settled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('failure_reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('total_gross_amount >= 0.00', name='chk_payout_runs_gross_pos'),
        sa.CheckConstraint('total_deductions_amount >= 0.00', name='chk_payout_runs_deductions_pos'),
        sa.CheckConstraint('total_net_amount >= 0.00', name='chk_payout_runs_net_pos'),
    )
    op.create_index('ix_payout_runs_batch_reference', 'payout_runs', ['batch_reference'])
    op.create_index('ix_payout_runs_status', 'payout_runs', ['status'])
    op.create_index('ix_payout_runs_created_by_user_id', 'payout_runs', ['created_by_user_id'])

    # 2. Create payout_items table
    op.create_table(
        'payout_items',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('payout_run_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('payout_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('partner_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('partner_type', sa.String(length=20), nullable=False),
        sa.Column('settlement_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('settlements.id', ondelete='SET NULL'), nullable=True),
        sa.Column('gross_amount', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('deductions_amount', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('net_amount', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column('status', sa.String(length=30), server_default='PENDING', nullable=False),
        sa.Column('bank_account_mask', sa.String(length=50), nullable=True),
        sa.Column('bank_ifsc_code', sa.String(length=20), nullable=True),
        sa.Column('banking_reference', sa.String(length=100), nullable=True),
        sa.Column('reconciliation_status', sa.String(length=30), server_default='UNRECONCILED', nullable=False),
        sa.Column('failure_reason', sa.Text(), nullable=True),
        sa.Column('disbursed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('financial_transaction_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('financial_transactions.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('gross_amount >= 0.00', name='chk_payout_items_gross_pos'),
        sa.CheckConstraint('deductions_amount >= 0.00', name='chk_payout_items_deductions_pos'),
        sa.CheckConstraint('net_amount >= 0.00', name='chk_payout_items_net_pos'),
    )
    op.create_index('ix_payout_items_payout_run_id', 'payout_items', ['payout_run_id'])
    op.create_index('ix_payout_items_partner_id', 'payout_items', ['partner_id'])
    op.create_index('ix_payout_items_status', 'payout_items', ['status'])
    op.create_index('ix_payout_items_banking_reference', 'payout_items', ['banking_reference'])
    op.create_index('ix_payout_items_financial_transaction_id', 'payout_items', ['financial_transaction_id'])

    # Partial unique index to prevent duplicate inclusion of settlements in active or successful payouts
    op.execute("""
        CREATE UNIQUE INDEX uq_payout_items_active_settlement
        ON payout_items (settlement_id)
        WHERE status != 'FAILED' AND settlement_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.drop_index('uq_payout_items_active_settlement', table_name='payout_items')
    op.drop_table('payout_items')
    op.drop_table('payout_runs')
