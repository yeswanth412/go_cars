from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import (
    CurrencyMismatchError,
    EmptyTransactionError,
    InvalidAccountCodeError,
    InvalidAmountError,
    PolarityViolationError,
    UnbalancedTransactionError,
)
from app.models.enums import FinancialTransactionType, PartyType
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate
from app.services.ledger_service import LedgerService


def test_balanced_transaction_succeeds(db_session: Session, customer_user):
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"TX_TEST_{uuid.uuid4().hex[:8]}",
        description="Test balanced customer payment",
        currency="INR",
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("1500.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=customer_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1500.00"),
                currency="INR"
            )
        ]
    )
    tx = service.post_transaction(tx_data)
    assert tx.id is not None
    assert len(tx.lines) == 2
    assert tx.reference_id == tx_data.reference_id

    # Check account balances
    cash_bal = service.get_account_balance("ASSET_CASH_GATEWAY")
    hold_bal = service.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id)
    assert cash_bal >= Decimal("1500.00")
    assert hold_bal >= Decimal("1500.00")


def test_unbalanced_transaction_fails(db_session: Session):
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"TX_UNBAL_{uuid.uuid4().hex[:8]}",
        description="Unbalanced transaction",
        currency="INR",
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                debit=Decimal("1500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")  # 500 difference!
            )
        ]
    )
    with pytest.raises(UnbalancedTransactionError):
        service.post_transaction(tx_data)


def test_empty_transaction_fails(db_session: Session):
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id="TX_EMPTY",
        description="Empty lines",
        lines=[]
    )
    with pytest.raises(EmptyTransactionError):
        service.post_transaction(tx_data)


def test_invalid_account_code_fails(db_session: Session):
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"TX_INV_{uuid.uuid4().hex[:8]}",
        description="Invalid account code",
        lines=[
            LedgerLineCreate(
                account_code="NON_EXISTENT_ACCOUNT",
                debit=Decimal("100.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                debit=Decimal("0.00"),
                credit=Decimal("100.00")
            )
        ]
    )
    with pytest.raises(InvalidAccountCodeError):
        service.post_transaction(tx_data)


def test_negative_or_zero_line_amount_fails(db_session: Session):
    service = LedgerService(db_session)
    # Zero amount line
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id="TX_ZERO",
        description="Zero line",
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                debit=Decimal("0.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                debit=Decimal("0.00"),
                credit=Decimal("0.00")
            )
        ]
    )
    with pytest.raises(PolarityViolationError):
        service.post_transaction(tx_data)


def test_both_debit_and_credit_fails_polarity(db_session: Session):
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id="TX_POLARITY",
        description="Dual polarity line",
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                debit=Decimal("500.00"),
                credit=Decimal("500.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    )
    with pytest.raises(PolarityViolationError):
        service.post_transaction(tx_data)


def test_currency_mismatch_fails(db_session: Session):
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id="TX_CURR",
        description="Currency mismatch",
        currency="INR",
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                debit=Decimal("500.00"),
                currency="USD"  # Mismatch
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                credit=Decimal("500.00"),
                currency="INR"
            )
        ]
    )
    with pytest.raises(CurrencyMismatchError):
        service.post_transaction(tx_data)


def test_multi_line_compound_transaction_balances(db_session: Session, customer_user):
    """Verify that compound transactions with multiple debits and credits post successfully if balanced."""
    service = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REFUND,
        reference_id=f"TX_COMP_{uuid.uuid4().hex[:8]}",
        description="Compound refund spanning trip hold and security deposit",
        currency="INR",
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=customer_user.id,
                debit=Decimal("1200.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_SECURITY_DEPOSIT",
                party_type=PartyType.CUSTOMER,
                party_id=customer_user.id,
                debit=Decimal("800.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00"),
                currency="INR"
            )
        ]
    )
    tx = service.post_transaction(tx_data)
    assert tx.id is not None
    assert len(tx.lines) == 3


def test_ledger_immutability_append_only(db_session: Session):
    """Verify that ledger service and repository maintain strict append-only APIs without update/delete."""
    from app.repositories.ledger_repo import LedgerRepository

    service = LedgerService(db_session)
    repo = LedgerRepository(db_session)

    # Invariant: No mutation methods exist on service
    service_methods = [m for m in dir(service) if not m.startswith("_")]
    for forbidden in ["update_transaction", "delete_transaction", "update_line", "delete_line", "modify_transaction"]:
        assert forbidden not in service_methods, f"LedgerService must not expose '{forbidden}'"

    # Invariant: No mutation methods exist on repository
    repo_methods = [m for m in dir(repo) if not m.startswith("_")]
    for forbidden in ["update_transaction", "delete_transaction", "update_line", "delete_line", "delete", "update"]:
        assert forbidden not in repo_methods, f"LedgerRepository must not expose '{forbidden}'"

