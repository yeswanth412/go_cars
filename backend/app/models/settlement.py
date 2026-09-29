import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.booking import Booking
    from app.models.ledger import FinancialTransaction, FinancialTransactionLine


class Settlement(Base):
    __tablename__ = "settlements"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    recipient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    recipient_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    gross_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    deductions_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    net_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="INR",
        nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="DRAFT",
        nullable=False
    )

    payout_reference: Mapped[str | None] = mapped_column(
        String(100),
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
    recipient: Mapped["User"] = relationship("User", foreign_keys=[recipient_id])
    items: Mapped[list["SettlementItem"]] = relationship(
        "SettlementItem",
        back_populates="settlement",
        cascade="all, delete-orphan"
    )
    adjustments: Mapped[list["SettlementAdjustment"]] = relationship(
        "SettlementAdjustment",
        back_populates="settlement"
    )

    __table_args__ = (
        CheckConstraint("gross_amount >= 0.00", name="chk_settlements_gross_pos"),
        CheckConstraint("deductions_amount >= 0.00", name="chk_settlements_deductions_pos"),
    )


class SettlementItem(Base):
    __tablename__ = "settlement_items"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    settlement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("settlements.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    obligation_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transaction_lines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    item_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    allocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    settlement: Mapped["Settlement"] = relationship(
        "Settlement",
        back_populates="items",
        foreign_keys=[settlement_id]
    )
    obligation_line: Mapped["FinancialTransactionLine"] = relationship(
        "FinancialTransactionLine",
        back_populates="settlement_items",
        foreign_keys=[obligation_line_id]
    )
    booking: Mapped["Booking"] = relationship(
        "Booking",
        back_populates="settlement_items",
        foreign_keys=[booking_id]
    )

    __table_args__ = (
        CheckConstraint("allocated_amount > 0.00", name="chk_settlement_items_amount_pos"),
        UniqueConstraint("settlement_id", "obligation_line_id", name="uq_settlement_items_run_line"),
    )


class SettlementAdjustment(Base):
    __tablename__ = "settlement_adjustments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    recipient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    settlement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("settlements.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    financial_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    recipient_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    adjustment_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    payout_effect: Mapped[str] = mapped_column(
        String(15),
        nullable=False
    )

    reason: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    reference_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    recipient: Mapped["User"] = relationship("User", foreign_keys=[recipient_id])
    settlement: Mapped["Settlement | None"] = relationship(
        "Settlement",
        back_populates="adjustments",
        foreign_keys=[settlement_id]
    )
    financial_transaction: Mapped["FinancialTransaction | None"] = relationship(
        "FinancialTransaction",
        foreign_keys=[financial_transaction_id]
    )

    __table_args__ = (
        CheckConstraint("amount > 0.00", name="chk_settlement_adjustments_amount_pos"),
    )
