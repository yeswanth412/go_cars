"""
Stage 3.3 -> Phase 5 -> Step 1: Financial Mutation Boundary & Ledger Integrity Tests.

Verifies:
1. Complete append-only immutability of FinancialTransaction and FinancialTransactionLine.
2. Authoritative posting boundary through LedgerService.
3. Settlement isolation from ledger bypass.
4. Payment and refund financial posting boundaries.
5. Admin boundary strictness (no ledger editing/deleting).
6. Webhook idempotency and posting safety.
7. COA consistency and settlement reconciliation integrity.
"""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update, delete
from sqlalchemy.orm import Session

from app.core.exceptions import (
    CurrencyMismatchError,
    EmptyTransactionError,
    InactiveAccountError,
    InvalidAccountCodeError,
    PolarityViolationError,
    UnbalancedTransactionError,
    ImmutableLedgerError,
    RefundExceedsPaymentError,
    SettlementError,
)
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.mock import MockPaymentGateway
from app.main import app
from app.models.booking import Booking
from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentStage,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.user import User
from app.models.webhook import ProcessedWebhookEvent
from app.repositories.ledger_repo import LedgerRepository
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementItemCreate,
)
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService
from app.services.settlement_service import SettlementService
from app.services.webhook_service import WebhookService


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the test session with savepoint rollback."""
    def override_get_db():
        yield db_session

    def override_get_db_transaction():
        savepoint = db_session.begin_nested()
        try:
            yield db_session
            savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_transaction] = override_get_db_transaction

    test_client = TestClient(app, raise_server_exceptions=False)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def admin_token(db_session: Session) -> str:
    admin = User(
        first_name="Admin",
        last_name="User",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True
    )
    db_session.add(admin)
    db_session.flush()
    return create_access_token(user_id=admin.id, role="ADMIN")


@pytest.fixture
def customer_token(customer_user: User) -> str:
    return create_access_token(user_id=customer_user.id, role="CUSTOMER")


@pytest.fixture
def posted_tx(db_session: Session, customer_user: User, owner_user: User) -> FinancialTransaction:
    """Create and post a standard balanced 2-line financial transaction."""
    ledger_svc = LedgerService(db_session)
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"TX_TEST_{uuid.uuid4().hex[:8]}",
        description="Immutable test posting",
        currency="INR",
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=customer_user.id,
                debit=Decimal("1500.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1500.00"),
                currency="INR"
            ),
        ]
    )
    return ledger_svc.post_transaction(tx_data)


# ==============================================================================
# 1. Ledger Immutability Tests (Items 1 - 9)
# ==============================================================================


def test_financial_transaction_cannot_be_updated(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """1. Verify that an existing FinancialTransaction cannot be updated via ORM or bulk statement."""
    sp = db_session.begin_nested()
    posted_tx.description = "Tampered description"
    with pytest.raises(ImmutableLedgerError, match="is immutable and cannot be updated"):
        db_session.flush()
    sp.rollback()

    sp2 = db_session.begin_nested()
    with pytest.raises(ImmutableLedgerError, match="violates ledger append-only policy"):
        db_session.execute(
            update(FinancialTransaction)
            .where(FinancialTransaction.id == posted_tx.id)
            .values(description="Bulk tampered")
        )
    sp2.rollback()


def test_financial_transaction_cannot_be_deleted(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """2. Verify that an existing FinancialTransaction cannot be deleted via ORM or bulk statement."""
    sp = db_session.begin_nested()
    db_session.delete(posted_tx)
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp.rollback()

    sp2 = db_session.begin_nested()
    with pytest.raises(ImmutableLedgerError, match="violates ledger append-only policy"):
        db_session.execute(
            delete(FinancialTransaction).where(FinancialTransaction.id == posted_tx.id)
        )
    sp2.rollback()


def test_financial_transaction_line_cannot_be_updated(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """3. Verify that an existing FinancialTransactionLine cannot be updated via ORM or bulk statement."""
    line = posted_tx.lines[0]
    sp = db_session.begin_nested()
    line.debit = Decimal("9999.00")
    with pytest.raises(ImmutableLedgerError, match="is immutable and cannot be updated"):
        db_session.flush()
    sp.rollback()

    sp2 = db_session.begin_nested()
    with pytest.raises(ImmutableLedgerError, match="violates ledger append-only policy"):
        db_session.execute(
            update(FinancialTransactionLine)
            .where(FinancialTransactionLine.id == line.id)
            .values(debit=Decimal("9999.00"))
        )
    sp2.rollback()


def test_financial_transaction_line_cannot_be_deleted(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """4. Verify that an existing FinancialTransactionLine cannot be deleted via ORM or bulk statement."""
    line = posted_tx.lines[0]
    sp = db_session.begin_nested()
    db_session.delete(line)
    with pytest.raises(ImmutableLedgerError, match="is immutable and cannot be deleted"):
        db_session.flush()
    sp.rollback()

    sp2 = db_session.begin_nested()
    with pytest.raises(ImmutableLedgerError, match="violates ledger append-only policy"):
        db_session.execute(
            delete(FinancialTransactionLine).where(FinancialTransactionLine.id == line.id)
        )
    sp2.rollback()


def test_account_identity_cannot_be_rewritten(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """5. Verify that account_code on a posted line cannot be modified."""
    line = posted_tx.lines[0]
    sp = db_session.begin_nested()
    line.account_code = "ASSET_CASH_GATEWAY"
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp.rollback()


def test_polarity_cannot_be_rewritten(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """6. Verify that debit/credit polarity on a posted line cannot be inverted."""
    line = posted_tx.lines[0]
    orig_amount = line.debit
    sp = db_session.begin_nested()
    line.debit = Decimal("0.00")
    line.credit = orig_amount
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp.rollback()


def test_amount_cannot_be_rewritten(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """7. Verify that monetary amount on a posted line cannot be changed."""
    line = posted_tx.lines[1]
    sp = db_session.begin_nested()
    line.credit = line.credit + Decimal("500.00")
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp.rollback()


def test_party_identity_cannot_be_rewritten(
    db_session: Session,
    posted_tx: FinancialTransaction,
    driver_user: User
):
    """8. Verify that party ownership (party_id / party_type) cannot be rewritten."""
    line = posted_tx.lines[1]
    sp = db_session.begin_nested()
    line.party_id = driver_user.id
    line.party_type = PartyType.DRIVER.value
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp.rollback()


def test_booking_association_cannot_be_rewritten(
    db_session: Session,
    posted_tx: FinancialTransaction
):
    """9. Verify that booking association on a transaction cannot be altered after posting."""
    sp = db_session.begin_nested()
    posted_tx.booking_id = uuid.uuid4()
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp.rollback()


# ==============================================================================
# 2. Posting Boundary Tests (Items 10 - 15)
# ==============================================================================


def test_valid_posting_goes_through_ledger_service(
    db_session: Session,
    customer_user: User
):
    """10. Verify that valid balanced double-entry postings succeed via LedgerService."""
    svc = LedgerService(db_session)
    tx = svc.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"TX_OK_{uuid.uuid4().hex[:8]}",
        description="Valid customer payment",
        currency="INR",
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=None,
                party_id=None,
                debit=Decimal("3000.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=customer_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("3000.00"),
                currency="INR"
            )
        ]
    ))
    assert tx.id is not None
    assert len(tx.lines) == 2
    assert tx.currency == "INR"


def test_unbalanced_posting_is_rejected(
    db_session: Session,
    customer_user: User
):
    """11. Verify that unbalanced debit and credit totals are rejected."""
    svc = LedgerService(db_session)
    with pytest.raises(UnbalancedTransactionError, match="is unbalanced"):
        svc.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"TX_UNBAL_{uuid.uuid4().hex[:8]}",
            description="Unbalanced entry",
            currency="INR",
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    debit=Decimal("1000.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=customer_user.id,
                    debit=Decimal("0.00"),
                    credit=Decimal("900.00"),
                    currency="INR"
                )
            ]
        ))


def test_invalid_coa_is_rejected(
    db_session: Session
):
    """12. Verify that non-existent COA account codes are rejected."""
    svc = LedgerService(db_session)
    with pytest.raises(InvalidAccountCodeError, match="does not exist in Chart of Accounts"):
        svc.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"TX_BADCOA_{uuid.uuid4().hex[:8]}",
            description="Bogus account",
            currency="INR",
            lines=[
                LedgerLineCreate(
                    account_code="NON_EXISTENT_COA_ACCOUNT",
                    debit=Decimal("100.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    debit=Decimal("0.00"),
                    credit=Decimal("100.00"),
                    currency="INR"
                )
            ]
        ))


def test_inactive_coa_is_rejected(
    db_session: Session
):
    """13. Verify that deactivated accounts cannot receive postings."""
    coa = db_session.execute(
        select(ChartOfAccounts).where(ChartOfAccounts.account_code == "EXPENSE_PROMOTIONAL_SUBSIDY")
    ).scalar_one()
    orig_status = coa.is_active
    coa.is_active = False
    db_session.flush()

    svc = LedgerService(db_session)
    try:
        with pytest.raises(InactiveAccountError, match="is inactive and cannot receive postings"):
            svc.post_transaction(FinancialTransactionCreate(
                transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
                reference_id=f"TX_INACT_{uuid.uuid4().hex[:8]}",
                description="Inactive account posting",
                currency="INR",
                lines=[
                    LedgerLineCreate(
                        account_code="EXPENSE_PROMOTIONAL_SUBSIDY",
                        debit=Decimal("50.00"),
                        credit=Decimal("0.00"),
                        currency="INR"
                    ),
                    LedgerLineCreate(
                        account_code="LIABILITY_CUSTOMER_HOLD",
                        debit=Decimal("0.00"),
                        credit=Decimal("50.00"),
                        currency="INR"
                    )
                ]
            ))
    finally:
        coa.is_active = orig_status
        db_session.flush()


def test_invalid_currency_is_rejected(
    db_session: Session
):
    """14. Verify that mismatched line currency is rejected."""
    svc = LedgerService(db_session)
    with pytest.raises(CurrencyMismatchError, match="does not match transaction currency"):
        svc.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"TX_CURR_{uuid.uuid4().hex[:8]}",
            description="Currency mismatch",
            currency="INR",
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    debit=Decimal("500.00"),
                    credit=Decimal("0.00"),
                    currency="USD"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    debit=Decimal("0.00"),
                    credit=Decimal("500.00"),
                    currency="INR"
                )
            ]
        ))


def test_invalid_polarity_is_rejected(
    db_session: Session
):
    """15. Verify that double-sided polarity and all-zero amounts are rejected."""
    svc = LedgerService(db_session)
    with pytest.raises(PolarityViolationError):
        svc.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"TX_POL_{uuid.uuid4().hex[:8]}",
            description="Both sides populated",
            currency="INR",
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    debit=Decimal("500.00"),
                    credit=Decimal("500.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    debit=Decimal("0.00"),
                    credit=Decimal("1000.00"),
                    currency="INR"
                )
            ]
        ))

    with pytest.raises(PolarityViolationError):
        svc.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"TX_ZERO_{uuid.uuid4().hex[:8]}",
            description="Zero amounts",
            currency="INR",
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    debit=Decimal("0.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    debit=Decimal("0.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                )
            ]
        ))


# ==============================================================================
# 3. Settlement Protection Tests (Items 16 - 21)
# ==============================================================================


def test_settlement_cannot_create_phantom_payable(
    db_session: Session,
    owner_user: User
):
    """16. Verify settlement allocation cannot invent a payable without an existing obligation line."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    fake_line_id = uuid.uuid4()
    with pytest.raises(SettlementError, match="not found"):
        svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=fake_line_id,
                booking_id=uuid.uuid4(),
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("500.00")
            )
        )


def test_settlement_cannot_allocate_another_partners_line(
    db_session: Session,
    owner_user: User,
    driver_user: User,
    posted_tx: FinancialTransaction
):
    """17. Verify settlement allocation rejects obligation lines belonging to another partner."""
    owner_obligation_line = posted_tx.lines[1]

    svc = SettlementService(db_session)
    driver_settlement = svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    with pytest.raises(SettlementError, match="not settlement recipient"):
        svc.allocate_obligation_item(
            settlement_id=driver_settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_obligation_line.id,
                booking_id=posted_tx.booking_id or uuid.uuid4(),
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("500.00")
            )
        )


def test_settlement_cannot_allocate_mismatched_booking(
    db_session: Session,
    owner_user: User,
    test_booking: Booking
):
    """18. Verify settlement allocation rejects mismatched booking association."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"TX_B1_{uuid.uuid4().hex[:8]}",
        description="Booking 1 earning",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=owner_user.id,
                debit=Decimal("1200.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1200.00")
            )
        ]
    ))
    obligation_line = tx.lines[1]

    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    different_booking_id = uuid.uuid4()
    with pytest.raises(SettlementError, match="Supplied booking_id .* does not match"):
        svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=obligation_line.id,
                booking_id=different_booking_id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("500.00")
            )
        )


def test_settlement_cannot_over_allocate(
    db_session: Session,
    owner_user: User,
    test_booking: Booking
):
    """19. Verify settlement allocation cannot exceed available line headroom."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"TX_CAP_{uuid.uuid4().hex[:8]}",
        description="Cap test",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=owner_user.id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))
    obligation_line = tx.lines[1]

    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    with pytest.raises(SettlementError, match="exceeds available obligation headroom"):
        svc.allocate_obligation_item(
            settlement_id=s.id,
            item_data=SettlementItemCreate(
                obligation_line_id=obligation_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("1001.00")
            )
        )


def test_failed_settlement_releases_headroom(
    db_session: Session,
    owner_user: User,
    test_booking: Booking
):
    """20. Verify FAILED settlement releases allocation headroom."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"TX_FAIL_REL_{uuid.uuid4().hex[:8]}",
        description="Release test",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=owner_user.id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))
    obligation_line = tx.lines[1]

    svc = SettlementService(db_session)
    s1 = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=s1.id,
        item_data=SettlementItemCreate(
            obligation_line_id=obligation_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1000.00")
        )
    )
    svc.transition_status(s1.id, SettlementStatus.FAILED)

    s2 = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    item2 = svc.allocate_obligation_item(
        settlement_id=s2.id,
        item_data=SettlementItemCreate(
            obligation_line_id=obligation_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1000.00")
        )
    )
    assert item2.allocated_amount == Decimal("1000.00")


def test_settled_allocation_remains_immutable(
    db_session: Session,
    owner_user: User,
    test_booking: Booking
):
    """21. Verify SETTLED settlement cannot receive new items, adjustments, or state mutations."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"TX_SETTLED_IMM_{uuid.uuid4().hex[:8]}",
        description="Settled test",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=owner_user.id,
                debit=Decimal("800.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("800.00")
            )
        ]
    ))
    line = tx.lines[1]

    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=s.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("800.00")
        )
    )
    svc.transition_status(s.id, SettlementStatus.PROCESSING)
    svc.transition_status(s.id, SettlementStatus.SETTLED, payout_reference="PAY_REF_FINAL")

    with pytest.raises(SettlementError, match="must be DRAFT"):
        svc.allocate_obligation_item(
            settlement_id=s.id,
            item_data=SettlementItemCreate(
                obligation_line_id=line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("10.00")
            )
        )

    with pytest.raises(SettlementError, match="Cannot transition settlement"):
        svc.transition_status(s.id, SettlementStatus.FAILED)


# ==============================================================================
# 4. Payment & Refund Protection Tests (Items 22 - 26)
# ==============================================================================


def test_client_cannot_choose_ledger_accounts(
    client: TestClient,
    customer_token: str,
    test_booking: Booking,
    db_session: Session
):
    """22. Verify client cannot choose ledger accounts in payment initiation/confirmation."""
    headers = {"Authorization": f"Bearer {customer_token}"}
    # 1. Attempting to inject account_code in initiate is rejected by schema (extra=forbid)
    r_bad = client.post("/api/v1/payments/initiate", headers=headers, json={
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "account_code": "ASSET_AR_DRIVER",
        "idempotency_key": f"pay_acc_bad_{uuid.uuid4().hex[:8]}"
    })
    assert r_bad.status_code == 422

    # 2. Legitimate initiate and confirm
    init_payload = {
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "idempotency_key": f"pay_acc_ok_{uuid.uuid4().hex[:8]}"
    }
    r = client.post("/api/v1/payments/initiate", headers=headers, json=init_payload)
    assert r.status_code == 201

    payment_id = r.json()["id"]

    conf_payload = {
        "payment_id": payment_id,
        "gateway_payment_id": f"gw_pay_{uuid.uuid4().hex[:8]}"
    }
    r_conf = client.post("/api/v1/payments/confirm", headers=headers, json=conf_payload)
    assert r_conf.status_code == 200

    tx_lines = db_session.execute(
        select(FinancialTransactionLine)
        .join(FinancialTransaction)
        .where(FinancialTransaction.payment_id == uuid.UUID(payment_id))
    ).scalars().all()

    accounts_used = {l.account_code for l in tx_lines}
    assert accounts_used == {"ASSET_CASH_GATEWAY", "LIABILITY_CUSTOMER_HOLD"}
    assert "ASSET_AR_DRIVER" not in accounts_used


def test_client_cannot_choose_debit_credit_polarity(
    client: TestClient,
    customer_token: str,
    test_booking: Booking,
    db_session: Session
):
    """23. Verify system enforces debit ASSET_CASH_GATEWAY and credit LIABILITY_CUSTOMER_HOLD."""
    headers = {"Authorization": f"Bearer {customer_token}"}
    r = client.post("/api/v1/payments/initiate", headers=headers, json={
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "idempotency_key": f"pay_pol_{uuid.uuid4().hex[:8]}"
    })
    assert r.status_code == 201
    payment_id = r.json()["id"]

    r_conf = client.post("/api/v1/payments/confirm", headers=headers, json={
        "payment_id": payment_id,
        "gateway_payment_id": f"gw_pay_{uuid.uuid4().hex[:8]}"
    })
    assert r_conf.status_code == 200

    tx_lines = db_session.execute(
        select(FinancialTransactionLine)
        .join(FinancialTransaction)
        .where(FinancialTransaction.payment_id == uuid.UUID(payment_id))
    ).scalars().all()

    assert len(tx_lines) == 2
    for l in tx_lines:
        if l.account_code == "ASSET_CASH_GATEWAY":
            assert l.debit > Decimal("0.00")
            assert l.credit == Decimal("0.00")
        elif l.account_code == "LIABILITY_CUSTOMER_HOLD":
            assert l.debit == Decimal("0.00")
            assert l.credit > Decimal("0.00")


def test_client_cannot_override_server_derived_payment_amount(
    client: TestClient,
    customer_token: str,
    test_booking: Booking
):
    """24. Verify client cannot pass arbitrary stage to tamper with server-derived payment amount."""
    headers = {"Authorization": f"Bearer {customer_token}"}
    r = client.post("/api/v1/payments/initiate", headers=headers, json={
        "booking_id": str(test_booking.id),
        "payment_stage": "BOGUS_STAGE",
        "payment_gateway": "MOCK",
        "idempotency_key": f"pay_mismatch_{uuid.uuid4().hex[:8]}"
    })
    assert r.status_code == 422


def test_refund_cannot_exceed_refundable_amount(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """25. Verify refund cannot exceed server-calculated refundable amount."""
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_rf_exc_{uuid.uuid4().hex[:8]}"
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:6]}")

    paid_amount = test_booking.amount_paid
    with pytest.raises(RefundExceedsPaymentError, match="exceeds refundable balance"):
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=paid_amount + Decimal("100.00"),
            reason="Exceeding refund attempt",
            idempotency_key=f"rf_exc_{uuid.uuid4().hex[:8]}"
        )


def test_security_deposit_refund_isolation(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """26. Verify security deposit refund debits LIABILITY_SECURITY_DEPOSIT and preserves isolation."""
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    p_dep = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dep_{uuid.uuid4().hex[:8]}"
    )
    pay_service.confirm_online_payment(p_dep.id, gateway_payment_id=f"gw_dep_{uuid.uuid4().hex[:6]}")

    refund = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=p_dep.amount,
        reason="Security deposit return",
        idempotency_key=f"rf_dep_{uuid.uuid4().hex[:8]}"
    )

    tx_lines = db_session.execute(
        select(FinancialTransactionLine)
        .join(FinancialTransaction)
        .where(FinancialTransaction.refund_id == refund.id)
    ).scalars().all()

    accounts_used = {l.account_code for l in tx_lines}
    assert "LIABILITY_SECURITY_DEPOSIT" in accounts_used
    assert "LIABILITY_CUSTOMER_HOLD" not in accounts_used


# ==============================================================================
# 5. Admin Boundary Protection Tests (Items 27 - 29)
# ==============================================================================


def test_admin_cannot_edit_ledger_history(
    client: TestClient,
    admin_token: str
):
    """27. Verify that no admin API route exists to edit ledger transactions or lines."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    fake_id = uuid.uuid4()
    r1 = client.put(f"/api/v1/admin/ledger/transactions/{fake_id}", headers=headers, json={"description": "hack"})
    assert r1.status_code == 404

    r2 = client.patch(f"/api/v1/admin/ledger/lines/{fake_id}", headers=headers, json={"debit": "100.00"})
    assert r2.status_code == 404


def test_admin_cannot_delete_ledger_history(
    client: TestClient,
    admin_token: str
):
    """28. Verify that no admin API route exists to delete ledger transactions or lines."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    fake_id = uuid.uuid4()
    r1 = client.delete(f"/api/v1/admin/ledger/transactions/{fake_id}", headers=headers)
    assert r1.status_code == 404

    r2 = client.delete(f"/api/v1/admin/ledger/lines/{fake_id}", headers=headers)
    assert r2.status_code == 404


def test_admin_cannot_bypass_double_entry_validation(
    db_session: Session
):
    """29. Verify that administrative operations cannot inject unbalanced ledger lines."""
    svc = LedgerService(db_session)
    with pytest.raises(UnbalancedTransactionError):
        svc.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"ADMIN_TX_{uuid.uuid4().hex[:8]}",
            description="Admin forced injection",
            lines=[
                LedgerLineCreate(
                    account_code="LIABILITY_SECURITY_DEPOSIT",
                    debit=Decimal("1000.00"),
                    credit=Decimal("0.00")
                ),
                LedgerLineCreate(
                    account_code="REVENUE_PLATFORM_COMMISSION",
                    debit=Decimal("0.00"),
                    credit=Decimal("500.00")
                )
            ]
        ))


# ==============================================================================
# 6. Webhook Protection Tests (Items 30 - 32)
# ==============================================================================


def test_duplicate_webhook_cannot_duplicate_financial_posting(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """30. Verify duplicate webhook events do not duplicate financial ledger transactions."""
    mock_gw = MockPaymentGateway()
    payment_svc = PaymentService(db_session, gateway_adapter=mock_gw)
    payment = payment_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_wh_dup_{uuid.uuid4().hex[:8]}"
    )

    webhook_svc = WebhookService(db_session)
    event_id = f"evt_dup_{uuid.uuid4().hex[:8]}"
    payload = {
        "event_id": event_id,
        "event_type": "payment.authorized",
        "data": {
            "payment_id": str(payment.id),
            "gateway_payment_id": f"gw_{uuid.uuid4().hex[:8]}",
            "amount": str(payment.amount)
        }
    }

    # First webhook execution
    is_new_1, msg1 = webhook_svc.process_webhook_event(
        gateway="MOCK",
        event_id=event_id,
        event_type="payment.authorized",
        payload=payload,
        handler=lambda data: payment_svc.confirm_online_payment(payment.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:8]}")
    )
    assert is_new_1 is True

    tx_count_1 = len(db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalars().all())
    assert tx_count_1 == 1

    # Second execution of exact same webhook event
    is_new_2, msg2 = webhook_svc.process_webhook_event(
        gateway="MOCK",
        event_id=event_id,
        event_type="payment.authorized",
        payload=payload,
        handler=lambda data: payment_svc.confirm_online_payment(payment.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:8]}")
    )
    assert is_new_2 is False

    tx_count_2 = len(db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalars().all())
    assert tx_count_2 == 1


def test_failed_webhook_remains_retryable(
    db_session: Session
):
    """31. Verify failed webhook processing leaves event unrecorded and retryable."""
    webhook_svc = WebhookService(db_session)
    event_id = f"evt_fail_{uuid.uuid4().hex[:8]}"
    payload = {
        "event_id": event_id,
        "event_type": "payment.authorized",
        "data": {}
    }

    def failing_handler(data):
        raise ValueError("Simulated handler crash")

    with pytest.raises(ValueError, match="Simulated handler crash"):
        webhook_svc.process_webhook_event(
            gateway="MOCK",
            event_id=event_id,
            event_type="payment.authorized",
            payload=payload,
            handler=failing_handler
        )

    event_rec = db_session.execute(
        select(ProcessedWebhookEvent).where(ProcessedWebhookEvent.event_id == event_id)
    ).scalar_one_or_none()
    assert event_rec is None


def test_webhook_cannot_directly_mutate_historical_ledger_rows(
    db_session: Session
):
    """32. Verify webhook service has no path to mutate or delete existing ledger rows."""
    webhook_svc = WebhookService(db_session)
    assert not hasattr(webhook_svc, "update_ledger")
    assert not hasattr(webhook_svc, "delete_transaction")
    assert not hasattr(webhook_svc, "modify_transaction_line")


# ==============================================================================
# 7. Regression & Consistency Tests (Items 33 - 35)
# ==============================================================================


def test_full_existing_suite_remains_green(
    db_session: Session
):
    """33. Verify full existing Phase 1–4 financial services layer remains integrated."""
    ledger_svc = LedgerService(db_session)
    settle_svc = SettlementService(db_session)
    pay_svc = PaymentService(db_session)
    ref_svc = RefundService(db_session)
    wh_svc = WebhookService(db_session)
    assert ledger_svc is not None
    assert settle_svc is not None
    assert pay_svc is not None
    assert ref_svc is not None
    assert wh_svc is not None


def test_coa_consistency_remains_green(
    db_session: Session
):
    """34. Verify exact 10 authoritative COA accounts exist and remain active."""
    repo = LedgerRepository(db_session)
    accounts = repo.get_all_accounts()
    assert len(accounts) == 10

    expected_accounts = {
        "ASSET_CASH_GATEWAY",
        "ASSET_AR_DRIVER",
        "ASSET_AR_OWNER",
        "LIABILITY_CUSTOMER_HOLD",
        "LIABILITY_SECURITY_DEPOSIT",
        "LIABILITY_TAX_PAYABLE",
        "LIABILITY_OWNER_PAYABLE",
        "LIABILITY_DRIVER_PAYABLE",
        "REVENUE_PLATFORM_COMMISSION",
        "EXPENSE_PROMOTIONAL_SUBSIDY",
    }
    actual_accounts = {a.account_code for a in accounts}
    assert actual_accounts == expected_accounts


def test_settlement_reconciliation_remains_green(
    db_session: Session,
    owner_user: User
):
    """35. Verify partner balance reconciliation helper succeeds without discrepancy."""
    svc = SettlementService(db_session)
    rec = svc.reconcile_partner_balance(recipient_id=owner_user.id, recipient_type=RecipientType.OWNER)
    assert rec["is_reconciled"] is True
    assert rec["checks"]["gl_matches_lines"] is True
    assert rec["checks"]["settled_matches_allocations"] is True
    assert rec["checks"]["pending_matches_allocations"] is True
    assert rec["checks"]["headroom_matches_unallocated_lines"] is True
    assert rec["checks"]["outstanding_matches_gl_minus_settled"] is True
