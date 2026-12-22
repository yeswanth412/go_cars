import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.ledger import FinancialTransaction
    from app.models.settlement import Settlement
    from app.models.user import User


class PayoutRun(Base):
    __tablename__ = "payout_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    batch_reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    total_partners: Mapped[int] = mapped_column(
        Integer,
        server_default="0",
        default=0,
        nullable=False,
    )

    total_gross_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default="0.00",
        default=Decimal("0.00"),
        nullable=False,
    )

    total_deductions_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default="0.00",
        default=Decimal("0.00"),
        nullable=False,
    )

    total_net_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default="0.00",
        default=Decimal("0.00"),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        server_default="INR",
        default="INR",
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default="DRAFT",
        default="DRAFT",
        nullable=False,
        index=True,
    )

    created_by_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    approved_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    settled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    failure_reason: Mapped[str | None] = mapped_column(
        Text,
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

    __table_args__ = (
        CheckConstraint("total_gross_amount >= 0.00", name="chk_payout_runs_gross_pos"),
        CheckConstraint("total_deductions_amount >= 0.00", name="chk_payout_runs_deductions_pos"),
        CheckConstraint("total_net_amount >= 0.00", name="chk_payout_runs_net_pos"),
    )

    # Relationships
    created_by: Mapped["User"] = relationship("User", foreign_keys=[created_by_user_id])
    approved_by: Mapped["User | None"] = relationship("User", foreign_keys=[approved_by_user_id])
    items: Mapped[list["PayoutItem"]] = relationship(
        "PayoutItem",
        back_populates="payout_run",
        cascade="all, delete-orphan",
    )


class PayoutItem(Base):
    __tablename__ = "payout_items"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    payout_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("payout_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    partner_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    partner_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    settlement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("settlements.id", ondelete="SET NULL"),
        nullable=True,
    )

    gross_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default="0.00",
        default=Decimal("0.00"),
        nullable=False,
    )

    deductions_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default="0.00",
        default=Decimal("0.00"),
        nullable=False,
    )

    net_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        server_default="0.00",
        default=Decimal("0.00"),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        server_default="INR",
        default="INR",
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default="PENDING",
        default="PENDING",
        nullable=False,
        index=True,
    )

    bank_account_mask: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    bank_ifsc_code: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    banking_reference: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
    )

    reconciliation_status: Mapped[str] = mapped_column(
        String(30),
        server_default="UNRECONCILED",
        default="UNRECONCILED",
        nullable=False,
    )

    failure_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    disbursed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    financial_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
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
        CheckConstraint("gross_amount >= 0.00", name="chk_payout_items_gross_pos"),
        CheckConstraint("deductions_amount >= 0.00", name="chk_payout_items_deductions_pos"),
        CheckConstraint("net_amount >= 0.00", name="chk_payout_items_net_pos"),
    )

    # Relationships
    payout_run: Mapped["PayoutRun"] = relationship("PayoutRun", back_populates="items")
    partner: Mapped["User"] = relationship("User", foreign_keys=[partner_id])
    settlement: Mapped["Settlement | None"] = relationship("Settlement", foreign_keys=[settlement_id])
    financial_transaction: Mapped["FinancialTransaction | None"] = relationship(
        "FinancialTransaction",
        foreign_keys=[financial_transaction_id],
    )
