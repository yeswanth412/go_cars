"""task10_1_car_image_review_status

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-08 17:45:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "car_images",
        sa.Column(
            "review_status",
            sa.String(length=30),
            nullable=False,
            server_default="APPROVED",
        ),
    )
    op.add_column(
        "car_images",
        sa.Column("review_notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_car_images_review_status", "car_images", ["review_status"])

    # Non-destructive quarantine of color/identity-mismatched vehicle gallery records
    # (preserves DB rows and physical storage files intact for manual review).

    # 1. Honda City e:HEV Hybrid (Radiant Red) — exclude white City photo, ensure red City primary
    op.execute(
        sa.text(
            """
            UPDATE car_images
            SET is_primary = FALSE,
                review_status = 'EXCLUDED_MANUAL_REVIEW',
                review_notes = 'Excluded from public gallery: image shows a White Honda City e:HEV while vehicle listing color is Radiant Red. No matching White Honda City vehicle exists in fleet; preserved on disk for manual review.'
            WHERE id = '2c0e157c-6681-457e-9722-62ca373bce54'
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE car_images
            SET is_primary = TRUE,
                display_order = 0,
                review_status = 'APPROVED',
                review_notes = 'Verified match: Radiant Red Honda City e:HEV.'
            WHERE id = '55ff7e58-13cd-4654-bfc0-decd38cb8047'
            """
        )
    )

    # 2. Hyundai Creta SX(O) (Polar White) — exclude grey older-gen Creta, ensure white Creta primary
    op.execute(
        sa.text(
            """
            UPDATE car_images
            SET is_primary = FALSE,
                review_status = 'EXCLUDED_MANUAL_REVIEW',
                review_notes = 'Excluded from public gallery: image shows a Grey earlier-generation Hyundai Creta while vehicle listing color is Polar White. No matching Grey Creta vehicle exists in fleet; preserved on disk for manual review.'
            WHERE id = '3aafed14-7dda-47dc-be1e-419813166354'
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE car_images
            SET is_primary = TRUE,
                display_order = 0,
                review_status = 'APPROVED',
                review_notes = 'Verified match: Polar White Hyundai Creta SX(O).'
            WHERE id = 'fe1b1339-945b-46c8-94b2-9e595db28fb6'
            """
        )
    )

    # 3. Tata Curvv EV (Virtual Sunrise) — exclude silver/grey mismatched photos with two different plates
    op.execute(
        sa.text(
            """
            UPDATE car_images
            SET is_primary = FALSE,
                review_status = 'EXCLUDED_MANUAL_REVIEW',
                review_notes = 'Excluded from public gallery: photograph depicts a Silver/Pure Grey Tata Curvv EV (registrations KA 53 TC 06 / UP14GN8441) while vehicle listing color is Virtual Sunrise. Preserved on disk for manual review; vehicle displays neutral placeholder.'
            WHERE id IN (
                '63c3a6b1-baa2-4adf-b5b9-064073faccd1',
                'c06f77f7-81c0-4fdb-8444-8f1533739740'
            )
            """
        )
    )

    # 4. Mahindra XUV700 AX7L — if DB color is not Electric Blue (e.g. legacy Midnight Black), exclude blue shoot photos
    op.execute(
        sa.text(
            """
            UPDATE car_images ci
            SET is_primary = FALSE,
                review_status = 'EXCLUDED_MANUAL_REVIEW',
                review_notes = 'Excluded from public gallery: photograph shows an Electric Blue Mahindra XUV700 while database listing color does not match Electric Blue; preserved on disk for manual review.'
            FROM cars c
            WHERE ci.car_id = c.id
              AND ci.id IN (
                  '85c1e764-fd0c-4ffe-b87f-9e9ad8f7f0c7',
                  'ff12ed72-ef30-4a00-84f4-e89c45d0c1ec'
              )
              AND COALESCE(LOWER(c.color), '') <> 'electric blue'
            """
        )
    )

    op.create_check_constraint(
        "chk_car_images_primary_only_approved",
        "car_images",
        "NOT (review_status != 'APPROVED' AND is_primary = TRUE)",
    )


def downgrade() -> None:
    op.drop_constraint("chk_car_images_primary_only_approved", "car_images", type_="check")
    op.drop_index("ix_car_images_review_status", table_name="car_images")
    op.drop_column("car_images", "review_notes")
    op.drop_column("car_images", "review_status")
