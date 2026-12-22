import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.booking import Booking
    from app.models.car import Car
    from app.models.user import User


class TripHandoff(Base):
    __tablename__ = "trip_handoffs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    car_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    start_odometer: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
    )

    start_fuel_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        nullable=False,
    )

    existing_damage: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    inspection_checklist: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        nullable=False,
    )

    photos: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )

    customer_acknowledged: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    responsible_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    booking: Mapped["Booking"] = relationship("Booking", foreign_keys=[booking_id])
    car: Mapped["Car"] = relationship("Car", foreign_keys=[car_id])
    responsible_user: Mapped["User"] = relationship("User", foreign_keys=[responsible_user_id])

    __table_args__ = (
        CheckConstraint("start_odometer >= 0", name="chk_trip_handoffs_odometer_pos"),
        CheckConstraint(
            "start_fuel_percentage >= 0 AND start_fuel_percentage <= 100",
            name="chk_trip_handoffs_fuel_range",
        ),
    )


class TripReturn(Base):
    __tablename__ = "trip_returns"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    car_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    end_odometer: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
    )

    end_fuel_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        nullable=False,
    )

    return_condition: Mapped[str] = mapped_column(
        String(50),
        default="GOOD",
        nullable=False,
    )

    new_damage_observations: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    new_damage_charge: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    claimed_damage_charge: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    damage_review_status: Mapped[str] = mapped_column(
        String(30),
        default="NONE",
        nullable=False,
        index=True,
    )

    reviewed_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    review_notes: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    finalized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    total_distance_km: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    excess_distance_km: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    excess_mileage_charge: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    late_return_hours: Mapped[Decimal] = mapped_column(
        Numeric(6, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    late_return_charge: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )

    photos: Mapped[list[Any]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )

    customer_acknowledged: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    responsible_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    returned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    booking: Mapped["Booking"] = relationship("Booking", foreign_keys=[booking_id])
    car: Mapped["Car"] = relationship("Car", foreign_keys=[car_id])
    responsible_user: Mapped["User"] = relationship("User", foreign_keys=[responsible_user_id])
    reviewed_by_user: Mapped["User | None"] = relationship("User", foreign_keys=[reviewed_by_user_id])

    @property
    def total_additional_charges(self) -> Decimal:
        return (
            (self.excess_mileage_charge or Decimal("0.00"))
            + (self.late_return_charge or Decimal("0.00"))
            + (self.new_damage_charge or Decimal("0.00"))
        )

    __table_args__ = (
        CheckConstraint("end_odometer >= 0", name="chk_trip_returns_odometer_pos"),
        CheckConstraint(
            "end_fuel_percentage >= 0 AND end_fuel_percentage <= 100",
            name="chk_trip_returns_fuel_range",
        ),
        CheckConstraint("total_distance_km >= 0", name="chk_trip_returns_total_km_pos"),
        CheckConstraint("excess_distance_km >= 0", name="chk_trip_returns_excess_km_pos"),
        CheckConstraint("excess_mileage_charge >= 0", name="chk_trip_returns_mileage_charge_pos"),
        CheckConstraint("late_return_hours >= 0", name="chk_trip_returns_late_hours_pos"),
        CheckConstraint("late_return_charge >= 0", name="chk_trip_returns_late_charge_pos"),
        CheckConstraint("new_damage_charge >= 0", name="chk_trip_returns_damage_charge_pos"),
        CheckConstraint("claimed_damage_charge >= 0", name="chk_trip_returns_claimed_damage_pos"),
        CheckConstraint(
            "damage_review_status IN ('NONE', 'PENDING_REVIEW', 'APPROVED', 'REJECTED')",
            name="chk_trip_returns_damage_review_status",
        ),
    )


class TripTelemetry(Base):
    __tablename__ = "trip_telemetry"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    recorded_by_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    current_odometer: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    latitude: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 6),
        nullable=True,
    )

    longitude: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 6),
        nullable=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(30),
        default="LOCATION_PING",
        nullable=False,
    )

    notes: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    booking: Mapped["Booking"] = relationship("Booking", foreign_keys=[booking_id])
    recorded_by_user: Mapped["User"] = relationship("User", foreign_keys=[recorded_by_user_id])
