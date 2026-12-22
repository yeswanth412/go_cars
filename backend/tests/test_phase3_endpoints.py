from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.exceptions import PaymentGatewayError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.base import GatewayOrderResult, GatewayPaymentResult
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import PaymentGateway, PaymentStage, PaymentStatus
from app.models.payment import Payment
from app.models.user import User
from app.models.webhook import ProcessedWebhookEvent
from app.services.payment_service import PaymentService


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


# ==============================================================================
# 1. Authentication & Security Tests (Sections 12 & 13)
# ==============================================================================


def test_endpoint_missing_jwt(client, test_booking: Booking):
    res = client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_no_auth",
        },
    )
    assert res.status_code == 401
    data = res.json()
    assert data["success"] is False
    assert data["error_code"] == "UNAUTHORIZED"


def test_endpoint_invalid_jwt(client, test_booking: Booking):
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": "Bearer not.a.valid.jwt.signature"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_invalid_jwt",
        },
    )
    assert res.status_code == 401
    assert res.json()["error_code"] == "UNAUTHORIZED"


def test_endpoint_expired_jwt(client, test_booking: Booking, customer_user: User):
    expired_token = create_access_token(
        user_id=customer_user.id,
        role="CUSTOMER",
        expires_delta=timedelta(seconds=-60),
    )
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {expired_token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_exp_jwt",
        },
    )
    assert res.status_code == 401
    assert "expired" in res.json()["message"].lower()


def test_endpoint_inactive_user_rejected(client, db_session: Session, test_booking: Booking):
    inactive_user = User(
        first_name="Inactive",
        last_name="Person",
        email=f"inactive_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=False,
    )
    db_session.add(inactive_user)
    db_session.flush()

    token = create_access_token(user_id=inactive_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_inactive",
        },
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "FORBIDDEN"


def test_critical_security_backdoors_rejected(client, test_booking: Booking, customer_user: User):
    """
    CRITICAL SECURITY TEST (Section 13):
    Explicitly proves that X-User-Id, query params, body injection, or spoofed role headers
    cannot bypass or authenticate production requests.
    """
    payload = {
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "RAZORPAY",
        "idempotency_key": "ik_backdoor_probe",
    }

    # 1. X-User-Id header alone must fail
    res1 = client.post("/api/v1/payments/initiate", headers={"X-User-Id": str(customer_user.id)}, json=payload)
    assert res1.status_code == 401

    # 2. Query param ?user_id=... must fail
    res2 = client.post(f"/api/v1/payments/initiate?user_id={customer_user.id}", json=payload)
    assert res2.status_code == 401

    # 3. Injected body field 'user_id' fails (no token -> 401)
    payload_tampered = dict(payload, user_id=customer_user.id)
    res3 = client.post("/api/v1/payments/initiate", json=payload_tampered)
    assert res3.status_code == 401

    # 4. Spoofed role header alone must fail
    res4 = client.post("/api/v1/payments/initiate", headers={"X-Role": "ADMIN"}, json=payload)
    assert res4.status_code == 401


# ==============================================================================
# 2. Authorization Tests (Section 12)
# ==============================================================================


def test_customer_accessing_another_customer_booking_rejected(
    client, db_session: Session, test_booking: Booking
):
    other_customer = User(
        first_name="Other",
        last_name="Customer",
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    db_session.add(other_customer)
    db_session.flush()

    token = create_access_token(user_id=other_customer.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_cross_cust",
        },
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "FORBIDDEN"
    assert "you are not the customer for this booking" in res.json()["message"]


def test_driver_accessing_another_driver_booking_rejected(
    client, db_session: Session, test_booking: Booking
):
    other_driver = User(
        first_name="Other",
        last_name="Driver",
        email=f"other_drv_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(other_driver)
    db_session.flush()

    token = create_access_token(user_id=other_driver.id, role="DRIVER")
    res = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "idempotency_key": "ik_cross_drv",
            "collected_amount": "500.00",
        },
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "FORBIDDEN"
    assert "you are not the assigned driver" in res.json()["message"]


def test_non_driver_cannot_driver_collect(client, test_booking: Booking, customer_user: User):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "idempotency_key": "ik_non_drv",
            "collected_amount": "500.00",
        },
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "FORBIDDEN"


# ==============================================================================
# 3. Payment Endpoints Tests (Section 12)
# ==============================================================================


def test_payment_initiate_success_and_authoritative_derivation(
    client, test_booking: Booking, customer_user: User
):
    """
    Tests payment initiation and verifies:
    1. Status 201 Created.
    2. Authoritative amount derived server-side (ADVANCE_20: (4000+1500-500+1000)*0.20 = 1200.00).
    3. Privacy: gateway_response and internal accounts are NOT exposed.
    """
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": f"ik_init_{uuid.uuid4().hex[:8]}",
        },
    )
    assert res.status_code == 201
    data = res.json()
    assert data["amount"] == "1200.00"
    assert data["payment_stage"] == "ADVANCE_20"
    assert data["status"] == "PENDING"
    assert data["booking_id"] == str(test_booking.id)
    assert "gateway_order_id" in data

    # PRIVACY VERIFICATION
    assert "gateway_response" not in data
    assert "user_id" not in data
    assert "lines" not in data


def test_payment_initiate_client_amount_injection_rejected(
    client, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_tamper",
            "amount": "1.00",  # Client cannot supply amount
        },
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "VALIDATION_ERROR"


def test_payment_initiate_invalid_stage_rejected(
    client, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "BOGUS_STAGE",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_bogus",
        },
    )
    assert res.status_code == 422


def test_payment_initiate_offline_gateway_rejected(
    client, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "OFFLINE_DRIVER",
            "idempotency_key": "ik_offline_init",
        },
    )
    assert res.status_code == 422


def test_payment_confirm_success(
    client, db_session: Session, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    # 1. Initiate
    init_res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "MOCK",
            "idempotency_key": f"ik_conf_{uuid.uuid4().hex[:8]}",
        },
    )
    assert init_res.status_code == 201
    payment_id = init_res.json()["id"]

    # 2. Confirm
    conf_res = client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"pay_gw_{uuid.uuid4().hex[:8]}",
        },
    )
    assert conf_res.status_code == 200
    conf_data = conf_res.json()
    assert conf_data["status"] == "SUCCESSFUL"
    assert conf_data["id"] == payment_id

    # PRIVACY: Gateway response not leaked
    assert "gateway_response" not in conf_data


def test_payment_confirm_gateway_failure(
    client, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    init_res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "MOCK",
            "idempotency_key": f"ik_fail_{uuid.uuid4().hex[:8]}",
        },
    )
    payment_id = init_res.json()["id"]

    # Pass failure gateway prefix
    conf_res = client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": payment_id,
            "gateway_payment_id": "fail_card_verification",
        },
    )
    assert conf_res.status_code == 502
    assert conf_res.json()["error_code"] == "PAYMENT_GATEWAY_ERROR"


def test_payment_idempotency_replay_and_conflict(
    client, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    key = f"ik_idemp_{uuid.uuid4().hex[:8]}"

    body = {
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "RAZORPAY",
        "idempotency_key": key,
    }

    # 1. First call -> 201
    res1 = client.post("/api/v1/payments/initiate", headers={"Authorization": f"Bearer {token}"}, json=body)
    assert res1.status_code == 201
    p_id = res1.json()["id"]

    # 2. Identical replay -> returns 201 with exact same payment ID
    res2 = client.post("/api/v1/payments/initiate", headers={"Authorization": f"Bearer {token}"}, json=body)
    assert res2.status_code == 201
    assert res2.json()["id"] == p_id

    # 3. Conflicting payload with same key -> 409 Conflict
    body_conflict = dict(body, payment_stage="FULL_100")
    res3 = client.post(
        "/api/v1/payments/initiate", headers={"Authorization": f"Bearer {token}"}, json=body_conflict
    )
    assert res3.status_code == 409
    assert res3.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


# ==============================================================================
# 4. Direct Driver Collection Tests (Section 12)
# ==============================================================================


def test_driver_collect_success(
    client, test_booking: Booking, driver_user: User
):
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    key = f"ik_drv_coll_{uuid.uuid4().hex[:8]}"

    res = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "idempotency_key": key,
            "collected_amount": "1500.00",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["amount"] == "1500.00"
    assert data["status"] == "SUCCESSFUL"
    assert data["booking_id"] == str(test_booking.id)
    assert "collected_at" in data

    # PRIVACY VERIFICATION: Driver does not see customer payment tokens or owner settlement
    assert "user_id" not in data
    assert "owner_payable" not in data
    assert "gateway_response" not in data


def test_driver_collect_self_drive_rejected(
    client, db_session: Session, owner_user: User, test_car: Car, driver_user: User, customer_user: User
):
    # Create SELF_DRIVE booking
    self_drive_booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="City",
        dropoff_location="City",
        payment_stage="UNPAID",
        payment_option="FULL_100",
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
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00"),
    )
    db_session.add(self_drive_booking)
    db_session.flush()

    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    res = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(self_drive_booking.id),
            "idempotency_key": "ik_sd_coll",
            "collected_amount": "500.00",
        },
    )
    assert res.status_code == 400
    assert "WITH_DRIVER" in res.json()["message"]


def test_driver_collect_amount_exceeding_due_rejected(
    client, test_booking: Booking, driver_user: User
):
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    res = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "idempotency_key": "ik_excess_drv",
            "collected_amount": "99999.00",  # Exceeds booking amount_due (8000.00)
        },
    )
    assert res.status_code == 400
    assert "exceeds" in res.json()["message"].lower()


# ==============================================================================
# 5. Refund Endpoint Tests (Section 12)
# ==============================================================================


def test_refund_customer_success(
    client, db_session: Session, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    # 1. Pay
    svc = PaymentService(db_session)
    p = svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"ik_p_rf_{uuid.uuid4().hex[:8]}",
    )
    svc.confirm_online_payment(p.id, f"pay_gw_{uuid.uuid4().hex[:8]}")

    # 1b. Cancel booking before customer-initiated refund
    from app.services.booking_service import BookingService
    BookingService(db_session).cancel_booking(
        booking_id=test_booking.id,
        current_user_id=customer_user.id,
        reason="Customer cancellation",
    )

    # 2. Refund
    key = f"ik_rfnd_{uuid.uuid4().hex[:8]}"
    res = client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "amount": "500.00",
            "reason": "Customer cancellation",
            "idempotency_key": key,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["amount"] == "500.00"
    assert data["status"] == "PROCESSED"
    assert data["booking_id"] == str(test_booking.id)
    assert len(data["allocations"]) == 1

    # PRIVACY VERIFICATION: No ledger account codes or gateway internal refund ID leaked
    assert "gateway_refund_id" not in data
    assert "account_code" not in str(data)


def test_refund_unauthorized_customer_rejected(
    client, db_session: Session, test_booking: Booking
):
    unauth_cust = User(
        first_name="Unauth",
        last_name="Cust",
        email=f"unauth_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    db_session.add(unauth_cust)
    db_session.flush()

    token = create_access_token(user_id=unauth_cust.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "amount": "500.00",
            "reason": "Unauthorized refund",
            "idempotency_key": "ik_unauth_rfnd",
        },
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "FORBIDDEN"


def test_refund_admin_success(
    client, db_session: Session, test_booking: Booking, customer_user: User
):
    # Customer pays
    svc = PaymentService(db_session)
    p = svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"ik_p_adm_{uuid.uuid4().hex[:8]}",
    )
    svc.confirm_online_payment(p.id, f"pay_gw_{uuid.uuid4().hex[:8]}")

    # Admin issues refund using an actual ADMIN account
    admin_user = User(
        first_name="Refund",
        last_name="Admin",
        email=f"admin_rf_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()
    admin_token = create_access_token(user_id=admin_user.id, role="ADMIN")
    res = client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "booking_id": str(test_booking.id),
            "amount": "1000.00",
            "reason": "Administrative appeasement refund",
            "idempotency_key": f"ik_adm_rf_{uuid.uuid4().hex[:8]}",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["amount"] == "1000.00"
    assert data["status"] == "PROCESSED"
    # Admin response includes idempotency_key for audit
    assert "idempotency_key" in data


def test_refund_exceeds_paid_amount_rejected(
    client, test_booking: Booking, customer_user: User
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(test_booking.id),
            "amount": "5000.00",  # Booking amount_paid is 0.00
            "reason": "Excess refund",
            "idempotency_key": "ik_excess_rfnd",
        },
    )
    assert res.status_code in (400, 422)


# ==============================================================================
# 6. Webhook Endpoint Tests (Section 12)
# ==============================================================================


def test_webhook_success_new_event(client):
    evt_id = f"evt_{uuid.uuid4().hex[:8]}"
    headers = {
        "X-Gateway-Name": "MOCK",
        "X-Event-ID": evt_id,
        "X-Event-Type": "payment.captured",
    }
    payload = {"payment_id": "pay_123", "amount": 1000}

    # No JWT required for gateway webhook
    res = client.post("/api/v1/webhooks/gateway", headers=headers, json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["status"] == "processed"


def test_webhook_duplicate_event_is_safely_acknowledged(client):
    evt_id = f"evt_dup_{uuid.uuid4().hex[:8]}"
    headers = {
        "X-Gateway-Name": "RAZORPAY",
        "X-Event-ID": evt_id,
        "X-Event-Type": "order.paid",
    }
    payload = {"order_id": "ord_999"}

    # 1. First delivery
    res1 = client.post("/api/v1/webhooks/gateway", headers=headers, json=payload)
    assert res1.status_code == 200
    assert res1.json()["status"] == "processed"

    # 2. Duplicate delivery -> 200 with status="duplicate"
    res2 = client.post("/api/v1/webhooks/gateway", headers=headers, json=payload)
    assert res2.status_code == 200
    assert res2.json()["status"] == "duplicate"


def test_webhook_missing_headers_rejected(client):
    # Missing X-Event-ID
    res = client.post(
        "/api/v1/webhooks/gateway",
        headers={"X-Gateway-Name": "MOCK"},
        json={"data": "test"},
    )
    assert res.status_code == 400
    assert "Missing required gateway webhook headers" in res.json()["message"]


def test_webhook_unsupported_gateway_rejected(client):
    res = client.post(
        "/api/v1/webhooks/gateway",
        headers={
            "X-Gateway-Name": "UNSUPPORTED_GW",
            "X-Event-ID": "evt_unsupp",
            "X-Event-Type": "test",
        },
        json={},
    )
    assert res.status_code == 400
    assert "Unsupported gateway provider" in res.json()["message"]


def test_webhook_handler_failure_leaves_event_retryable(client, db_session: Session):
    evt_id = f"evt_fail_{uuid.uuid4().hex[:8]}"
    headers = {
        "X-Gateway-Name": "MOCK",
        "X-Event-ID": evt_id,
        "X-Event-Type": "charge.failed",
    }
    payload = {"force_handler_failure": True}

    # 1. Trigger simulated handler failure
    res1 = client.post("/api/v1/webhooks/gateway", headers=headers, json=payload)
    assert res1.status_code == 502  # PaymentGatewayError mapped to 502

    # Verify event was NOT recorded as processed in DB
    ev = (
        db_session.query(ProcessedWebhookEvent)
        .filter_by(gateway="MOCK", event_id=evt_id)
        .first()
    )
    assert ev is None, "Failed webhook handler must NOT persist ProcessedWebhookEvent!"

    # 2. Retry with valid handler payload -> succeeds
    payload_retry = {"force_handler_failure": False}
    res2 = client.post("/api/v1/webhooks/gateway", headers=headers, json=payload_retry)
    assert res2.status_code == 200
    assert res2.json()["status"] == "processed"
