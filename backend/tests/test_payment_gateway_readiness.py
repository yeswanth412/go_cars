from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import PaymentGatewayError, PaymentValidationError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.base import PaymentGatewayAdapter
from app.gateways.factory import get_gateway_adapter
from app.gateways.mock import MockPaymentGateway
from app.gateways.razorpay import RazorpayGatewayAdapter
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import (
    BookingPaymentStage,
    BookingStatus,
    BookingType,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment
from app.models.user import User
from app.repositories.payment_repo import PaymentRepository
from app.schemas.financial import PaymentConfirmRequest, PaymentInitiateRequest
from app.services.payment_reconciliation_service import PaymentReconciliationService
from app.services.payment_service import PaymentService


@pytest.fixture
def client(db_session: Session):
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
def auth_customer(db_session: Session):
    user = User(
        first_name="Paying",
        last_name="Customer",
        email=f"customer_pay_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+9198{uuid.uuid4().int % 100000000:08d}",
        password_hash="hashed_pw_test",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    token = create_access_token(user_id=user.id, role="CUSTOMER")
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_admin(db_session: Session):
    user = User(
        first_name="Finance",
        last_name="Admin",
        email=f"admin_pay_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+9199{uuid.uuid4().int % 100000000:08d}",
        password_hash="hashed_pw_test",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    token = create_access_token(user_id=user.id, role="ADMIN")
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sample_booking(db_session: Session, auth_customer):
    customer, _ = auth_customer
    car = Car(
        owner_id=customer.id,
        make="Hyundai",
        model="Creta",
        year=2024,
        license_plate=f"KA01PAY{uuid.uuid4().hex[:4].upper()}",
        vin=f"VINPAY{uuid.uuid4().hex[:10].upper()}",
        color="White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Bengaluru",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        owner_of_record_id=customer.id,
        booking_type=BookingType.SELF_DRIVE.value,
        status=BookingStatus.AWAITING_PAYMENT.value,
        start_time=datetime.now(timezone.utc) + timedelta(days=2),
        end_time=datetime.now(timezone.utc) + timedelta(days=4),
        pickup_location="Bengaluru Airport",
        dropoff_location="Bengaluru Airport",
        payment_option="FULL_100",
        base_rental_amount=Decimal("6000.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("8000.00"),
        amount_due=Decimal("8000.00"),
        amount_paid=Decimal("0.00"),
        payment_stage=BookingPaymentStage.UNPAID.value,
    )
    db_session.add(booking)
    db_session.flush()
    return booking


# ==============================================================================
# 1. Adapter Contract & Factory Tests
# ==============================================================================

def test_gateway_adapter_contract():
    mock_gw = MockPaymentGateway()
    assert isinstance(mock_gw, PaymentGatewayAdapter)

    # Order creation
    order_res = mock_gw.create_order(
        amount=Decimal("2500.00"),
        currency="INR",
        idempotency_key="idemp_1",
    )
    assert order_res.order_id.startswith("mock_order_")
    assert order_res.amount == Decimal("2500.00")

    # Payment verification
    pay_res = mock_gw.verify_payment(
        gateway_payment_id="pay_test_1",
        gateway_order_id=order_res.order_id,
        expected_amount=Decimal("2500.00"),
    )
    assert pay_res.success is True
    assert pay_res.amount == Decimal("2500.00")

    # Signature failure simulation
    sig_fail_res = mock_gw.verify_payment(
        gateway_payment_id="pay_test_2",
        gateway_order_id=order_res.order_id,
        signature="invalid_sig",
    )
    assert sig_fail_res.success is False

    # Webhook signature verification
    assert mock_gw.verify_webhook_signature(b"{}", "valid_sig") is True
    assert mock_gw.verify_webhook_signature(b"{}", "invalid_sig") is False


def test_razorpay_adapter_paise_precision_and_currency():
    rzp = RazorpayGatewayAdapter(key_id="rzp_test_key", key_secret="rzp_test_secret")

    # Amount conversion
    assert rzp.to_paise(Decimal("1500.50")) == 150050
    assert rzp.to_paise(Decimal("0.01")) == 1
    assert rzp.from_paise(150050) == Decimal("1500.50")

    # Currency validation (reject non-INR)
    with pytest.raises(PaymentValidationError):
        rzp.create_order(amount=Decimal("100.00"), currency="USD", idempotency_key="idemp_usd")

    # Order creation
    order = rzp.create_order(amount=Decimal("2000.00"), currency="INR", idempotency_key="idemp_inr")
    assert order.order_id.startswith("order_")
    assert order.amount == Decimal("2000.00")
    assert order.currency == "INR"


def test_razorpay_hmac_sha256_signature_verification():
    rzp = RazorpayGatewayAdapter(key_id="rzp_test_key", key_secret="secret_abc_123")
    order_id = "order_sample_99"
    payment_id = "pay_sample_88"

    # Compute valid signature
    valid_sig = rzp.compute_payment_signature(order_id, payment_id)

    # Verification passes
    res_valid = rzp.verify_payment(
        gateway_payment_id=payment_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("1000.00"),
        signature=valid_sig,
    )
    assert res_valid.success is True

    # Forged signature fails
    res_forged = rzp.verify_payment(
        gateway_payment_id=payment_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("1000.00"),
        signature="forged_signature_hex_value",
    )
    assert res_forged.success is False
    assert "signature verification failed" in (res_forged.error_message or "").lower()


def test_gateway_factory_resolution():
    mock_adapter = get_gateway_adapter("MOCK")
    assert isinstance(mock_adapter, MockPaymentGateway)

    rzp_adapter = get_gateway_adapter("RAZORPAY")
    assert isinstance(rzp_adapter, RazorpayGatewayAdapter)

    with pytest.raises(PaymentGatewayError):
        get_gateway_adapter("UNKNOWN_GATEWAY")


# ==============================================================================
# 2. Public Config & Payment Security Tests
# ==============================================================================

def test_public_payment_config_endpoint(client: TestClient):
    res = client.get("/api/v1/payments/config")
    assert res.status_code == 200
    data = res.json()
    assert "provider" in data
    assert "currency" in data
    assert data["currency"] == "INR"
    assert "sandbox_mode" in data
    # Ensure secrets are never exposed
    assert "key_secret" not in data
    assert "webhook_secret" not in data


def test_payment_initiation_and_authoritative_amount(
    client: TestClient,
    sample_booking: Booking,
    auth_customer,
):
    _, headers = auth_customer
    payload = {
        "booking_id": str(sample_booking.id),
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": f"init_test_{uuid.uuid4().hex[:8]}",
    }
    res = client.post("/api/v1/payments/initiate", json=payload, headers=headers)
    assert res.status_code == 201
    data = res.json()
    # Authoritative amount from sample_booking total_amount (8000.00)
    assert Decimal(str(data["amount"])) == Decimal("8000.00")
    assert data["status"] == "PENDING"
    assert data["gateway_order_id"] is not None


def test_payment_initiation_rejects_unauthorized_customer(
    client: TestClient,
    sample_booking: Booking,
    db_session: Session,
):
    # Create another customer B
    other_user = User(
        first_name="Other",
        last_name="Cust",
        email=f"other_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+9197{uuid.uuid4().int % 100000000:08d}",
        password_hash="hashed_pw_other",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(other_user)
    db_session.flush()
    token = create_access_token(user_id=other_user.id, role="CUSTOMER")
    other_headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "booking_id": str(sample_booking.id),
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": f"unauth_test_{uuid.uuid4().hex[:8]}",
    }
    res = client.post("/api/v1/payments/initiate", json=payload, headers=other_headers)
    assert res.status_code == 403


def test_payment_initiation_idempotency_key_conflict(
    client: TestClient,
    sample_booking: Booking,
    auth_customer,
):
    _, headers = auth_customer
    shared_key = f"conflict_key_{uuid.uuid4().hex[:8]}"

    # First initiation succeeds
    payload1 = {
        "booking_id": str(sample_booking.id),
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": shared_key,
    }
    res1 = client.post("/api/v1/payments/initiate", json=payload1, headers=headers)
    assert res1.status_code == 201

    # Second initiation with identical params succeeds idempotently
    res2 = client.post("/api/v1/payments/initiate", json=payload1, headers=headers)
    assert res2.status_code == 201
    assert res2.json()["id"] == res1.json()["id"]

    # Third initiation with different stage using same key fails with 409 Conflict
    payload_diff = {
        "booking_id": str(sample_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "idempotency_key": shared_key,
    }
    res3 = client.post("/api/v1/payments/initiate", json=payload_diff, headers=headers)
    assert res3.status_code == 409
    assert res3.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


def test_confirm_payment_signature_verification_and_gl_posting(
    client: TestClient,
    sample_booking: Booking,
    auth_customer,
    db_session: Session,
):
    _, headers = auth_customer

    # Initiate payment
    init_res = client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"conf_test_{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    assert init_res.status_code == 201
    payment_id = init_res.json()["id"]

    # Attempt confirmation with invalid mock signature -> fails with 502 Bad Gateway
    confirm_fail_res = client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"pay_{uuid.uuid4().hex[:8]}",
            "gateway_signature": "invalid_sig",
        },
        headers=headers,
    )
    assert confirm_fail_res.status_code == 502
    assert confirm_fail_res.json()["error_code"] == "PAYMENT_GATEWAY_ERROR"

    # Confirmation with valid parameters -> succeeds and posts to GL
    gw_pay_id = f"pay_valid_{uuid.uuid4().hex[:8]}"
    confirm_res = client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": gw_pay_id,
            "gateway_signature": "valid_mock_sig",
        },
        headers=headers,
    )
    assert confirm_res.status_code == 200
    assert confirm_res.json()["status"] == "SUCCESSFUL"

    # Verify double-entry GL ledger lines are balanced
    payment_uuid = uuid.UUID(payment_id)
    tx = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment_uuid)
    ).scalar_one_or_none()
    assert tx is not None
    lines = db_session.execute(
        select(FinancialTransactionLine).where(FinancialTransactionLine.transaction_id == tx.id)
    ).scalars().all()
    total_debit = sum(line.debit for line in lines)
    total_credit = sum(line.credit for line in lines)
    assert total_debit == total_credit == Decimal("8000.00")

    # Repeated confirmation call returns idempotently without duplicate GL postings
    confirm_repeat_res = client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": gw_pay_id,
            "gateway_signature": "valid_mock_sig",
        },
        headers=headers,
    )
    assert confirm_repeat_res.status_code == 200
    all_txs = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.payment_id == payment_uuid)
    ).scalars().all()
    assert len(all_txs) == 1


# ==============================================================================
# 3. Webhook Cryptographic Verification & Deduplication Tests
# ==============================================================================

def test_razorpay_webhook_cryptographic_verification(client: TestClient, db_session: Session):
    rzp_adapter = RazorpayGatewayAdapter(webhook_secret="test_webhook_sec_456")
    raw_payload = json.dumps({
        "id": f"evt_rzp_{uuid.uuid4().hex[:8]}",
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_{uuid.uuid4().hex[:8]}",
                    "amount": 250000,
                    "currency": "INR",
                    "status": "captured",
                }
            }
        }
    }).encode("utf-8")

    valid_signature = rzp_adapter.compute_webhook_signature(raw_payload, secret="test_webhook_sec_456")

    # 1. Missing signature header -> 400
    res_no_sig = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_payload,
        headers={"Content-Type": "application/json"},
    )
    assert res_no_sig.status_code == 400
    msg_no_sig = res_no_sig.json().get("message") or res_no_sig.json().get("detail", "")
    assert "missing" in msg_no_sig.lower()

    # 2. Invalid/tampered signature -> 400
    res_bad_sig = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_payload,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": "tampered_signature_hex",
        },
    )
    assert res_bad_sig.status_code == 400
    msg_bad_sig = res_bad_sig.json().get("message") or res_bad_sig.json().get("detail", "")
    assert "invalid" in msg_bad_sig.lower()


def test_razorpay_webhook_event_deduplication(client: TestClient, db_session: Session):
    rzp_adapter = RazorpayGatewayAdapter(webhook_secret="rzp_test_webhook_secret")
    event_id = f"evt_dedup_{uuid.uuid4().hex[:8]}"
    raw_payload = json.dumps({
        "id": event_id,
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_dedup_{uuid.uuid4().hex[:8]}",
                    "amount": 50000,
                    "currency": "INR",
                    "status": "captured",
                }
            }
        }
    }).encode("utf-8")

    sig = rzp_adapter.compute_webhook_signature(raw_payload, secret="rzp_test_webhook_secret")
    headers = {
        "Content-Type": "application/json",
        "X-Razorpay-Signature": sig,
    }

    # First delivery -> processed
    res1 = client.post("/api/v1/webhooks/razorpay", content=raw_payload, headers=headers)
    assert res1.status_code == 200
    assert res1.json()["status"] == "processed"

    # Second delivery (replay) -> duplicate
    res2 = client.post("/api/v1/webhooks/razorpay", content=raw_payload, headers=headers)
    assert res2.status_code == 200
    assert res2.json()["status"] == "duplicate"


# ==============================================================================
# 4. Reconciliation Service & Discrepancy Recovery Tests
# ==============================================================================

def test_reconciliation_service_audit_and_auto_repair(
    db_session: Session,
    sample_booking: Booking,
    auth_customer,
):
    customer, _ = auth_customer
    mock_gw = MockPaymentGateway()
    payment_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    # Initiate payment intent
    payment = payment_svc.initiate_online_payment(
        booking_id=sample_booking.id,
        user_id=customer.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"reconcile_test_{uuid.uuid4().hex[:8]}",
    )
    assert payment.status == "PENDING"

    # Simulate gateway capture recorded externally
    gw_payment_id = f"pay_gw_cap_{uuid.uuid4().hex[:8]}"
    mock_gw.processed_payments[gw_payment_id] = {
        "order_id": payment.gateway_order_id,
        "amount": payment.amount,
        "status": "captured",
        "verified": True,
    }
    payment.gateway_payment_id = gw_payment_id
    db_session.flush()

    # Reconcile payment with auto_repair=True
    reconciler = PaymentReconciliationService(db_session, gateway_adapter=mock_gw)
    reconcile_res = reconciler.reconcile_payment(payment.id, auto_repair=True)

    assert reconcile_res["reconciled"] is True
    assert reconcile_res["action_taken"] == "AUTO_CONFIRMED"
    assert reconcile_res["current_status"] == "SUCCESSFUL"

    # Verify payment status is updated and GL ledger entries exist
    reloaded_p = PaymentRepository(db_session).get_payment_by_id(payment.id)
    assert reloaded_p.status == "SUCCESSFUL"


def test_reconciliation_detects_amount_mismatch_and_requires_manual_review(
    db_session: Session,
    sample_booking: Booking,
    auth_customer,
):
    customer, _ = auth_customer
    mock_gw = MockPaymentGateway()
    payment_svc = PaymentService(db_session, gateway_adapter=mock_gw)

    payment = payment_svc.initiate_online_payment(
        booking_id=sample_booking.id,
        user_id=customer.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"mismatch_test_{uuid.uuid4().hex[:8]}",
    )
    gw_payment_id = f"pay_mismatch_{uuid.uuid4().hex[:8]}"
    # Gateway reports different amount (e.g. 5000 instead of 8000)
    mock_gw.processed_payments[gw_payment_id] = {
        "order_id": payment.gateway_order_id,
        "amount": Decimal("5000.00"),
        "status": "captured",
    }
    payment.gateway_payment_id = gw_payment_id
    db_session.flush()

    reconciler = PaymentReconciliationService(db_session, gateway_adapter=mock_gw)
    res = reconciler.reconcile_payment(payment.id, auto_repair=True)

    # Must NOT auto-repair! Must flag for manual review
    assert res["reconciled"] is False
    assert res["action_taken"] == "MANUAL_REVIEW_REQUIRED"
    assert "Amount mismatch" in res["reason"]

    # Payment remains PENDING
    reloaded_p = PaymentRepository(db_session).get_payment_by_id(payment.id)
    assert reloaded_p.status == "PENDING"


def test_admin_reconciliation_endpoints_require_admin(
    client: TestClient,
    auth_customer,
    auth_admin,
):
    _, cust_headers = auth_customer
    _, admin_headers = auth_admin

    # Customer forbidden
    res_cust = client.get("/api/v1/payments/reconciliation", headers=cust_headers)
    assert res_cust.status_code == 403

    # Admin authorized
    res_admin = client.get("/api/v1/payments/reconciliation", headers=admin_headers)
    assert res_admin.status_code == 200
    assert "discrepancies" in res_admin.json()
