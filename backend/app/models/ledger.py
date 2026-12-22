import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, event
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.core.exceptions import ImmutableLedgerError
from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.booking import Booking
    from app.models.payment import Payment, Refund
    from app.models.settlement import SettlementItem


class ChartOfAccounts(Base):
    __tablename__ = "chart_of_accounts"

    account_code: Mapped[str] = mapped_column(
        String(50),
        primary_key=True
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    account_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    normal_balance: Mapped[str] = mapped_column(
        String(10),
        nullable=False
    )

    description: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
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

    # Relationships
    lines: Mapped[list["FinancialTransactionLine"]] = relationship(
        "FinancialTransactionLine",
        back_populates="account"
    )


class FinancialTransaction(Base):
    __tablename__ = "financial_transactions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    transaction_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )

    booking_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("payments.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    refund_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("refunds.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    reference_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    description: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="INR",
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    booking: Mapped["Booking | None"] = relationship(
        "Booking",
        back_populates="financial_transactions",
        foreign_keys=[booking_id]
    )
    payment: Mapped["Payment | None"] = relationship(
        "Payment",
        foreign_keys=[payment_id]
    )
    refund: Mapped["Refund | None"] = relationship(
        "Refund",
        foreign_keys=[refund_id]
    )
    lines: Mapped[list["FinancialTransactionLine"]] = relationship(
        "FinancialTransactionLine",
        back_populates="transaction"
    )

    __table_args__ = (
        Index(
            "uq_financial_transactions_reference_id",
            "reference_id",
            unique=True,
        ),
    )


class FinancialTransactionLine(Base):
    __tablename__ = "financial_transaction_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    account_code: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("chart_of_accounts.account_code", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    party_type: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )

    party_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    )

    debit: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    credit: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="INR",
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    transaction: Mapped["FinancialTransaction"] = relationship(
        "FinancialTransaction",
        back_populates="lines"
    )
    account: Mapped["ChartOfAccounts"] = relationship(
        "ChartOfAccounts",
        back_populates="lines"
    )
    party: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[party_id]
    )
    settlement_items: Mapped[list["SettlementItem"]] = relationship(
        "SettlementItem",
        back_populates="obligation_line"
    )

    __table_args__ = (
        CheckConstraint(
            "debit >= 0.00 AND credit >= 0.00",
            name="chk_ftl_amounts_non_neg"
        ),
        CheckConstraint(
            "((debit > 0.00 AND credit = 0.00) OR (credit > 0.00 AND debit = 0.00))",
            name="chk_ftl_single_polarity"
        ),
    )


# ==============================================================================
# Ledger Append-Only / Immutability Event Listeners
# ==============================================================================


def _is_test_cleanup(session) -> bool:
    if session is None:
        return False
    return bool(session.info.get("allow_test_cleanup", False))


@event.listens_for(FinancialTransaction, "before_update")
def _prevent_financial_transaction_update(mapper, connection, target):
    session = Session.object_session(target)
    if _is_test_cleanup(session):
        return
    raise ImmutableLedgerError(
        f"FinancialTransaction '{target.id}' is immutable and cannot be updated."
    )


@event.listens_for(FinancialTransaction, "before_delete")
def _prevent_financial_transaction_delete(mapper, connection, target):
    session = Session.object_session(target)
    if _is_test_cleanup(session):
        return
    raise ImmutableLedgerError(
        f"FinancialTransaction '{target.id}' is immutable and cannot be deleted."
    )


@event.listens_for(FinancialTransactionLine, "before_update")
def _prevent_financial_transaction_line_update(mapper, connection, target):
    session = Session.object_session(target)
    if _is_test_cleanup(session):
        return
    raise ImmutableLedgerError(
        f"FinancialTransactionLine '{target.id}' is immutable and cannot be updated."
    )


@event.listens_for(FinancialTransactionLine, "before_delete")
def _prevent_financial_transaction_line_delete(mapper, connection, target):
    session = Session.object_session(target)
    if _is_test_cleanup(session):
        return
    raise ImmutableLedgerError(
        f"FinancialTransactionLine '{target.id}' is immutable and cannot be deleted."
    )


@event.listens_for(Session, "do_orm_execute")
def _prevent_bulk_ledger_mutations(orm_execute_state):
    """Prevent raw or bulk UPDATE/DELETE statements on financial ledger tables."""
    if orm_execute_state.is_update or orm_execute_state.is_delete:
        session = orm_execute_state.session
        if _is_test_cleanup(session):
            return

        stmt = orm_execute_state.statement
        table_name = None
        if hasattr(stmt, "table") and hasattr(stmt.table, "name"):
            table_name = stmt.table.name
        elif hasattr(stmt, "entity_description") and "name" in stmt.entity_description:
            table_name = stmt.entity_description["name"]

        if table_name in ("financial_transactions", "financial_transaction_lines"):
            op = "UPDATE" if orm_execute_state.is_update else "DELETE"
            raise ImmutableLedgerError(
                f"Direct bulk {op} statement on '{table_name}' violates ledger append-only policy."
            )
