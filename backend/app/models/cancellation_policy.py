import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.booking import Booking


class CancellationPolicy(Base):
    __tablename__ = "cancellation_policies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    policy_code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        index=True
    )

    booking_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    min_hours_before_start: Mapped[Decimal] = mapped_column(
        Numeric(6, 2),
        nullable=False
    )

    refund_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        nullable=False
    )

    cancellation_fee_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        nullable=False
    )

    is_tax_refundable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    priority: Mapped[int] = mapped_column(
        Integer,
        default=0,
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
    bookings: Mapped[list["Booking"]] = relationship("Booking", back_populates="cancellation_policy")

    __table_args__ = (
        CheckConstraint(
            "refund_percentage >= 0.00 AND refund_percentage <= 100.00",
            name="chk_canc_refund_pct"
        ),
        CheckConstraint(
            "cancellation_fee_percentage >= 0.00 AND cancellation_fee_percentage <= 100.00",
            name="chk_canc_fee_pct"
        ),
        CheckConstraint(
            "refund_percentage + cancellation_fee_percentage <= 100.00",
            name="chk_canc_total_pct_lte_100"
        ),
        UniqueConstraint(
            "booking_type",
            "min_hours_before_start",
            name="uq_cancellation_policy_type_hours"
        ),
    )
