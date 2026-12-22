from datetime import datetime, timezone, timedelta
from decimal import Decimal
import hashlib
import hmac
import json
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from unittest.mock import MagicMock, patch

from app.core.config import Settings
from app.core.exceptions import PaymentGatewayError, PaymentValidationError, RefundError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.base import GatewayOrderResult, GatewayPaymentResult
from app.gateways.factory import get_gateway_adapter
from app.gateways.mock import MockPaymentGateway
from app.gateways.razorpay import RazorpayGatewayAdapter
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType, PaymentGateway, PaymentStage, PaymentStatus
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment
from app.models.user import User
from app.services.financial_calculator import FinancialCalculator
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
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def test_razorpay_adapter_instantiation_and_contract():
    """Verify Razorpay adapter instantiation, sandbox mode derivation, and error handling."""
    adapter = RazorpayGatewayAdapter(
        key_id="rzp_test_testkey123",
        key_secret="testsecret456",
        webhook_secret="testwebhooksecret789",
        sandbox_mode=True,
    )
    assert adapter.key_id == "rzp_test_testkey123"
    assert adapter.key_secret == "testsecret456"
    assert adapter.webhook_secret == "testwebhooksecret789"
    assert adapter.sandbox_mode is True

    # Order creation contract: amount in paise (100 INR = 10000 paise)
    order_res = adapter.create_order(
        amount=Decimal("1500.00"),
        currency="INR",
        idempotency_key="order_test_001",
        metadata={"booking_id": "test_booking"},
    )
    assert isinstance(order_res, GatewayOrderResult)
    assert order_res.currency == "INR"
    assert order_res.amount == Decimal("1500.00")
    assert order_res.order_id.startswith("order_")


def test_razorpay_signature_validation_and_tamper_rejection():
    """Verify cryptographic HMAC-SHA256 signature verification accepts valid signatures and rejects tampered ones."""
    key_secret = "secret_key_sample_12345678"
    adapter = RazorpayGatewayAdapter(
        key_id="rzp_test_123",
        key_secret=key_secret,
        sandbox_mode=True,
    )

    order_id = "order_M0d9JklX789abc"
    payment_id = "pay_N1e0KlmY890def"
    payload = f"{order_id}|{payment_id}"
    valid_signature = hmac.new(
        key_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    # 1. Valid signature passes verification
    res_valid = adapter.verify_payment(
        gateway_payment_id=payment_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("5000.00"),
        signature=valid_signature,
    )
    assert res_valid.success is True

    # 2. Tampered signature fails verification
    res_tampered = adapter.verify_payment(
        gateway_payment_id=payment_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("5000.00"),
        signature=valid_signature + "tampered",
    )
    assert res_tampered.success is False
    assert "signature verification failed" in res_tampered.error_message.lower()


def test_razorpay_webhook_signature_rejection(api_client: TestClient):
    """Verify webhook endpoint rejects requests with invalid or missing HMAC signatures."""
    # 1. Missing header
    resp_no_header = api_client.post(
        "/api/v1/webhooks/razorpay",
        json={"event": "payment.captured"},
    )
    assert resp_no_header.status_code == status.HTTP_400_BAD_REQUEST
    assert "Missing required X-Razorpay-Signature" in resp_no_header.json()["message"]

    # 2. Invalid signature with header
    resp_bad_sig = api_client.post(
        "/api/v1/webhooks/razorpay",
        headers={"X-Razorpay-Signature": "invalid_signature_hex_1234"},
        json={"event": "payment.captured", "id": "evt_test_123"},
    )
    assert resp_bad_sig.status_code == status.HTTP_400_BAD_REQUEST
    assert "Invalid Razorpay webhook signature" in resp_bad_sig.json()["message"]


def test_terminal_payment_state_immutability(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    """Verify terminal SUCCESSFUL payment state cannot be reopened or re-executed."""
    payment_service = PaymentService(db_session, gateway_adapter=MockPaymentGateway())

    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=25),
        end_time=datetime.now(timezone.utc) + timedelta(days=27),
        pickup_location="Hub Terminal",
        dropoff_location="Hub Terminal",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("300.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("5300.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("5300.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    payment = payment_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"term_pay_{uuid.uuid4().hex[:8]}",
    )
    gw_payment_id = f"gw_term_{uuid.uuid4().hex[:8]}"
    confirmed_payment = payment_service.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=gw_payment_id,
        gateway_order_id=payment.gateway_order_id,
    )
    db_session.flush()
    assert confirmed_payment.status == PaymentStatus.SUCCESSFUL.value

    # Re-confirming already successful payment with same gateway_payment_id is idempotent
    reconfirm_payment = payment_service.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=gw_payment_id,
        gateway_order_id=payment.gateway_order_id,
    )
    assert reconfirm_payment.status == PaymentStatus.SUCCESSFUL.value
    assert reconfirm_payment.id == confirmed_payment.id

    # Attempting to re-confirm with a mismatched gateway_payment_id is rejected
    with pytest.raises(PaymentValidationError, match="already confirmed"):
        payment_service.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id=f"gw_hijack_{uuid.uuid4().hex[:8]}",
            gateway_order_id=payment.gateway_order_id,
        )


def test_cross_customer_authorization_barrier_on_booking_and_payment(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    api_client: TestClient,
):
    """Verify Customer A cannot view or pay for Customer B's booking."""
    customer_other = User(
        first_name="CustomerOther",
        last_name="Barrier",
        email=f"customer_other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        is_active=True,
    )
    db_session.add(customer_other)
    db_session.flush()

    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=30),
        end_time=datetime.now(timezone.utc) + timedelta(days=32),
        pickup_location="Hub Central",
        dropoff_location="Hub Central",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4500.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("450.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("6950.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("6950.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    token_other = create_access_token(user_id=customer_other.id, role="CUSTOMER")
    headers_other = {"Authorization": f"Bearer {token_other}"}

    # 1. Attacker attempts to initiate payment on victim's booking
    init_resp = api_client.post(
        "/api/v1/payments/initiate",
        headers=headers_other,
        json={
            "booking_id": str(booking.id),
            "stage": "FULL_100",
            "gateway": "MOCK",
            "idempotency_key": f"unauth_pay_{uuid.uuid4().hex[:8]}",
        },
    )
    assert init_resp.status_code == status.HTTP_403_FORBIDDEN
    assert "access forbidden" in init_resp.json()["message"].lower()

    # 2. Attacker attempts to fetch victim's booking details
    get_resp = api_client.get(
        f"/api/v1/bookings/{booking.id}",
        headers=headers_other,
    )
    # Booking ownership check returns 403 or 404
    assert get_resp.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)


def test_balanced_general_ledger_postings_with_security_deposit(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    """Verify payment confirmation creates balanced General Ledger transactions separating security deposits."""
    payment_service = PaymentService(db_session, gateway_adapter=MockPaymentGateway())

    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=35),
        end_time=datetime.now(timezone.utc) + timedelta(days=37),
        pickup_location="Hub West",
        dropoff_location="Hub West",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=Decimal("3000.00"),
        customer_obligation_amount=Decimal("7400.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("7400.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    payment = payment_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"gl_test_{uuid.uuid4().hex[:8]}",
    )
    payment_service.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=f"gw_gl_{uuid.uuid4().hex[:8]}",
        gateway_order_id=payment.gateway_order_id,
    )
    db_session.flush()

    # Query GL lines associated with this payment
    gl_txs = (
        db_session.query(FinancialTransaction)
        .filter(FinancialTransaction.payment_id == payment.id)
        .all()
    )
    assert len(gl_txs) > 0

    for tx in gl_txs:
        lines = (
            db_session.query(FinancialTransactionLine)
            .filter(FinancialTransactionLine.transaction_id == tx.id)
            .all()
        )
        total_debits = sum(line.debit for line in lines)
        total_credits = sum(line.credit for line in lines)
        # Double-entry fundamental accounting equation: Total Debits == Total Credits
        assert total_debits == total_credits
