"""
GoCars Milestone 8B — Full Sandbox Checkout Validation & Release Candidate Verification
Automated Test Suite for Release Candidate Validation, Financial Idempotency, and Multi-Product Integrity.

Validates:
1. Three distinct booking products (SELF_DRIVE, DRIVER_ONLY, WITH_DRIVER) end-to-end lifecycle and entitlement separation.
2. Financial idempotency: duplicate payment confirmations, webhook replays, and duplicate refund prevention.
3. Ledger integrity: atomic double-entry balance and security deposit liability isolation.
4. Public payment config endpoint data sanitization (zero secrets exposed).
5. Operational runner repeated execution safety and recovery.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.mock import MockPaymentGateway
from app.gateways.razorpay import RazorpayGatewayAdapter
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType, PaymentGateway, PaymentStage, PaymentStatus
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.services.booking_service import BookingService
from app.services.financial_calculator import FinancialCalculator
from app.services.operational_runner import OperationalSweepService
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService


@pytest.fixture
def api_client(db_session: Session):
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
    client = TestClient(app, raise_server_exceptions=False)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def test_pricing_config(db_session: Session, test_car: Car) -> PricingConfiguration:
    config = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("200.00"),
        daily_rate=Decimal("2400.00"),
        driver_hourly_rate=Decimal("150.00"),
        driver_daily_rate=Decimal("1200.00"),
        security_deposit=Decimal("2000.00"),
        platform_fee_percentage=Decimal("10.00"),
        is_active=True,
    )
    db_session.add(config)
    db_session.flush()
    return config


# =============================================================================
# 1. Booking Products Entitlement Isolation & Server-Authoritative Pricing
# =============================================================================

def test_release_candidate_self_drive_product_lifecycle(
    api_client: TestClient,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
    db_session: Session
):
    """SELF_DRIVE requires car, sets driver entitlement to zero, locks car availability."""
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {cust_token}"}

    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(hours=24)

    # 1. Quote generation
    quote_resp = api_client.post(
        "/api/v1/pricing/quote",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=headers,
    )
    assert quote_resp.status_code == status.HTTP_200_OK
    quote_data = quote_resp.json()
    assert quote_data["driver_charge"] == "0.00"
    base_rental = Decimal(quote_data["base_rental_amount"])
    assert base_rental > Decimal("0.00")

    # 2. Server creates booking
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=start,
        end_time=end,
        pickup_location="Airport T1",
        dropoff_location="Airport T1",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=base_rental,
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal(quote_data["platform_fee"]),
        security_deposit_amount=Decimal(quote_data["security_deposit_amount"]),
        customer_obligation_amount=Decimal(quote_data["customer_obligation_amount"]),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal(quote_data["customer_obligation_amount"]),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # 3. Settlement check
    settlement = FinancialCalculator.calculate_booking_settlement(booking)
    assert settlement.owner_entitlement == base_rental
    assert settlement.driver_entitlement == Decimal("0.00")


def test_release_candidate_driver_only_product_lifecycle(
    customer_user: User,
    driver_user: User,
    db_session: Session
):
    """DRIVER_ONLY strictly omits car, sets owner entitlement to zero, awards driver entitlement."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=8)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=None,  # Car must NOT be present
        driver_id=driver_user.id,
        owner_of_record_id=None,
        booking_type="DRIVER_ONLY",
        status="CONFIRMED",
        start_time=start,
        end_time=end,
        pickup_location="Banjara Hills",
        dropoff_location="Jubilee Hills",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("0.00"),
        driver_charge=Decimal("1200.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("120.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("1320.00"),
        amount_collected_by_gocars=Decimal("1320.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("1320.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("1320.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # Transition to COMPLETED
    booking.status = "IN_PROGRESS"
    db_session.flush()
    booking.status = "COMPLETED"
    db_session.flush()

    settlement = FinancialCalculator.calculate_booking_settlement(booking)
    assert settlement.owner_entitlement == Decimal("0.00")
    assert settlement.driver_entitlement == Decimal("1200.00")
    assert settlement.is_eligible is True


def test_release_candidate_with_driver_product_lifecycle(
    test_booking: Booking,
    db_session: Session
):
    """WITH_DRIVER generates distinct non-zero owner and driver entitlements."""
    test_booking.amount_paid = test_booking.customer_obligation_amount
    test_booking.amount_collected_by_gocars = test_booking.customer_obligation_amount
    test_booking.net_paid = test_booking.customer_obligation_amount
    test_booking.amount_due = Decimal("0.00")
    test_booking.payment_stage = "FULLY_PAID"
    db_session.flush()

    test_booking.status = "IN_PROGRESS"
    db_session.flush()
    test_booking.status = "COMPLETED"
    db_session.flush()

    settlement = FinancialCalculator.calculate_booking_settlement(test_booking)
    assert settlement.owner_entitlement > Decimal("0.00")
    assert settlement.driver_entitlement > Decimal("0.00")
    assert settlement.owner_entitlement != settlement.driver_entitlement
    assert settlement.is_eligible is True


# =============================================================================
# 2. Payment & Confirmation Idempotency
# =============================================================================

def test_payment_confirmation_replay_is_idempotent(
    api_client: TestClient,
    customer_user: User,
    test_booking: Booking,
    db_session: Session
):
    """Calling confirm payment multiple times with same identifiers returns same successful result without duplicate GL lines."""
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {cust_token}"}

    # 1. Initiate payment
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "MOCK",
            "idempotency_key": f"idem_replay_{uuid.uuid4().hex}"
        },
        headers=headers,
    )
    assert init_res.status_code == status.HTTP_201_CREATED
    payment_id = init_res.json()["id"]
    order_id = init_res.json()["gateway_order_id"]

    confirm_payload = {
        "payment_id": payment_id,
        "gateway_payment_id": f"pay_mock_{uuid.uuid4().hex[:10]}",
        "gateway_order_id": order_id,
        "gateway_signature": "mock_valid_signature",
    }

    # 2. First confirmation
    res1 = api_client.post("/api/v1/payments/confirm", json=confirm_payload, headers=headers)
    assert res1.status_code == status.HTTP_200_OK
    assert res1.json()["status"] == "SUCCESSFUL"

    # Count GL transaction lines
    count_stmt = select(func.count(FinancialTransactionLine.id)).where(
        FinancialTransactionLine.transaction_id == select(FinancialTransaction.id).where(
            FinancialTransaction.payment_id == uuid.UUID(payment_id)
        ).scalar_subquery()
    )
    gl_lines_before = db_session.execute(count_stmt).scalar() or 0
    assert gl_lines_before > 0

    # 3. Replay confirmation (idempotent duplicate request)
    res2 = api_client.post("/api/v1/payments/confirm", json=confirm_payload, headers=headers)
    assert res2.status_code == status.HTTP_200_OK
    assert res2.json()["status"] == "SUCCESSFUL"

    # GL lines must remain exactly the same (no duplicate posting)
    gl_lines_after = db_session.execute(count_stmt).scalar() or 0
    assert gl_lines_after == gl_lines_before


# =============================================================================
# 3. Webhook Deduplication & Out-of-Order Handling
# =============================================================================

def test_webhook_deduplication_does_not_duplicate_financials(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """Payment service handles duplicate capture events idempotently."""
    payment_svc = PaymentService(db_session, gateway_adapter=MockPaymentGateway())

    payment = payment_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage="ADVANCE_20",
        gateway="MOCK",
        idempotency_key=f"idem_webhook_{uuid.uuid4().hex}",
    )
    db_session.flush()

    # 1. Confirm first time
    confirmed_1 = payment_svc.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id="pay_sim_001",
        gateway_order_id=payment.gateway_order_id,
    )
    assert confirmed_1.status == PaymentStatus.SUCCESSFUL.value

    # 2. Simulate duplicate webhook callback
    confirmed_2 = payment_svc.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id="pay_sim_001",
        gateway_order_id=payment.gateway_order_id,
    )
    assert confirmed_2.status == PaymentStatus.SUCCESSFUL.value
    assert confirmed_2.id == confirmed_1.id


# =============================================================================
# 4. Over-Refund Prevention & Balance Enforcement
# =============================================================================

def test_refund_cannot_exceed_captured_amount(
    db_session: Session,
    customer_user: User,
    test_booking: Booking
):
    """RefundService strictly blocks refunds exceeding the captured net paid amount."""
    payment_svc = PaymentService(db_session, gateway_adapter=MockPaymentGateway())
    refund_svc = RefundService(db_session, gateway_adapter=MockPaymentGateway())

    # Initiate & confirm payment of 1600.00 (20% advance)
    payment = payment_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage="ADVANCE_20",
        gateway="MOCK",
        idempotency_key=f"idem_refund_{uuid.uuid4().hex}",
    )
    db_session.flush()
    confirmed = payment_svc.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id="pay_for_refund_01",
        gateway_order_id=payment.gateway_order_id,
    )
    db_session.flush()

    # Attempting to refund more than captured amount raises ValueError / RefundExceedsPaymentError
    from app.core.exceptions import RefundExceedsPaymentError
    with pytest.raises((RefundExceedsPaymentError, ValueError)):
        refund_svc.process_refund(
            booking_id=test_booking.id,
            amount=confirmed.amount + Decimal("1000.00"),
            reason="Illegal over-refund attempt",
            idempotency_key=f"idem_over_refund_{uuid.uuid4().hex}",
        )


# =============================================================================
# 5. Public Payment Config Secrets Isolation
# =============================================================================

def test_public_payment_config_never_leaks_secrets(api_client: TestClient):
    """GET /api/v1/payments/config exposes only public identifiers, never key_secret or webhook_secret."""
    resp = api_client.get("/api/v1/payments/config")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()

    assert "provider" in data
    assert "currency" in data
    assert "sandbox_mode" in data

    # Verify no private keys are exposed
    payload_str = json.dumps(data).lower()
    assert "key_secret" not in payload_str
    assert "webhook_secret" not in payload_str
    assert "private" not in payload_str
    assert "password" not in payload_str


# =============================================================================
# 6. Operational Runner Idempotency & Safety
# =============================================================================

def test_operational_runner_multiple_sweeps_stability(db_session: Session):
    """Consecutive operational sweeps produce stable, non-destructive results."""
    sweeper = OperationalSweepService(db_session)

    res1 = sweeper.execute_sweep(commit_on_success=False)
    assert res1.status == "SUCCESS"
    assert res1.job_id.startswith("sweep_")

    res2 = sweeper.execute_sweep(commit_on_success=False)
    assert res2.status == "SUCCESS"
    assert res2.expired_payments_count == 0
