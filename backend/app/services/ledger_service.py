from decimal import Decimal
import uuid
from sqlalchemy.orm import Session

from app.core.exceptions import (
    CurrencyMismatchError,
    EmptyTransactionError,
    IdempotencyConflictError,
    InactiveAccountError,
    InvalidAccountCodeError,
    InvalidAmountError,
    PolarityViolationError,
    UnbalancedTransactionError,
)
from app.models.enums import FinancialTransactionType
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.repositories.ledger_repo import LedgerRepository
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate


class LedgerService:
    """
    Authoritative double-entry general ledger service.
    
    Guarantees:
    - Balanced transactions (sum(debits) == sum(credits)).
    - Strict line polarity (single debit or credit > 0).
    - Complete immutability of posted transactions and lines.
    - Strict adherence to the approved 10-account Chart of Accounts.
    """

    def __init__(self, db: Session):
        self.db = db
        self.repo = LedgerRepository(db)

    def post_transaction(self, tx_data: FinancialTransactionCreate) -> FinancialTransaction:
        """
        Validate and atomically persist a double-entry financial transaction.
        Raises domain exceptions if any accounting invariant is violated.
        """
        if not tx_data.lines or len(tx_data.lines) < 2:
            raise EmptyTransactionError("A financial transaction must contain at least two ledger lines.")

        if self.repo.get_transaction_by_reference(tx_data.reference_id):
            raise IdempotencyConflictError(
                f"Financial transaction with reference_id '{tx_data.reference_id}' already exists."
            )

        total_debit = Decimal("0.00")
        total_credit = Decimal("0.00")

        # 1. Fetch active accounts for validation
        all_accounts = {a.account_code: a for a in self.repo.get_all_accounts()}

        validated_lines: list[FinancialTransactionLine] = []

        for line_data in tx_data.lines:
            # Account code validation
            account = all_accounts.get(line_data.account_code)
            if not account:
                raise InvalidAccountCodeError(
                    f"Account code '{line_data.account_code}' does not exist in Chart of Accounts."
                )
            if not account.is_active:
                raise InactiveAccountError(
                    f"Account code '{line_data.account_code}' is inactive and cannot receive postings."
                )

            # Polarity and non-negative amount validation
            debit = line_data.debit
            credit = line_data.credit

            if debit < 0 or credit < 0:
                raise InvalidAmountError("Debit and credit amounts must be non-negative.")

            if (debit > 0 and credit > 0) or (debit == 0 and credit == 0):
                raise PolarityViolationError(
                    f"Ledger line on account '{line_data.account_code}' must have exactly one positive debit or credit, not both or neither."
                )

            # Currency consistency
            if line_data.currency != tx_data.currency:
                raise CurrencyMismatchError(
                    f"Line currency '{line_data.currency}' does not match transaction currency '{tx_data.currency}'."
                )

            total_debit += debit
            total_credit += credit

            line_model = FinancialTransactionLine(
                account_code=line_data.account_code,
                party_type=line_data.party_type.value if line_data.party_type else None,
                party_id=line_data.party_id,
                debit=debit,
                credit=credit,
                currency=line_data.currency
            )
            validated_lines.append(line_model)

        # 2. Balanced transaction invariant: sum(debit) == sum(credit)
        if total_debit != total_credit:
            raise UnbalancedTransactionError(
                f"Transaction '{tx_data.reference_id}' is unbalanced. Total Debits: {total_debit}, Total Credits: {total_credit}."
            )

        # 3. Construct and persist transaction
        transaction = FinancialTransaction(
            transaction_type=tx_data.transaction_type.value if isinstance(tx_data.transaction_type, FinancialTransactionType) else tx_data.transaction_type,
            booking_id=tx_data.booking_id,
            payment_id=tx_data.payment_id,
            refund_id=tx_data.refund_id,
            reference_id=tx_data.reference_id,
            description=tx_data.description,
            currency=tx_data.currency,
            lines=validated_lines
        )

        return self.repo.create_transaction(transaction)

    def get_transaction(self, transaction_id: uuid.UUID) -> FinancialTransaction | None:
        return self.repo.get_transaction(transaction_id)

    def get_account_balance(self, account_code: str, party_id: int | None = None) -> Decimal:
        return self.repo.get_account_balance(account_code, party_id)
