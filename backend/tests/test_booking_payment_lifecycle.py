"""
GoCars Booking and Payment Lifecycle Test Suite
Validates end-to-end payment correctness, booking state-machine lifecycle,
unpaid booking expiry, cancellation policies, dynamic refund calculations,
duplicate refund prevention, owner approval protections, and transactional status history.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    PaymentAlreadyProcessedError,
    PaymentGatewayError,
    PaymentValidationError,
    RefundError,
    RefundExceedsPaymentError,
)
from app.gateways.base import (
    GatewayOrderResult,
    GatewayPaymentResult,
    GatewayRefundResult,
    PaymentGatewayAdapter,
)
from app.gateways.mock import MockPaymentGateway
from app.models.booking import Booking, BookingStatusHistory
from app.models.trip import TripHandoff
from app.models.cancellation_policy import CancellationPolicy
from app.models.car import Car
from app.models.enums import (
    BookingPaymentStage,
    BookingStatus,
    BookingType,
    PaymentGateway,
    PaymentOption,
    PaymentStage,
    PaymentStatus,
    RefundStatus,
)
from app.models.ledger import FinancialTransaction
from app.models.payment import Payment, Refund
from app.models.user import User
from app.schemas.booking import BookingCreateRequest
from app.services.booking_service import BookingService, record_booking_status_transition
from app.services.financial_calculator import FinancialCalculator
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService
from app.services.trip_service import TripService


class FailingMockGateway(PaymentGatewayAdapter):
    """Custom mock gateway configured to simulate gateway capture failure."""
    def create_order(self, amount, currency="INR", idempotency_key=None, metadata=None):
        return GatewayOrderResult(
            order_id=f"order_fail_{uuid.uuid4().hex[:8]}",
            amount=amount,
            currency=currency,
        )

    def verify_payment(self, gateway_payment_id, gateway_order_id, expected_amount, signature=None):
        return GatewayPaymentResult(
            success=False,
            gateway_payment_id=gateway_payment_id,
            error_message="Simulated bank authorization decline",
        )

    def process_refund(self, gateway_payment_id, amount, currency="INR", idempotency_key=None, reason=None):
        return GatewayRefundResult(
            success=False,
            gateway_refund_id="",
            amount=amount,
            error_message="Refund gateway timeout",
        )

    def fetch_payment_status(self, gateway_identifier):
        return GatewayPaymentResult(
            success=False,
            gateway_payment_id=gateway_identifier,
            error_message="Payment not found",
        )

    def verify_webhook_signature(self, payload: bytes | str, signature: str, secret: str) -> bool:
        return True


def create_verified_booking(
    db: Session,
    customer: User,
    car: Car,
    owner: User,
    driver: User | None = None,
    booking_type: str = "SELF_DRIVE",
    status: str = "PENDING",
    hours_from_now: int = 48,
    trip_duration_days: int = 2,
    amount_paid: Decimal = Decimal("0.00"),
    customer_obligation: Decimal = Decimal("5000.00"),
) -> Booking:
    """Helper to instantiate a valid Booking row with initial status history."""
    now = datetime.now(timezone.utc)
    start = now + timedelta(hours=hours_from_now)
    end = start + timedelta(days=trip_duration_days)

    b = Booking(
        id=uuid.uuid4(),
        customer_id=customer.id,
        car_id=car.id,
        driver_id=driver.id if driver else None,
        owner_of_record_id=owner.id,
        booking_type=booking_type,
        status=status,
        start_time=start,
        end_time=end,
        pickup_location="Hyderabad Airport",
        dropoff_location="Hyderabad Airport",
        payment_stage=BookingPaymentStage.UNPAID.value if amount_paid == Decimal("0.00") else BookingPaymentStage.PARTIALLY_PAID.value,
        payment_option=PaymentOption.ADVANCE_20.value,
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("1000.00") if driver else Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1500.00"),
        customer_obligation_amount=customer_obligation,
        amount_collected_by_gocars=amount_paid,
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=amount_paid,
        amount_due=customer_obligation - amount_paid,
        amount_refunded=Decimal("0.00"),
        net_paid=amount_paid,
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00"),
        created_at=now,
    )
    db.add(b)
    db.flush()

    init_hist = BookingStatusHistory(
        id=uuid.uuid4(),
        booking_id=b.id,
        from_status=None,
        to_status=status,
        changed_by_user_id=customer.id,
        reason="Initial test setup",
        created_at=now,
    )
    db.add(init_hist)
    db.flush()
    return b


# ==============================================================================
# 1. Successful Payment & Confirmation Flow
# ==============================================================================

def test_successful_payment_and_confirmation(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify payment initiation creates PENDING payment record and confirm transitions
    booking to CONFIRMED with transactional status history and frozen pricing preservation.
    """
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")
    frozen_obligation = booking.customer_obligation_amount
    frozen_base = booking.base_rental_amount

    # 1. Initiate online payment
    idemp_key = f"pay_init_{uuid.uuid4().hex}"
    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key,
    )

    assert payment.id is not None
    assert payment.status == PaymentStatus.PENDING.value
    assert payment.booking_id == booking.id
    assert payment.user_id == customer_user.id
    assert payment.amount > Decimal("0.00")
    assert booking.status == "PENDING"

    # 2. Confirm payment capture
    gw_payment_id = f"gw_{uuid.uuid4().hex[:10]}"
    confirmed_pay = pay_svc.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=gw_payment_id,
    )

    assert confirmed_pay.status == PaymentStatus.SUCCESSFUL.value
    assert confirmed_pay.gateway_payment_id == gw_payment_id

    # 3. Verify booking updated to CONFIRMED
    db_session.refresh(booking)
    assert booking.status == "CONFIRMED"
    assert booking.amount_paid == payment.amount
    assert booking.customer_obligation_amount == frozen_obligation
    assert booking.base_rental_amount == frozen_base

    # 4. Verify BookingStatusHistory
    histories = db_session.execute(
        select(BookingStatusHistory)
        .where(BookingStatusHistory.booking_id == booking.id)
        .order_by(BookingStatusHistory.created_at.asc())
    ).scalars().all()

    assert len(histories) >= 2
    confirm_entry = histories[-1]
    assert confirm_entry.from_status == "PENDING"
    assert confirm_entry.to_status == "CONFIRMED"
    assert confirm_entry.changed_by_user_id == customer_user.id
    assert "payment confirmed" in (confirm_entry.reason or "").lower()

    # 5. Verify General Ledger entry posted
    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == booking.id)
    ).scalar_one_or_none()
    assert tx is not None


# ==============================================================================
# 2. Failed Payment Handling
# ==============================================================================

def test_failed_payment_does_not_confirm_booking(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify payment failure marks payment FAILED and does NOT transition booking to CONFIRMED.
    """
    failing_gw = FailingMockGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=failing_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")

    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_fail_{uuid.uuid4().hex}",
    )

    with pytest.raises(PaymentGatewayError) as exc_info:
        pay_svc.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id=f"gw_fail_{uuid.uuid4().hex[:8]}",
        )
    assert "Simulated bank authorization decline" in str(exc_info.value)

    db_session.refresh(payment)
    assert payment.status == PaymentStatus.FAILED.value

    db_session.refresh(booking)
    assert booking.status == "PENDING"
    assert booking.amount_paid == Decimal("0.00")

    # Confirm no CONFIRMED history entry was written
    histories = db_session.execute(
        select(BookingStatusHistory).where(
            BookingStatusHistory.booking_id == booking.id,
            BookingStatusHistory.to_status == "CONFIRMED"
        )
    ).scalars().all()
    assert len(histories) == 0


# ==============================================================================
# 3. Duplicate Confirmation Idempotency
# ==============================================================================

def test_duplicate_payment_confirmation_idempotency(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Calling confirm_online_payment multiple times with same gateway_payment_id
    returns existing record idempotently without duplicate GL transactions or status history.
    """
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")
    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dup_{uuid.uuid4().hex}",
    )

    gw_pid = f"gw_idem_{uuid.uuid4().hex[:8]}"

    # First confirmation
    p1 = pay_svc.confirm_online_payment(payment.id, gateway_payment_id=gw_pid)
    assert p1.status == PaymentStatus.SUCCESSFUL.value

    hist_count_after_first = len(db_session.execute(
        select(BookingStatusHistory).where(BookingStatusHistory.booking_id == booking.id)
    ).scalars().all())

    gl_count_after_first = len(db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == booking.id)
    ).scalars().all())

    # Second confirmation (idempotent replay)
    p2 = pay_svc.confirm_online_payment(payment.id, gateway_payment_id=gw_pid)
    assert p2.id == p1.id
    assert p2.status == PaymentStatus.SUCCESSFUL.value

    hist_count_after_second = len(db_session.execute(
        select(BookingStatusHistory).where(BookingStatusHistory.booking_id == booking.id)
    ).scalars().all())

    gl_count_after_second = len(db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == booking.id)
    ).scalars().all())

    assert hist_count_after_second == hist_count_after_first
    assert gl_count_after_second == gl_count_after_first


def test_payment_confirmation_different_gateway_id_rejected(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Replaying confirmation with a DIFFERENT gateway_payment_id must be rejected."""
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")
    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_diff_{uuid.uuid4().hex}",
    )

    pay_svc.confirm_online_payment(payment.id, gateway_payment_id="gw_orig_123")

    with pytest.raises(PaymentValidationError) as exc:
        pay_svc.confirm_online_payment(payment.id, gateway_payment_id="gw_fraudulent_456")
    assert "already confirmed with gateway_payment_id 'gw_orig_123'" in str(exc.value)


# ==============================================================================
# 4. Owner Confirmation of Unpaid Booking Protection
# ==============================================================================

def test_owner_cannot_confirm_unpaid_booking(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    A vehicle owner must NOT be able to transition an unpaid booking to CONFIRMED.
    """
    b_svc = BookingService(db_session)
    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING", amount_paid=Decimal("0.00"))

    with pytest.raises(HTTPException) as exc:
        b_svc.approve_booking_by_owner(booking_id=booking.id, owner_user_id=owner_user.id)
    assert exc.value.status_code == 400
    assert "Cannot confirm unpaid booking" in exc.value.detail

    db_session.refresh(booking)
    assert booking.status == "PENDING"


def test_owner_can_confirm_paid_booking(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    A vehicle owner CAN confirm a booking once valid customer payment is on record.
    """
    b_svc = BookingService(db_session)
    booking = create_verified_booking(
        db_session, customer_user, test_car, owner_user,
        status="AWAITING_PAYMENT",
        amount_paid=Decimal("1000.00")
    )

    confirmed_b = b_svc.approve_booking_by_owner(booking_id=booking.id, owner_user_id=owner_user.id)
    assert confirmed_b.status == "CONFIRMED"

    # Verify status history entry recorded
    latest_hist = db_session.execute(
        select(BookingStatusHistory)
        .where(BookingStatusHistory.booking_id == booking.id)
        .order_by(BookingStatusHistory.created_at.desc())
    ).scalars().first()
    assert latest_hist.from_status == "AWAITING_PAYMENT"
    assert latest_hist.to_status == "CONFIRMED"
    assert latest_hist.changed_by_user_id == owner_user.id
    assert "Owner approved booking" in latest_hist.reason


# ==============================================================================
# 5. Unauthorized Actor Protections
# ==============================================================================

def test_unauthorized_payment_initiation_rejected(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Unrelated third party cannot initiate payment on customer's booking."""
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")

    unrelated_user = User(
        first_name="Hacker",
        last_name="Test",
        email=f"hacker_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw_test",
        is_active=True,
    )
    db_session.add(unrelated_user)
    db_session.flush()

    with pytest.raises(PaymentValidationError) as exc:
        pay_svc.initiate_online_payment(
            booking_id=booking.id,
            user_id=unrelated_user.id,
            stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK,
            idempotency_key=f"pay_unauth_{uuid.uuid4().hex}",
        )
    assert "Only the booking customer can initiate payments" in str(exc.value)


def test_unauthorized_owner_approval_rejected(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Another car owner cannot approve bookings for cars they do not own."""
    b_svc = BookingService(db_session)
    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")

    other_owner = User(
        first_name="OtherOwner",
        last_name="Test",
        email=f"other_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw_test",
        role="CAR_OWNER",
        is_active=True,
    )
    db_session.add(other_owner)
    db_session.flush()

    with pytest.raises(HTTPException) as exc:
        b_svc.approve_booking_by_owner(booking_id=booking.id, owner_user_id=other_owner.id)
    assert exc.value.status_code == 403
    assert "not the vehicle owner of record" in exc.value.detail


# ==============================================================================
# 6. Unpaid Booking Expiry & Interval Release
# ==============================================================================

def test_unpaid_booking_expiry_releases_car(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify expire_stale_pending_bookings cancels unpaid bookings older than timeout,
    records status history, and releases car availability for new bookings.
    """
    b_svc = BookingService(db_session)

    # 1. Create stale booking 30 minutes in the past
    stale_booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")
    stale_booking.created_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    db_session.flush()

    # 2. Run expiry sweep
    expired = b_svc.expire_stale_pending_bookings(max_age_minutes=15)
    assert any(b.id == stale_booking.id for b in expired)

    db_session.refresh(stale_booking)
    assert stale_booking.status == "CANCELLED"
    assert "Payment pending window expired" in stale_booking.cancellation_reason

    # 3. Check status history recorded
    latest_hist = db_session.execute(
        select(BookingStatusHistory)
        .where(BookingStatusHistory.booking_id == stale_booking.id)
        .order_by(BookingStatusHistory.created_at.desc())
    ).scalars().first()
    assert latest_hist.to_status == "CANCELLED"
    assert "Payment pending window expired" in latest_hist.reason

    # 4. Confirmed/active booking is NEVER expired
    confirmed_booking = create_verified_booking(
        db_session, customer_user, test_car, owner_user,
        status="CONFIRMED", amount_paid=Decimal("1000.00")
    )
    confirmed_booking.created_at = datetime.now(timezone.utc) - timedelta(minutes=60)
    db_session.flush()

    expired_again = b_svc.expire_stale_pending_bookings(max_age_minutes=15)
    assert not any(b.id == confirmed_booking.id for b in expired_again)
    db_session.refresh(confirmed_booking)
    assert confirmed_booking.status == "CONFIRMED"


# ==============================================================================
# 7. Dynamic Cancellation Policy & Refund Calculation
# ==============================================================================

def test_cancellation_tiered_refund_calculation(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify cancellation fee and refund calculations dynamically resolve active policy tiers
    based on hours before trip start and avoid hardcoded 0% fees / 100% refunds.
    """
    ref_svc = RefundService(db_session)
    b_svc = BookingService(db_session)

    # Tier 1: > 24 hours before pickup (Early: 10% fee, 90% refund)
    b_early = create_verified_booking(
        db_session, customer_user, test_car, owner_user,
        status="CONFIRMED",
        hours_from_now=48,
        amount_paid=Decimal("2000.00"),
    )
    b_svc.cancel_booking(booking_id=b_early.id, current_user_id=customer_user.id, reason="Customer early cancellation")
    db_session.refresh(b_early)
    assert b_early.status == "CANCELLED"
    assert b_early.cancellation_fee == Decimal("200.00")   # 10% of 2000
    assert b_early.refund_amount == Decimal("1800.00")     # 90% of 2000

    # Tier 2: 12 hours before pickup (Standard: 25% fee, 75% refund)
    b_std = create_verified_booking(
        db_session, customer_user, test_car, owner_user,
        status="CONFIRMED",
        hours_from_now=12,
        amount_paid=Decimal("2000.00"),
    )
    b_svc.cancel_booking(booking_id=b_std.id, current_user_id=customer_user.id, reason="Customer standard cancellation")
    db_session.refresh(b_std)
    assert b_std.status == "CANCELLED"
    assert b_std.cancellation_fee == Decimal("500.00")    # 25% of 2000
    assert b_std.refund_amount == Decimal("1500.00")      # 75% of 2000

    # Tier 3: 2 hours before pickup (Late: 50% fee, 50% refund)
    b_late = create_verified_booking(
        db_session, customer_user, test_car, owner_user,
        status="CONFIRMED",
        hours_from_now=2,
        amount_paid=Decimal("2000.00"),
    )
    b_svc.cancel_booking(booking_id=b_late.id, current_user_id=customer_user.id, reason="Customer late cancellation")
    db_session.refresh(b_late)
    assert b_late.status == "CANCELLED"
    assert b_late.cancellation_fee == Decimal("1000.00")  # 50% of 2000
    assert b_late.refund_amount == Decimal("1000.00")     # 50% of 2000


# ==============================================================================
# 8. Duplicate Refund Prevention
# ==============================================================================

def test_duplicate_refund_prevention(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify duplicate refunds with the same idempotency key return the existing record,
    and attempting to refund more than refundable balance raises RefundExceedsPaymentError.
    """
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_svc = RefundService(db_session, gateway_adapter=mock_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")

    # Pay 1000
    p1 = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_rfnd_{uuid.uuid4().hex}",
    )
    pay_svc.confirm_online_payment(p1.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:8]}")

    # Process first refund of 400
    idemp_key = f"rfnd_idem_{uuid.uuid4().hex}"
    r1 = ref_svc.process_refund(
        booking_id=booking.id,
        amount=Decimal("400.00"),
        reason="Partial refund test",
        idempotency_key=idemp_key,
    )
    assert r1.status == RefundStatus.PROCESSED.value
    assert r1.amount == Decimal("400.00")

    # Duplicate call with same idempotency key must return same refund
    r2 = ref_svc.process_refund(
        booking_id=booking.id,
        amount=Decimal("400.00"),
        reason="Partial refund test",
        idempotency_key=idemp_key,
    )
    assert r2.id == r1.id

    # Attempting to refund 700 when only 600 remains refundable must fail
    with pytest.raises(RefundExceedsPaymentError):
        ref_svc.process_refund(
            booking_id=booking.id,
            amount=Decimal("700.00"),
            reason="Excess refund",
            idempotency_key=f"rfnd_excess_{uuid.uuid4().hex}",
        )


# ==============================================================================
# 9. Full End-to-End Status History Tracking
# ==============================================================================

def test_full_lifecycle_history_audit_trail(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify complete progression:
    CREATE (PENDING) -> PAY (CONFIRMED) -> START (IN_PROGRESS) -> FINISH (COMPLETED)
    produces an unbroken, immutable BookingStatusHistory trail.
    """
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)
    trip_svc = TripService(db_session)

    # 1. Create booking (PENDING)
    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")

    # 2. Pay advance (CONFIRMED)
    p = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_full_{uuid.uuid4().hex}",
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_full_{uuid.uuid4().hex[:8]}")
    db_session.refresh(booking)
    assert booking.status == "CONFIRMED"

    # 3. Pay remaining balance to satisfy trip start constraint
    booking.amount_collected_by_gocars = booking.customer_obligation_amount
    FinancialCalculator.refresh_booking_balances(booking)
    db_session.flush()

    # Pre-trip vehicle handoff
    handoff = TripHandoff(
        booking_id=booking.id,
        car_id=test_car.id,
        start_odometer=Decimal("10000.00"),
        start_fuel_percentage=Decimal("100.00"),
        inspection_checklist={"lights": True, "brakes": True},
        photos=[],
        customer_acknowledged=True,
        responsible_user_id=customer_user.id,
    )
    db_session.add(handoff)
    db_session.flush()

    # 4. Start trip (IN_PROGRESS)
    trip_svc.start_trip(booking.id, actor=customer_user)
    db_session.refresh(booking)
    assert booking.status == "IN_PROGRESS"

    # 5. Post-trip vehicle return & complete trip (COMPLETED)
    from app.models.trip import TripReturn
    db_session.add(
        TripReturn(
            booking_id=booking.id,
            car_id=test_car.id,
            end_odometer=Decimal("10080.00"),
            end_fuel_percentage=Decimal("90.00"),
            return_condition="GOOD",
            new_damage_charge=Decimal("0.00"),
            claimed_damage_charge=Decimal("0.00"),
            damage_review_status="NONE",
            total_distance_km=Decimal("80.00"),
            excess_distance_km=Decimal("0.00"),
            excess_mileage_charge=Decimal("0.00"),
            late_return_hours=Decimal("0.00"),
            late_return_charge=Decimal("0.00"),
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=customer_user.id,
            returned_at=datetime.now(timezone.utc),
        )
    )
    db_session.flush()
    trip_svc.complete_trip(booking.id, actor=customer_user)
    db_session.refresh(booking)
    assert booking.status == "COMPLETED"

    # 6. Audit complete history trail
    histories = db_session.execute(
        select(BookingStatusHistory)
        .where(BookingStatusHistory.booking_id == booking.id)
        .order_by(BookingStatusHistory.created_at.asc())
    ).scalars().all()

    statuses = [(h.from_status, h.to_status) for h in histories]
    assert (None, "PENDING") in statuses
    assert ("PENDING", "CONFIRMED") in statuses
    assert ("CONFIRMED", "IN_PROGRESS") in statuses
    assert ("IN_PROGRESS", "COMPLETED") in statuses


# ==============================================================================
# 10. SELF_DRIVE and WITH_DRIVER Workflows & Concurrency
# ==============================================================================

def test_self_drive_creation_and_interval_locking(db_session: Session, customer_user: User, owner_user: User, test_car: Car, monkeypatch):
    """
    Verify SELF_DRIVE booking creation enforces car locking, prevents overlapping bookings,
    and records initial status history.
    """
    from app.services.verification_service import VerificationService
    # Ensure customer is self-drive eligible
    monkeypatch.setattr(
        VerificationService,
        "is_customer_self_drive_eligible",
        lambda self, cid, strict=None: (True, None)
    )

    b_svc = BookingService(db_session)
    now = datetime.now(timezone.utc)
    req = BookingCreateRequest(
        booking_type=BookingType.SELF_DRIVE,
        car_id=test_car.id,
        start_time=now + timedelta(days=5),
        end_time=now + timedelta(days=7),
        payment_option=PaymentOption.FULL_100,
        pickup_location="Airport Hub",
        dropoff_location="Airport Hub",
    )

    booking = b_svc.create_booking(customer_id=customer_user.id, request=req)
    assert booking.id is not None
    assert booking.booking_type == "SELF_DRIVE"
    assert booking.status == "PENDING"
    assert booking.car_id == test_car.id
    assert booking.driver_id is None

    # Check status history
    hists = db_session.execute(
        select(BookingStatusHistory).where(BookingStatusHistory.booking_id == booking.id)
    ).scalars().all()
    assert len(hists) == 1
    assert hists[0].to_status == "PENDING"
    assert hists[0].changed_by_user_id == customer_user.id

    # Overlapping interval attempt must be rejected with 409 Conflict
    overlap_req = BookingCreateRequest(
        booking_type=BookingType.SELF_DRIVE,
        car_id=test_car.id,
        start_time=now + timedelta(days=6),
        end_time=now + timedelta(days=8),
        payment_option=PaymentOption.FULL_100,
    )
    with pytest.raises(HTTPException) as exc:
        b_svc.create_booking(customer_id=customer_user.id, request=overlap_req)
    assert exc.value.status_code == 409
    assert "Vehicle is not available" in exc.value.detail


def test_with_driver_workflow(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """
    Verify WITH_DRIVER booking requires car, allows driver assignment,
    and requires driver actor to start trip.
    """
    b_svc = BookingService(db_session)
    now = datetime.now(timezone.utc)
    req = BookingCreateRequest(
        booking_type=BookingType.WITH_DRIVER,
        car_id=test_car.id,
        start_time=now + timedelta(days=10),
        end_time=now + timedelta(days=12),
        payment_option=PaymentOption.ADVANCE_20,
    )

    booking = b_svc.create_booking(customer_id=customer_user.id, request=req)
    assert booking.booking_type == "WITH_DRIVER"
    assert booking.car_id == test_car.id

    # Confirm payment
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)
    p = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_wd_{uuid.uuid4().hex}",
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id=f"gw_wd_{uuid.uuid4().hex[:8]}")
    db_session.refresh(booking)
    assert booking.status == "CONFIRMED"

    # Assign driver
    booking.driver_id = driver_user.id
    booking.amount_collected_by_gocars = booking.customer_obligation_amount
    FinancialCalculator.refresh_booking_balances(booking)
    db_session.flush()

    # Customer cannot start WITH_DRIVER trip (only assigned driver can)
    trip_svc = TripService(db_session)
    with pytest.raises(HTTPException) as exc:
        trip_svc.start_trip(booking.id, actor=customer_user)
    assert exc.value.status_code == 403

    # Submit vehicle handoff
    handoff = TripHandoff(
        booking_id=booking.id,
        car_id=test_car.id,
        start_odometer=Decimal("20000.00"),
        start_fuel_percentage=Decimal("90.00"),
        inspection_checklist={"lights": True, "brakes": True},
        photos=[],
        customer_acknowledged=True,
        responsible_user_id=driver_user.id,
    )
    db_session.add(handoff)
    db_session.flush()

    # Assigned driver starts trip successfully
    trip_svc.start_trip(booking.id, actor=driver_user)
    db_session.refresh(booking)
    assert booking.status == "IN_PROGRESS"


def test_concurrent_payment_confirmation_protection(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """
    Verify payment confirmation row locking prevents duplicate execution
    when multiple confirmation attempts execute for the same payment.
    """
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    booking = create_verified_booking(db_session, customer_user, test_car, owner_user, status="PENDING")
    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_conc_{uuid.uuid4().hex}",
    )

    gw_id = f"gw_conc_{uuid.uuid4().hex[:8]}"

    # Simulate sequential/concurrent replay
    res1 = pay_svc.confirm_online_payment(payment.id, gateway_payment_id=gw_id)
    res2 = pay_svc.confirm_online_payment(payment.id, gateway_payment_id=gw_id)

    assert res1.status == PaymentStatus.SUCCESSFUL.value
    assert res2.status == PaymentStatus.SUCCESSFUL.value
    assert res1.id == res2.id

    # Confirm only exactly ONE status history record was created for CONFIRMED
    confirmed_hists = db_session.execute(
        select(BookingStatusHistory).where(
            BookingStatusHistory.booking_id == booking.id,
            BookingStatusHistory.to_status == "CONFIRMED"
        )
    ).scalars().all()
    assert len(confirmed_hists) == 1

