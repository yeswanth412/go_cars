import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.booking import Booking


class Car(Base):
    __tablename__ = "cars"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    owner_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    make: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    model: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    year: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    license_plate: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        nullable=False,
        index=True
    )

    vin: Mapped[str | None] = mapped_column(
        String(50),
        unique=True,
        nullable=True
    )

    color: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True
    )

    seating_capacity: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    fuel_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    transmission: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    location_city: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    current_latitude: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 6),
        nullable=True
    )

    current_longitude: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 6),
        nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    is_available: Mapped[bool] = mapped_column(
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
    owner: Mapped["User"] = relationship("User", foreign_keys=[owner_id])
    bookings: Mapped[list["Booking"]] = relationship("Booking", back_populates="car")

    __table_args__ = (
        CheckConstraint("year >= 1990", name="chk_cars_year"),
        CheckConstraint("seating_capacity > 0", name="chk_cars_seating_capacity"),
    )
