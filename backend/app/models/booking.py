import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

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

    car_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cars.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    driver_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    owner_of_record_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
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

    security_deposit_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    customer_obligation_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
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
    car: Mapped["Car"] = relationship("Car", back_populates="bookings", foreign_keys=[car_id])
    driver: Mapped["User | None"] = relationship("User", foreign_keys=[driver_id])
    owner_of_record: Mapped["User"] = relationship("User", foreign_keys=[owner_of_record_id])
    cancellation_policy: Mapped["CancellationPolicy | None"] = relationship(
        "CancellationPolicy",
        back_populates="bookings",
        foreign_keys=[cancellation_policy_id]
    )

    payments: Mapped[list["Payment"]] = relationship("Payment", back_populates="booking")
    refunds: Mapped[list["Refund"]] = relationship("Refund", back_populates="booking")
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
            "booking_type != 'SELF_DRIVE' OR (driver_id IS NULL AND driver_charge = 0.00)",
            name="chk_bookings_self_drive_driver"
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
    )
