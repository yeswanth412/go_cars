"""
Stage 3.3 -> Phase 5 -> Step 5: Authoritative Accounting Contract Reconciliation & Regression Audit.

Forensic reconciliation and verification of the LIVE CODE against the authoritative accounting architecture:
1. Direct-driver collection accounting:
   - Debit: ASSET_AR_DRIVER
   - Credit: REVENUE_PLATFORM_COMMISSION
   - Amount: capped by remaining platform_fee
   - No liability customer hold, no phantom owner payable, no unapproved commercial split
2. Deferred partner revenue recognition verification:
   - Zero production creation of LIABILITY_OWNER_PAYABLE, LIABILITY_DRIVER_PAYABLE, LIABILITY_TAX_PAYABLE
   - Trip completion does not post unapproved 60/40 or 80/20 earnings
3. Authoritative COA Contract Matrix:
   - Online payment: Dr ASSET_CASH_GATEWAY, Cr LIABILITY_CUSTOMER_HOLD
   - Security deposit collection: Dr ASSET_CASH_GATEWAY, Cr LIABILITY_SECURITY_DEPOSIT
   - Customer trip refund: Dr LIABILITY_CUSTOMER_HOLD, Cr ASSET_CASH_GATEWAY
   - Security deposit refund: Dr LIABILITY_SECURITY_DEPOSIT, Cr ASSET_CASH_GATEWAY
   - Direct-driver collection: Dr ASSET_AR_DRIVER, Cr REVENUE_PLATFORM_COMMISSION (capped)
   - Partner revenue recognition: DEFERRED
   - Security deposit forfeiture: DEFERRED
   - Cancellation penalties: DEFERRED
4. FinancialCalculator exact formula validation:
   - customer_obligation_amount
   - amount_paid = amount_collected_by_gocars + amount_collected_by_driver
   - amount_due = max(0, customer_obligation_amount - amount_paid)
   - net_paid = max(0, amount_paid - amount_refunded)
5. Payment stage semantics:
   - ADVANCE_20, FULL_100, REMAINING, SECURITY_DEPOSIT
6. Cancellation accounting boundary:
   - Zero financial postings on cancellation
7. Settlement obligation-source boundary:
   - Consumes only authoritative ledger lines (LIABILITY_OWNER_PAYABLE / LIABILITY_DRIVER_PAYABLE)
8. Security deposit complete isolation
9. Legacy COA identifier rejection:
   - LIABILITY_AP_CAR_OWNER, LIABILITY_AP_DRIVER, ASSET_CASH_OPERATING,
     REVENUE_RENTAL_COMMISSION, EXPENSE_GATEWAY_FEES, EXPENSE_PROMO_DISCOUNT
10. Ledger append-only immutability & boundary enforcement
11. Idempotency & concurrency for driver collection
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    IdempotencyConflictError,
    ImmutableLedgerError,
    InvalidAccountCodeError,
    PaymentAlreadyProcessedError,
    PaymentValidationError,
    RefundError,
    RefundExceedsPaymentError,
    SettlementAllocationError,
    SettlementError,
    UnbalancedTransactionError,
)
from app.db.database import SessionLocal
from app.gateways.mock import MockPaymentGateway
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import (
    BookingStatus,
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentOption,
    PaymentStage,
    PaymentStatus,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment, Refund, RefundAllocation
from app.models.settlement import Settlement, SettlementItem
from app.models.user import User
from app.repositories.booking_repo import BookingRepository
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementItemCreate,
)
from app.services.financial_calculator import FinancialCalculator
from app.services.idempotency_service import IdempotencyService
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService
from app.services.settlement_service import SettlementService


# ==============================================================================
# Helper Factories
# ==============================================================================

def create_reconciliation_booking(
    db_session: Session,
    customer: User,
    owner: User,
    driver: User | None,
    car: Car,
    status: str = "CONFIRMED",
    booking_type: str = "WITH_DRIVER",
    base_rental: Decimal = Decimal("4000.00"),
    driver_charge: Decimal = Decimal("1500.00"),
    promo_discount: Decimal = Decimal("500.00"),
    platform_fee: Decimal = Decimal("1000.00"),
    security_deposit: Decimal = Decimal("2000.00"),
) -> Booking:
    total_obligation = FinancialCalculator.calculate_customer_obligation(
        base_rental, driver_charge, promo_discount, platform_fee, security_deposit
    )
    now = datetime.now(timezone.utc)
    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        driver_id=driver.id if driver else None,
        owner_of_record_id=owner.id,
        booking_type=booking_type,
        status=status,
        pickup_location="LocA",
        dropoff_location="LocB",
        start_time=now + timedelta(days=2),
        end_time=now + timedelta(days=5),
        base_rental_amount=base_rental,
        driver_charge=driver_charge,
        promotional_discount=promo_discount,
        platform_fee=platform_fee,
        security_deposit_amount=security_deposit,
        customer_obligation_amount=total_obligation,
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=total_obligation,
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
    )
    db_session.add(booking)
    db_session.flush()
    return booking


# ==============================================================================
# SECTION 1: Direct-Driver Collection Accounting Contract (Tests 1-6)
# ==============================================================================

def test_01_direct_driver_collection_debit_credit_contract(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """
    1. Verify direct-driver collection strictly posts:
       DR ASSET_AR_DRIVER
       CR REVENUE_PLATFORM_COMMISSION
    """
    svc = PaymentService(db_session)
    payment = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_acct_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("3000.00")
    )
    assert payment.status == PaymentStatus.SUCCESSFUL.value
    assert payment.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalar_one()

    assert tx.transaction_type == FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL.value
    assert len(tx.lines) == 2

    debit_lines = [l for l in tx.lines if l.debit > Decimal("0.00")]
    credit_lines = [l for l in tx.lines if l.credit > Decimal("0.00")]

    assert len(debit_lines) == 1
    assert len(credit_lines) == 1

    # Exact authoritative accounts
    assert debit_lines[0].account_code == "ASSET_AR_DRIVER"
    assert debit_lines[0].party_type == PartyType.DRIVER.value
    assert debit_lines[0].party_id == driver_user.id

    assert credit_lines[0].account_code == "REVENUE_PLATFORM_COMMISSION"
    assert credit_lines[0].party_type == PartyType.PLATFORM.value


def test_02_direct_driver_collection_capped_by_platform_commission(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """
    2. Verify commission receivable is capped by remaining platform_fee (1000.00)
       even when driver collects a larger amount (e.g. 5000.00).
    """
    svc = PaymentService(db_session)
    payment = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_cap_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("5000.00")
    )

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalar_one()

    # Driver collected 5000.00, but platform_fee is 1000.00
    debit_line = [l for l in tx.lines if l.account_code == "ASSET_AR_DRIVER"][0]
    credit_line = [l for l in tx.lines if l.account_code == "REVENUE_PLATFORM_COMMISSION"][0]

    assert debit_line.debit == Decimal("1000.00")
    assert credit_line.credit == Decimal("1000.00")
    assert test_booking.amount_collected_by_driver == Decimal("5000.00")


def test_03_direct_driver_collection_multiple_collections_accrue_up_to_fee(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """
    3. Multi-collection test:
       First collection 400.00 -> accrues 400.00 commission
       Second collection 800.00 -> accrues 600.00 remaining commission (total 1000.00 cap)
       Third collection 1000.00 -> accrues 0.00 commission (no new ledger tx)
    """
    svc = PaymentService(db_session)

    # Collection 1: 400.00
    p1 = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_multi1_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("400.00")
    )
    tx1 = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == p1.id)
    ).scalar_one()
    deb1 = [l for l in tx1.lines if l.account_code == "ASSET_AR_DRIVER"][0]
    assert deb1.debit == Decimal("400.00")

    # Collection 2: 800.00 (remaining platform fee was 600.00)
    p2 = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_multi2_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("800.00")
    )
    tx2 = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == p2.id)
    ).scalar_one()
    deb2 = [l for l in tx2.lines if l.account_code == "ASSET_AR_DRIVER"][0]
    assert deb2.debit == Decimal("600.00")

    # Collection 3: 1000.00 (commission is fully accrued)
    p3 = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_multi3_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("1000.00")
    )
    tx3 = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == p3.id)
    ).scalar_one_or_none()
    # No commission due -> zero ledger lines posted
    assert tx3 is None


def test_04_direct_driver_collection_zero_commission_when_platform_fee_zero(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """4. If booking.platform_fee is 0.00, driver collection records 0 commission and no ledger tx."""
    booking = create_reconciliation_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        platform_fee=Decimal("0.00")
    )
    svc = PaymentService(db_session)
    payment = svc.record_direct_driver_collection(
        booking_id=booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_zero_fee_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("2000.00")
    )
    assert payment.status == PaymentStatus.SUCCESSFUL.value
    assert booking.amount_collected_by_driver == Decimal("2000.00")

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalar_one_or_none()
    assert tx is None


def test_05_direct_driver_collection_no_customer_hold_posting(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """5. Explicitly confirm direct-driver collection NEVER posts to LIABILITY_CUSTOMER_HOLD."""
    svc = PaymentService(db_session)
    payment = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_no_hold_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("3000.00")
    )
    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalar_one()

    accounts_used = {line.account_code for line in tx.lines}
    assert "LIABILITY_CUSTOMER_HOLD" not in accounts_used
    assert accounts_used == {"ASSET_AR_DRIVER", "REVENUE_PLATFORM_COMMISSION"}


def test_06_direct_driver_collection_no_partner_payable_posting(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """6. Confirm direct driver collection does not create LIABILITY_OWNER_PAYABLE or LIABILITY_DRIVER_PAYABLE."""
    svc = PaymentService(db_session)
    payment = svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_no_payable_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("2500.00")
    )
    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment.id)
    ).scalar_one()

    accounts_used = {line.account_code for line in tx.lines}
    assert "LIABILITY_OWNER_PAYABLE" not in accounts_used
    assert "LIABILITY_DRIVER_PAYABLE" not in accounts_used


# ==============================================================================
# SECTION 2: Online Customer Payment & Refund Accounting (Tests 7-11)
# ==============================================================================

def test_07_online_customer_payment_standard_stage_posting(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    7. Online customer payment for standard stages (ADVANCE_20, FULL_100, REMAINING) posts:
       DR ASSET_CASH_GATEWAY
       CR LIABILITY_CUSTOMER_HOLD
    """
    svc = PaymentService(db_session)
    payment = svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"onl_std_{uuid.uuid4().hex[:12]}"
    )
    confirmed = svc.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id="gw_std_123"
    )

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == confirmed.id)
    ).scalar_one()

    assert tx.transaction_type == FinancialTransactionType.CUSTOMER_PAYMENT.value
    debit_lines = [l for l in tx.lines if l.debit > Decimal("0.00")]
    credit_lines = [l for l in tx.lines if l.credit > Decimal("0.00")]

    assert debit_lines[0].account_code == "ASSET_CASH_GATEWAY"
    assert credit_lines[0].account_code == "LIABILITY_CUSTOMER_HOLD"
    assert debit_lines[0].debit == confirmed.amount
    assert credit_lines[0].credit == confirmed.amount


def test_08_online_customer_payment_security_deposit_posting(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    8. Online payment for SECURITY_DEPOSIT stage posts:
       DR ASSET_CASH_GATEWAY
       CR LIABILITY_SECURITY_DEPOSIT
    """
    svc = PaymentService(db_session)
    payment = svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"onl_dep_{uuid.uuid4().hex[:12]}"
    )
    confirmed = svc.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id="gw_dep_123"
    )

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == confirmed.id)
    ).scalar_one()

    debit_lines = [l for l in tx.lines if l.debit > Decimal("0.00")]
    credit_lines = [l for l in tx.lines if l.credit > Decimal("0.00")]

    assert debit_lines[0].account_code == "ASSET_CASH_GATEWAY"
    assert credit_lines[0].account_code == "LIABILITY_SECURITY_DEPOSIT"


def test_09_customer_trip_refund_posting(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    9. Customer trip refund of standard payment posts:
       DR LIABILITY_CUSTOMER_HOLD
       CR ASSET_CASH_GATEWAY
    """
    pay_svc = PaymentService(db_session)
    ref_svc = RefundService(db_session)

    payment = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"onl_ref_base_{uuid.uuid4().hex[:12]}"
    )
    pay_svc.confirm_online_payment(payment.id, "gw_ref_123")

    refund = ref_svc.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Customer cancellation refund",
        idempotency_key=f"ref_trip_{uuid.uuid4().hex[:12]}"
    )

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.refund_id == refund.id)
    ).scalar_one()

    debit_lines = [l for l in tx.lines if l.debit > Decimal("0.00")]
    credit_lines = [l for l in tx.lines if l.credit > Decimal("0.00")]

    assert debit_lines[0].account_code == "LIABILITY_CUSTOMER_HOLD"
    assert credit_lines[0].account_code == "ASSET_CASH_GATEWAY"
    assert debit_lines[0].debit == Decimal("500.00")
    assert credit_lines[0].credit == Decimal("500.00")


def test_10_security_deposit_refund_posting(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    10. Security deposit refund posts:
        DR LIABILITY_SECURITY_DEPOSIT
        CR ASSET_CASH_GATEWAY
    """
    pay_svc = PaymentService(db_session)
    ref_svc = RefundService(db_session)

    payment = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"dep_ref_base_{uuid.uuid4().hex[:12]}"
    )
    pay_svc.confirm_online_payment(payment.id, "gw_dep_ref_123")

    refund = ref_svc.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("2000.00"),
        reason="Security deposit release",
        idempotency_key=f"ref_dep_{uuid.uuid4().hex[:12]}"
    )

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.refund_id == refund.id)
    ).scalar_one()

    debit_lines = [l for l in tx.lines if l.debit > Decimal("0.00")]
    credit_lines = [l for l in tx.lines if l.credit > Decimal("0.00")]

    assert debit_lines[0].account_code == "LIABILITY_SECURITY_DEPOSIT"
    assert credit_lines[0].account_code == "ASSET_CASH_GATEWAY"
    assert debit_lines[0].debit == Decimal("2000.00")
    assert credit_lines[0].credit == Decimal("2000.00")


def test_11_mixed_refund_fifo_allocation_posting(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    11. Mixed payment FIFO refund:
        Payment 1: ADVANCE_20 (1200.00) -> LIABILITY_CUSTOMER_HOLD
        Payment 2: SECURITY_DEPOSIT (2000.00) -> LIABILITY_SECURITY_DEPOSIT
        Refund 1500.00:
        1200.00 debits LIABILITY_CUSTOMER_HOLD, 300.00 debits LIABILITY_SECURITY_DEPOSIT, 1500.00 credits ASSET_CASH_GATEWAY
    """
    pay_svc = PaymentService(db_session)
    ref_svc = RefundService(db_session)

    p1 = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"fifo_p1_{uuid.uuid4().hex[:12]}"
    )
    pay_svc.confirm_online_payment(p1.id, "gw_fifo_1")

    p2 = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"fifo_p2_{uuid.uuid4().hex[:12]}"
    )
    pay_svc.confirm_online_payment(p2.id, "gw_fifo_2")

    refund = ref_svc.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("1500.00"),
        reason="Partial mixed refund",
        idempotency_key=f"fifo_ref_{uuid.uuid4().hex[:12]}"
    )

    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.refund_id == refund.id)
    ).scalar_one()

    debits = {l.account_code: l.debit for l in tx.lines if l.debit > 0}
    credits = {l.account_code: l.credit for l in tx.lines if l.credit > 0}

    assert debits["LIABILITY_CUSTOMER_HOLD"] == Decimal("1200.00")
    assert debits["LIABILITY_SECURITY_DEPOSIT"] == Decimal("300.00")
    assert credits["ASSET_CASH_GATEWAY"] == Decimal("1500.00")


# ==============================================================================
# SECTION 3: FinancialCalculator Authoritative Formulas (Tests 12-15)
# ==============================================================================

def test_12_financial_calculator_customer_obligation_formula():
    """
    12. customer_obligation_amount =
        base_rental + driver_charge - promo_discount + platform_fee + security_deposit
    """
    res = FinancialCalculator.calculate_customer_obligation(
        base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("1200.00"),
        promotional_discount=Decimal("700.00"),
        platform_fee=Decimal("800.00"),
        security_deposit_amount=Decimal("2500.00"),
    )
    # 5000 + 1200 - 700 + 800 + 2500 = 8800.00
    assert res == Decimal("8800.00")


def test_13_financial_calculator_amount_paid_formula(test_booking: Booking):
    """
    13. amount_paid = amount_collected_by_gocars + amount_collected_by_driver
    """
    test_booking.amount_collected_by_gocars = Decimal("3500.00")
    test_booking.amount_collected_by_driver = Decimal("1500.00")
    FinancialCalculator.refresh_booking_balances(test_booking)

    assert test_booking.amount_paid == Decimal("5000.00")


def test_14_financial_calculator_amount_due_formula(test_booking: Booking):
    """
    14. amount_due = max(0, customer_obligation_amount - amount_paid)
    """
    test_booking.customer_obligation_amount = Decimal("8000.00")
    test_booking.amount_collected_by_gocars = Decimal("5000.00")
    test_booking.amount_collected_by_driver = Decimal("0.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.amount_due == Decimal("3000.00")

    # Overpayment edge case clamps to 0.00
    test_booking.amount_collected_by_gocars = Decimal("9000.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.amount_due == Decimal("0.00")


def test_15_financial_calculator_net_paid_formula(test_booking: Booking):
    """
    15. net_paid = max(0, amount_paid - amount_refunded)
    """
    test_booking.amount_collected_by_gocars = Decimal("6000.00")
    test_booking.amount_collected_by_driver = Decimal("0.00")
    test_booking.amount_refunded = Decimal("2000.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.net_paid == Decimal("4000.00")

    # Full refund
    test_booking.amount_refunded = Decimal("6000.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.net_paid == Decimal("0.00")


# ==============================================================================
# SECTION 4: Payment Stage Semantics (Tests 16-17)
# ==============================================================================

def test_16_payment_stage_amount_derivation_semantics(test_booking: Booking):
    """
    16. Stage amount derivations:
        - ADVANCE_20 = 20% of (base + driver - promo + fee) = 20% of 6000 = 1200.00
        - FULL_100 = obligation - amount_paid = 8000 - 0 = 8000.00
        - REMAINING = amount_due = 8000.00
        - SECURITY_DEPOSIT = security_deposit_amount = 2000.00
    """
    amt_adv = FinancialCalculator.calculate_payment_amount_for_stage(
        test_booking, PaymentStage.ADVANCE_20
    )
    amt_full = FinancialCalculator.calculate_payment_amount_for_stage(
        test_booking, PaymentStage.FULL_100
    )
    amt_rem = FinancialCalculator.calculate_payment_amount_for_stage(
        test_booking, PaymentStage.REMAINING
    )
    amt_dep = FinancialCalculator.calculate_payment_amount_for_stage(
        test_booking, PaymentStage.SECURITY_DEPOSIT
    )

    assert amt_adv == Decimal("1200.00")
    assert amt_full == Decimal("8000.00")
    assert amt_rem == Decimal("8000.00")
    assert amt_dep == Decimal("2000.00")


def test_17_payment_stage_does_not_trigger_unapproved_partner_settlement(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    17. Completing FULL_100 payment updates booking projections but does NOT trigger
        partner earnings calculation or write partner payable lines.
    """
    svc = PaymentService(db_session)
    payment = svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"full_nopay_{uuid.uuid4().hex[:12]}"
    )
    svc.confirm_online_payment(payment.id, "gw_full_1")

    assert test_booking.amount_paid == test_booking.customer_obligation_amount
    assert test_booking.amount_due == Decimal("0.00")
    assert test_booking.payment_stage == "FULLY_PAID"

    # Verify no partner payable lines were created anywhere in the ledger for this booking
    txs = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == test_booking.id)
    ).scalars().all()

    for tx in txs:
        for line in tx.lines:
            assert line.account_code not in ("LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE")


# ==============================================================================
# SECTION 5: Deferred Partner Revenue Recognition & Tax Boundaries (Tests 18-19)
# ==============================================================================

def test_18_no_unauthorized_revenue_recognition_on_trip_completion(
    db_session: Session, test_booking: Booking
):
    """
    18. Transitioning booking to COMPLETED does NOT auto-generate revenue recognition or
        partner payables. Commercial formulas (60/40, 80/20) remain unresolved and deferred.
    """
    # Fully pay booking so it can transition to IN_PROGRESS
    test_booking.amount_collected_by_gocars = test_booking.customer_obligation_amount
    FinancialCalculator.refresh_booking_balances(test_booking)
    db_session.flush()

    # Transition to IN_PROGRESS then COMPLETED
    test_booking.status = "IN_PROGRESS"
    db_session.flush()
    test_booking.status = "COMPLETED"
    db_session.flush()

    # Verify zero revenue-recognition transactions were auto-generated
    txs = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == test_booking.id)
    ).scalars().all()
    assert len(txs) == 0


def test_19_no_tax_payable_generation(
    db_session: Session, test_booking: Booking, customer_user: User, driver_user: User
):
    """
    19. Verify that neither online payment, driver collection, nor refund writes to LIABILITY_TAX_PAYABLE.
    """
    pay_svc = PaymentService(db_session)
    ref_svc = RefundService(db_session)

    # Online payment
    p = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"tax_test_p_{uuid.uuid4().hex[:12]}"
    )
    pay_svc.confirm_online_payment(p.id, "gw_tax_1")

    # Driver collection
    pay_svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"tax_test_drv_{uuid.uuid4().hex[:12]}",
        collected_amount=Decimal("1000.00")
    )

    # Refund
    ref_svc.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("200.00"),
        reason="Tax audit test refund",
        idempotency_key=f"tax_test_ref_{uuid.uuid4().hex[:12]}"
    )

    # Query all ledger lines across the DB for this booking
    lines = db_session.execute(
        select(FinancialTransactionLine)
        .join(FinancialTransaction)
        .where(FinancialTransaction.booking_id == test_booking.id)
    ).scalars().all()

    tax_lines = [l for l in lines if l.account_code == "LIABILITY_TAX_PAYABLE"]
    assert len(tax_lines) == 0


# ==============================================================================
# SECTION 6: Cancellation Accounting Boundaries (Tests 20-21)
# ==============================================================================

def test_20_cancellation_creates_zero_ledger_transactions(
    db_session: Session, test_booking: Booking
):
    """20. Cancelling a booking produces ZERO ledger entries (no revenue, no fee, no payable)."""
    booking_repo = BookingRepository(db_session)
    cancelled = booking_repo.cancel_booking(test_booking.id, reason="Customer request")
    assert cancelled.status == "CANCELLED"

    txs = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == test_booking.id)
    ).scalars().all()
    assert len(txs) == 0


def test_21_cancellation_blocks_further_payment_and_driver_collection(
    db_session: Session, test_booking: Booking, customer_user: User, driver_user: User
):
    """21. Cancelled booking rejects both online payment and direct driver collection."""
    booking_repo = BookingRepository(db_session)
    booking_repo.cancel_booking(test_booking.id, reason="Cancelled test")

    pay_svc = PaymentService(db_session)

    # Online payment initiation rejected
    with pytest.raises(PaymentValidationError, match="cancelled"):
        pay_svc.initiate_online_payment(
            booking_id=test_booking.id,
            user_id=customer_user.id,
            stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK,
            idempotency_key=f"pay_cancelled_{uuid.uuid4().hex[:12]}"
        )

    # Direct driver collection rejected
    with pytest.raises(PaymentValidationError, match="cancelled"):
        pay_svc.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=f"drv_cancelled_{uuid.uuid4().hex[:12]}",
            collected_amount=Decimal("1000.00")
        )


# ==============================================================================
# SECTION 7: Settlement Source Obligation Boundaries (Tests 22-24)
# ==============================================================================

def test_22_settlement_requires_authoritative_ledger_obligation(
    db_session: Session, owner_user: User, test_booking: Booking
):
    """
    22. Settlement allocation cannot fabricate obligations.
        If no LIABILITY_OWNER_PAYABLE lines exist, no settlement allocation is possible.
    """
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)
    settlement = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    fake_obligation_id = uuid.uuid4()

    with pytest.raises(SettlementError, match="Obligation ledger line.*not found"):
        settle_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=fake_obligation_id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("1000.00")
            )
        )


def test_23_settlement_allocates_only_against_matching_party_payable(
    db_session: Session, test_booking: Booking, owner_user: User, driver_user: User
):
    """
    23. Owner settlement cannot allocate against a DRIVER payable line.
    """
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)

    # Post an authoritative DRIVER payable line
    tx_data = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_PAY_TX_{uuid.uuid4().hex[:8]}",
        description="Driver payable for trip",
        currency="INR",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1500.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1500.00"),
                currency="INR"
            )
        ]
    )
    tx = ledger.post_transaction(tx_data)
    driver_payable_line = [l for l in tx.lines if l.account_code == "LIABILITY_DRIVER_PAYABLE"][0]

    # Car owner attempts to allocate driver payable line
    settlement = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now
    )

    with pytest.raises(SettlementAllocationError, match="belongs to party"):
        settle_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=driver_payable_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("1000.00")
            )
        )


def test_24_driver_ar_recovery_in_settlement(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """
    24. Driver AR recovery in settlement:
        Allocating against ASSET_AR_DRIVER requires OFFLINE_COLLECTION_OFFSET and reduces payout.
    """
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)

    # Setup 1: Driver earned 3000.00
    tx1 = ledger.post_transaction(
        FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"DRV_EARN_{uuid.uuid4().hex[:8]}",
            description="Driver earnings",
            currency="INR",
            booking_id=test_booking.id,
            lines=[
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=test_booking.customer_id,
                    debit=Decimal("3000.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_DRIVER_PAYABLE",
                    party_type=PartyType.DRIVER,
                    party_id=driver_user.id,
                    debit=Decimal("0.00"),
                    credit=Decimal("3000.00"),
                    currency="INR"
                )
            ]
        )
    )
    payable_line = [l for l in tx1.lines if l.account_code == "LIABILITY_DRIVER_PAYABLE"][0]

    # Setup 2: Driver collected offline cash resulting in AR of 1000.00
    tx2 = ledger.post_transaction(
        FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
            reference_id=f"DRV_AR_{uuid.uuid4().hex[:8]}",
            description="Driver AR platform fee",
            currency="INR",
            booking_id=test_booking.id,
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_AR_DRIVER",
                    party_type=PartyType.DRIVER,
                    party_id=driver_user.id,
                    debit=Decimal("1000.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="REVENUE_PLATFORM_COMMISSION",
                    party_type=PartyType.PLATFORM,
                    debit=Decimal("0.00"),
                    credit=Decimal("1000.00"),
                    currency="INR"
                )
            ]
        )
    )
    ar_line = [l for l in tx2.lines if l.account_code == "ASSET_AR_DRIVER"][0]

    # Create settlement: 3000.00 payable - 1000.00 recovery = 2000.00 net
    settlement = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    settle_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=payable_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("3000.00")
        )
    )
    settle_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=ar_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.OFFLINE_COLLECTION_OFFSET,
            allocated_amount=Decimal("1000.00")
        )
    )

    db_session.refresh(settlement)
    assert settlement.gross_amount == Decimal("3000.00")
    assert settlement.deductions_amount == Decimal("1000.00")
    assert settlement.net_amount == Decimal("2000.00")


# ==============================================================================
# SECTION 8: Security Deposit Complete Isolation (Test 25)
# ==============================================================================

def test_25_security_deposit_complete_isolation(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    25. Security deposit is isolated in LIABILITY_SECURITY_DEPOSIT.
        It cannot be consumed as platform commission or rental revenue.
    """
    pay_svc = PaymentService(db_session)
    payment = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"dep_isol_{uuid.uuid4().hex[:12]}"
    )
    pay_svc.confirm_online_payment(payment.id, "gw_iso_1")

    ledger = LedgerService(db_session)
    dep_balance = ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id)
    assert dep_balance == Decimal("2000.00")

    # Verify that the transaction for security deposit contains ZERO revenue lines
    txs = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == test_booking.id)
    ).scalars().all()
    lines = [l for tx in txs for l in tx.lines]
    unwanted_revenue = [
        l for l in lines
        if l.account_code in ("REVENUE_PLATFORM_COMMISSION", "LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE")
    ]
    assert len(unwanted_revenue) == 0


# ==============================================================================
# SECTION 9: Legacy Identifier Strict Rejection (Test 26)
# ==============================================================================

def test_26_rejection_of_all_legacy_coa_identifiers(
    db_session: Session, test_booking: Booking
):
    """
    26. Verify that ALL 6 legacy COA accounts are strictly rejected by the Ledger:
        - LIABILITY_AP_CAR_OWNER
        - LIABILITY_AP_DRIVER
        - ASSET_CASH_OPERATING
        - REVENUE_RENTAL_COMMISSION
        - EXPENSE_GATEWAY_FEES
        - EXPENSE_PROMO_DISCOUNT
    """
    ledger = LedgerService(db_session)
    legacy_accounts = [
        "LIABILITY_AP_CAR_OWNER",
        "LIABILITY_AP_DRIVER",
        "ASSET_CASH_OPERATING",
        "REVENUE_RENTAL_COMMISSION",
        "EXPENSE_GATEWAY_FEES",
        "EXPENSE_PROMO_DISCOUNT"
    ]

    for legacy in legacy_accounts:
        tx_data = FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"LEGACY_TEST_{uuid.uuid4().hex[:8]}",
            description=f"Attempting legacy account {legacy}",
            currency="INR",
            booking_id=test_booking.id,
            lines=[
                LedgerLineCreate(
                    account_code=legacy,
                    party_type=PartyType.PLATFORM,
                    debit=Decimal("100.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=test_booking.customer_id,
                    debit=Decimal("0.00"),
                    credit=Decimal("100.00"),
                    currency="INR"
                )
            ]
        )
        with pytest.raises(InvalidAccountCodeError):
            ledger.post_transaction(tx_data)


# ==============================================================================
# SECTION 10: Ledger Immutability & Mutation Boundaries (Tests 27-28)
# ==============================================================================

def test_27_ledger_append_only_immutability(
    db_session: Session, test_booking: Booking
):
    """27. FinancialTransaction and FinancialTransactionLine cannot be modified or deleted."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(
        FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"IMMUT_{uuid.uuid4().hex[:8]}",
            description="Immutability test transaction",
            currency="INR",
            booking_id=test_booking.id,
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    party_type=PartyType.GATEWAY,
                    debit=Decimal("500.00"),
                    credit=Decimal("0.00"),
                    currency="INR"
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=test_booking.customer_id,
                    debit=Decimal("0.00"),
                    credit=Decimal("500.00"),
                    currency="INR"
                )
            ]
        )
    )
    db_session.flush()

    # Attempt UPDATE
    sp1 = db_session.begin_nested()
    tx.description = "Altered description"
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp1.rollback()

    # Attempt DELETE
    sp2 = db_session.begin_nested()
    db_session.delete(tx)
    with pytest.raises(ImmutableLedgerError):
        db_session.flush()
    sp2.rollback()


def test_28_ledger_service_mandatory_posting_boundary(
    db_session: Session, test_booking: Booking
):
    """28. Unbalanced ledger postings are rejected by LedgerService."""
    ledger = LedgerService(db_session)
    unbalanced = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"UNBAL_{uuid.uuid4().hex[:8]}",
        description="Unbalanced transaction",
        currency="INR",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("0.00"),
                credit=Decimal("900.00"),  # Out of balance!
                currency="INR"
            )
        ]
    )
    with pytest.raises(UnbalancedTransactionError):
        ledger.post_transaction(unbalanced)


# ==============================================================================
# SECTION 11: Idempotency & Concurrency for Driver Collection (Tests 29-32)
# ==============================================================================

def test_29_idempotency_driver_collection_replay(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """29. Replaying driver collection with same key and payload returns existing payment without duplicate posting."""
    pay_svc = PaymentService(db_session)
    key = f"drv_idem_{uuid.uuid4().hex[:12]}"

    p1 = pay_svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=key,
        collected_amount=Decimal("1500.00")
    )

    p2 = pay_svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=key,
        collected_amount=Decimal("1500.00")
    )

    assert p1.id == p2.id
    assert test_booking.amount_collected_by_driver == Decimal("1500.00")


def test_30_idempotency_driver_collection_payload_conflict(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """30. Replaying driver collection with same key but different amount raises PaymentValidationError."""
    pay_svc = PaymentService(db_session)
    key = f"drv_conflict_{uuid.uuid4().hex[:12]}"

    pay_svc.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=key,
        collected_amount=Decimal("1500.00")
    )

    with pytest.raises(PaymentValidationError, match="different collection amount"):
        pay_svc.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=key,
            collected_amount=Decimal("2000.00")
        )


def test_31_concurrency_driver_collection_vs_online_payment():
    """31. Concurrent driver collection and online payment do not corrupt booking balances."""
    setup_sess = SessionLocal()
    cust = User(first_name="C31", last_name="U", email=f"c31_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    own = User(first_name="O31", last_name="U", email=f"o31_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    drv = User(first_name="D31", last_name="U", email=f"d31_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, own, drv])
    setup_sess.flush()

    car = Car(
        owner_id=own.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
        location_city="HYDERABAD", is_active=True
    )
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, driver_id=drv.id, owner_of_record_id=own.id, booking_type="WITH_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("1000.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("1000.00"),
        security_deposit_amount=Decimal("2000.00"), customer_obligation_amount=Decimal("7000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("7000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00"),
    )
    setup_sess.add(b)
    setup_sess.commit()
    cust_id, owner_id, drv_id, car_id, b_id = cust.id, own.id, drv.id, car.id, b.id
    setup_sess.close()

    def do_driver_collect():
        s = SessionLocal()
        try:
            ps = PaymentService(s)
            ps.record_direct_driver_collection(
                booking_id=b_id,
                driver_user_id=drv_id,
                idempotency_key=f"race_drv_{uuid.uuid4().hex[:10]}",
                collected_amount=Decimal("2500.00")
            )
            s.commit()
            return "SUCCESS"
        except Exception as e:
            s.rollback()
            return f"ERROR: {e}"
        finally:
            s.close()

    def do_online_payment():
        s = SessionLocal()
        try:
            ps = PaymentService(s)
            p = ps.initiate_online_payment(
                booking_id=b_id,
                user_id=cust_id,
                stage=PaymentStage.SECURITY_DEPOSIT,
                gateway=PaymentGateway.MOCK,
                idempotency_key=f"race_onl_{uuid.uuid4().hex[:10]}"
            )
            ps.confirm_online_payment(p.id, f"gw_race_onl_{uuid.uuid4().hex[:8]}")
            s.commit()
            return "SUCCESS"
        except Exception as e:
            s.rollback()
            return f"ERROR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_driver_collect)
            f2 = executor.submit(do_online_payment)
            res1 = f1.result()
            res2 = f2.result()

        verify_db = SessionLocal()
        b_final = verify_db.execute(select(Booking).where(Booking.id == b_id)).scalar_one()

        # Both succeeded in sequence under row-level lock
        assert res1 == "SUCCESS"
        assert res2 == "SUCCESS"
        assert b_final.amount_paid == b_final.amount_collected_by_gocars + b_final.amount_collected_by_driver
        assert b_final.amount_due == max(Decimal("0.00"), b_final.customer_obligation_amount - b_final.amount_paid)
        verify_db.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == b_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == b_id).delete()
            clean_sess.query(Booking).filter(Booking.id == b_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id, drv_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_32_concurrency_duplicate_driver_collection():
    """32. Two concurrent identical driver collections result in exactly one execution and no double booking increment."""
    setup_sess = SessionLocal()
    cust = User(first_name="C32", last_name="U", email=f"c32_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    own = User(first_name="O32", last_name="U", email=f"o32_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    drv = User(first_name="D32", last_name="U", email=f"d32_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, own, drv])
    setup_sess.flush()

    car = Car(
        owner_id=own.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
        location_city="HYDERABAD", is_active=True
    )
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, driver_id=drv.id, owner_of_record_id=own.id, booking_type="WITH_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("1500.00"), promotional_discount=Decimal("500.00"), platform_fee=Decimal("1000.00"),
        security_deposit_amount=Decimal("2000.00"), customer_obligation_amount=Decimal("8000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("8000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00"),
    )
    setup_sess.add(b)
    setup_sess.commit()
    cust_id, owner_id, drv_id, car_id, b_id = cust.id, own.id, drv.id, car.id, b.id
    setup_sess.close()

    shared_key = f"dup_drv_race_{uuid.uuid4().hex[:10]}"

    def try_collect():
        s = SessionLocal()
        try:
            ps = PaymentService(s)
            ps.record_direct_driver_collection(
                booking_id=b_id,
                driver_user_id=drv_id,
                idempotency_key=shared_key,
                collected_amount=Decimal("3000.00")
            )
            s.commit()
            return "SUCCESS"
        except Exception as e:
            s.rollback()
            return f"ERROR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(try_collect)
            f2 = executor.submit(try_collect)
            r1 = f1.result()
            r2 = f2.result()

        verify_db = SessionLocal()
        b_final = verify_db.execute(select(Booking).where(Booking.id == b_id)).scalar_one()

        # Amount collected by driver must be exactly 3000.00, NEVER 6000.00
        assert b_final.amount_collected_by_driver == Decimal("3000.00")
        verify_db.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == b_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == b_id).delete()
            clean_sess.query(Booking).filter(Booking.id == b_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id, drv_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()
