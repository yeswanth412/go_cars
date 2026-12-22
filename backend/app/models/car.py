import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, text as sql_text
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

    category: Mapped[str] = mapped_column(
        String(30),
        server_default="SEDAN",
        default="SEDAN",
        nullable=False,
    )

    odometer_km: Mapped[int] = mapped_column(
        Integer,
        server_default="0",
        default=0,
        nullable=False,
    )

    service_area: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    verification_status: Mapped[str] = mapped_column(
        String(30),
        server_default="APPROVED",
        default="APPROVED",
        nullable=False,
        index=True,
    )

    rejection_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    rc_number: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    rc_expiry: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    insurance_policy_number: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    insurance_expiry: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    verified_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    suspended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    suspension_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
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
    images: Mapped[list["CarImage"]] = relationship(
        "CarImage",
        primaryjoin="and_(Car.id == CarImage.car_id, CarImage.review_status == 'APPROVED')",
        back_populates="car",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="[CarImage.is_primary.desc(), CarImage.display_order, CarImage.created_at]"
    )
    documents: Mapped[list["CarDocument"]] = relationship(
        "CarDocument",
        back_populates="car",
        cascade="all, delete-orphan",
        order_by="CarDocument.created_at.desc()",
    )
    maintenance_blocks: Mapped[list["CarMaintenanceBlock"]] = relationship(
        "CarMaintenanceBlock",
        back_populates="car",
        cascade="all, delete-orphan",
        order_by="CarMaintenanceBlock.start_time.asc()",
    )

    @property
    def primary_image_url(self) -> str | None:
        """Derive the primary/cover image URL from the attached images collection."""
        if not self.images:
            return None
        for img in self.images:
            if img.is_primary:
                return f"/api/v1/cars/{self.id}/images/{img.id}"
        return f"/api/v1/cars/{self.id}/images/{self.images[0].id}"

    __table_args__ = (
        CheckConstraint("year >= 1990", name="chk_cars_year"),
        CheckConstraint("seating_capacity > 0", name="chk_cars_seating_capacity"),
    )


class CarImage(Base):
    __tablename__ = "car_images"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    car_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    file_path: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    content_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    file_size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    is_primary: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    review_status: Mapped[str] = mapped_column(
        String(30),
        default="APPROVED",
        server_default="APPROVED",
        nullable=False,
        index=True
    )

    review_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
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

    # Relationship back to Car
    car: Mapped["Car"] = relationship(
        "Car",
        primaryjoin="Car.id == CarImage.car_id",
        back_populates="images",
    )

    @property
    def image_url(self) -> str:
        """Derive the customer-safe retrieval URL for this image."""
        return f"/api/v1/cars/{self.car_id}/images/{self.id}"

    __table_args__ = (
        CheckConstraint(
            "NOT (review_status != 'APPROVED' AND is_primary = TRUE)",
            name="chk_car_images_primary_only_approved",
        ),
        Index(
            "uq_car_images_primary_per_car",
            "car_id",
            unique=True,
            postgresql_where=sql_text("is_primary = TRUE")
        ),
    )


class CarDocument(Base):
    __tablename__ = "car_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    car_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    doc_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )

    document_number: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    expiry_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    verification_status: Mapped[str] = mapped_column(
        String(30),
        server_default="PENDING",
        default="PENDING",
        nullable=False,
        index=True,
    )

    rejection_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    verified_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationship back to Car
    car: Mapped["Car"] = relationship("Car", back_populates="documents")
    verified_by: Mapped["User | None"] = relationship("User", foreign_keys=[verified_by_user_id])


class CarMaintenanceBlock(Base):
    __tablename__ = "car_maintenance_blocks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    car_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    end_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default="SCHEDULED",
        default="SCHEDULED",
        nullable=False,
        index=True,
    )

    created_by_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="chk_car_maintenance_time_window"),
    )

    # Relationship back to Car
    car: Mapped["Car"] = relationship("Car", back_populates="maintenance_blocks")
    created_by: Mapped["User"] = relationship("User", foreign_keys=[created_by_user_id])


