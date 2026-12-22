"""add_pricing_configuration_unique_constraints

Revision ID: 395246744bb8
Revises: 3861c89d5686
Create Date: 2026-10-07 22:58:00.146170

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '395246744bb8'
down_revision: Union[str, Sequence[str], None] = '3861c89d5686'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Enforce strict uniqueness for active pricing configurations to prevent ambiguity."""
    # 1. At most one active global configuration (car_id IS NULL AND is_active = TRUE)
    op.create_index(
        'uq_pricing_config_global_active',
        'pricing_configurations',
        ['is_active'],
        unique=True,
        postgresql_where=sa.text('car_id IS NULL AND is_active = TRUE'),
    )

    # 2. At most one active configuration per vehicle (car_id IS NOT NULL AND is_active = TRUE)
    op.create_index(
        'uq_pricing_config_car_active',
        'pricing_configurations',
        ['car_id'],
        unique=True,
        postgresql_where=sa.text('car_id IS NOT NULL AND is_active = TRUE'),
    )


def downgrade() -> None:
    """Drop active pricing configuration partial uniqueness indexes."""
    op.drop_index('uq_pricing_config_car_active', table_name='pricing_configurations')
    op.drop_index('uq_pricing_config_global_active', table_name='pricing_configurations')
