from decimal import Decimal
from typing import Sequence
import uuid
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine


class LedgerRepository:
    """Repository for immutable General Ledger double-entry transactions."""

    def __init__(self, db: Session):
        self.db = db

    def get_account(self, account_code: str) -> ChartOfAccounts | None:
        """Fetch a Chart of Accounts entry by its unique account_code."""
        return self.db.execute(
            select(ChartOfAccounts).where(ChartOfAccounts.account_code == account_code)
        ).scalar_one_or_none()

    def get_all_accounts(self) -> Sequence[ChartOfAccounts]:
        """Fetch all configured accounts in Chart of Accounts."""
        return self.db.execute(
            select(ChartOfAccounts).order_by(ChartOfAccounts.account_code)
        ).scalars().all()

    def create_transaction(self, transaction: FinancialTransaction) -> FinancialTransaction:
        """Persist a newly posted financial transaction along with its lines."""
        self.db.add(transaction)
        self.db.flush()
        return transaction

    def get_transaction(self, transaction_id: uuid.UUID) -> FinancialTransaction | None:
        """Fetch a financial transaction by its UUID."""
        return self.db.execute(
            select(FinancialTransaction).where(FinancialTransaction.id == transaction_id)
        ).scalar_one_or_none()

    def get_transaction_by_reference(self, reference_id: str) -> FinancialTransaction | None:
        """Fetch a financial transaction by its external reference_id."""
        return self.db.execute(
            select(FinancialTransaction).where(FinancialTransaction.reference_id == reference_id)
        ).scalar_one_or_none()

    def get_transactions_for_booking(self, booking_id: uuid.UUID) -> Sequence[FinancialTransaction]:
        """Fetch all financial transactions associated with a booking."""
        return self.db.execute(
            select(FinancialTransaction)
            .where(FinancialTransaction.booking_id == booking_id)
            .order_by(FinancialTransaction.created_at)
        ).scalars().all()

    def get_lines_for_account(
        self,
        account_code: str,
        party_id: int | None = None
    ) -> Sequence[FinancialTransactionLine]:
        """Fetch all posted lines for a specific account code, optionally filtered by party_id."""
        stmt = select(FinancialTransactionLine).where(
            FinancialTransactionLine.account_code == account_code
        )
        if party_id is not None:
            stmt = stmt.where(FinancialTransactionLine.party_id == party_id)
        return self.db.execute(stmt.order_by(FinancialTransactionLine.created_at)).scalars().all()

    def get_account_balance(
        self,
        account_code: str,
        party_id: int | None = None
    ) -> Decimal:
        """
        Calculate net normal balance for an account code.
        For DEBIT normal accounts (ASSET, EXPENSE): sum(debit) - sum(credit)
        For CREDIT normal accounts (LIABILITY, REVENUE): sum(credit) - sum(debit)
        """
        account = self.get_account(account_code)
        if not account:
            return Decimal("0.00")

        stmt = select(
            func.coalesce(func.sum(FinancialTransactionLine.debit), Decimal("0.00")),
            func.coalesce(func.sum(FinancialTransactionLine.credit), Decimal("0.00"))
        ).where(FinancialTransactionLine.account_code == account_code)

        if party_id is not None:
            stmt = stmt.where(FinancialTransactionLine.party_id == party_id)

        total_debit, total_credit = self.db.execute(stmt).one()

        if account.normal_balance == "DEBIT":
            return Decimal(total_debit) - Decimal(total_credit)
        else:
            return Decimal(total_credit) - Decimal(total_debit)
