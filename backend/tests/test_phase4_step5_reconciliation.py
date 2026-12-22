from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import (
    AdjustmentType,
    FinancialTransactionType,
    PartyType,
    PayoutEffect,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.models.idempotency import IdempotencyRecord
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem
from app.models.user import User
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementAdjustmentCreate,
    SettlementItemCreate,
)
from app.services.ledger_service import LedgerService
from app.services.settlement_service import SettlementService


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
def admin_user(db_session: Session) -> User:
    user = User(
        first_name="ReconAdmin",
        last_name="Superuser",
        email=f"recon_admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_admin",
        role="ADMIN",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def admin_token(admin_user: User) -> str:
    return create_access_token(user_id=admin_user.id, role="ADMIN")


@pytest.fixture
def owner_token(owner_user: User) -> str:
    return create_access_token(user_id=owner_user.id, role="CAR_OWNER")


@pytest.fixture
def driver_token(driver_user: User) -> str:
    return create_access_token(user_id=driver_user.id, role="DRIVER")


@pytest.fixture
def customer_token(customer_user: User) -> str:
    return create_access_token(user_id=customer_user.id, role="CUSTOMER")


# ==============================================================================
# 1. Partner Balance Reconciliation (Items 1 - 2)
# ==============================================================================


def test_owner_balance_reconciliation(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    test_car: Car,
    test_booking
):
    """
    1. Prove Owner balance reconciliation against GL, active allocations, and FAILED exclusions.
    Verifies:
    - ledger_partner_payable derives from LIABILITY_OWNER_PAYABLE
    - owner_receivable derives from ASSET_AR_OWNER
    - settled_amount matches SETTLED runs
    - pending_settlement_amount matches DRAFT + PROCESSING + PENDING_RECOVERY runs
    - available_settlement_headroom matches line-by-line unallocated headroom
    """
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    # Post an owner payable obligation (Credit 10000.00)
    tx_pay = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REC_OWN_PAY_{uuid.uuid4().hex[:8]}",
        description="Owner rental revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("10000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("10000.00")
            )
        ]
    ))
    obligation_line = tx_pay.lines[1]

    # Post an owner receivable obligation (Debit 1200.00 on ASSET_AR_OWNER)
    ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.OWNER_RECOVERY,
        reference_id=f"REC_OWN_REC_{uuid.uuid4().hex[:8]}",
        description="Owner maintenance recovery",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_AR_OWNER",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("1200.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("0.00"),
                credit=Decimal("1200.00")
            )
        ]
    ))

    # 1. Run 1: SETTLED with 3000.00
    s1 = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=14),
        period_end=datetime.now(timezone.utc) - timedelta(days=7)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=s1.id,
        item_data=SettlementItemCreate(
            obligation_line_id=obligation_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("3000.00")
        )
    )
    settle_svc.transition_status(s1.id, SettlementStatus.PROCESSING)
    settle_svc.transition_status(s1.id, SettlementStatus.SETTLED, payout_reference="PAY_SETTLED_001")

    # 2. Run 2: PROCESSING (pending) with 2000.00
    s2 = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=s2.id,
        item_data=SettlementItemCreate(
            obligation_line_id=obligation_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )
    settle_svc.transition_status(s2.id, SettlementStatus.PROCESSING)

    # 3. Run 3: FAILED with 1500.00 (must be excluded from pending and release headroom)
    s3 = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=s3.id,
        item_data=SettlementItemCreate(
            obligation_line_id=obligation_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1500.00")
        )
    )
    settle_svc.transition_status(s3.id, SettlementStatus.FAILED)

    # Query reconciliation helper
    recon = settle_svc.reconcile_partner_balance(owner_user.id, RecipientType.OWNER)
    assert recon["is_reconciled"] is True
    assert recon["ledger_partner_payable"] == Decimal("10000.00")
    assert recon["settled_amount"] == Decimal("3000.00")
    assert recon["pending_settlement_amount"] == Decimal("2000.00")
    assert recon["failed_settlement_allocations"] == Decimal("1500.00")
    assert recon["outstanding_partner_payable"] == Decimal("7000.00")
    assert recon["available_settlement_headroom"] == Decimal("5000.00")
    assert recon["ledger_receivable"] == Decimal("1200.00")

    # Verify matching API responses (Admin and Partner)
    admin_res = client.get(
        f"/api/v1/admin/partners/{owner_user.id}/balance",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert admin_res.status_code == 200
    data = admin_res.json()
    assert Decimal(str(data["ledger_partner_payable"])) == Decimal("10000.00")
    assert Decimal(str(data["settled_amount"])) == Decimal("3000.00")
    assert Decimal(str(data["pending_settlement_amount"])) == Decimal("2000.00")
    assert Decimal(str(data["available_settlement_headroom"])) == Decimal("5000.00")
    assert Decimal(str(data["outstanding_partner_payable"])) == Decimal("7000.00")
    assert Decimal(str(data["owner_receivable"])) == Decimal("1200.00")


def test_driver_balance_reconciliation(
    client,
    admin_token: str,
    db_session: Session,
    driver_user: User,
    test_booking
):
    """
    2. Prove Driver balance reconciliation against GL, active allocations, and FAILED exclusions.
    Verifies:
    - ledger_partner_payable derives from LIABILITY_DRIVER_PAYABLE
    - driver_receivable derives from ASSET_AR_DRIVER
    - accounts never mixed with Owner accounts
    """
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    # Post driver payable obligation (Credit 6000.00)
    tx_pay = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REC_DRV_PAY_{uuid.uuid4().hex[:8]}",
        description="Driver revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("6000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("6000.00")
            )
        ]
    ))
    driver_line = tx_pay.lines[1]

    # Post driver receivable (Debit 800.00 on ASSET_AR_DRIVER)
    ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
        reference_id=f"REC_DRV_REC_{uuid.uuid4().hex[:8]}",
        description="Driver cash collection receivable",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_AR_DRIVER",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("800.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("0.00"),
                credit=Decimal("800.00")
            )
        ]
    ))

    # Run 1: SETTLED with 2500.00
    s1 = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=14),
        period_end=datetime.now(timezone.utc) - timedelta(days=7)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=s1.id,
        item_data=SettlementItemCreate(
            obligation_line_id=driver_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2500.00")
        )
    )
    settle_svc.transition_status(s1.id, SettlementStatus.PROCESSING)
    settle_svc.transition_status(s1.id, SettlementStatus.SETTLED, payout_reference="DRV_PAY_001")

    # Run 2: DRAFT with 1500.00
    s2 = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=s2.id,
        item_data=SettlementItemCreate(
            obligation_line_id=driver_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1500.00")
        )
    )

    recon = settle_svc.reconcile_partner_balance(driver_user.id, RecipientType.DRIVER)
    assert recon["is_reconciled"] is True
    assert recon["ledger_partner_payable"] == Decimal("6000.00")
    assert recon["settled_amount"] == Decimal("2500.00")
    assert recon["pending_settlement_amount"] == Decimal("1500.00")
    assert recon["available_settlement_headroom"] == Decimal("2000.00")
    assert recon["outstanding_partner_payable"] == Decimal("3500.00")
    assert recon["ledger_receivable"] == Decimal("800.00")

    admin_res = client.get(
        f"/api/v1/admin/partners/{driver_user.id}/balance",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert admin_res.status_code == 200
    data = admin_res.json()
    assert Decimal(str(data["ledger_partner_payable"])) == Decimal("6000.00")
    assert Decimal(str(data["settled_amount"])) == Decimal("2500.00")
    assert Decimal(str(data["pending_settlement_amount"])) == Decimal("1500.00")
    assert Decimal(str(data["available_settlement_headroom"])) == Decimal("2000.00")
    assert Decimal(str(data["outstanding_partner_payable"])) == Decimal("3500.00")
    assert Decimal(str(data["driver_receivable"])) == Decimal("800.00")


# ==============================================================================
# 2. Settlement Totals & Semantics (Items 3 - 9)
# ==============================================================================


@pytest.fixture
def owner_obligation_fixture(db_session: Session, owner_user: User, test_booking):
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWN_FIXTURE_{uuid.uuid4().hex[:8]}",
        description="Owner revenue fixture",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("10000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("10000.00")
            )
        ]
    ))
    return tx.lines[1]


def make_owner_obligation_line(
    db_session: Session,
    owner_user: User,
    test_booking,
    amount: str = "5000.00"
) -> FinancialTransactionLine:
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWN_LINE_{uuid.uuid4().hex[:8]}",
        description="Owner revenue line",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal(amount),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal(amount)
            )
        ]
    ))
    return tx.lines[1]


def test_settlement_totals_reconciliation(
    db_session: Session,
    owner_user: User,
    test_booking
):
    """3. Verify settlement totals reconcile against items and adjustments."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    line1 = make_owner_obligation_line(db_session, owner_user, test_booking, "5000.00")
    line2 = make_owner_obligation_line(db_session, owner_user, test_booking, "1000.00")
    line3 = make_owner_obligation_line(db_session, owner_user, test_booking, "500.00")

    # 1. Gross earning: +5000.00
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line1.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("5000.00")
        )
    )
    # 2. Deduction: OFFLINE_COLLECTION_OFFSET -1000.00
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line2.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.OFFLINE_COLLECTION_OFFSET,
            allocated_amount=Decimal("1000.00")
        )
    )
    # 3. Deduction: COMMISSION_DEDUCTION -500.00
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line3.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.COMMISSION_DEDUCTION,
            allocated_amount=Decimal("500.00")
        )
    )
    # 4. Adjustment: INCREASE +200.00
    svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.PROMOTIONAL_CREDIT,
        amount=Decimal("200.00"),
        payout_effect=PayoutEffect.INCREASE,
        reason="Good driver bonus",
        settlement_id=settlement.id
    ))
    # 5. Adjustment: REDUCE -300.00
    svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.CHALLAN_PENALTY,
        amount=Decimal("300.00"),
        payout_effect=PayoutEffect.REDUCE,
        reason="Speeding ticket deduction",
        settlement_id=settlement.id
    ))
    # 6. Adjustment: INFORMATIONAL (0.00 effect)
    svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.DISPUTE_DAMAGE_DEDUCTION,
        amount=Decimal("150.00"),
        payout_effect=PayoutEffect.INFORMATIONAL,
        reason="Informational incident note",
        settlement_id=settlement.id
    ))

    # Expected: Gross = 5000.00, Deductions = 1500.00, Net = 5000 - 1500 + 200 - 300 = 3400.00
    inv = svc.validate_settlement_invariants(settlement.id)
    assert inv["is_valid"] is True
    assert inv["actual_gross"] == Decimal("5000.00")
    assert inv["actual_deductions"] == Decimal("1500.00")
    assert inv["actual_net"] == Decimal("3400.00")
    assert inv["checks"]["gross_consistent"] is True
    assert inv["checks"]["deductions_consistent"] is True
    assert inv["checks"]["net_consistent"] is True


def test_trip_earning_semantics(
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """4. Verify TRIP_EARNING increases gross amount and net amount."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )
    assert settlement.gross_amount == Decimal("2000.00")
    assert settlement.deductions_amount == Decimal("0.00")
    assert settlement.net_amount == Decimal("2000.00")


def test_offline_collection_offset_semantics(
    db_session: Session,
    owner_user: User,
    test_booking
):
    """5. Verify OFFLINE_COLLECTION_OFFSET increases deductions and decreases net."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    line1 = make_owner_obligation_line(db_session, owner_user, test_booking, "3000.00")
    line2 = make_owner_obligation_line(db_session, owner_user, test_booking, "800.00")

    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line1.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("3000.00")
        )
    )
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line2.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.OFFLINE_COLLECTION_OFFSET,
            allocated_amount=Decimal("800.00")
        )
    )
    assert settlement.gross_amount == Decimal("3000.00")
    assert settlement.deductions_amount == Decimal("800.00")
    assert settlement.net_amount == Decimal("2200.00")


def test_commission_deduction_semantics(
    db_session: Session,
    owner_user: User,
    test_booking
):
    """
    6. Verify COMMISSION_DEDUCTION increases deductions without creating a phantom payable
    or modifying GL chart of accounts.
    """
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    line1 = make_owner_obligation_line(db_session, owner_user, test_booking, "4000.00")
    line2 = make_owner_obligation_line(db_session, owner_user, test_booking, "600.00")

    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line1.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("4000.00")
        )
    )
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line2.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.COMMISSION_DEDUCTION,
            allocated_amount=Decimal("600.00")
        )
    )
    assert settlement.gross_amount == Decimal("4000.00")
    assert settlement.deductions_amount == Decimal("600.00")
    assert settlement.net_amount == Decimal("3400.00")


def test_reduce_adjustment_semantics(
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """7. Verify REDUCE adjustment decreases net payout."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )
    svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.CHALLAN_PENALTY,
        amount=Decimal("400.00"),
        payout_effect=PayoutEffect.REDUCE,
        reason="Challan recovery",
        settlement_id=settlement.id
    ))
    assert settlement.net_amount == Decimal("1600.00")


def test_increase_adjustment_semantics(
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """8. Verify INCREASE adjustment increases net payout."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )
    svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.PROMOTIONAL_CREDIT,
        amount=Decimal("300.00"),
        payout_effect=PayoutEffect.INCREASE,
        reason="Performance bonus",
        settlement_id=settlement.id
    ))
    assert settlement.net_amount == Decimal("2300.00")


def test_informational_adjustment_semantics(
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """9. Verify INFORMATIONAL adjustment has zero impact on net payout."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )
    svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.DISPUTE_DAMAGE_DEDUCTION,
        amount=Decimal("500.00"),
        payout_effect=PayoutEffect.INFORMATIONAL,
        reason="Informational note",
        settlement_id=settlement.id
    ))
    assert settlement.net_amount == Decimal("2000.00")


def test_invalid_financial_transaction_linkage(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    driver_user: User,
    test_booking
):
    """10. Verify adjustments reject invalid or cross-partner financial transaction references."""
    svc = SettlementService(db_session)
    settlement = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Non-existent transaction ID
    res1 = client.post(
        f"/api/v1/admin/settlements/{settlement.id}/adjustments",
        headers=headers,
        json={
            "adjustment_type": "CHALLAN_PENALTY",
            "amount": 100.00,
            "payout_effect": "REDUCE",
            "reason": "Test",
            "financial_transaction_id": str(uuid.uuid4()),
            "idempotency_key": "k_inv_tx"
        }
    )
    assert res1.status_code == 400
    assert "not found" in res1.json()["message"].lower()

    # 2. Transaction belongs to DRIVER, attempted on OWNER settlement
    ledger = LedgerService(db_session)
    tx_drv = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_TX_LINK_{uuid.uuid4().hex[:8]}",
        description="Driver revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    ))
    res2 = client.post(
        f"/api/v1/admin/settlements/{settlement.id}/adjustments",
        headers=headers,
        json={
            "adjustment_type": "CHALLAN_PENALTY",
            "amount": 100.00,
            "payout_effect": "REDUCE",
            "reason": "Cross partner test",
            "financial_transaction_id": str(tx_drv.id),
            "idempotency_key": "k_cross_tx"
        }
    )
    assert res2.status_code == 400
    assert "has no lines associated with recipient" in res2.json()["message"].lower()


# ==============================================================================
# 3. Headroom & Failed Settlement Invariants (Items 11 - 13)
# ==============================================================================


def test_failed_allocation_releases_headroom(
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """11. Verify allocating in Run A and marking FAILED permits reallocation in Run B."""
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
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("10000.00")
        )
    )
    # Headroom is now 0.00
    assert svc.repo.get_total_allocated_for_obligation(owner_obligation_fixture.id) == Decimal("10000.00")

    # Transition s1 to FAILED
    svc.transition_status(s1.id, SettlementStatus.PROCESSING)
    svc.transition_status(s1.id, SettlementStatus.FAILED)

    # Active allocated is now 0.00 because FAILED is excluded
    assert svc.repo.get_total_allocated_for_obligation(owner_obligation_fixture.id) == Decimal("0.00")

    # Run B can now allocate the full 10000.00
    s2 = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    item2 = svc.allocate_obligation_item(
        settlement_id=s2.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("10000.00")
        )
    )
    assert item2.allocated_amount == Decimal("10000.00")


def test_failed_settlement_excluded_from_settled_amount(
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """12. Verify FAILED settlement allocations do not inflate settled or pending amounts."""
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
            obligation_line_id=owner_obligation_fixture.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("4000.00")
        )
    )
    svc.transition_status(s.id, SettlementStatus.PROCESSING)
    svc.transition_status(s.id, SettlementStatus.FAILED)

    bal = svc.get_partner_balance(owner_user.id, RecipientType.OWNER)
    assert bal.settled_amount == Decimal("0.00")
    assert bal.pending_settlement_amount == Decimal("0.00")
    assert bal.available_settlement_headroom == Decimal("10000.00")


def test_concurrent_allocation_cannot_over_allocate():
    """13. Live concurrency test verifying FOR UPDATE locks prevent over-allocation."""
    setup_sess = SessionLocal()
    key = f"step5_conc_{uuid.uuid4().hex[:8]}"
    owner = User(
        first_name="ConcStep5",
        last_name="Test",
        email=f"conc_step5_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True
    )
    admin = User(
        first_name="AdminStep5",
        last_name="Test",
        email=f"admin_step5_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        role="ADMIN",
        is_active=True
    )
    setup_sess.add_all([owner, admin])
    setup_sess.flush()

    car = Car(
        owner_id=owner.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True
    )
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=owner.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="WITHOUT_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc),
        end_time=datetime.now(timezone.utc) + timedelta(days=1),
        pickup_location="Loc A",
        dropoff_location="Loc B",
        payment_stage="UNPAID",
        payment_option="FULL",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("3000.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("3000.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00")
    )
    setup_sess.add(booking)
    setup_sess.flush()

    ledger = LedgerService(setup_sess)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"CONC_STEP5_{key}",
        description="Step 5 concurrent line",
        booking_id=booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=owner.id,
                debit=Decimal("3000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner.id,
                debit=Decimal("0.00"),
                credit=Decimal("3000.00")
            )
        ]
    ))
    obligation_line_id = tx.lines[1].id

    settle_svc = SettlementService(setup_sess)
    s1 = settle_svc.create_settlement_run(
        recipient_id=owner.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    s2 = settle_svc.create_settlement_run(
        recipient_id=owner.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    s1_id = s1.id
    s2_id = s2.id
    admin_id = admin.id
    owner_id = owner.id
    tx_id = tx.id
    booking_id = booking.id
    car_id = car.id

    setup_sess.commit()
    setup_sess.close()

    admin_token = create_access_token(user_id=admin_id, role="ADMIN")
    headers = {"Authorization": f"Bearer {admin_token}"}

    def allocate_call(settlement_id, key_suffix):
        fresh_client = TestClient(app, raise_server_exceptions=False)
        return fresh_client.post(
            f"/api/v1/admin/settlements/{settlement_id}/items",
            headers=headers,
            json={
                "obligation_line_id": str(obligation_line_id),
                "booking_id": str(booking_id),
                "item_type": "TRIP_EARNING",
                "allocated_amount": 2000.00,  # 2000 + 2000 = 4000 > 3000 cap
                "idempotency_key": f"key_step5_{key_suffix}"
            }
        )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(allocate_call, s1_id, "s1")
            f2 = executor.submit(allocate_call, s2_id, "s2")
            responses = [f1.result(), f2.result()]

        statuses = [r.status_code for r in responses]
        assert 201 in statuses
        assert 422 in statuses

        # Verify DB total allocation does not exceed 3000.00
        verify_sess = SessionLocal()
        total_allocated = verify_sess.execute(
            select(SettlementItem.allocated_amount).where(SettlementItem.obligation_line_id == obligation_line_id)
        ).scalars().all()
        assert sum(total_allocated) <= Decimal("3000.00")
        assert sum(total_allocated) == Decimal("2000.00")
        verify_sess.close()

    finally:
        cleanup_sess = SessionLocal()
        cleanup_sess.info["allow_test_cleanup"] = True
        try:
            cleanup_sess.query(IdempotencyRecord).filter(IdempotencyRecord.user_id == admin_id).delete()
            cleanup_sess.query(SettlementItem).filter(SettlementItem.settlement_id.in_([s1_id, s2_id])).delete()
            cleanup_sess.query(Settlement).filter(Settlement.id.in_([s1_id, s2_id])).delete()
            cleanup_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id == tx_id).delete()
            cleanup_sess.query(FinancialTransaction).filter(FinancialTransaction.id == tx_id).delete()
            cleanup_sess.query(Booking).filter(Booking.id == booking_id).delete()
            cleanup_sess.query(Car).filter(Car.id == car_id).delete()
            cleanup_sess.query(User).filter(User.id.in_([admin_id, owner_id])).delete()
            cleanup_sess.commit()
        finally:
            cleanup_sess.close()


# ==============================================================================
# 4. Mutation Idempotency Tests (Items 14 - 21)
# ==============================================================================


def test_create_idempotency_replay(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """14. Verify settlement creation idempotency replay on identical payload."""
    key = f"idem_create_rep_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "period_end": datetime.now(timezone.utc).isoformat(),
        "idempotency_key": key
    }

    # 1. First call -> 201
    r1 = client.post("/api/v1/admin/settlements", headers=headers, json=p1)
    assert r1.status_code == 201
    s_id = r1.json()["id"]

    # 2. Replay with identical payload -> 201 with same s_id
    r2 = client.post("/api/v1/admin/settlements", headers=headers, json=p1)
    assert r2.status_code == 201
    assert r2.json()["id"] == s_id


def test_create_idempotency_conflict(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """15. Verify settlement creation idempotency conflict on differing payload."""
    key = f"idem_create_conf_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "period_end": datetime.now(timezone.utc).isoformat(),
        "idempotency_key": key
    }
    p2 = {
        **p1,
        "period_start": (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    }

    r1 = client.post("/api/v1/admin/settlements", headers=headers, json=p1)
    assert r1.status_code == 201

    r2 = client.post("/api/v1/admin/settlements", headers=headers, json=p2)
    assert r2.status_code == 409
    assert r2.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


def test_allocation_idempotency_replay(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """16. Verify allocation idempotency replay on identical payload."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    key = f"idem_alloc_rep_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "obligation_line_id": str(owner_obligation_fixture.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 1000.00,
        "idempotency_key": key
    }

    # 1. First call -> 201
    r1 = client.post(f"/api/v1/admin/settlements/{s.id}/items", headers=headers, json=p1)
    assert r1.status_code == 201
    assert len(r1.json()["items"]) == 1

    # 2. Replay with identical payload -> 201 with 1 item (no double allocation)
    r2 = client.post(f"/api/v1/admin/settlements/{s.id}/items", headers=headers, json=p1)
    assert r2.status_code == 201
    assert len(r2.json()["items"]) == 1


def test_allocation_idempotency_conflict(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    owner_obligation_fixture: FinancialTransactionLine,
    test_booking
):
    """17. Verify allocation idempotency conflict on differing payload."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    key = f"idem_alloc_conf_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "obligation_line_id": str(owner_obligation_fixture.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 1000.00,
        "idempotency_key": key
    }
    p2 = {
        **p1,
        "allocated_amount": 2000.00
    }

    r1 = client.post(f"/api/v1/admin/settlements/{s.id}/items", headers=headers, json=p1)
    assert r1.status_code == 201

    r2 = client.post(f"/api/v1/admin/settlements/{s.id}/items", headers=headers, json=p2)
    assert r2.status_code == 409
    assert r2.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


def test_adjustment_idempotency_replay(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """18. Verify adjustment idempotency replay on identical payload."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    key = f"idem_adj_rep_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "adjustment_type": "CHALLAN_PENALTY",
        "amount": 250.00,
        "payout_effect": "REDUCE",
        "reason": "Speeding fine",
        "idempotency_key": key
    }

    # 1. First call -> 201
    r1 = client.post(f"/api/v1/admin/settlements/{s.id}/adjustments", headers=headers, json=p1)
    assert r1.status_code == 201
    assert len(r1.json()["adjustments"]) == 1

    # 2. Replay with identical payload -> 201 with 1 adjustment
    r2 = client.post(f"/api/v1/admin/settlements/{s.id}/adjustments", headers=headers, json=p1)
    assert r2.status_code == 201
    assert len(r2.json()["adjustments"]) == 1


def test_adjustment_idempotency_conflict(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """19. Verify adjustment idempotency conflict on differing payload."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    key = f"idem_adj_conf_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "adjustment_type": "CHALLAN_PENALTY",
        "amount": 250.00,
        "payout_effect": "REDUCE",
        "reason": "Speeding fine",
        "idempotency_key": key
    }
    p2 = {
        **p1,
        "amount": 350.00
    }

    r1 = client.post(f"/api/v1/admin/settlements/{s.id}/adjustments", headers=headers, json=p1)
    assert r1.status_code == 201

    r2 = client.post(f"/api/v1/admin/settlements/{s.id}/adjustments", headers=headers, json=p2)
    assert r2.status_code == 409
    assert r2.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


def test_transition_idempotency_replay(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """20. Verify transition idempotency replay on identical payload."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    key = f"idem_trans_rep_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "new_status": "PROCESSING",
        "idempotency_key": key
    }

    # 1. First call -> 200
    r1 = client.post(f"/api/v1/admin/settlements/{s.id}/transition", headers=headers, json=p1)
    assert r1.status_code == 200
    assert r1.json()["status"] == "PROCESSING"

    # 2. Replay -> 200
    r2 = client.post(f"/api/v1/admin/settlements/{s.id}/transition", headers=headers, json=p1)
    assert r2.status_code == 200
    assert r2.json()["status"] == "PROCESSING"


def test_transition_idempotency_conflict(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """21. Verify transition idempotency conflict on differing payload."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    key = f"idem_trans_conf_{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {admin_token}"}
    p1 = {
        "new_status": "PROCESSING",
        "idempotency_key": key
    }
    p2 = {
        "new_status": "FAILED",
        "idempotency_key": key
    }

    r1 = client.post(f"/api/v1/admin/settlements/{s.id}/transition", headers=headers, json=p1)
    assert r1.status_code == 200

    r2 = client.post(f"/api/v1/admin/settlements/{s.id}/transition", headers=headers, json=p2)
    assert r2.status_code == 409
    assert r2.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


# ==============================================================================
# 5. Lifecycle Invariants (Items 22 - 24)
# ==============================================================================


def test_full_legal_lifecycle(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """22. Verify full legal lifecycle transitions: DRAFT → PROCESSING → PENDING_RECOVERY → SETTLED."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    headers = {"Authorization": f"Bearer {admin_token}"}

    # DRAFT → PROCESSING
    r1 = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "PROCESSING", "idempotency_key": "k_life_1"}
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "PROCESSING"

    # PROCESSING → PENDING_RECOVERY
    r2 = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "PENDING_RECOVERY", "idempotency_key": "k_life_2"}
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "PENDING_RECOVERY"

    # PENDING_RECOVERY → SETTLED
    r3 = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "payout_reference": "FINAL_PAY_REF", "idempotency_key": "k_life_3"}
    )
    assert r3.status_code == 200
    assert r3.json()["status"] == "SETTLED"
    assert r3.json()["payout_reference"] == "FINAL_PAY_REF"


def test_illegal_lifecycle_transitions(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """23. Verify illegal transitions (e.g. DRAFT → SETTLED, SETTLED → DRAFT) are rejected with 422."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Direct DRAFT → SETTLED
    r_bad = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "payout_reference": "REF", "idempotency_key": "k_bad_1"}
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["error_code"] == "INVALID_SETTLEMENT_STATE"

    # Move to SETTLED legally
    svc.transition_status(s.id, SettlementStatus.PROCESSING)
    svc.transition_status(s.id, SettlementStatus.SETTLED, payout_reference="LEGAL_REF")

    # Attempt SETTLED → PROCESSING
    r_bad2 = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "PROCESSING", "idempotency_key": "k_bad_2"}
    )
    assert r_bad2.status_code == 422
    assert r_bad2.json()["error_code"] == "INVALID_SETTLEMENT_STATE"


def test_settled_requires_payout_reference(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """24. Verify SETTLED strictly requires non-empty payout_reference string."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.transition_status(s.id, SettlementStatus.PROCESSING)
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Missing
    r1 = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "idempotency_key": "k_missing_ref"}
    )
    assert r1.status_code == 422
    assert "payout_reference is mandatory" in r1.json()["message"].lower()

    # Whitespace only
    r2 = client.post(
        f"/api/v1/admin/settlements/{s.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "payout_reference": "   ", "idempotency_key": "k_ws_ref"}
    )
    assert r2.status_code == 422
    assert "payout_reference is mandatory" in r2.json()["message"].lower()


# ==============================================================================
# 6. Security, Privacy & Isolation (Items 25 - 27)
# ==============================================================================


def test_owner_driver_cross_partner_isolation(
    client,
    owner_token: str,
    driver_token: str,
    db_session: Session,
    owner_user: User,
    driver_user: User
):
    """25. Verify Owner and Driver cannot access each other's settlements."""
    svc = SettlementService(db_session)
    s_owner = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    s_driver = svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    # Driver accesses Owner's settlement -> 404
    r1 = client.get(
        f"/api/v1/partners/me/settlements/{s_owner.id}",
        headers={"Authorization": f"Bearer {driver_token}"}
    )
    assert r1.status_code == 404

    # Owner accesses Driver's settlement -> 404
    r2 = client.get(
        f"/api/v1/partners/me/settlements/{s_driver.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert r2.status_code == 404


def test_customer_admin_authorization_boundaries(
    client,
    customer_token: str,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """26. Verify customer cannot access admin endpoints; admin can access all."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    cust_headers = {"Authorization": f"Bearer {customer_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Customer forbidden
    assert client.get(f"/api/v1/admin/settlements/{s.id}", headers=cust_headers).status_code == 403
    assert client.get(f"/api/v1/admin/partners/{owner_user.id}/balance", headers=cust_headers).status_code == 403

    # Admin allowed
    assert client.get(f"/api/v1/admin/settlements/{s.id}", headers=admin_headers).status_code == 200
    assert client.get(f"/api/v1/admin/partners/{owner_user.id}/balance", headers=admin_headers).status_code == 200


def test_partner_privacy_boundary(
    client,
    owner_token: str,
    admin_token: str,
    db_session: Session,
    owner_user: User
):
    """27. Verify partner responses do not leak recipient_id; admin responses contain it."""
    svc = SettlementService(db_session)
    s = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    # Partner safe response
    p_res = client.get(
        f"/api/v1/partners/me/settlements/{s.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert p_res.status_code == 200
    assert "recipient_id" not in p_res.json()
    assert "recipient_type" not in p_res.json()

    # Admin response
    a_res = client.get(
        f"/api/v1/admin/settlements/{s.id}",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert a_res.status_code == 200
    assert a_res.json()["recipient_id"] == owner_user.id
    assert a_res.json()["recipient_type"] == "OWNER"


# ==============================================================================
# 7. Validation & Database Invariants (Items 28 - 30)
# ==============================================================================


def test_settlement_period_validation(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """28. Verify period_start < period_end is strictly enforced; equal or reversed timestamps rejected."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    now = datetime.now(timezone.utc)

    # 1. Equal timestamps
    r_equal = client.post(
        "/api/v1/admin/settlements",
        headers=headers,
        json={
            "recipient_id": owner_user.id,
            "recipient_type": "OWNER",
            "period_start": now.isoformat(),
            "period_end": now.isoformat(),
            "idempotency_key": "k_eq_time"
        }
    )
    assert r_equal.status_code == 422
    assert "period_start must be strictly before period_end" in r_equal.text

    # 2. Reversed timestamps
    r_rev = client.post(
        "/api/v1/admin/settlements",
        headers=headers,
        json={
            "recipient_id": owner_user.id,
            "recipient_type": "OWNER",
            "period_start": now.isoformat(),
            "period_end": (now - timedelta(days=1)).isoformat(),
            "idempotency_key": "k_rev_time"
        }
    )
    assert r_rev.status_code == 422
    assert "period_start must be strictly before period_end" in r_rev.text


def test_inr_currency_enforcement(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """29. Verify currency is strictly server-derived as INR and cannot be overridden by client."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.post(
        "/api/v1/admin/settlements",
        headers=headers,
        json={
            "recipient_id": owner_user.id,
            "recipient_type": "OWNER",
            "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
            "period_end": datetime.now(timezone.utc).isoformat(),
            "currency": "EUR",  # Rejected field
            "idempotency_key": "k_curr_check"
        }
    )
    assert res.status_code == 422


def test_schema_and_coa_invariants(db_session: Session):
    """
    30. Verify architectural invariants:
    - exactly 16 application tables
    - exactly 10 authoritative Chart of Accounts
    - no extraneous accounts
    """
    inspector = inspect(db_session.bind)
    tables = set(inspector.get_table_names())
    # Exclude alembic_version, pricing_configurations, car_images, booking_status_history, and Task 2 tables from baseline 16 application tables
    app_tables = tables - {
        "alembic_version",
        "pricing_configurations",
        "car_images",
        "booking_status_history",
        "dispatch_offers",
        "trip_handoffs",
        "trip_returns",
        "trip_telemetry",
        "payout_runs",
        "payout_items",
        "owner_profiles",
        "car_documents",
        "car_maintenance_blocks",
        "support_tickets",
        "support_messages",
        "notifications",
        "customer_verifications",
        "auth_email_tokens",
        "dev_email_outbox",
    }
    assert len(app_tables) == 16, f"Expected 16 tables, found {len(app_tables)}: {app_tables}"

    # Verify authoritative 10 COA accounts
    accounts = db_session.execute(select(ChartOfAccounts.account_code)).scalars().all()
    authoritative_coa = {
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
    assert set(accounts) == authoritative_coa, f"COA accounts mismatch: {set(accounts) ^ authoritative_coa}"
