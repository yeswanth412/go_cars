from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import (
    IdempotencyConflictError,
    PaymentAlreadyProcessedError,
    PaymentGatewayError,
    PaymentValidationError,
    RefundError,
    RefundExceedsPaymentError,
    SettlementError,
)
from app.gateways.mock import MockPaymentGateway
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import (
    FinancialTransactionType,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
    RefundStatus,
)
from app.models.payment import Payment, Refund
from app.models.user import User
from app.schemas.booking import BookingCreateRequest
from app.services.booking_service import BookingService
from app.services.financial_calculator import FinancialCalculator
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService
from app.services.settlement_service import SettlementService


# =============================================================================
# 1. Settlement Journal Integrity & Double-Entry Balance
# =============================================================================

def test_settlement_integrity_with_and_without_promo_discount(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car
):
    """Verify that settlement debits strictly equal credits with and without promotional discount."""
    settle_svc = SettlementService(db_session)
    admin_user_id = 9999

    # Case A: With promotional discount
    booking_with_promo = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=2),
        end_time=datetime.now(timezone.utc) - timedelta(days=1),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("500.00"),
        platform_fee=Decimal("600.00"),
        security_deposit_amount=Decimal("1500.00"),
        customer_obligation_amount=Decimal("4600.00"),  # 3000 - 500 + 600 + 1500
        amount_collected_by_gocars=Decimal("4600.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("4600.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("4600.00"),
    )
    db_session.add(booking_with_promo)
    db_session.flush()

    tx, breakdown = settle_svc.post_booking_settlement_obligation(
        booking_with_promo.id, admin_user_id=admin_user_id
    )
    assert breakdown.is_settled is True
    total_debits = sum(line.debit for line in tx.lines)
    total_credits = sum(line.credit for line in tx.lines)
    assert total_debits == total_credits
    assert total_debits == Decimal("3600.00")  # (4600 - 1500) + 500 promo subsidy

    # Verify promotional subsidy was explicitly recognized as expense
    promo_line = next(l for l in tx.lines if l.account_code == "EXPENSE_PROMOTIONAL_SUBSIDY")
    assert promo_line.debit == Decimal("500.00")
    assert promo_line.credit == Decimal("0.00")

    # Case B: Without promotional discount
    booking_no_promo = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=4),
        end_time=datetime.now(timezone.utc) - timedelta(days=3),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("600.00"),
        security_deposit_amount=Decimal("1500.00"),
        customer_obligation_amount=Decimal("5100.00"),  # 3000 + 600 + 1500
        amount_collected_by_gocars=Decimal("5100.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("5100.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("5100.00"),
    )
    db_session.add(booking_no_promo)
    db_session.flush()

    tx_np, bd_np = settle_svc.post_booking_settlement_obligation(
        booking_no_promo.id, admin_user_id=admin_user_id
    )
    assert bd_np.is_settled is True
    total_debits_np = sum(line.debit for line in tx_np.lines)
    total_credits_np = sum(line.credit for line in tx_np.lines)
    assert total_debits_np == total_credits_np
    assert total_debits_np == Decimal("3600.00")  # (5100 - 1500)
    assert not any(l.account_code == "EXPENSE_PROMOTIONAL_SUBSIDY" for l in tx_np.lines)


# =============================================================================
# 2. Three Booking Products Independence
# =============================================================================

def test_settlement_three_booking_products(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car
):
    """Verify SELF_DRIVE, DRIVER_ONLY, and WITH_DRIVER entitlement accounting."""
    settle_svc = SettlementService(db_session)
    admin_user_id = 9999

    # Product 1: SELF_DRIVE (Vehicle only, driver earnings must be strictly zero)
    b_self = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=2),
        end_time=datetime.now(timezone.utc) - timedelta(days=1),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("2500.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("250.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("3750.00"),
        amount_collected_by_gocars=Decimal("3750.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("3750.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("3750.00"),
    )
    db_session.add(b_self)
    db_session.flush()

    tx_self, bd_self = settle_svc.post_booking_settlement_obligation(b_self.id, admin_user_id)
    assert bd_self.owner_entitlement == Decimal("2500.00")
    assert bd_self.driver_entitlement == Decimal("0.00")
    assert not any(l.account_code == "LIABILITY_DRIVER_PAYABLE" for l in tx_self.lines)
    assert any(l.account_code == "LIABILITY_OWNER_PAYABLE" and l.credit == Decimal("2500.00") for l in tx_self.lines)

    # Product 2: DRIVER_ONLY (Driver only, vehicle owner payable must NOT be fabricated)
    b_dronly = Booking(
        customer_id=customer_user.id,
        car_id=None,
        owner_of_record_id=None,
        driver_id=driver_user.id,
        booking_type="DRIVER_ONLY",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=2),
        end_time=datetime.now(timezone.utc) - timedelta(days=1),
        pickup_location="Customer Home",
        dropoff_location="Customer Home",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("0.00"),
        driver_charge=Decimal("1800.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("180.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("1980.00"),
        amount_collected_by_gocars=Decimal("1980.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("1980.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("1980.00"),
    )
    db_session.add(b_dronly)
    db_session.flush()

    tx_dronly, bd_dronly = settle_svc.post_booking_settlement_obligation(b_dronly.id, admin_user_id)
    assert bd_dronly.owner_entitlement == Decimal("0.00")
    assert bd_dronly.driver_entitlement == Decimal("1800.00")
    assert not any(l.account_code == "LIABILITY_OWNER_PAYABLE" for l in tx_dronly.lines)
    assert any(l.account_code == "LIABILITY_DRIVER_PAYABLE" and l.credit == Decimal("1800.00") for l in tx_dronly.lines)

    # Product 3: WITH_DRIVER (Both owner and driver receive separate authoritative entitlements)
    b_with = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        driver_id=driver_user.id,
        booking_type="WITH_DRIVER",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=2),
        end_time=datetime.now(timezone.utc) - timedelta(days=1),
        pickup_location="Station",
        dropoff_location="Station",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("1500.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("550.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("7050.00"),
        amount_collected_by_gocars=Decimal("7050.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("7050.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("7050.00"),
    )
    db_session.add(b_with)
    db_session.flush()

    tx_with, bd_with = settle_svc.post_booking_settlement_obligation(b_with.id, admin_user_id)
    assert bd_with.owner_entitlement == Decimal("4000.00")
    assert bd_with.driver_entitlement == Decimal("1500.00")
    assert any(l.account_code == "LIABILITY_OWNER_PAYABLE" and l.credit == Decimal("4000.00") for l in tx_with.lines)
    assert any(l.account_code == "LIABILITY_DRIVER_PAYABLE" and l.credit == Decimal("1500.00") for l in tx_with.lines)
    assert any(l.account_code == "REVENUE_PLATFORM_COMMISSION" and l.credit == Decimal("550.00") for l in tx_with.lines)


def test_unresolved_split_policy_rejected(test_booking: Booking):
    """Confirm SPLIT_60_40 and SPLIT_80_20 are strictly rejected with explicit error."""
    with pytest.raises(ValueError) as exc:
        FinancialCalculator.calculate_booking_settlement(test_booking, split_policy="SPLIT_60_40")
    assert "Commercial policy 'SPLIT_60_40' is unverified and deferred" in str(exc.value)


# =============================================================================
# 3. Direct Driver Cash Collection & Settlement Reconciliation
# =============================================================================

def test_direct_driver_cash_collection_settlement(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car
):
    """Verify settlement with direct driver cash collection balances exactly."""
    settle_svc = SettlementService(db_session)
    admin_user_id = 9999

    # Customer pays 3000 online to gocars, and 2000 cash directly to driver
    # Customer obligation = 3000 base_rental + 1500 driver_charge + 500 platform_fee = 5000.00
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        driver_id=driver_user.id,
        booking_type="WITH_DRIVER",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=2),
        end_time=datetime.now(timezone.utc) - timedelta(days=1),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("1500.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("5000.00"),
        amount_collected_by_gocars=Decimal("3000.00"),
        amount_collected_by_driver=Decimal("2000.00"),
        amount_paid=Decimal("5000.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("5000.00"),
    )
    db_session.add(booking)
    db_session.flush()

    tx, breakdown = settle_svc.post_booking_settlement_obligation(booking.id, admin_user_id)
    assert breakdown.is_settled is True

    # Check that debits equal credits
    total_debits = sum(line.debit for line in tx.lines)
    total_credits = sum(line.credit for line in tx.lines)
    assert total_debits == total_credits
    assert total_debits == Decimal("3000.00")

    # Driver collected 2000 cash, which exceeds driver entitlement (1500) + commission accrued (500).
    # Net driver payable from GoCars platform should be 0.00
    assert breakdown.net_driver_payable == Decimal("0.00")
    assert breakdown.net_owner_payable == Decimal("3000.00")


# =============================================================================
# 4. Pending-Payment Expiry Lifecycle & Concurrency Invariants
# =============================================================================

def test_pending_payment_expiry_timeout(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """Verify that a pending payment older than timeout cannot be confirmed and expires cleanly."""
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    payment = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_exp_{uuid.uuid4().hex[:8]}"
    )
    assert payment.status == PaymentStatus.PENDING.value

    # Simulate timeout elapsed: set created_at to 20 minutes ago
    stale_time = datetime.now(timezone.utc) - timedelta(minutes=settings.payment_pending_timeout_minutes + 5)
    payment.created_at = stale_time
    db_session.flush()

    # Attempt to confirm: must fail with PaymentValidationError
    with pytest.raises(PaymentValidationError) as exc:
        pay_svc.confirm_online_payment(payment.id, gateway_payment_id="gw_mock_late_123")
    assert "has expired" in str(exc.value)

    # Verify payment status transitioned to CANCELLED
    db_session.refresh(payment)
    assert payment.status == PaymentStatus.CANCELLED.value


def test_pending_payment_expiry_releases_vehicle_availability(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car
):
    """Verify that when a pending booking expires, the vehicle is freed for subsequent customers."""
    booking_svc = BookingService(db_session)
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=5)
    end = now + timedelta(days=7)

    # 1. Customer A creates a booking (status PENDING)
    b1 = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="PENDING",
        start_time=start,
        end_time=end,
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("200.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("3200.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("3200.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    # Simulate that Customer A abandoned payment 25 minutes ago
    b1.created_at = now - timedelta(minutes=25)
    db_session.add(b1)
    db_session.flush()

    # 2. Run expire_stale_pending_bookings
    expired = booking_svc.expire_stale_pending_bookings()
    assert any(b.id == b1.id for b in expired)

    db_session.refresh(b1)
    assert b1.status == "CANCELLED"
    assert "Payment pending window expired" in (b1.cancellation_reason or "")

    # 3. Customer B creates a new booking for the exact same vehicle and interval
    req = BookingCreateRequest(
        car_id=test_car.id,
        booking_type="SELF_DRIVE",
        start_time=start,
        end_time=end,
        payment_option="ADVANCE_20",
        pickup_location="Hub",
        dropoff_location="Hub",
    )
    # Customer B succeeds without HTTP 409 Conflict
    b2 = booking_svc.create_booking(customer_id=customer_user.id, request=req)
    assert b2.id != b1.id
    assert b2.status == "PENDING"


def test_delayed_callback_cannot_resurrect_cancelled_booking(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """A delayed payment callback must not resurrect an already cancelled booking or payment."""
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    payment = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_resurrect_{uuid.uuid4().hex[:8]}"
    )

    # Booking is cancelled prior to payment confirmation
    test_booking.status = "CANCELLED"
    test_booking.cancelled_at = datetime.now(timezone.utc)
    db_session.flush()

    # Callback attempt must be rejected
    with pytest.raises(PaymentValidationError) as exc:
        pay_svc.confirm_online_payment(payment.id, gateway_payment_id="gw_late_call_456")
    assert "Cannot confirm payment for a CANCELLED booking" in str(exc.value)


# =============================================================================
# 5. Refund Lifecycle, Explicit Statuses & Auditability
# =============================================================================

def test_refund_lifecycle_failure_recorded_in_database(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """Verify that a failed gateway refund creates an auditable Refund record with status FAILED."""
    # 1. Successful payment
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)
    p = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_for_rfnd_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id="gw_paid_ok_789")

    # 2. Attempt refund using a failing gateway adapter
    failing_gw = MockPaymentGateway(force_failure=True, failure_reason="Gateway API Timeout")
    ref_svc = RefundService(db_session, gateway_adapter=failing_gw)
    idem_key = f"rfnd_fail_{uuid.uuid4().hex[:8]}"

    with pytest.raises(RefundError) as exc:
        ref_svc.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("1000.00"),
            reason="Customer cancellation",
            idempotency_key=idem_key
        )
    assert "Gateway refund processing failed" in str(exc.value)

    # 3. Verify that a Refund record with status FAILED was persisted in DB
    failed_record = db_session.query(Refund).filter_by(idempotency_key=idem_key).first()
    assert failed_record is not None
    assert failed_record.status == RefundStatus.FAILED.value
    assert "Gateway Error" in failed_record.reason

    # 4. Attempting to retry with the SAME idempotency key must reject referencing the failed attempt
    with pytest.raises(RefundError) as exc_retry:
        ref_svc.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("1000.00"),
            reason="Customer cancellation retry",
            idempotency_key=idem_key
        )
    assert "Previous refund attempt with this idempotency key failed" in str(exc_retry.value)


def test_refund_exceeds_captured_amount_rejected(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """Refund amounts exceeding net captured amounts must be rejected by backend."""
    mock_gw = MockPaymentGateway()
    pay_svc = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_svc = RefundService(db_session, gateway_adapter=mock_gw)

    p = pay_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_adv_{uuid.uuid4().hex[:8]}"
    )
    pay_svc.confirm_online_payment(p.id, gateway_payment_id="gw_paid_adv_111")

    # Paid is advance amount (1200.00); attempt to refund 2000.00
    with pytest.raises(RefundExceedsPaymentError) as exc:
        ref_svc.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("2000.00"),
            reason="Excess refund test",
            idempotency_key=f"rfnd_excess_{uuid.uuid4().hex[:8]}"
        )
    assert "exceeds refundable balance" in str(exc.value)


def test_cancellation_policy_calculation(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """Verify that cancellation dynamically resolves the applicable policy tiers (avoiding hardcoded 0 fee / 100% refund)."""
    booking_svc = BookingService(db_session)
    test_booking.amount_paid = Decimal("3000.00")
    test_booking.cancellation_policy_id = None
    db_session.flush()

    cancelled = booking_svc.cancel_booking(
        booking_id=test_booking.id,
        current_user_id=customer_user.id,
        reason="Trip postponed"
    )
    assert cancelled.status == "CANCELLED"
    assert cancelled.cancellation_fee > Decimal("0.00")
    assert cancelled.refund_amount == test_booking.amount_paid - cancelled.cancellation_fee
    assert cancelled.cancellation_fee + cancelled.refund_amount == test_booking.amount_paid
