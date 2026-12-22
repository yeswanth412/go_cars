import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, event
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from sqlalchemy.orm.attributes import get_history

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.car import Car
    from app.models.cancellation_policy import CancellationPolicy
    from app.models.payment import Payment, Refund
    from app.models.ledger import FinancialTransaction
    from app.models.settlement import SettlementItem


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    customer_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    car_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    driver_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    owner_of_record_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    cancellation_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cancellation_policies.id", ondelete="SET NULL"),
        nullable=True
    )

    # Operational Lifecycle Attributes
    booking_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="PENDING",
        nullable=False
    )

    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    end_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    pickup_location: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    dropoff_location: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    driver_reporting_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    # Financial Extension Attributes (Operational Projections)
    payment_stage: Mapped[str] = mapped_column(
        String(30),
        default="UNPAID",
        nullable=False
    )

    payment_option: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    base_rental_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    driver_charge: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    promotional_discount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    platform_fee: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    security_deposit_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    deposit_status: Mapped[str] = mapped_column(
        String(30),
        default="NONE",
        nullable=False
    )

    security_deposit_held_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    security_deposit_captured_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    security_deposit_released_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    customer_obligation_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    pricing_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True
    )

    amount_collected_by_gocars: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    amount_collected_by_driver: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    amount_paid: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    amount_due: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    amount_refunded: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    net_paid: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    cancellation_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    cancellation_fee: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    refund_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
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

    # Relationships
    customer: Mapped["User"] = relationship("User", foreign_keys=[customer_id])
    car: Mapped["Car | None"] = relationship("Car", back_populates="bookings", foreign_keys=[car_id])
    driver: Mapped["User | None"] = relationship("User", foreign_keys=[driver_id])
    owner_of_record: Mapped["User | None"] = relationship("User", foreign_keys=[owner_of_record_id])
    cancellation_policy: Mapped["CancellationPolicy | None"] = relationship(
        "CancellationPolicy",
        back_populates="bookings",
        foreign_keys=[cancellation_policy_id]
    )

    payments: Mapped[list["Payment"]] = relationship("Payment", back_populates="booking")
    refunds: Mapped[list["Refund"]] = relationship("Refund", back_populates="booking")
    status_history: Mapped[list["BookingStatusHistory"]] = relationship(
        "BookingStatusHistory",
        back_populates="booking",
        cascade="all, delete-orphan",
        order_by="BookingStatusHistory.created_at.asc()"
    )
    financial_transactions: Mapped[list["FinancialTransaction"]] = relationship(
        "FinancialTransaction",
        back_populates="booking"
    )
    settlement_items: Mapped[list["SettlementItem"]] = relationship(
        "SettlementItem",
        back_populates="booking"
    )

    __table_args__ = (
        CheckConstraint(
            "booking_type != 'SELF_DRIVE' OR (car_id IS NOT NULL AND driver_id IS NULL AND driver_charge = 0.00)",
            name="chk_bookings_self_drive_driver"
        ),
        CheckConstraint(
            "booking_type != 'DRIVER_ONLY' OR (car_id IS NULL AND owner_of_record_id IS NULL AND base_rental_amount = 0.00)",
            name="chk_bookings_driver_only"
        ),
        CheckConstraint(
            "booking_type != 'WITH_DRIVER' OR (car_id IS NOT NULL)",
            name="chk_bookings_with_driver"
        ),
        CheckConstraint(
            "customer_obligation_amount >= 0.00",
            name="chk_bk_cust_ob_non_neg"
        ),
        CheckConstraint(
            "amount_paid >= 0.00 AND amount_due >= 0.00 AND amount_refunded >= 0.00 AND "
            "net_paid >= 0.00 AND amount_collected_by_gocars >= 0.00 AND amount_collected_by_driver >= 0.00",
            name="chk_bk_amounts_non_neg"
        ),
        CheckConstraint(
            "amount_paid <= customer_obligation_amount",
            name="chk_bk_paid_lte_obligation"
        ),
        CheckConstraint(
            "amount_refunded <= amount_paid",
            name="chk_bk_refund_lte_paid"
        ),
        CheckConstraint(
            "tax_amount >= 0.00",
            name="chk_bk_tax_non_neg"
        ),
        CheckConstraint(
            "deposit_status IN ('NONE', 'HELD', 'PENDING_REVIEW', 'PARTIALLY_CAPTURED', 'CAPTURED', 'RELEASED')",
            name="chk_bk_deposit_status"
        ),
        CheckConstraint(
            "security_deposit_held_amount >= 0.00 AND security_deposit_captured_amount >= 0.00 AND security_deposit_released_amount >= 0.00",
            name="chk_bk_deposit_amounts_non_neg"
        ),
        CheckConstraint(
            "security_deposit_captured_amount + security_deposit_released_amount <= security_deposit_held_amount",
            name="chk_bk_deposit_bound"
        ),
    )

    @validates("status")
    def validate_status(self, key: str, value: str) -> str:
        current_status = self.__dict__.get("status")
        if current_status is not None:
            if current_status == "CANCELLED" and value != "CANCELLED":
                raise ValueError(f"Booking is CANCELLED and cannot transition to {value}.")
            if current_status == "COMPLETED" and value != "COMPLETED":
                raise ValueError(f"Booking is COMPLETED and cannot transition to {value}.")
            if value == "IN_PROGRESS" and current_status not in ("CONFIRMED", "IN_PROGRESS"):
                raise ValueError(
                    f"Cannot transition booking from {current_status} to IN_PROGRESS. Booking must be CONFIRMED."
                )
            if value == "COMPLETED" and current_status not in ("IN_PROGRESS", "COMPLETED"):
                raise ValueError(
                    f"Cannot transition booking from {current_status} to COMPLETED. Booking must be IN_PROGRESS."
                )
            if value == "CANCELLED" and current_status == "IN_PROGRESS":
                raise ValueError(
                    "Cannot cancel an IN_PROGRESS booking. Mid-trip cancellation is not supported."
                )

        if value == "IN_PROGRESS" and getattr(self, "amount_due", None) is not None and self.amount_due > Decimal("0.00"):
            raise ValueError(
                f"Booking cannot transition to IN_PROGRESS while amount_due ({self.amount_due}) > 0.00."
            )
        return value


@event.listens_for(Booking, "before_insert")
def check_booking_before_insert(mapper, connection, target: Booking) -> None:
    if target.status == "IN_PROGRESS" and target.amount_due is not None and target.amount_due > Decimal("0.00"):
        raise ValueError(
            f"Booking cannot transition to IN_PROGRESS while amount_due ({target.amount_due}) > 0.00."
        )


@event.listens_for(Booking, "before_update")
def check_booking_before_update(mapper, connection, target: Booking) -> None:
    if target.status == "IN_PROGRESS" and target.amount_due is not None and target.amount_due > Decimal("0.00"):
        raise ValueError(
            f"Booking cannot transition to IN_PROGRESS while amount_due ({target.amount_due}) > 0.00."
        )

    history = get_history(target, "status")
    if history.has_changes():
        old_statuses = history.deleted
        if old_statuses:
            old_status = old_statuses[0]
            if old_status == "CANCELLED" and target.status != "CANCELLED":
                raise ValueError(f"Booking is CANCELLED and cannot transition to {target.status}.")
            if old_status == "COMPLETED" and target.status != "COMPLETED":
                raise ValueError(f"Booking is COMPLETED and cannot transition to {target.status}.")
            if target.status == "IN_PROGRESS" and old_status not in ("CONFIRMED", "IN_PROGRESS"):
                raise ValueError(
                    f"Cannot transition booking from {old_status} to IN_PROGRESS. Booking must be CONFIRMED."
                )
            if target.status == "COMPLETED" and old_status not in ("IN_PROGRESS", "COMPLETED"):
                raise ValueError(
                    f"Cannot transition booking from {old_status} to COMPLETED. Booking must be IN_PROGRESS."
                )
            if target.status == "CANCELLED" and old_status == "IN_PROGRESS":
                raise ValueError(
                    "Cannot cancel an IN_PROGRESS booking. Mid-trip cancellation is not supported."
                )


class BookingStatusHistory(Base):
    __tablename__ = "booking_status_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    from_status: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True
    )

    to_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    changed_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )

    reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    booking: Mapped["Booking"] = relationship(
        "Booking",
        back_populates="status_history",
        foreign_keys=[booking_id]
    )
    changed_by: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[changed_by_user_id]
    )


