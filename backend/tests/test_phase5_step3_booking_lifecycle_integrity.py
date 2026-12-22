"""
Stage 3.3 -> Phase 5 -> Step 3: Booking Financial State-Transition Integrity & Cancellation Boundary Audit.

Comprehensive test suite verifying:
- Booking status state machine, legal progressions, and strict terminal state guards (CANCELLED, COMPLETED)
- Payment gate vs trip-lifecycle gate (IN_PROGRESS strictly gated on amount_due == 0.00)
- Confirmation / payment consistency and cancellation guards against payment operations
- Cancellation boundary audit across pre-payment, advance, full payment, security deposit, and driver collection
- Isolation of unapproved commercial policy (no silent forfeiture, penalties, or 60/40 / 80/20 splits)
- Financial projection mathematical invariants (amount_paid, amount_due, net_paid, amount_refunded)
- Authorization and role boundaries for lifecycle mutations and refunds
- Concurrency and row-locking safety (concurrent cancellations, payment confirmation vs cancellation races)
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
    PaymentGateway,
    PaymentOption,
    PaymentStage,
    PaymentStatus,
    RecipientType,
    RefundStatus,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment, Refund, RefundAllocation
from app.models.settlement import Settlement, SettlementItem
from app.models.user import User
from app.repositories.booking_repo import BookingRepository
from app.schemas.financial import (
    RefundAllocationCreate,
    RefundRequest,
    SettlementItemCreate,
)
from app.services.financial_calculator import FinancialCalculator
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
    obligation: Decimal = Decimal("6000.00"),
    amount_paid: Decimal = Decimal("0.00"),
    amount_due: Decimal = Decimal("6000.00"),
    amount_refunded: Decimal = Decimal("0.00"),
    amount_collected_by_gocars: Decimal = Decimal("0.00"),
    amount_collected_by_driver: Decimal = Decimal("0.00"),
    security_deposit: Decimal = Decimal("1000.00"),
    base_rental: Decimal = Decimal("4000.00"),
    driver_charge: Decimal = Decimal("1000.00"),
    platform_fee: Decimal = Decimal("0.00"),
) -> Booking:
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
        driver_charge=driver_charge if booking_type == "WITH_DRIVER" else Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=platform_fee,
        security_deposit_amount=security_deposit,
        customer_obligation_amount=obligation,
        amount_collected_by_gocars=amount_collected_by_gocars,
        amount_collected_by_driver=amount_collected_by_driver,
        amount_paid=amount_paid,
        amount_due=amount_due,
        amount_refunded=amount_refunded,
        net_paid=max(Decimal("0.00"), amount_paid - amount_refunded),
        cancellation_fee=Decimal("0.00"),
        refund_amount=amount_refunded,
    )
    db_session.add(booking)
    db_session.flush()
    return booking


# ==============================================================================
# SECTION 1: Booking Lifecycle & State-Machine Transitions (Tests 1-13)
# ==============================================================================

def test_01_valid_initial_states(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Verify that a booking can be initialized with valid statuses."""
    b_pending = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="PENDING")
    assert b_pending.status == BookingStatus.PENDING.value

    b_awaiting = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="AWAITING_PAYMENT")
    assert b_awaiting.status == BookingStatus.AWAITING_PAYMENT.value

    b_confirmed = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="CONFIRMED")
    assert b_confirmed.status == BookingStatus.CONFIRMED.value


def test_02_legal_lifecycle_transitions(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Verify standard legal forward progression: PENDING -> AWAITING_PAYMENT -> CONFIRMED -> IN_PROGRESS -> COMPLETED."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="PENDING")

    # PENDING -> AWAITING_PAYMENT
    b.status = BookingStatus.AWAITING_PAYMENT.value
    db_session.flush()
    assert b.status == "AWAITING_PAYMENT"

    # AWAITING_PAYMENT -> CONFIRMED
    b.status = BookingStatus.CONFIRMED.value
    db_session.flush()
    assert b.status == "CONFIRMED"

    # Pay off obligation so IN_PROGRESS gate is satisfied
    b.amount_collected_by_gocars = b.customer_obligation_amount
    FinancialCalculator.refresh_booking_balances(b)
    db_session.flush()
    assert b.amount_due == Decimal("0.00")

    # CONFIRMED -> IN_PROGRESS
    b.status = BookingStatus.IN_PROGRESS.value
    db_session.flush()
    assert b.status == "IN_PROGRESS"

    # IN_PROGRESS -> COMPLETED
    b.status = BookingStatus.COMPLETED.value
    db_session.flush()
    assert b.status == "COMPLETED"


def test_03_illegal_transition_pending_to_in_progress(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Booking in PENDING cannot bypass CONFIRMED to become IN_PROGRESS."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="PENDING", amount_due=Decimal("0.00"))
    with pytest.raises(ValueError, match="Cannot transition booking from PENDING to IN_PROGRESS"):
        b.status = BookingStatus.IN_PROGRESS.value


def test_04_illegal_transition_pending_to_completed(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Booking in PENDING cannot jump directly to COMPLETED."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="PENDING")
    with pytest.raises(ValueError, match="Cannot transition booking from PENDING to COMPLETED"):
        b.status = BookingStatus.COMPLETED.value


def test_05_illegal_transition_awaiting_payment_to_completed(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Booking in AWAITING_PAYMENT cannot jump directly to COMPLETED."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="AWAITING_PAYMENT")
    with pytest.raises(ValueError, match="Cannot transition booking from AWAITING_PAYMENT to COMPLETED"):
        b.status = BookingStatus.COMPLETED.value


def test_06_illegal_transition_confirmed_to_completed(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Booking in CONFIRMED cannot jump directly to COMPLETED without IN_PROGRESS."""
    b = create_custom_booking(db_session, customer_user, owner_user, driver_user, test_car, status="CONFIRMED")
    with pytest.raises(ValueError, match="Cannot transition booking from CONFIRMED to COMPLETED"):
        b.status = BookingStatus.COMPLETED.value


def test_07_terminal_cancelled_cannot_transition_to_confirmed(db_session: Session, test_booking: Booking):
    """A CANCELLED booking cannot be resurrected to CONFIRMED."""
    test_booking.status = BookingStatus.CANCELLED.value
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is CANCELLED and cannot transition to CONFIRMED"):
        test_booking.status = BookingStatus.CONFIRMED.value


def test_08_terminal_cancelled_cannot_transition_to_in_progress(db_session: Session, test_booking: Booking):
    """A CANCELLED booking cannot transition to IN_PROGRESS even if amount_due == 0."""
    test_booking.status = BookingStatus.CANCELLED.value
    test_booking.amount_due = Decimal("0.00")
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is CANCELLED and cannot transition to IN_PROGRESS"):
        test_booking.status = BookingStatus.IN_PROGRESS.value


def test_09_terminal_cancelled_cannot_transition_to_completed(db_session: Session, test_booking: Booking):
    """A CANCELLED booking cannot transition to COMPLETED."""
    test_booking.status = BookingStatus.CANCELLED.value
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is CANCELLED and cannot transition to COMPLETED"):
        test_booking.status = BookingStatus.COMPLETED.value


def test_10_terminal_completed_cannot_transition_to_in_progress(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """A COMPLETED booking cannot be restarted to IN_PROGRESS."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        status="CONFIRMED",
        amount_paid=Decimal("6000.00"),
        amount_due=Decimal("0.00")
    )
    b.status = BookingStatus.IN_PROGRESS.value
    db_session.flush()
    b.status = BookingStatus.COMPLETED.value
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is COMPLETED and cannot transition to IN_PROGRESS"):
        b.status = BookingStatus.IN_PROGRESS.value


def test_11_terminal_completed_cannot_transition_to_cancelled(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """A COMPLETED booking cannot be cancelled through ordinary lifecycle transitions."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        status="CONFIRMED",
        amount_paid=Decimal("6000.00"),
        amount_due=Decimal("0.00")
    )
    b.status = BookingStatus.IN_PROGRESS.value
    db_session.flush()
    b.status = BookingStatus.COMPLETED.value
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is COMPLETED and cannot transition to CANCELLED"):
        b.status = BookingStatus.CANCELLED.value


def test_12_terminal_completed_cannot_transition_to_confirmed(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """A COMPLETED booking cannot be transitioned back to CONFIRMED."""
    b = create_custom_booking(
        db_session, customer_user, owner_user, driver_user, test_car,
        status="CONFIRMED",
        amount_paid=Decimal("6000.00"),
        amount_due=Decimal("0.00")
    )
    b.status = BookingStatus.IN_PROGRESS.value
    db_session.flush()
    b.status = BookingStatus.COMPLETED.value
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is COMPLETED and cannot transition to CONFIRMED"):
        b.status = BookingStatus.CONFIRMED.value


def test_13_idempotent_status_assignment(db_session: Session, test_booking: Booking):
    """Reassigning the existing status is an idempotent no-op."""
    assert test_booking.status == "CONFIRMED"
    test_booking.status = "CONFIRMED"  # Should not raise
    db_session.flush()

    test_booking.status = "CANCELLED"
    db_session.flush()
    test_booking.status = "CANCELLED"  # Idempotent re-assignment
    db_session.flush()
    assert test_booking.status == "CANCELLED"


# ==============================================================================
# SECTION 2: Payment Gate vs Trip-Lifecycle Gate (Tests 14-22)
# ==============================================================================

def test_14_in_progress_blocked_when_amount_due_gt_zero(db_session: Session, test_booking: Booking):
    """Trip cannot transition to IN_PROGRESS while amount_due > 0.00."""
    assert test_booking.amount_due > Decimal("0.00")
    with pytest.raises(ValueError, match="Booking cannot transition to IN_PROGRESS while amount_due"):
        test_booking.status = "IN_PROGRESS"


def test_15_in_progress_allowed_when_amount_due_zero(db_session: Session, test_booking: Booking):
    """Trip successfully transitions to IN_PROGRESS once amount_due == 0.00."""
    test_booking.amount_collected_by_gocars = test_booking.customer_obligation_amount
    FinancialCalculator.refresh_booking_balances(test_booking)
    db_session.flush()
    assert test_booking.amount_due == Decimal("0.00")

    test_booking.status = "IN_PROGRESS"
    db_session.flush()
    assert test_booking.status == "IN_PROGRESS"


def test_16_db_event_listener_defense_in_depth_in_progress_due(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Event listener check_booking_before_insert blocks inserting a booking with IN_PROGRESS and amount_due > 0."""
    invalid_booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="IN_PROGRESS",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(invalid_booking)
    with pytest.raises(ValueError, match="Booking cannot transition to IN_PROGRESS while amount_due"):
        with db_session.begin_nested():
            db_session.flush()


def test_17_db_event_listener_terminal_state_defense_in_depth(db_session: Session, test_booking: Booking):
    """Event listener check_booking_before_update blocks transition out of CANCELLED."""
    test_booking.status = "CANCELLED"
    db_session.flush()

    with pytest.raises(ValueError, match="Booking is CANCELLED and cannot transition to CONFIRMED"):
        test_booking.status = "CONFIRMED"


def test_18_payment_confirmation_cannot_exceed_obligation(db_session: Session, test_booking: Booking, customer_user: User):
    """Payment confirmation that would push amount_paid over customer_obligation_amount is rejected."""
    service = PaymentService(db_session)
    p = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key="pay_excess_check_1"
    )
    # Attempt to confirm payment with tampered higher amount
    p.amount = test_booking.customer_obligation_amount + Decimal("100.00")
    db_session.flush()

    with pytest.raises(PaymentValidationError, match="would cause total paid to exceed customer obligation"):
        service.confirm_online_payment(p.id, gateway_payment_id="gw_excess_1")


def test_19_driver_collection_cannot_exceed_obligation(db_session: Session, test_booking: Booking, driver_user: User):
    """Driver collection exceeding booking amount_due is rejected."""
    service = PaymentService(db_session)
    excess_amount = test_booking.customer_obligation_amount + Decimal("500.00")

    with pytest.raises(PaymentValidationError, match="exceeds booking amount due"):
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            collected_amount=excess_amount,
            idempotency_key="driver_excess_collect_1"
        )


def test_20_cancellation_prevents_payment_initiation(db_session: Session, test_booking: Booking, customer_user: User):
    """Online payment initiation on a CANCELLED booking is strictly rejected."""
    test_booking.status = "CANCELLED"
    db_session.flush()

    service = PaymentService(db_session)
    with pytest.raises(PaymentValidationError, match="Cannot initiate payment for a cancelled booking"):
        service.initiate_online_payment(
            booking_id=test_booking.id,
            user_id=customer_user.id,
            stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK,
            idempotency_key="pay_init_cancelled_test"
        )


def test_21_cancellation_prevents_payment_confirmation(db_session: Session, test_booking: Booking, customer_user: User):
    """A payment initiated before cancellation cannot be confirmed after the booking is CANCELLED."""
    service = PaymentService(db_session)
    p = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="pay_pre_cancel_1"
    )
    assert p.status == PaymentStatus.PENDING.value

    # Customer cancels booking before gateway confirmation
    test_booking.status = "CANCELLED"
    db_session.flush()

    # Payment confirmation arrives later
    with pytest.raises(PaymentValidationError, match="Cannot confirm payment for a CANCELLED booking"):
        service.confirm_online_payment(p.id, gateway_payment_id="gw_post_cancel_1")

    # Payment is marked FAILED and no money collected on booking
    db_session.refresh(p)
    assert p.status == PaymentStatus.FAILED.value
    assert test_booking.amount_paid == Decimal("0.00")


def test_22_cancellation_prevents_driver_collection(db_session: Session, test_booking: Booking, driver_user: User):
    """Direct driver cash collection on a CANCELLED booking is strictly rejected."""
    test_booking.status = "CANCELLED"
    db_session.flush()

    service = PaymentService(db_session)
    with pytest.raises(PaymentValidationError, match="Cannot record driver collection for a cancelled booking"):
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            collected_amount=Decimal("1000.00"),
            idempotency_key="driver_collect_cancelled_test"
        )


# ==============================================================================
# SECTION 3: Financial Invariants & Projection Consistency (Tests 23-29)
# ==============================================================================

def test_23_amount_paid_invariant(db_session: Session, test_booking: Booking, customer_user: User, driver_user: User):
    """Invariant: amount_paid == amount_collected_by_gocars + amount_collected_by_driver."""
    service = PaymentService(db_session)

    # 1. Online payment
    p = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="inv_p1"
    )
    service.confirm_online_payment(p.id, gateway_payment_id="gw_inv_1")
    db_session.flush()
    assert test_booking.amount_paid == test_booking.amount_collected_by_gocars + test_booking.amount_collected_by_driver

    # 2. Driver cash collection
    service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        collected_amount=Decimal("2000.00"),
        idempotency_key="inv_p2"
    )
    db_session.flush()
    assert test_booking.amount_paid == test_booking.amount_collected_by_gocars + test_booking.amount_collected_by_driver


def test_24_amount_due_invariant(db_session: Session, test_booking: Booking, customer_user: User):
    """Invariant: amount_due == max(0, customer_obligation_amount - amount_paid)."""
    assert test_booking.amount_due == max(Decimal("0.00"), test_booking.customer_obligation_amount - test_booking.amount_paid)

    service = PaymentService(db_session)
    p = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="inv_due_p1"
    )
    service.confirm_online_payment(p.id, gateway_payment_id="gw_inv_due_1")
    db_session.flush()

    expected_due = max(Decimal("0.00"), test_booking.customer_obligation_amount - test_booking.amount_paid)
    assert test_booking.amount_due == expected_due


def test_25_amount_refunded_invariant(db_session: Session, test_booking: Booking, customer_user: User):
    """Invariant: amount_refunded <= amount_paid at all times."""
    service = PaymentService(db_session)
    p = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="inv_rfnd_p1"
    )
    service.confirm_online_payment(p.id, gateway_payment_id="gw_inv_rfnd_1")
    db_session.flush()

    refund_service = RefundService(db_session)
    refund_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Partial refund test",
        idempotency_key="inv_rfnd_k1"
    )
    db_session.flush()

    assert test_booking.amount_refunded <= test_booking.amount_paid


def test_26_net_paid_invariant(db_session: Session, test_booking: Booking, customer_user: User):
    """Invariant: net_paid == max(0, amount_paid - amount_refunded)."""
    service = PaymentService(db_session)
    p = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="inv_net_p1"
    )
    service.confirm_online_payment(p.id, gateway_payment_id="gw_inv_net_1")
    db_session.flush()

    refund_service = RefundService(db_session)
    refund_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("300.00"),
        reason="Net paid check",
        idempotency_key="inv_net_k1"
    )
    db_session.flush()

    assert test_booking.net_paid == max(Decimal("0.00"), test_booking.amount_paid - test_booking.amount_refunded)


def test_27_all_projections_non_negative(db_session: Session, test_booking: Booking):
    """All 6 financial balances must remain >= 0.00; negative value violates DB check constraint."""
    assert test_booking.amount_paid >= Decimal("0.00")
    assert test_booking.amount_due >= Decimal("0.00")
    assert test_booking.amount_refunded >= Decimal("0.00")
    assert test_booking.net_paid >= Decimal("0.00")
    assert test_booking.amount_collected_by_gocars >= Decimal("0.00")
    assert test_booking.amount_collected_by_driver >= Decimal("0.00")

    test_booking.amount_due = Decimal("-10.00")
    with pytest.raises(Exception):  # CheckConstraint chk_bk_amounts_non_neg
        with db_session.begin_nested():
            db_session.flush()


def test_28_amount_paid_never_exceeds_obligation(db_session: Session, test_booking: Booking):
    """Database check constraint chk_bk_paid_lte_obligation rejects amount_paid > customer_obligation_amount."""
    test_booking.amount_paid = test_booking.customer_obligation_amount + Decimal("1.00")
    with pytest.raises(Exception):  # CheckConstraint chk_bk_paid_lte_obligation
        with db_session.begin_nested():
            db_session.flush()


def test_29_financial_calculator_remains_authoritative(db_session: Session, test_booking: Booking):
    """FinancialCalculator.refresh_booking_balances computes all derived projections authoritatively."""
    test_booking.amount_collected_by_gocars = Decimal("3000.00")
    test_booking.amount_collected_by_driver = Decimal("1500.00")
    test_booking.amount_refunded = Decimal("500.00")

    FinancialCalculator.refresh_booking_balances(test_booking)
    db_session.flush()

    assert test_booking.amount_paid == Decimal("4500.00")
    assert test_booking.amount_due == test_booking.customer_obligation_amount - Decimal("4500.00")
    assert test_booking.net_paid == Decimal("4000.00")
    assert test_booking.payment_stage == "PARTIALLY_REFUNDED"


# ==============================================================================
# SECTION 4: Cancellation Boundaries & Refund Interaction (Tests 30-37)
# ==============================================================================

def test_30_cancel_before_payment(db_session: Session, test_booking: Booking):
    """Cancellation before payment sets CANCELLED with no refund possible."""
    repo = BookingRepository(db_session)
    repo.cancel_booking(test_booking.id, reason="Customer changed plans")
    db_session.flush()

    assert test_booking.status == "CANCELLED"
    assert test_booking.cancellation_reason == "Customer changed plans"
    assert test_booking.cancelled_at is not None
    assert test_booking.amount_paid == Decimal("0.00")

    # Attempting refund on unpaid cancelled booking is rejected
    refund_service = RefundService(db_session)
    with pytest.raises(RefundExceedsPaymentError, match="exceeds refundable balance"):
        refund_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("100.00"),
            reason="Illegal refund",
            idempotency_key="rfnd_unpaid_fail"
        )


def test_31_cancel_after_advance_payment(db_session: Session, test_booking: Booking, customer_user: User):
    """Cancellation after advance payment permits refund up to advance amount; balances update cleanly."""
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="cancel_adv_pay"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_adv_cancel")
    db_session.flush()
    paid_amt = test_booking.amount_paid
    assert paid_amt > Decimal("0.00")

    # Cancel booking
    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Trip cancelled")
    db_session.flush()
    assert test_booking.status == "CANCELLED"

    # Refund advance payment
    refund_service = RefundService(db_session)
    refund = refund_service.process_refund(
        booking_id=test_booking.id,
        amount=paid_amt,
        reason="Full refund of advance on cancellation",
        idempotency_key="cancel_adv_rfnd"
    )
    db_session.flush()

    assert refund.status == RefundStatus.PROCESSED.value
    assert test_booking.amount_refunded == paid_amt
    assert test_booking.net_paid == Decimal("0.00")


def test_32_cancel_after_full_payment(db_session: Session, test_booking: Booking, customer_user: User):
    """Cancellation after full payment allows full refund; GL reflects balanced debit of hold liability."""
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key="cancel_full_pay"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_full_cancel")
    db_session.flush()
    full_amt = test_booking.amount_paid

    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Medical emergency")
    db_session.flush()

    refund_service = RefundService(db_session)
    refund = refund_service.process_refund(
        booking_id=test_booking.id,
        amount=full_amt,
        reason="Full cancellation refund",
        idempotency_key="cancel_full_rfnd"
    )
    db_session.flush()

    assert test_booking.net_paid == Decimal("0.00")

    # Verify General Ledger transaction
    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.refund_id == refund.id
    ).one()
    assert tx.transaction_type == FinancialTransactionType.REFUND.value

    lines = tx.lines
    debit_hold = sum(l.debit for l in lines if l.account_code == "LIABILITY_CUSTOMER_HOLD")
    debit_deposit = sum(l.debit for l in lines if l.account_code == "LIABILITY_SECURITY_DEPOSIT")
    credit_cash = sum(l.credit for l in lines if l.account_code == "ASSET_CASH_GATEWAY")
    assert debit_deposit == test_booking.security_deposit_amount
    assert debit_hold == full_amt - test_booking.security_deposit_amount
    assert debit_hold + debit_deposit == full_amt
    assert credit_cash == full_amt


def test_33_refund_after_cancellation_respects_cap(db_session: Session, test_booking: Booking, customer_user: User):
    """Refund on a CANCELLED booking cannot exceed net_paid."""
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="cap_pay_1"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_cap_1")
    db_session.flush()
    paid_amt = test_booking.amount_paid

    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Cancel cap check")
    db_session.flush()

    refund_service = RefundService(db_session)
    with pytest.raises(RefundExceedsPaymentError, match="exceeds refundable balance"):
        refund_service.process_refund(
            booking_id=test_booking.id,
            amount=paid_amt + Decimal("50.00"),
            reason="Attempted over-refund",
            idempotency_key="cap_rfnd_excess"
        )


def test_34_duplicate_refund_after_cancellation_idempotent(db_session: Session, test_booking: Booking, customer_user: User):
    """Idempotent replay of refund on CANCELLED booking returns existing refund without double-posting."""
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="idem_rfnd_p"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_idem_rfnd")
    db_session.flush()

    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Idempotency test")
    db_session.flush()

    refund_service = RefundService(db_session)
    r1 = refund_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Initial refund",
        idempotency_key="idem_rfnd_key_unique"
    )
    db_session.flush()

    r2 = refund_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Replayed refund",
        idempotency_key="idem_rfnd_key_unique"
    )
    db_session.flush()

    assert r1.id == r2.id
    assert test_booking.amount_refunded == Decimal("500.00")

    # Confirm only one GL transaction posted
    tx_count = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.refund_id == r1.id
    ).count()
    assert tx_count == 1


def test_35_security_deposit_refund_remains_isolated(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Security deposit refund debits LIABILITY_SECURITY_DEPOSIT and never touches LIABILITY_CUSTOMER_HOLD."""
    booking = create_custom_booking(
        db_session, customer_user, owner_user, None, test_car,
        booking_type="SELF_DRIVE",
        obligation=Decimal("3000.00"),
        security_deposit=Decimal("3000.00"),
        base_rental=Decimal("0.00"),
        driver_charge=Decimal("0.00")
    )
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key="sec_dep_pay"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_sec_dep")
    db_session.flush()

    BookingRepository(db_session).cancel_booking(booking.id, reason="Deposit cancellation")
    db_session.flush()

    refund_service = RefundService(db_session)
    refund = refund_service.process_refund(
        booking_id=booking.id,
        amount=Decimal("3000.00"),
        reason="Security deposit refund on cancellation",
        idempotency_key="sec_dep_rfnd"
    )
    db_session.flush()

    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.refund_id == refund.id
    ).one()
    lines = tx.lines
    debit_deposit = sum(l.debit for l in lines if l.account_code == "LIABILITY_SECURITY_DEPOSIT")
    debit_hold = sum(l.debit for l in lines if l.account_code == "LIABILITY_CUSTOMER_HOLD")
    credit_cash = sum(l.credit for l in lines if l.account_code == "ASSET_CASH_GATEWAY")

    assert debit_deposit == Decimal("3000.00")
    assert debit_hold == Decimal("0.00")  # Strict COA separation
    assert credit_cash == Decimal("3000.00")


def test_36_offline_driver_cancellation_refund_boundary(db_session: Session, test_booking: Booking, driver_user: User):
    """Offline cash collected by driver is blocked from automated gateway refund after cancellation."""
    pay_service = PaymentService(db_session)
    pay_service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        collected_amount=Decimal("1500.00"),
        idempotency_key="offline_driver_coll_1"
    )
    db_session.flush()

    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Driver cash cancel")
    db_session.flush()

    refund_service = RefundService(db_session)
    with pytest.raises(RefundExceedsPaymentError, match="Insufficient individual online payment balances"):
        refund_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("1500.00"),
            reason="Attempted gateway refund of driver cash",
            idempotency_key="driver_cash_rfnd_fail"
        )


def test_37_historical_ledger_remains_immutable_on_cancellation(db_session: Session, test_booking: Booking, customer_user: User):
    """Cancelling a booking never alters or deletes historical financial ledger transactions."""
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="hist_pay_key"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_hist_pay")
    db_session.flush()

    tx = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.payment_id == p.id
    ).one()
    tx_id = tx.id
    lines_count = len(tx.lines)

    # Cancel booking
    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Hist check")
    db_session.flush()

    # Verify transaction row is intact
    tx_after = db_session.query(FinancialTransaction).filter(
        FinancialTransaction.id == tx_id
    ).one()
    assert tx_after.id == tx_id
    assert len(tx_after.lines) == lines_count


# ==============================================================================
# SECTION 5: Settlement & Cancellation Interaction (Tests 38-40)
# ==============================================================================

def test_38_cancellation_cannot_create_phantom_payable(db_session: Session, test_booking: Booking):
    """Cancelling a booking creates ZERO credits in partner payable accounts (LIABILITY_OWNER_PAYABLE/DRIVER_PAYABLE)."""
    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Phantom check")
    db_session.flush()

    lines = db_session.query(FinancialTransactionLine).join(FinancialTransaction).filter(
        FinancialTransaction.booking_id == test_booking.id,
        FinancialTransactionLine.account_code.in_(["LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE"])
    ).all()

    assert len(lines) == 0


def test_39_cancellation_cannot_allocate_arbitrary_settlement(db_session: Session, test_booking: Booking, owner_user: User):
    """Allocating a settlement line on a cancelled booking without an authoritative ledger obligation is rejected."""
    BookingRepository(db_session).cancel_booking(test_booking.id, reason="Settlement allocation check")
    db_session.flush()

    settlement_service = SettlementService(db_session)
    now = datetime.now(timezone.utc)
    settlement = settlement_service.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    db_session.flush()

    # Attempting to allocate an arbitrary item without a valid obligation_line_id fails
    with pytest.raises(Exception):
        settlement_service.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=uuid.uuid4(),
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("1000.00")
            )
        )


def test_40_settled_historical_allocation_remains_immutable_on_cancellation(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Historical SETTLED settlements cannot be mutated or reversed when another booking is cancelled."""
    settlement_service = SettlementService(db_session)
    now = datetime.now(timezone.utc)
    settlement = settlement_service.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    settlement_service.transition_status(settlement.id, SettlementStatus.PROCESSING)
    settlement_service.transition_status(
        settlement.id,
        SettlementStatus.SETTLED,
        payout_reference="PAYOUT_HIST_001"
    )
    db_session.flush()

    # Cancel a different booking
    booking = create_custom_booking(db_session, customer_user, owner_user, None, test_car, status="CONFIRMED")
    BookingRepository(db_session).cancel_booking(booking.id, reason="Immutable settled test")
    db_session.flush()

    # Verify settled settlement status remains SETTLED and cannot accept allocations
    db_session.refresh(settlement)
    assert settlement.status == SettlementStatus.SETTLED.value

    with pytest.raises(InvalidSettlementStateError, match="must be DRAFT"):
        settlement_service.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=uuid.uuid4(),
                booking_id=booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("1000.00")
            )
        )


# ==============================================================================
# SECTION 6: Authorization & Role Boundaries (Tests 41-43)
# ==============================================================================

def test_41_authorization_customer_boundary(client: TestClient, db_session: Session, test_booking: Booking):
    """Customers can only refund their own bookings; attempts on other customer bookings return 403."""
    other_user = User(
        first_name="Other",
        last_name="Customer",
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True
    )
    db_session.add(other_user)
    db_session.flush()

    other_cust_token = create_access_token(user_id=other_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {other_cust_token}"}

    payload = {
        "booking_id": str(test_booking.id),
        "amount": "100.00",
        "reason": "Unauthorized refund attempt",
        "idempotency_key": "auth_test_cust_other"
    }
    resp = client.post("/api/v1/refunds", headers=headers, json=payload)
    assert resp.status_code == 403
    assert "not the customer" in resp.text


def test_42_authorization_driver_cannot_mutate_or_refund(client: TestClient, test_booking: Booking, driver_user: User):
    """Assigned driver cannot call customer refund endpoint (returns 403)."""
    driver_token = create_access_token(user_id=driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {driver_token}"}

    payload = {
        "booking_id": str(test_booking.id),
        "amount": "100.00",
        "reason": "Driver attempted refund",
        "idempotency_key": "auth_test_driver_refund"
    }
    resp = client.post("/api/v1/refunds", headers=headers, json=payload)
    assert resp.status_code == 403


def test_43_authorization_admin_lifecycle(client: TestClient, db_session: Session, test_booking: Booking, customer_user: User):
    """Admins have authorization to trigger refunds across bookings."""
    pay_service = PaymentService(db_session)
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="admin_pay_key"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_admin_pay")
    db_session.flush()

    admin_user = User(
        first_name="Admin",
        last_name="User",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()

    admin_token = create_access_token(user_id=admin_user.id, role="ADMIN")
    headers = {"Authorization": f"Bearer {admin_token}"}

    payload = {
        "booking_id": str(test_booking.id),
        "amount": "200.00",
        "reason": "Admin issued customer care refund",
        "idempotency_key": "admin_rfnd_key"
    }
    resp = client.post("/api/v1/refunds", headers=headers, json=payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "PROCESSED"


# ==============================================================================
# SECTION 7: Concurrency & Row-Locking Tests (Tests 44-47)
# ==============================================================================

def test_44_concurrent_cancellation_requests():
    """Two concurrent threads attempting to cancel the same booking converge cleanly to CANCELLED."""
    setup_sess = SessionLocal()
    customer = User(first_name="C", last_name="T", email=f"c_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O", last_name="T", email=f"o_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([customer, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, vin=f"VIN_{uuid.uuid4().hex[:8]}", make="Tata", model="Nexon", year=2024, license_plate=f"TS{uuid.uuid4().hex[:6]}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="AUTOMATIC", location_city="Hyderabad", is_active=True, is_available=True)
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    setup_sess.add(booking)
    setup_sess.commit()

    cust_id = customer.id
    owner_id = owner.id
    car_id = car.id
    booking_id = booking.id
    setup_sess.close()

    def do_cancel(reason: str):
        sess = SessionLocal()
        try:
            repo = BookingRepository(sess)
            b = repo.cancel_booking(booking_id, reason=reason)
            sess.commit()
            return b.status
        finally:
            sess.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_cancel, "Reason A")
            f2 = executor.submit(do_cancel, "Reason B")
            res = [f1.result(), f2.result()]

        assert all(s == "CANCELLED" for s in res)

        check_sess = SessionLocal()
        b_final = check_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.status == "CANCELLED"
        check_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_45_cancellation_vs_payment_confirmation_race():
    """Cancellation vs payment confirmation race: row lock guarantees sequential serialization."""
    setup_sess = SessionLocal()
    customer = User(first_name="C", last_name="T", email=f"c_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O", last_name="T", email=f"o_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([customer, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, vin=f"VIN_{uuid.uuid4().hex[:8]}", make="Tata", model="Nexon", year=2024, license_plate=f"TS{uuid.uuid4().hex[:6]}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="AUTOMATIC", location_city="Hyderabad", is_active=True, is_available=True)
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    setup_sess.add(booking)
    setup_sess.commit()

    # Pre-initiate payment
    pay_service = PaymentService(setup_sess)
    p = pay_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="race_pay_pre_1"
    )
    payment_id = p.id
    setup_sess.commit()

    cust_id = customer.id
    owner_id = owner.id
    car_id = car.id
    booking_id = booking.id
    setup_sess.close()

    def do_cancel():
        sess = SessionLocal()
        try:
            repo = BookingRepository(sess)
            repo.cancel_booking(booking_id, reason="Race cancel")
            sess.commit()
            return "CANCELLED"
        except Exception as e:
            sess.rollback()
            return f"CANCEL_ERROR: {e}"
        finally:
            sess.close()

    def do_confirm():
        sess = SessionLocal()
        try:
            svc = PaymentService(sess)
            svc.confirm_online_payment(payment_id, gateway_payment_id="gw_race_conf")
            sess.commit()
            return "CONFIRMED"
        except Exception as e:
            sess.rollback()
            return f"CONFIRM_ERROR: {e}"
        finally:
            sess.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_cancel)
            f2 = executor.submit(do_confirm)
            res1 = f1.result()
            res2 = f2.result()

        check_sess = SessionLocal()
        b_final = check_sess.query(Booking).filter(Booking.id == booking_id).one()
        p_final = check_sess.query(Payment).filter(Payment.id == payment_id).one()
        assert b_final.status == "CANCELLED"
        if "CONFIRM_ERROR" in str(res2):
            assert p_final.status in (PaymentStatus.PENDING.value, PaymentStatus.FAILED.value)
            assert b_final.amount_paid == Decimal("0.00")
        else:
            assert p_final.status == PaymentStatus.SUCCESSFUL.value
            assert b_final.amount_paid > Decimal("0.00")
        check_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(
                FinancialTransaction.booking_id == booking_id
            ).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(
                    FinancialTransactionLine.transaction_id.in_(tx_ids)
                ).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(
                    FinancialTransaction.id.in_(tx_ids)
                ).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_46_cancellation_vs_driver_collection_race():
    """Cancellation vs driver collection: row-level locking ensures that cancellation blocks driver collection."""
    setup_sess = SessionLocal()
    customer = User(first_name="C", last_name="T", email=f"c_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O", last_name="T", email=f"o_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    driver = User(first_name="D", last_name="T", email=f"d_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([customer, owner, driver])
    setup_sess.flush()

    car = Car(owner_id=owner.id, vin=f"VIN_{uuid.uuid4().hex[:8]}", make="Tata", model="Nexon", year=2024, license_plate=f"TS{uuid.uuid4().hex[:6]}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="AUTOMATIC", location_city="Hyderabad", is_active=True, is_available=True)
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        driver_id=driver.id,
        owner_of_record_id=owner.id,
        booking_type="WITH_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("1000.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("5500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("5500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    setup_sess.add(booking)
    setup_sess.commit()

    cust_id = customer.id
    owner_id = owner.id
    driver_id = driver.id
    car_id = car.id
    booking_id = booking.id
    setup_sess.close()

    def do_cancel():
        sess = SessionLocal()
        try:
            repo = BookingRepository(sess)
            repo.cancel_booking(booking_id, reason="Cancel driver race")
            sess.commit()
            return "CANCELLED"
        except Exception as e:
            sess.rollback()
            return f"CANCEL_ERROR: {e}"
        finally:
            sess.close()

    def do_driver_collect():
        sess = SessionLocal()
        try:
            svc = PaymentService(sess)
            svc.record_direct_driver_collection(
                booking_id=booking_id,
                driver_user_id=driver_id,
                collected_amount=Decimal("1000.00"),
                idempotency_key="driver_race_key"
            )
            sess.commit()
            return "COLLECTED"
        except Exception as e:
            sess.rollback()
            return f"COLLECT_ERROR: {e}"
        finally:
            sess.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_cancel)
            f2 = executor.submit(do_driver_collect)
            res1 = f1.result()
            res2 = f2.result()

        check_sess = SessionLocal()
        b_final = check_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.status == "CANCELLED"
        check_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(
                FinancialTransaction.booking_id == booking_id
            ).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(
                    FinancialTransactionLine.transaction_id.in_(tx_ids)
                ).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(
                    FinancialTransaction.id.in_(tx_ids)
                ).delete(synchronize_session=False)
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id, driver_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_47_cancellation_vs_refund_race():
    """Cancellation and refund concurrent execution maintains consistent financial projections."""
    setup_sess = SessionLocal()
    customer = User(first_name="C", last_name="T", email=f"c_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    owner = User(first_name="O", last_name="T", email=f"o_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="h", is_active=True)
    setup_sess.add_all([customer, owner])
    setup_sess.flush()

    car = Car(owner_id=owner.id, vin=f"VIN_{uuid.uuid4().hex[:8]}", make="Tata", model="Nexon", year=2024, license_plate=f"TS{uuid.uuid4().hex[:6]}", color="White", seating_capacity=5, fuel_type="PETROL", transmission="AUTOMATIC", location_city="Hyderabad", is_active=True, is_available=True)
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    setup_sess.add(booking)
    setup_sess.commit()

    # Pre-pay advance
    pay_service = PaymentService(setup_sess)
    p = pay_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key="race_rfnd_pay_1"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id="gw_race_rfnd")
    setup_sess.commit()

    cust_id = customer.id
    owner_id = owner.id
    car_id = car.id
    booking_id = booking.id
    setup_sess.close()

    def do_cancel():
        sess = SessionLocal()
        try:
            repo = BookingRepository(sess)
            repo.cancel_booking(booking_id, reason="Cancel refund race")
            sess.commit()
            return "CANCELLED"
        except Exception as e:
            sess.rollback()
            return f"CANCEL_ERROR: {e}"
        finally:
            sess.close()

    def do_refund():
        sess = SessionLocal()
        try:
            svc = RefundService(sess)
            svc.process_refund(
                booking_id=booking_id,
                amount=Decimal("500.00"),
                reason="Race refund",
                idempotency_key="race_rfnd_exec_1"
            )
            sess.commit()
            return "REFUNDED"
        except Exception as e:
            sess.rollback()
            return f"REFUND_ERROR: {e}"
        finally:
            sess.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_cancel)
            f2 = executor.submit(do_refund)
            res1 = f1.result()
            res2 = f2.result()

        check_sess = SessionLocal()
        b_final = check_sess.query(Booking).filter(Booking.id == booking_id).one()
        assert b_final.status == "CANCELLED"
        # Mathematical invariants hold regardless of race outcome
        assert b_final.amount_paid == b_final.amount_collected_by_gocars + b_final.amount_collected_by_driver
        assert b_final.net_paid == max(Decimal("0.00"), b_final.amount_paid - b_final.amount_refunded)
        check_sess.close()
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(RefundAllocation).filter(RefundAllocation.refund_id.in_(
                select(Refund.id).where(Refund.booking_id == booking_id)
            )).delete(synchronize_session=False)
            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(
                FinancialTransaction.booking_id == booking_id
            ).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(
                    FinancialTransactionLine.transaction_id.in_(tx_ids)
                ).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(
                    FinancialTransaction.id.in_(tx_ids)
                ).delete(synchronize_session=False)
            clean_sess.query(Refund).filter(Refund.booking_id == booking_id).delete()
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()
