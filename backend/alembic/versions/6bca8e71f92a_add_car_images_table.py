"""add_car_images_table

Revision ID: 6bca8e71f92a
Revises: 5aab7d9c5e5c
Create Date: 2026-10-28 18:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '6bca8e71f92a'
down_revision: Union[str, Sequence[str], None] = '5aab7d9c5e5c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create car_images table to support multiple vehicle photos and primary cover image."""
    op.create_table(
        'car_images',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('car_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cars.id', ondelete='CASCADE'), nullable=False),
        sa.Column('file_path', sa.String(length=255), nullable=False),
        sa.Column('file_name', sa.String(length=255), nullable=False),
        sa.Column('content_type', sa.String(length=50), nullable=False),
        sa.Column('file_size_bytes', sa.Integer(), nullable=False),
        sa.Column('is_primary', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )

    op.create_index('ix_car_images_car_id', 'car_images', ['car_id'])
    op.create_index(
        'uq_car_images_primary_per_car',
        'car_images',
        ['car_id'],
        unique=True,
        postgresql_where=sa.text('is_primary = true'),
    )


def downgrade() -> None:
    """Drop car_images table and associated indexes."""
    op.drop_index('uq_car_images_primary_per_car', table_name='car_images')
    op.drop_index('ix_car_images_car_id', table_name='car_images')
    op.drop_table('car_images')

