import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.car import Car


class PricingConfiguration(Base):
    """
    Authoritative server-side pricing configuration for GoCars fleet.
    Supports vehicle-specific rates or platform-wide fallback rules (car_id=NULL).
    """
    __tablename__ = "pricing_configurations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    car_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )

    category: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
        index=True
    )

    hourly_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False
    )

    daily_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False
    )

    weekly_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True
    )

    included_km_per_day: Mapped[int] = mapped_column(
        Integer,
        default=250,
        server_default="250",
        nullable=False
    )

    included_km_per_hour: Mapped[int] = mapped_column(
        Integer,
        default=20,
        server_default="20",
        nullable=False
    )

    extra_km_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("15.00"),
        server_default="15.00",
        nullable=False
    )

    tax_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False
    )

    driver_hourly_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    driver_daily_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    security_deposit: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    platform_fee_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        default=Decimal("10.00"),
        nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    car: Mapped["Car | None"] = relationship("Car", foreign_keys=[car_id])

    __table_args__ = (
        Index(
            "uq_pricing_config_global_active",
            "is_active",
            unique=True,
            postgresql_where=text("car_id IS NULL AND category IS NULL AND is_active = TRUE"),
        ),
        Index(
            "uq_pricing_config_category_active",
            "category",
            unique=True,
            postgresql_where=text("car_id IS NULL AND category IS NOT NULL AND is_active = TRUE"),
        ),
        Index(
            "uq_pricing_config_car_active",
            "car_id",
            unique=True,
            postgresql_where=text("car_id IS NOT NULL AND is_active = TRUE"),
        ),
        CheckConstraint("hourly_rate >= 0.00", name="chk_pricing_hourly_rate_non_neg"),
        CheckConstraint("daily_rate >= 0.00", name="chk_pricing_daily_rate_non_neg"),
        CheckConstraint("weekly_rate IS NULL OR weekly_rate >= 0.00", name="chk_pricing_weekly_rate_non_neg"),
        CheckConstraint("included_km_per_day >= 0", name="chk_pricing_included_km_day_non_neg"),
        CheckConstraint("included_km_per_hour >= 0", name="chk_pricing_included_km_hour_non_neg"),
        CheckConstraint("extra_km_rate >= 0.00", name="chk_pricing_extra_km_rate_non_neg"),
        CheckConstraint("tax_percentage >= 0.00 AND tax_percentage <= 50.00", name="chk_pricing_tax_pct_range"),
        CheckConstraint("driver_hourly_rate >= 0.00", name="chk_pricing_driver_hourly_rate_non_neg"),
        CheckConstraint("driver_daily_rate >= 0.00", name="chk_pricing_driver_daily_rate_non_neg"),
        CheckConstraint("security_deposit >= 0.00", name="chk_pricing_security_deposit_non_neg"),
        CheckConstraint(
            "platform_fee_percentage >= 0.00 AND platform_fee_percentage <= 100.00",
            name="chk_pricing_platform_fee_pct_range"
        ),
    )
