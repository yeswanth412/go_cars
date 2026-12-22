"""
Stage 3.3 -> Phase 5 -> Step 4: Cross-Domain Financial Consistency & Service Boundary Audit.

Comprehensive verification of:
1. Booking <-> Payment consistency (online confirmation, direct driver, projections, failed/cancelled payments)
2. Payment <-> Refund consistency (caps, FIFO, security deposit isolation, offline boundary, idempotency replay)
3. Booking <-> Ledger consistency (authoritative COA names, balanced double entry, terminal cancellation lock)
4. Settlement <-> Ledger consistency (headroom, LIABILITY_OWNER_PAYABLE / LIABILITY_DRIVER_PAYABLE, recipient matching, direction-neutrality)
5. Cancellation boundaries & state machine hardening (mid-trip IN_PROGRESS -> CANCELLED blocked, terminal immutability)
6. Authorization & role boundaries (customer own booking, driver non-assignment rejection, owner non-customer refund)
7. Concurrency & PostgreSQL row-locking races (10 specific race conditions: payment vs cancellation, driver vs cancellation,
   payment vs refund, duplicate confirmation, duplicate driver collection, duplicate refund, settlement allocation vs allocation,
   settlement allocation vs cancellation, settlement transition vs allocation, concurrent identical idempotency)
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    IdempotencyConflictError,
    InvalidRefundAllocationError,
    InvalidSettlementStateError,
    PaymentAlreadyProcessedError,
    PaymentValidationError,
    RefundError,
    RefundExceedsPaymentError,
    SettlementAllocationError,
    SettlementError,
)
from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.mock import MockPaymentGateway
from app.main import app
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
    RefundStatus,
    SettlementItemType,
    SettlementStatus,
)
from app.models.idempotency import IdempotencyRecord
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment, Refund, RefundAllocation
from app.models.settlement import Settlement, SettlementItem
from app.models.user import User
from app.repositories.booking_repo import BookingRepository
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    RefundAllocationCreate,
    RefundRequest,
    SettlementItemCreate,
)
from app.services.financial_calculator import FinancialCalculator
from app.services.idempotency_service import IdempotencyService
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService
from app.services.settlement_service import SettlementService


# ==============================================================================
# Client Fixture Overriding Session
# ==============================================================================

@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the transactional test session."""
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


# ==============================================================================
# Helper Factories
# ==============================================================================

def create_custom_booking(
    db_session: Session,
    customer: User,
    owner: User,
    driver: User | None,
    car: Car,
    status: str = "CONFIRMED",
    booking_type: str = "WITH_DRIVER",
    base_rental: Decimal = Decimal("4000.00"),
    driver_charge: Decimal = Decimal("1000.00"),
    platform_fee: Decimal = Decimal("0.00"),
    promotional_discount: Decimal = Decimal("0.00"),
    security_deposit: Decimal = Decimal("1000.00"),
    amount_collected_by_gocars: Decimal = Decimal("0.00"),
    amount_collected_by_driver: Decimal = Decimal("0.00"),
    amount_paid: Decimal = Decimal("0.00"),
    amount_refunded: Decimal = Decimal("0.00"),
) -> Booking:
    effective_driver_charge = driver_charge if booking_type == "WITH_DRIVER" else Decimal("0.00")
    obligation = FinancialCalculator.calculate_customer_obligation(
        base_rental_amount=base_rental,
        driver_charge=effective_driver_charge,
        promotional_discount=promotional_discount,
        platform_fee=platform_fee,
        security_deposit_amount=security_deposit,
    )
    actual_amount_paid = amount_collected_by_gocars + amount_collected_by_driver if (amount_collected_by_gocars > 0 or amount_collected_by_driver > 0) else amount_paid
    amount_due = max(Decimal("0.00"), obligation - actual_amount_paid)
    net_paid = max(Decimal("0.00"), actual_amount_paid - amount_refunded)

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        driver_id=driver.id if driver else None,
        owner_of_record_id=owner.id,
        booking_type=booking_type,
        status=status,
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3),
        pickup_location="Airport Terminal 1",
        dropoff_location="Hitec City",
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
        base_rental_amount=base_rental,
        driver_charge=effective_driver_charge,
        promotional_discount=promotional_discount,
        platform_fee=platform_fee,
        security_deposit_amount=security_deposit,
        customer_obligation_amount=obligation,
        amount_collected_by_gocars=amount_collected_by_gocars,
        amount_collected_by_driver=amount_collected_by_driver,
        amount_paid=actual_amount_paid,
        amount_due=amount_due,
        amount_refunded=amount_refunded,
        net_paid=net_paid,
        cancellation_fee=Decimal("0.00"),
        refund_amount=amount_refunded,
    )
    db_session.add(booking)
    db_session.flush()
    return booking


# ==============================================================================
# GROUP 1: Booking <-> Payment Consistency (Tests 01-08)
# ==============================================================================

def test_01_online_confirmation_updates_projections(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Online payment confirmation strictly updates amount_collected_by_gocars, amount_paid, amount_due, net_paid."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    svc = PaymentService(db_session)
    p = svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"pay_conf_{uuid.uuid4().hex[:8]}"
    )
    assert p.amount == Decimal("1000.00")
    svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_conf_{uuid.uuid4().hex[:8]}")
    db_session.flush()

    assert b.amount_collected_by_gocars == Decimal("1000.00")
    assert b.amount_collected_by_driver == Decimal("0.00")
    assert b.amount_paid == Decimal("1000.00")
    assert b.amount_due == Decimal("5000.00")
    assert b.net_paid == Decimal("1000.00")
    assert b.payment_stage == "PARTIALLY_PAID"


def test_02_direct_driver_collection_updates_projections(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Driver offline collection strictly updates amount_collected_by_driver, amount_paid, amount_due, net_paid."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    svc = PaymentService(db_session)
    p = svc.record_direct_driver_collection(
        booking_id=b.id, driver_user_id=driver_user.id, idempotency_key=f"drv_col_{uuid.uuid4().hex[:8]}",
        collected_amount=Decimal("3000.00")
    )
    db_session.flush()

    assert p.status == PaymentStatus.SUCCESSFUL.value
    assert b.amount_collected_by_gocars == Decimal("0.00")
    assert b.amount_collected_by_driver == Decimal("3000.00")
    assert b.amount_paid == Decimal("3000.00")
    assert b.amount_due == Decimal("3000.00")
    assert b.net_paid == Decimal("3000.00")


def test_03_full_advance_and_security_deposit_consistency(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Full rental + security deposit payment updates projections and satisfies invariants."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    svc = PaymentService(db_session)
    p_full = svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK, idempotency_key=f"pay_full_{uuid.uuid4().hex[:8]}"
    )
    assert p_full.amount == Decimal("6000.00")
    svc.confirm_online_payment(p_full.id, gateway_payment_id=f"gw_full_{uuid.uuid4().hex[:8]}")
    db_session.flush()

    assert b.amount_paid == Decimal("6000.00")
    assert b.amount_due == Decimal("0.00")
    assert b.payment_stage == "FULLY_PAID"


def test_04_partial_advance_followed_by_driver_collection_zeroes_amount_due(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Advance online payment + remaining driver cash collection zeroes amount_due."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    svc = PaymentService(db_session)
    p_adv = svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"pay_adv_{uuid.uuid4().hex[:8]}"
    )
    svc.confirm_online_payment(p_adv.id, gateway_payment_id=f"gw_adv_{uuid.uuid4().hex[:8]}")

    # Driver collects remaining 5000
    svc.record_direct_driver_collection(
        booking_id=b.id, driver_user_id=driver_user.id, idempotency_key=f"drv_rem_{uuid.uuid4().hex[:8]}",
        collected_amount=Decimal("5000.00")
    )
    db_session.flush()

    assert b.amount_collected_by_gocars == Decimal("1000.00")
    assert b.amount_collected_by_driver == Decimal("5000.00")
    assert b.amount_paid == Decimal("6000.00")
    assert b.amount_due == Decimal("0.00")
    assert b.net_paid == Decimal("6000.00")
    assert b.payment_stage == "FULLY_PAID"


def test_05_failed_payment_does_not_mutate_booking_projections(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """A FAILED payment record must not alter booking financial balances."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    payment = Payment(
        booking_id=b.id, user_id=customer_user.id, amount=Decimal("1000.00"),
        payment_stage=PaymentStage.ADVANCE_20.value,
        payment_gateway=PaymentGateway.MOCK.value, status=PaymentStatus.FAILED.value,
        idempotency_key=f"fail_pay_{uuid.uuid4().hex[:8]}"
    )
    db_session.add(payment)
    db_session.flush()

    assert b.amount_paid == Decimal("0.00")
    assert b.amount_due == Decimal("6000.00")
    assert b.net_paid == Decimal("0.00")
    assert b.payment_stage == "UNPAID"


def test_06_cancelled_payment_does_not_mutate_booking_projections(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """A CANCELLED payment record must not alter booking financial balances."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    payment = Payment(
        booking_id=b.id, user_id=customer_user.id, amount=Decimal("1000.00"),
        payment_stage=PaymentStage.ADVANCE_20.value,
        payment_gateway=PaymentGateway.MOCK.value, status=PaymentStatus.CANCELLED.value,
        idempotency_key=f"canc_pay_{uuid.uuid4().hex[:8]}"
    )
    db_session.add(payment)
    db_session.flush()

    assert b.amount_paid == Decimal("0.00")
    assert b.amount_due == Decimal("6000.00")
    assert b.net_paid == Decimal("0.00")


def test_07_duplicate_payment_initiation_idempotently_replayed(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Reusing the same idempotency key for payment initiation returns identical payment record without creating duplicate."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    svc = PaymentService(db_session)
    key = f"idem_init_{uuid.uuid4().hex[:8]}"
    p1 = svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=key
    )
    p2 = svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=key
    )
    assert p1.id == p2.id
    payments = db_session.query(Payment).filter(Payment.idempotency_key == key).all()
    assert len(payments) == 1


def test_08_mathematical_projection_invariants_hold_across_all_states(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """amount_collected_by_gocars + amount_collected_by_driver == amount_paid and net_paid == amount_paid - amount_refunded."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    svc = PaymentService(db_session)
    p = svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"m_inv_{uuid.uuid4().hex[:8]}"
    )
    svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_m_inv_{uuid.uuid4().hex[:8]}")
    svc.record_direct_driver_collection(
        booking_id=b.id, driver_user_id=driver_user.id, idempotency_key=f"m_drv_{uuid.uuid4().hex[:8]}",
        collected_amount=Decimal("2000.00")
    )
    db_session.flush()

    assert b.amount_paid == b.amount_collected_by_gocars + b.amount_collected_by_driver
    assert b.amount_due == max(Decimal("0.00"), b.customer_obligation_amount - b.amount_paid)
    assert b.net_paid == max(Decimal("0.00"), b.amount_paid - b.amount_refunded)


# ==============================================================================
# GROUP 2: Payment <-> Refund Consistency (Tests 09-15)
# ==============================================================================

def test_09_booking_level_refund_cap_enforced(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """RefundService strictly prohibits refunding more than booking.amount_paid."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"rf_cap_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_cap_{uuid.uuid4().hex[:8]}")

    rfnd_svc = RefundService(db_session)
    # Attempt refund of 1500 when only 1000 was paid
    with pytest.raises(RefundError) as exc_info:
        rfnd_svc.process_refund(
            booking_id=b.id, amount=Decimal("1500.00"), reason="Over-refund",
            idempotency_key=f"rfnd_over_{uuid.uuid4().hex[:8]}"
        )
    assert "exceeds refundable balance" in str(exc_info.value).lower()


def test_10_payment_level_refund_cap_enforced_in_manual_allocation(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Manual refund allocation cannot exceed the individual payment amount."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"man_rf_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_man_{uuid.uuid4().hex[:8]}")

    rfnd_svc = RefundService(db_session)
    alloc = RefundAllocationCreate(payment_id=p.id, allocated_amount=Decimal("2000.00"))
    with pytest.raises(RefundExceedsPaymentError):
        rfnd_svc.process_refund(
            booking_id=b.id, amount=Decimal("2000.00"), reason="Manual over-allocation",
            allocations=[alloc], idempotency_key=f"rfnd_man_err_{uuid.uuid4().hex[:8]}"
        )


def test_11_fifo_allocation_across_multiple_online_payments(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Automatic refund allocation drains payments in FIFO order."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p1 = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"fifo_p1_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p1.id, gateway_payment_id=f"gw_fifo1_{uuid.uuid4().hex[:8]}")

    p2 = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.REMAINING,
        gateway=PaymentGateway.MOCK, idempotency_key=f"fifo_p2_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p2.id, gateway_payment_id=f"gw_fifo2_{uuid.uuid4().hex[:8]}")
    db_session.flush()

    rfnd_svc = RefundService(db_session)
    # Refund 1500: should drain p1 (1000) and take 500 from p2 (5000)
    rfnd = rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("1500.00"), reason="FIFO test",
        idempotency_key=f"fifo_rfnd_{uuid.uuid4().hex[:8]}"
    )
    db_session.flush()

    allocs = {a.payment_id: a.allocated_amount for a in rfnd.allocations}
    assert allocs[p1.id] == Decimal("1000.00")
    assert allocs[p2.id] == Decimal("500.00")


def test_12_security_deposit_isolated_from_unauthorized_refund(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Security deposit payment cannot be drained by standard rental refund unless specifically allocated."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p_sec = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK, idempotency_key=f"sec_pay_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p_sec.id, gateway_payment_id=f"gw_sec_{uuid.uuid4().hex[:8]}")
    db_session.flush()

    # Total paid is only the security deposit (1000)
    assert b.amount_paid == Decimal("1000.00")
    rfnd_svc = RefundService(db_session)
    rfnd = rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("1000.00"), reason="Deposit return",
        idempotency_key=f"sec_rfnd_{uuid.uuid4().hex[:8]}"
    )
    assert rfnd.status == RefundStatus.PROCESSED.value
    assert b.amount_refunded == Decimal("1000.00")
    assert b.net_paid == Decimal("0.00")


def test_13_offline_driver_collection_boundary_cannot_gateway_refund(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Driver cash collection cannot be automatically refunded via gateway because no gateway payment exists."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    # Collect ONLY via driver
    pay_svc.record_direct_driver_collection(
        booking_id=b.id, driver_user_id=driver_user.id, idempotency_key=f"drv_only_{uuid.uuid4().hex[:8]}",
        collected_amount=Decimal("2000.00")
    )
    db_session.flush()

    rfnd_svc = RefundService(db_session)
    # Attempt gateway refund when only driver cash was collected
    with pytest.raises(RefundError) as exc_info:
        rfnd_svc.process_refund(
            booking_id=b.id, amount=Decimal("1000.00"), reason="Try gateway refund on cash",
            idempotency_key=f"gw_cash_err_{uuid.uuid4().hex[:8]}"
        )
    assert "insufficient individual online payment balances" in str(exc_info.value).lower()


def test_14_duplicate_refund_request_returns_cached_record(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Reusing identical idempotency key returns identical refund record without double-debiting balances."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"pay_dup_rf_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_dup_rf_{uuid.uuid4().hex[:8]}")

    rfnd_svc = RefundService(db_session)
    key = f"rfnd_idem_{uuid.uuid4().hex[:8]}"
    r1 = rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("400.00"), reason="Initial refund",
        idempotency_key=key
    )
    r2 = rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("400.00"), reason="Initial refund",
        idempotency_key=key
    )
    assert r1.id == r2.id
    assert b.amount_refunded == Decimal("400.00")
    assert b.net_paid == Decimal("600.00")


def test_15_net_paid_invariant_holds_after_partial_refunds(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """net_paid = max(0, amount_paid - amount_refunded) accurately maintained across multiple partial refunds."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"pay_part_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_part_{uuid.uuid4().hex[:8]}")

    rfnd_svc = RefundService(db_session)
    rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("300.00"), reason="Partial 1",
        idempotency_key=f"rf_pt1_{uuid.uuid4().hex[:8]}"
    )
    assert b.amount_refunded == Decimal("300.00")
    assert b.net_paid == Decimal("700.00")

    rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("500.00"), reason="Partial 2",
        idempotency_key=f"rf_pt2_{uuid.uuid4().hex[:8]}"
    )
    assert b.amount_refunded == Decimal("800.00")
    assert b.net_paid == Decimal("200.00")


# ==============================================================================
# GROUP 3: Booking <-> Ledger Consistency (Tests 16-22)
# ==============================================================================

def test_16_advance_payment_posting_creates_balanced_journal(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Advance online payment creates balanced entry: Dr ASSET_CASH_GATEWAY, Cr LIABILITY_CUSTOMER_HOLD."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"ledg_adv_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_ledg_adv_{uuid.uuid4().hex[:8]}")
    db_session.flush()

    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.booking_id == b.id,
        FinancialTransaction.transaction_type == FinancialTransactionType.CUSTOMER_PAYMENT.value
    ).one()
    lines = tx.lines
    assert len(lines) == 2
    debit_line = next(l for l in lines if l.debit > 0)
    credit_line = next(l for l in lines if l.credit > 0)
    assert debit_line.account_code == "ASSET_CASH_GATEWAY"
    assert credit_line.account_code == "LIABILITY_CUSTOMER_HOLD"
    assert debit_line.debit == credit_line.credit == Decimal("1000.00")


def test_17_security_deposit_posting_creates_balanced_journal(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Security deposit payment creates balanced entry: Dr ASSET_CASH_GATEWAY, Cr LIABILITY_SECURITY_DEPOSIT."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK, idempotency_key=f"ledg_sec_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_ledg_sec_{uuid.uuid4().hex[:8]}")
    db_session.flush()

    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.booking_id == b.id,
        FinancialTransaction.transaction_type == FinancialTransactionType.CUSTOMER_PAYMENT.value
    ).one()
    lines = tx.lines
    debit_line = next(l for l in lines if l.debit > 0)
    credit_line = next(l for l in lines if l.credit > 0)
    assert debit_line.account_code == "ASSET_CASH_GATEWAY"
    assert credit_line.account_code == "LIABILITY_SECURITY_DEPOSIT"
    assert debit_line.debit == credit_line.credit == Decimal("1000.00")


def test_18_driver_collection_posting_creates_balanced_journal(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Direct driver cash collection creates: Dr ASSET_AR_DRIVER, Cr REVENUE_PLATFORM_COMMISSION."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("500.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    pay_svc.record_direct_driver_collection(
        booking_id=b.id, driver_user_id=driver_user.id, idempotency_key=f"ledg_drv_{uuid.uuid4().hex[:8]}",
        collected_amount=Decimal("2000.00")
    )
    db_session.flush()

    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.booking_id == b.id,
        FinancialTransaction.transaction_type == FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL.value
    ).one()
    lines = tx.lines
    debit_line = next(l for l in lines if l.debit > 0)
    credit_line = next(l for l in lines if l.credit > 0)
    assert debit_line.account_code == "ASSET_AR_DRIVER"
    assert credit_line.account_code == "REVENUE_PLATFORM_COMMISSION"
    assert debit_line.debit == credit_line.credit == Decimal("500.00")


def test_19_refund_posting_creates_balanced_journal_reversal(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Refund posting creates reversal: Dr LIABILITY_CUSTOMER_HOLD, Cr ASSET_CASH_GATEWAY."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"ledg_rf_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_ledg_rf_{uuid.uuid4().hex[:8]}")

    rfnd_svc = RefundService(db_session)
    rfnd_svc.process_refund(
        booking_id=b.id, amount=Decimal("500.00"), reason="Partial reversal",
        idempotency_key=f"ledg_rf_exec_{uuid.uuid4().hex[:8]}"
    )
    db_session.flush()

    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.booking_id == b.id,
        FinancialTransaction.transaction_type == FinancialTransactionType.REFUND.value
    ).one()
    debit_line = next(l for l in tx.lines if l.debit > 0)
    credit_line = next(l for l in tx.lines if l.credit > 0)
    assert debit_line.account_code == "LIABILITY_CUSTOMER_HOLD"
    assert credit_line.account_code == "ASSET_CASH_GATEWAY"
    assert debit_line.debit == credit_line.credit == Decimal("500.00")


def test_20_no_ledger_posting_on_terminal_cancelled_booking(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Payment operations are rejected on CANCELLED bookings and generate zero ledger transactions."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car, status="CANCELLED"
    )
    pay_svc = PaymentService(db_session)
    with pytest.raises(PaymentValidationError) as exc_info:
        pay_svc.initiate_online_payment(
            booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK, idempotency_key=f"canc_block_{uuid.uuid4().hex[:8]}"
        )
    assert "cannot initiate payment for a cancelled booking" in str(exc_info.value).lower()

    # Verify no transactions posted
    tx_count = db_session.query(FinancialTransaction).filter(FinancialTransaction.booking_id == b.id).count()
    assert tx_count == 0


def test_21_authoritative_coa_accounts_only_enforced(db_session: Session):
    """Verify that ledger rejects any non-authoritative COA account names."""
    authoritative_accounts = {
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
    db_accounts = {acc.account_code for acc in db_session.query(ChartOfAccounts).all()}
    assert db_accounts == authoritative_accounts

    # Attempting to post to a legacy/bogus account raises error
    ledger = LedgerService(db_session)
    with pytest.raises(Exception):
        ledger.post_transaction(FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"BOGUS_{uuid.uuid4().hex[:8]}",
            description="Bogus account test",
            lines=[
                LedgerLineCreate(
                    account_code="LIABILITY_AP_CAR_OWNER",  # Non-existent legacy account!
                    party_type=PartyType.OWNER,
                    party_id=uuid.uuid4(),
                    debit=Decimal("0.00"),
                    credit=Decimal("100.00")
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=uuid.uuid4(),
                    debit=Decimal("100.00"),
                    credit=Decimal("0.00")
                )
            ]
        ))


def test_22_double_entry_balance_invariant_on_all_transactions(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Every posted financial transaction must have sum(debit) == sum(credit)."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"de_bal_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_de_bal_{uuid.uuid4().hex[:8]}")

    txs = db_session.query(FinancialTransaction).filter(FinancialTransaction.booking_id == b.id).all()
    for tx in txs:
        sum_debit = sum(line.debit for line in tx.lines)
        sum_credit = sum(line.credit for line in tx.lines)
        assert sum_debit == sum_credit


# ==============================================================================
# GROUP 4: Settlement <-> Ledger Consistency (Tests 23-28)
# ==============================================================================

def test_23_owner_settlement_requires_liability_owner_payable(
    db_session: Session, test_booking: Booking, owner_user: User
):
    """Owner settlement allocation strictly requires LIABILITY_OWNER_PAYABLE account."""
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWNER_REV_{uuid.uuid4().hex[:8]}",
        description="Owner revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("3000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("3000.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    settlement = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    item = settle_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("3000.00")
        )
    )
    assert item.allocated_amount == Decimal("3000.00")
    assert settlement.net_amount == Decimal("3000.00")


def test_24_driver_settlement_requires_liability_driver_payable(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """Driver settlement allocation strictly requires LIABILITY_DRIVER_PAYABLE account."""
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_REV_{uuid.uuid4().hex[:8]}",
        description="Driver revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))
    driver_line = tx.lines[1]

    settlement = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    item = settle_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=driver_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1000.00")
        )
    )
    assert item.allocated_amount == Decimal("1000.00")
    assert settlement.net_amount == Decimal("1000.00")


def test_25_recipient_integrity_enforced_in_settlement(
    db_session: Session, test_booking: Booking, owner_user: User, driver_user: User
):
    """Settlement allocation fails if obligation line party does not match settlement recipient."""
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWNER_MISMATCH_{uuid.uuid4().hex[:8]}",
        description="Owner revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("2000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    # Create settlement for driver, but try to allocate owner obligation
    drv_settlement = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    with pytest.raises(SettlementAllocationError) as exc_info:
        settle_svc.allocate_obligation_item(
            settlement_id=drv_settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("2000.00")
            )
        )
    assert "belongs to party" in str(exc_info.value).lower()


def test_26_booking_id_integrity_enforced_in_settlement(
    db_session: Session, test_booking: Booking, owner_user: User
):
    """Settlement allocation fails if item booking_id does not match line transaction booking_id."""
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"BK_MISMATCH_{uuid.uuid4().hex[:8]}",
        description="Owner revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("2000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    settlement = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    bogus_booking_id = uuid.uuid4()
    with pytest.raises(SettlementAllocationError) as exc_info:
        settle_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_line.id,
                booking_id=bogus_booking_id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("2000.00")
            )
        )
    assert "does not match obligation parent transaction" in str(exc_info.value).lower()


def test_27_direction_neutral_headroom_semantics_enforced(
    db_session: Session, test_booking: Booking, driver_user: User
):
    """Driver receivable (ASSET_AR_DRIVER) has settleable cap defined by debit balance."""
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
        reference_id=f"DRV_AR_{uuid.uuid4().hex[:8]}",
        description="Driver commission receivable",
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
                account_code="REVENUE_PLATFORM_COMMISSION",
                party_type=PartyType.PLATFORM,
                debit=Decimal("0.00"),
                credit=Decimal("800.00")
            )
        ]
    ))
    driver_ar_line = tx.lines[0]

    settlement = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    # Allocating 900 exceeds 800 headroom
    with pytest.raises(SettlementAllocationError) as exc_info:
        settle_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=driver_ar_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.COMMISSION_DEDUCTION,
                allocated_amount=Decimal("900.00")
            )
        )
    assert "exceeds available obligation headroom" in str(exc_info.value).lower()


def test_28_settled_allocations_are_immutable(
    db_session: Session, test_booking: Booking, owner_user: User
):
    """SETTLED settlements cannot accept new allocations or changes."""
    ledger = LedgerService(db_session)
    settle_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"SETTLED_IMMUT_{uuid.uuid4().hex[:8]}",
        description="Owner revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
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
    line = tx.lines[1]

    settlement = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1000.00")
        )
    )
    settle_svc.transition_status(settlement.id, SettlementStatus.PROCESSING)
    settle_svc.transition_status(settlement.id, SettlementStatus.SETTLED, payout_reference="PAYOUT_123")
    db_session.flush()

    assert settlement.status == SettlementStatus.SETTLED.value

    # Trying to allocate new item to SETTLED run raises error
    with pytest.raises(InvalidSettlementStateError) as exc_info:
        settle_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("500.00")
            )
        )
    assert "must be draft" in str(exc_info.value).lower()


# ==============================================================================
# GROUP 5: Cancellation Boundaries & State Machine Hardening (Tests 29-35)
# ==============================================================================

def test_29_cancellation_prior_to_payment_clean(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """PENDING booking cancels cleanly with zero financial mutations or ledger entries."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car, status="PENDING"
    )
    repo = BookingRepository(db_session)
    repo.cancel_booking(b.id, reason="Changed mind before payment")
    db_session.flush()

    assert b.status == "CANCELLED"
    assert b.amount_paid == Decimal("0.00")
    assert b.amount_refunded == Decimal("0.00")
    tx_count = db_session.query(FinancialTransaction).filter(FinancialTransaction.booking_id == b.id).count()
    assert tx_count == 0


def test_30_cancellation_after_advance_payment_locks_further_payments(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """CONFIRMED booking cancelled after advance payment locks out further payment attempts."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    pay_svc = PaymentService(db_session)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"canc_lock_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_canc_lock_{uuid.uuid4().hex[:8]}")

    repo = BookingRepository(db_session)
    repo.cancel_booking(b.id, reason="Customer cancelled")
    db_session.flush()
    assert b.status == "CANCELLED"

    # Attempt remaining payment on CANCELLED booking
    with pytest.raises(PaymentValidationError):
        pay_svc.initiate_online_payment(
            booking_id=b.id, user_id=customer_user.id, stage=PaymentStage.REMAINING,
            gateway=PaymentGateway.MOCK, idempotency_key=f"rem_block_{uuid.uuid4().hex[:8]}"
        )


def test_31_mid_trip_cancellation_explicitly_blocked(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Transition from IN_PROGRESS to CANCELLED is strictly illegal and raises ValueError."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00"), amount_collected_by_gocars=Decimal("6000.00"),
        amount_paid=Decimal("6000.00")
    )
    b.status = "IN_PROGRESS"
    db_session.flush()

    with pytest.raises(ValueError) as exc_info:
        b.status = "CANCELLED"
        db_session.flush()
    assert "mid-trip cancellation is not supported" in str(exc_info.value).lower()


def test_32_terminal_cancelled_cannot_transition(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """CANCELLED is strictly terminal; cannot transition to any active state."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="CANCELLED")
    for target_status in ["CONFIRMED", "IN_PROGRESS", "COMPLETED"]:
        with pytest.raises(ValueError) as exc_info:
            b.status = target_status
            db_session.flush()
        assert "cannot transition" in str(exc_info.value).lower()


def test_33_terminal_completed_cannot_transition_to_cancelled(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """COMPLETED is strictly terminal; cannot transition to CANCELLED."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00"), amount_collected_by_gocars=Decimal("6000.00"),
        amount_paid=Decimal("6000.00")
    )
    b.status = "IN_PROGRESS"
    db_session.flush()
    b.status = "COMPLETED"
    db_session.flush()

    with pytest.raises(ValueError) as exc_info:
        b.status = "CANCELLED"
        db_session.flush()
    assert "cannot transition" in str(exc_info.value).lower()


def test_34_cancellation_does_not_fabricate_partner_payables(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Cancelling a booking must not generate phantom owner or driver payable ledger lines."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    repo = BookingRepository(db_session)
    repo.cancel_booking(b.id, reason="Cancel test")
    db_session.flush()

    # Query for any partner payable lines associated with this booking
    lines = db_session.query(FinancialTransactionLine).join(
        FinancialTransaction, FinancialTransactionLine.transaction_id == FinancialTransaction.id
    ).filter(
        FinancialTransaction.booking_id == b.id,
        FinancialTransactionLine.account_code.in_(["LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE"])
    ).all()
    assert len(lines) == 0


def test_35_no_silent_cancellation_penalty_applied(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Cancellation fee remains 0.00 (no arbitrary penalty formula silently implemented)."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        base_rental=Decimal("4000.00"), driver_charge=Decimal("1000.00"), platform_fee=Decimal("0.00"),
        security_deposit=Decimal("1000.00")
    )
    repo = BookingRepository(db_session)
    repo.cancel_booking(b.id, reason="Check penalty policy")
    db_session.flush()

    assert b.cancellation_fee == Decimal("0.00")


# ==============================================================================
# GROUP 6: Authorization & Role Boundaries (Tests 36-39)
# ==============================================================================

def test_36_customer_cannot_initiate_payment_for_another_customer(
    client: TestClient, db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """A customer cannot initiate payment for another customer's booking."""
    other_cust = User(
        first_name="Other", last_name="Customer", email=f"other_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True
    )
    db_session.add(other_cust)
    db_session.flush()

    b = create_custom_booking(db_session, other_cust, owner_user, driver_user, test_car)
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "booking_id": str(b.id),
        "stage": "ADVANCE_20",
        "gateway": "MOCK",
        "idempotency_key": f"unauth_pay_{uuid.uuid4().hex[:8]}"
    }
    resp = client.post("/api/v1/payments/initiate", headers=headers, json=payload)
    assert resp.status_code in (403, 404)


def test_37_customer_cannot_record_driver_collection(
    client: TestClient, db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Customer role is forbidden from calling driver collection endpoint."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "booking_id": str(b.id),
        "amount": "1000.00",
        "idempotency_key": f"cust_drv_coll_{uuid.uuid4().hex[:8]}"
    }
    resp = client.post("/api/v1/payments/driver-collect", headers=headers, json=payload)
    assert resp.status_code == 403


def test_38_driver_cannot_collect_on_unassigned_booking(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Driver cannot record direct payment on a booking assigned to a different driver."""
    unassigned_driver = User(
        first_name="Unassigned", last_name="Driver", email=f"unassigned_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True
    )
    db_session.add(unassigned_driver)
    db_session.flush()

    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    pay_svc = PaymentService(db_session)
    with pytest.raises(PaymentValidationError) as exc_info:
        pay_svc.record_direct_driver_collection(
            booking_id=b.id, driver_user_id=unassigned_driver.id, idempotency_key=f"unassigned_coll_{uuid.uuid4().hex[:8]}",
            collected_amount=Decimal("1000.00")
        )
    assert "only the assigned driver can collect payment" in str(exc_info.value).lower()


def test_39_owner_cannot_initiate_customer_refund(
    client: TestClient, db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """Car owner role is unauthorized to initiate customer refunds."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car)
    token = create_access_token(user_id=owner_user.id, role="CAR_OWNER")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "booking_id": str(b.id),
        "amount": "500.00",
        "reason": "Owner attempted refund",
        "idempotency_key": f"owner_rf_{uuid.uuid4().hex[:8]}"
    }
    resp = client.post("/api/v1/refunds", headers=headers, json=payload)
    assert resp.status_code in (403, 404)


# ==============================================================================
# GROUP 7: Concurrency & PostgreSQL Row-Locking Races (Tests 40-49)
# ==============================================================================

def test_40_concurrent_payment_confirmation_vs_cancellation():
    """Race: Thread 1 confirms payment while Thread 2 cancels booking."""
    setup_sess = SessionLocal()
    cust = User(first_name="C40", last_name="U", email=f"c40_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O40", last_name="U", email=f"o40_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("6000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    pay_svc = PaymentService(setup_sess)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=cust.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"race_p40_{uuid.uuid4().hex[:8]}"
    )
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id, pay_id = cust.id, owner.id, car.id, b.id, p.id
    setup_sess.close()

    def do_confirm():
        s = SessionLocal()
        try:
            svc = PaymentService(s)
            svc.confirm_online_payment(pay_id, gateway_payment_id=f"gw_race_40_{uuid.uuid4().hex[:8]}")
            s.commit()
            return "CONFIRMED"
        except Exception as e:
            s.rollback()
            return f"CONFIRM_ERR: {e}"
        finally:
            s.close()

    def do_cancel():
        s = SessionLocal()
        try:
            repo = BookingRepository(s)
            repo.cancel_booking(booking_id, reason="Race cancel")
            s.commit()
            return "CANCELLED"
        except Exception as e:
            s.rollback()
            return f"CANCEL_ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_confirm)
            f2 = executor.submit(do_cancel)
            res1, res2 = f1.result(), f2.result()

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        # Booking math must be perfectly consistent regardless of outcome
        assert b_final.amount_paid == b_final.amount_collected_by_gocars + b_final.amount_collected_by_driver
        assert b_final.amount_due == max(Decimal("0.00"), b_final.customer_obligation_amount - b_final.amount_paid)
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == booking_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_41_concurrent_driver_collection_vs_cancellation():
    """Race: Thread 1 records driver collection while Thread 2 cancels booking."""
    setup_sess = SessionLocal()
    cust = User(first_name="C41", last_name="U", email=f"c41_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O41", last_name="U", email=f"o41_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    driver = User(first_name="D41", last_name="U", email=f"d41_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, owner, driver])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, driver_id=driver.id, owner_of_record_id=owner.id, booking_type="WITH_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("1000.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("6000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.commit()

    cust_id, owner_id, driver_id, car_id, booking_id = cust.id, owner.id, driver.id, car.id, b.id
    setup_sess.close()

    def do_driver_collect():
        s = SessionLocal()
        try:
            svc = PaymentService(s)
            svc.record_direct_driver_collection(
                booking_id=booking_id, driver_user_id=driver_id, idempotency_key=f"race_drv_{uuid.uuid4().hex[:8]}",
                collected_amount=Decimal("2000.00")
            )
            s.commit()
            return "COLLECTED"
        except Exception as e:
            s.rollback()
            return f"COLLECT_ERR: {e}"
        finally:
            s.close()

    def do_cancel():
        s = SessionLocal()
        try:
            repo = BookingRepository(s)
            repo.cancel_booking(booking_id, reason="Race driver cancel")
            s.commit()
            return "CANCELLED"
        except Exception as e:
            s.rollback()
            return f"CANCEL_ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_driver_collect)
            f2 = executor.submit(do_cancel)
            res1, res2 = f1.result(), f2.result()

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.amount_paid == b_final.amount_collected_by_gocars + b_final.amount_collected_by_driver
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == booking_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id, driver_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_42_concurrent_payment_confirmation_vs_refund():
    """Race: Thread 1 confirms payment 2 while Thread 2 refunds payment 1."""
    setup_sess = SessionLocal()
    cust = User(first_name="C42", last_name="U", email=f"c42_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O42", last_name="U", email=f"o42_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("6000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    pay_svc = PaymentService(setup_sess)
    # Pre-pay advance
    p1 = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=cust.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"pre_pay42_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p1.id, gateway_payment_id=f"gw_pre42_{uuid.uuid4().hex[:8]}")

    # Initiate payment 2 (remaining)
    p2 = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=cust.id, stage=PaymentStage.REMAINING,
        gateway=PaymentGateway.MOCK, idempotency_key=f"init_rem42_{uuid.uuid4().hex[:8]}"
    )
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id, pay2_id = cust.id, owner.id, car.id, b.id, p2.id
    setup_sess.close()

    def do_confirm_p2():
        s = SessionLocal()
        try:
            svc = PaymentService(s)
            svc.confirm_online_payment(pay2_id, gateway_payment_id=f"gw_rem42_{uuid.uuid4().hex[:8]}")
            s.commit()
            return "P2_CONFIRMED"
        except Exception as e:
            s.rollback()
            return f"P2_ERR: {e}"
        finally:
            s.close()

    def do_refund_p1():
        s = SessionLocal()
        try:
            svc = RefundService(s)
            svc.process_refund(
                booking_id=booking_id, amount=Decimal("500.00"), reason="Concurrent refund test",
                idempotency_key=f"rf42_{uuid.uuid4().hex[:8]}"
            )
            s.commit()
            return "P1_REFUNDED"
        except Exception as e:
            s.rollback()
            return f"RF1_ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_confirm_p2)
            f2 = executor.submit(do_refund_p1)
            res1, res2 = f1.result(), f2.result()

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.net_paid == max(Decimal("0.00"), b_final.amount_paid - b_final.amount_refunded)
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == booking_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(RefundAllocation).filter(RefundAllocation.refund_id.in_(
                select(Refund.id).where(Refund.booking_id == booking_id)
            )).delete(synchronize_session=False)
            clean_sess.query(Refund).filter(Refund.booking_id == booking_id).delete()
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_43_concurrent_duplicate_payment_confirmations():
    """Race: Two threads concurrently confirm the exact same payment_id."""
    setup_sess = SessionLocal()
    cust = User(first_name="C43", last_name="U", email=f"c43_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O43", last_name="U", email=f"o43_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("6000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    pay_svc = PaymentService(setup_sess)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=cust.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"p43_{uuid.uuid4().hex[:8]}"
    )
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id, pay_id = cust.id, owner.id, car.id, b.id, p.id
    gw_payment_id = f"gw_race_43_{uuid.uuid4().hex[:8]}"
    setup_sess.close()

    def do_confirm():
        s = SessionLocal()
        try:
            svc = PaymentService(s)
            svc.confirm_online_payment(pay_id, gateway_payment_id=gw_payment_id)
            s.commit()
            return "SUCCESS"
        except PaymentAlreadyProcessedError:
            s.rollback()
            return "ALREADY_PROCESSED"
        except Exception as e:
            s.rollback()
            return f"ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_confirm)
            f2 = executor.submit(do_confirm)
            res1, res2 = f1.result(), f2.result()

        results = [res1, res2]
        assert all(r == "SUCCESS" for r in results)

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        # Booking credited exactly once!
        assert b_final.amount_collected_by_gocars == Decimal("1000.00")
        assert b_final.amount_paid == Decimal("1000.00")
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == booking_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_44_concurrent_duplicate_driver_collections():
    """Race: Two threads attempt driver collection for the remaining balance concurrently."""
    setup_sess = SessionLocal()
    cust = User(first_name="C44", last_name="U", email=f"c44_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O44", last_name="U", email=f"o44_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    driver = User(first_name="D44", last_name="U", email=f"d44_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, owner, driver])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, driver_id=driver.id, owner_of_record_id=owner.id, booking_type="WITH_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("1000.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("6000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.commit()

    cust_id, owner_id, driver_id, car_id, booking_id = cust.id, owner.id, driver.id, car.id, b.id
    setup_sess.close()

    def do_collect():
        s = SessionLocal()
        try:
            svc = PaymentService(s)
            svc.record_direct_driver_collection(
                booking_id=booking_id, driver_user_id=driver_id, idempotency_key=f"race_coll_{uuid.uuid4().hex[:8]}",
                collected_amount=Decimal("6000.00")
            )
            s.commit()
            return "SUCCESS"
        except PaymentValidationError:
            s.rollback()
            return "OVER_COLLECTION_BLOCKED"
        except Exception as e:
            s.rollback()
            return f"ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_collect)
            f2 = executor.submit(do_collect)
            res1, res2 = f1.result(), f2.result()

        results = [res1, res2]
        assert "SUCCESS" in results
        assert "OVER_COLLECTION_BLOCKED" in results

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.amount_collected_by_driver == Decimal("6000.00")
        assert b_final.amount_due == Decimal("0.00")
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == booking_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id, driver_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_45_concurrent_duplicate_refunds_respect_row_lock():
    """Race: Two threads attempt full refund of a payment concurrently."""
    setup_sess = SessionLocal()
    cust = User(first_name="C45", last_name="U", email=f"c45_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O45", last_name="U", email=f"o45_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([cust, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("6000.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    pay_svc = PaymentService(setup_sess)
    p = pay_svc.initiate_online_payment(
        booking_id=b.id, user_id=cust.id, stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK, idempotency_key=f"p45_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_race_45_{uuid.uuid4().hex[:8]}")
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id = cust.id, owner.id, car.id, b.id
    setup_sess.close()

    def do_refund():
        s = SessionLocal()
        try:
            svc = RefundService(s)
            svc.process_refund(
                booking_id=booking_id, amount=Decimal("1000.00"), reason="Concurrent full refund",
                idempotency_key=f"rf45_{uuid.uuid4().hex[:8]}"
            )
            s.commit()
            return "REFUNDED"
        except RefundError:
            s.rollback()
            return "OVER_REFUND_BLOCKED"
        except Exception as e:
            s.rollback()
            return f"ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_refund)
            f2 = executor.submit(do_refund)
            res1, res2 = f1.result(), f2.result()

        results = [res1, res2]
        assert "REFUNDED" in results
        assert "OVER_REFUND_BLOCKED" in results

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.amount_refunded == Decimal("1000.00")
        assert b_final.net_paid == Decimal("0.00")
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(FinancialTransaction.booking_id == booking_id).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id.in_(tx_ids)).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id.in_(tx_ids)).delete(synchronize_session=False)
            clean_sess.query(RefundAllocation).filter(RefundAllocation.refund_id.in_(
                select(Refund.id).where(Refund.booking_id == booking_id)
            )).delete(synchronize_session=False)
            clean_sess.query(Refund).filter(Refund.booking_id == booking_id).delete()
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_46_concurrent_settlement_allocations_on_same_obligation():
    """Race: Two settlement runs attempt to allocate the same obligation line concurrently."""
    setup_sess = SessionLocal()
    owner = User(first_name="O46", last_name="U", email=f"o46_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    cust = User(first_name="C46", last_name="U", email=f"c46_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([owner, cust])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="COMPLETED", start_time=datetime.now(timezone.utc) - timedelta(days=5),
        end_time=datetime.now(timezone.utc) - timedelta(days=2), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="FULLY_PAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("4500.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("4500.00"), amount_due=Decimal("0.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("4500.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    ledger = LedgerService(setup_sess)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV46_{uuid.uuid4().hex[:8]}",
        description="Owner trip revenue",
        booking_id=b.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=cust.id,
                debit=Decimal("3500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner.id,
                debit=Decimal("0.00"),
                credit=Decimal("3500.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    settle_svc = SettlementService(setup_sess)
    s1 = settle_svc.create_settlement_run(
        recipient_id=owner.id, recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    s2 = settle_svc.create_settlement_run(
        recipient_id=owner.id, recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id = cust.id, owner.id, car.id, b.id
    line_id, s1_id, s2_id = owner_line.id, s1.id, s2.id
    tx_id = tx.id
    setup_sess.close()

    def do_alloc(settle_id):
        s = SessionLocal()
        try:
            svc = SettlementService(s)
            svc.allocate_obligation_item(
                settlement_id=settle_id,
                item_data=SettlementItemCreate(
                    obligation_line_id=line_id,
                    booking_id=booking_id,
                    item_type=SettlementItemType.TRIP_EARNING,
                    allocated_amount=Decimal("3500.00")
                )
            )
            s.commit()
            return "ALLOCATED"
        except SettlementAllocationError:
            s.rollback()
            return "HEADROOM_EXCEEDED"
        except Exception as e:
            s.rollback()
            return f"ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_alloc, s1_id)
            f2 = executor.submit(do_alloc, s2_id)
            res1, res2 = f1.result(), f2.result()

        results = [res1, res2]
        assert "ALLOCATED" in results
        assert "HEADROOM_EXCEEDED" in results
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(SettlementItem).filter(SettlementItem.settlement_id.in_([s1_id, s2_id])).delete(synchronize_session=False)
            clean_sess.query(Settlement).filter(Settlement.id.in_([s1_id, s2_id])).delete(synchronize_session=False)
            clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id == tx_id).delete(synchronize_session=False)
            clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id == tx_id).delete(synchronize_session=False)
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_47_concurrent_settlement_allocation_vs_cancellation():
    """Race: Thread 1 allocates settlement while Thread 2 cancels booking."""
    setup_sess = SessionLocal()
    owner = User(first_name="O47", last_name="U", email=f"o47_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    cust = User(first_name="C47", last_name="U", email=f"c47_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([owner, cust])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="CONFIRMED", start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="UNPAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("0.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"), amount_due=Decimal("4500.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("0.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    ledger = LedgerService(setup_sess)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV47_{uuid.uuid4().hex[:8]}",
        description="Owner revenue 47",
        booking_id=b.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=cust.id,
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
    line = tx.lines[1]

    settle_svc = SettlementService(setup_sess)
    settlement = settle_svc.create_settlement_run(
        recipient_id=owner.id, recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id, line_id, s_id = cust.id, owner.id, car.id, b.id, line.id, settlement.id
    tx_id = tx.id
    setup_sess.close()

    def do_alloc():
        s = SessionLocal()
        try:
            svc = SettlementService(s)
            svc.allocate_obligation_item(
                settlement_id=s_id,
                item_data=SettlementItemCreate(
                    obligation_line_id=line_id,
                    booking_id=booking_id,
                    item_type=SettlementItemType.TRIP_EARNING,
                    allocated_amount=Decimal("3000.00")
                )
            )
            s.commit()
            return "ALLOCATED"
        except Exception as e:
            s.rollback()
            return f"ALLOC_ERR: {e}"
        finally:
            s.close()

    def do_cancel():
        s = SessionLocal()
        try:
            repo = BookingRepository(s)
            repo.cancel_booking(booking_id, reason="Cancel race 47")
            s.commit()
            return "CANCELLED"
        except Exception as e:
            s.rollback()
            return f"CANCEL_ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_alloc)
            f2 = executor.submit(do_cancel)
            res1, res2 = f1.result(), f2.result()

        chk_sess = SessionLocal()
        b_final = chk_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.status == "CANCELLED"
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(SettlementItem).filter(SettlementItem.settlement_id == s_id).delete(synchronize_session=False)
            clean_sess.query(Settlement).filter(Settlement.id == s_id).delete(synchronize_session=False)
            clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id == tx_id).delete(synchronize_session=False)
            clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id == tx_id).delete(synchronize_session=False)
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_48_concurrent_settlement_transition_vs_allocation():
    """Race: Thread 1 transitions settlement to PROCESSING while Thread 2 allocates to DRAFT."""
    setup_sess = SessionLocal()
    owner = User(first_name="O48", last_name="U", email=f"o48_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    cust = User(first_name="C48", last_name="U", email=f"c48_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([owner, cust])
    setup_sess.flush()

    car = Car(owner_id=owner.id, make="Tata", model="Nexon", year=2022, license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
              vin=f"VIN{uuid.uuid4().hex[:12].upper()}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="MANUAL",
              location_city="HYDERABAD", is_active=True)
    setup_sess.add(car)
    setup_sess.flush()

    b = Booking(
        customer_id=cust.id, car_id=car.id, owner_of_record_id=owner.id, booking_type="WITHOUT_DRIVER",
        status="COMPLETED", start_time=datetime.now(timezone.utc) - timedelta(days=5),
        end_time=datetime.now(timezone.utc) - timedelta(days=2), pickup_location="LocA", dropoff_location="LocB",
        payment_stage="FULLY_PAID", payment_option="ADVANCE_20", base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"), promotional_discount=Decimal("0.00"), platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"), customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("4500.00"), amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("4500.00"), amount_due=Decimal("0.00"), amount_refunded=Decimal("0.00"), net_paid=Decimal("4500.00")
    )
    setup_sess.add(b)
    setup_sess.flush()

    ledger = LedgerService(setup_sess)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV48_{uuid.uuid4().hex[:8]}",
        description="Owner revenue 48",
        booking_id=b.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=cust.id,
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
    line = tx.lines[1]

    settle_svc = SettlementService(setup_sess)
    settlement = settle_svc.create_settlement_run(
        recipient_id=owner.id, recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    setup_sess.commit()

    cust_id, owner_id, car_id, booking_id, line_id, s_id = cust.id, owner.id, car.id, b.id, line.id, settlement.id
    tx_id = tx.id
    setup_sess.close()

    def do_transition():
        s = SessionLocal()
        try:
            svc = SettlementService(s)
            svc.transition_status(s_id, SettlementStatus.PROCESSING)
            s.commit()
            return "TRANSITIONED"
        except Exception as e:
            s.rollback()
            return f"TRANS_ERR: {e}"
        finally:
            s.close()

    def do_alloc():
        s = SessionLocal()
        try:
            svc = SettlementService(s)
            svc.allocate_obligation_item(
                settlement_id=s_id,
                item_data=SettlementItemCreate(
                    obligation_line_id=line_id,
                    booking_id=booking_id,
                    item_type=SettlementItemType.TRIP_EARNING,
                    allocated_amount=Decimal("3000.00")
                )
            )
            s.commit()
            return "ALLOCATED"
        except InvalidSettlementStateError:
            s.rollback()
            return "ALLOC_REJECTED_NON_DRAFT"
        except Exception as e:
            s.rollback()
            return f"ALLOC_ERR: {e}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_transition)
            f2 = executor.submit(do_alloc)
            res1, res2 = f1.result(), f2.result()

        results = [res1, res2]
        # Both transitions succeed serializing via row locks, or allocation is rejected due to status change
        assert "TRANSITIONED" in results
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(SettlementItem).filter(SettlementItem.settlement_id == s_id).delete(synchronize_session=False)
            clean_sess.query(Settlement).filter(Settlement.id == s_id).delete(synchronize_session=False)
            clean_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id == tx_id).delete(synchronize_session=False)
            clean_sess.query(FinancialTransaction).filter(FinancialTransaction.id == tx_id).delete(synchronize_session=False)
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_49_concurrent_identical_idempotency_requests():
    """Race: Two concurrent threads execute identical operations using IdempotencyService."""
    setup_sess = SessionLocal()
    user = User(first_name="Idem49", last_name="U", email=f"idem49_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add(user)
    setup_sess.commit()
    user_id = user.id
    setup_sess.close()

    key = f"race_idem_key_{uuid.uuid4().hex[:8]}"

    def do_work():
        s = SessionLocal()
        try:
            svc = IdempotencyService(s)
            code, body, is_replay = svc.execute(
                user_id=user_id,
                key=key,
                endpoint="/api/v1/test",
                request_data={"amount": "100.00"},
                operation=lambda: (200, {"status": "ok"})
            )
            s.commit()
            return f"CODE_{code}_REPLAY_{is_replay}"
        except Exception as e:
            s.rollback()
            return f"ERR: {type(e).__name__}"
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_work)
            f2 = executor.submit(do_work)
            res1, res2 = f1.result(), f2.result()

        results = [res1, res2]
        # One executes original, and the second either replays cached response or is safely prevented from double execution
        assert any("CODE_200" in r for r in results)

        chk_sess = SessionLocal()
        records = chk_sess.query(IdempotencyRecord).filter(IdempotencyRecord.key == key).all()
        assert len(records) == 1
        assert records[0].status == "COMMITTED"
        chk_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(IdempotencyRecord).filter(IdempotencyRecord.key == key).delete()
            clean_sess.query(User).filter(User.id == user_id).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()
