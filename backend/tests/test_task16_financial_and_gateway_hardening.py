from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.razorpay import RazorpayGatewayAdapter
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import (
    BookingPaymentStage,
    BookingStatus,
    BookingType,
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment, Refund
from app.models.user import User
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate
from app.services.booking_service import BookingService
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService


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


def _create_paid_booking(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    *,
    booking_status: str = BookingStatus.CONFIRMED.value,
    gateway: PaymentGateway = PaymentGateway.MOCK,
    stage: PaymentStage = PaymentStage.FULL_100,
    confirm: bool = True,
) -> tuple[Booking, Payment]:
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type=BookingType.SELF_DRIVE.value,
        status=BookingStatus.AWAITING_PAYMENT.value,
        start_time=datetime.now(timezone.utc) + timedelta(days=3),
        end_time=datetime.now(timezone.utc) + timedelta(days=5),
        pickup_location="Bengaluru Hub",
        dropoff_location="Bengaluru Hub",
        payment_stage=BookingPaymentStage.UNPAID.value,
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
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
    db_session.add(booking)
    db_session.flush()

    pay_svc = PaymentService(db_session)
    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=stage,
        gateway=gateway,
        idempotency_key=f"t16_pay_{uuid.uuid4().hex[:10]}",
    )
    if confirm:
        sig = None
        gw_pay_id = f"pay_t16_{uuid.uuid4().hex[:8]}"
        if gateway == PaymentGateway.RAZORPAY:
            rzp = RazorpayGatewayAdapter()
            sig = rzp.compute_payment_signature(payment.gateway_order_id, gw_pay_id)
        payment = pay_svc.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id=gw_pay_id,
            gateway_order_id=payment.gateway_order_id,
            gateway_signature=sig,
        )
    if booking_status == BookingStatus.COMPLETED.value:
        booking.status = BookingStatus.IN_PROGRESS.value
        db_session.flush()
        booking.status = BookingStatus.COMPLETED.value
    else:
        booking.status = booking_status
    db_session.flush()
    return booking, payment


# ==============================================================================
# 1. Refund Authorization & Balance Protection Tests
# ==============================================================================


@pytest.mark.parametrize(
    "blocked_status",
    [
        BookingStatus.PENDING.value,
        BookingStatus.CONFIRMED.value,
        BookingStatus.IN_PROGRESS.value,
        BookingStatus.COMPLETED.value,
    ],
)
def test_customer_refund_rejected_for_non_cancelled_booking(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    blocked_status: str,
):
    is_confirmed_or_later = blocked_status != BookingStatus.PENDING.value
    booking, _ = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=blocked_status,
        confirm=is_confirmed_or_later,
    )
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    res = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(booking.id),
            "amount": "500.00",
            "reason": f"Attempt refund on {blocked_status}",
            "idempotency_key": f"t16_blk_{uuid.uuid4().hex[:8]}",
        },
    )
    assert res.status_code == 400, res.text
    msg = (res.json().get("message") or res.json().get("detail") or "").lower()
    assert "cancelled" in msg
    assert db_session.scalar(select(func.count(Refund.id)).where(Refund.booking_id == booking.id)) == 0


def test_customer_refund_on_cancelled_booking_idempotent_and_capped(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    booking, _ = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=BookingStatus.CONFIRMED.value,
    )
    BookingService(db_session).cancel_booking(
        booking_id=booking.id,
        current_user_id=customer_user.id,
        reason="Plans changed",
    )
    db_session.refresh(booking)
    eligible = booking.refund_amount
    assert eligible > Decimal("0.00")
    assert booking.cancellation_fee > Decimal("0.00")

    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    idem_key = f"t16_cust_ok_{uuid.uuid4().hex[:8]}"

    # 1. Refunding more than eligible balance (trying to recover cancellation fee) is rejected
    over_res = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(booking.id),
            "amount": str(booking.amount_paid),
            "reason": "Over-refund attempt",
            "idempotency_key": f"t16_over_{uuid.uuid4().hex[:8]}",
        },
    )
    assert over_res.status_code == 422

    # 2. Eligible refund succeeds
    ok_res = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(booking.id),
            "amount": str(eligible),
            "reason": "Eligible cancellation refund",
            "idempotency_key": idem_key,
        },
    )
    assert ok_res.status_code == 200, ok_res.text
    assert Decimal(ok_res.json()["amount"]) == eligible

    # 3. Duplicate replay with same idempotency key returns identical refund without creating another
    dup_res = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(booking.id),
            "amount": str(eligible),
            "reason": "Eligible cancellation refund",
            "idempotency_key": idem_key,
        },
    )
    assert dup_res.status_code == 200
    assert dup_res.json()["id"] == ok_res.json()["id"]
    assert db_session.scalar(select(func.count(Refund.id)).where(Refund.booking_id == booking.id)) == 1

    # 4. Second refund attempt with new key fails because remaining refundable balance is 0
    second_res = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_id": str(booking.id),
            "amount": "1.00",
            "reason": "Duplicate refund attempt",
            "idempotency_key": f"t16_dup2_{uuid.uuid4().hex[:8]}",
        },
    )
    assert second_res.status_code == 422


def test_admin_operational_refund_allowed_and_settled_hold_protected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    # 1. Admin operational refund on active CONFIRMED booking succeeds within refundable balance
    booking1, _ = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=BookingStatus.CONFIRMED.value,
    )
    admin_user = User(
        first_name="Ops",
        last_name="Admin",
        email=f"ops_admin_{uuid.uuid4().hex[:6]}@example.com",
        phone=f"+9197{uuid.uuid4().int % 100000000:08d}",
        password_hash="hashed_pw",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()
    admin_token = create_access_token(user_id=admin_user.id, role="ADMIN")

    res_ok = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "booking_id": str(booking1.id),
            "amount": "300.00",
            "reason": "Admin operational goodwill adjustment",
            "idempotency_key": f"t16_adm_ok_{uuid.uuid4().hex[:8]}",
        },
    )
    assert res_ok.status_code == 200, res_ok.text
    assert res_ok.json()["status"] == "PROCESSED"

    # 2. Once settlement has drained LIABILITY_CUSTOMER_HOLD, hold refund is blocked
    booking2, _ = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=BookingStatus.COMPLETED.value,
    )
    LedgerService(db_session).post_transaction(
        FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"SETTLE_{booking2.id.hex[:10]}",
            description="Simulated settlement release",
            currency="INR",
            booking_id=booking2.id,
            lines=[
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=customer_user.id,
                    debit=Decimal("5500.00"),
                    credit=Decimal("0.00"),
                    currency="INR",
                ),
                LedgerLineCreate(
                    account_code="LIABILITY_OWNER_PAYABLE",
                    party_type=PartyType.OWNER,
                    party_id=owner_user.id,
                    debit=Decimal("0.00"),
                    credit=Decimal("4000.00"),
                    currency="INR",
                ),
                LedgerLineCreate(
                    account_code="REVENUE_PLATFORM_COMMISSION",
                    party_type=PartyType.PLATFORM,
                    debit=Decimal("0.00"),
                    credit=Decimal("1500.00"),
                    currency="INR",
                ),
            ],
        )
    )
    db_session.flush()

    res_settled = api_client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "booking_id": str(booking2.id),
            "amount": "500.00",
            "reason": "Post-settlement hold refund attempt",
            "idempotency_key": f"t16_adm_set_{uuid.uuid4().hex[:8]}",
        },
    )
    assert res_settled.status_code == 400
    assert "settlement" in (res_settled.json().get("message") or "").lower()


# ==============================================================================
# 2. Razorpay Signature Verification & Demo Mock Flow Tests
# ==============================================================================


def test_razorpay_adapter_rejects_missing_and_empty_signature():
    rzp = RazorpayGatewayAdapter(key_id="rzp_test_1", key_secret="secret_key_123")
    order_id = "order_t16_1"
    pay_id = "pay_t16_1"

    res_none = rzp.verify_payment(
        gateway_payment_id=pay_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("500.00"),
        signature=None,
    )
    assert res_none.success is False
    assert "missing signature" in (res_none.error_message or "").lower()

    res_empty = rzp.verify_payment(
        gateway_payment_id=pay_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("500.00"),
        signature="   ",
    )
    assert res_empty.success is False

    # Production mode (sandbox_mode=False) with missing or placeholder secret fails closed
    rzp_prod_missing = RazorpayGatewayAdapter(key_id="rzp_live_1", key_secret=None, sandbox_mode=False)
    res_prod_none = rzp_prod_missing.verify_payment(
        gateway_payment_id=pay_id,
        gateway_order_id=order_id,
        expected_amount=Decimal("500.00"),
        signature="some_sig",
    )
    assert res_prod_none.success is False
    assert rzp_prod_missing.verify_webhook_signature(b"{}", "some_sig") is False


def test_confirm_razorpay_payment_requires_valid_signature_and_keeps_mock_working(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    booking, rzp_payment = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=BookingStatus.AWAITING_PAYMENT.value,
        gateway=PaymentGateway.RAZORPAY,
        confirm=False,
    )
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    gw_pay_id = f"pay_rzp_{uuid.uuid4().hex[:8]}"

    # 1. Missing signature rejected (booking stays AWAITING_PAYMENT)
    res_missing = api_client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": str(rzp_payment.id),
            "gateway_payment_id": gw_pay_id,
            "gateway_order_id": rzp_payment.gateway_order_id,
        },
    )
    assert res_missing.status_code == 400
    db_session.refresh(booking)
    assert booking.status == BookingStatus.AWAITING_PAYMENT.value

    # 2. Invalid signature rejected (booking remains unconfirmed)
    res_bad = api_client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": str(rzp_payment.id),
            "gateway_payment_id": gw_pay_id,
            "gateway_order_id": rzp_payment.gateway_order_id,
            "gateway_signature": "forged_sig_123",
        },
    )
    assert res_bad.status_code == 502
    db_session.refresh(booking)
    assert booking.status == BookingStatus.AWAITING_PAYMENT.value

    # 3. Valid HMAC-SHA256 signature on fresh Razorpay attempt confirms payment & booking
    rzp_pay2 = PaymentService(db_session).initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.RAZORPAY,
        idempotency_key=f"t16_rzp2_{uuid.uuid4().hex[:8]}",
    )
    valid_sig = RazorpayGatewayAdapter().compute_payment_signature(rzp_pay2.gateway_order_id, gw_pay_id)
    res_ok = api_client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "payment_id": str(rzp_pay2.id),
            "gateway_payment_id": gw_pay_id,
            "gateway_order_id": rzp_pay2.gateway_order_id,
            "gateway_signature": valid_sig,
        },
    )
    assert res_ok.status_code == 200, res_ok.text
    assert res_ok.json()["status"] == PaymentStatus.SUCCESSFUL.value
    db_session.refresh(booking)
    assert booking.status == BookingStatus.CONFIRMED.value

    # 4. MOCK demo payment workflow remains fully functional
    booking_mock, mock_payment = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=BookingStatus.AWAITING_PAYMENT.value,
        gateway=PaymentGateway.MOCK,
        confirm=False,
    )
    demo_res = api_client.post(
        f"/api/v1/payments/{mock_payment.id}/demo-outcome",
        headers={"Authorization": f"Bearer {token}"},
        json={"outcome": "SUCCESS", "payment_method": "DEMO_UPI"},
    )
    assert demo_res.status_code == 200, demo_res.text
    assert demo_res.json()["status"] == PaymentStatus.SUCCESSFUL.value
    db_session.refresh(booking_mock)
    assert booking_mock.status == BookingStatus.CONFIRMED.value


# ==============================================================================
# 3. Razorpay Webhook Validation & Generic Gateway Webhook Protection Tests
# ==============================================================================


def _signed_razorpay_webhook(body_dict: dict) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body_dict).encode("utf-8")
    sig = RazorpayGatewayAdapter(webhook_secret=settings.razorpay_webhook_secret).compute_webhook_signature(raw)
    return raw, {"Content-Type": "application/json", "X-Razorpay-Signature": sig}


def test_razorpay_webhook_rejects_wrong_amount_wrong_currency_and_invalid_sig(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    booking, payment = _create_paid_booking(
        db_session,
        customer_user,
        owner_user,
        test_car,
        booking_status=BookingStatus.AWAITING_PAYMENT.value,
        gateway=PaymentGateway.RAZORPAY,
        confirm=False,
    )
    gw_pay_id = f"pay_wh_{uuid.uuid4().hex[:8]}"

    # 1. Wrong amount (e.g. 10000 paise = ₹100.00 instead of ₹5500.00 = 550000 paise)
    raw_bad_amt, headers_bad_amt = _signed_razorpay_webhook({
        "id": f"evt_amt_{uuid.uuid4().hex[:8]}",
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": gw_pay_id,
                    "order_id": payment.gateway_order_id,
                    "amount": 10000,
                    "currency": "INR",
                    "status": "captured",
                }
            }
        },
    })
    res_bad_amt = api_client.post("/api/v1/webhooks/razorpay", content=raw_bad_amt, headers=headers_bad_amt)
    assert res_bad_amt.status_code == 400
    db_session.refresh(payment)
    db_session.refresh(booking)
    assert payment.status == PaymentStatus.PENDING.value
    assert booking.status == BookingStatus.AWAITING_PAYMENT.value

    # 2. Wrong currency (USD instead of INR)
    raw_bad_cur, headers_bad_cur = _signed_razorpay_webhook({
        "id": f"evt_cur_{uuid.uuid4().hex[:8]}",
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": gw_pay_id,
                    "order_id": payment.gateway_order_id,
                    "amount": 550000,
                    "currency": "USD",
                    "status": "captured",
                }
            }
        },
    })
    res_bad_cur = api_client.post("/api/v1/webhooks/razorpay", content=raw_bad_cur, headers=headers_bad_cur)
    assert res_bad_cur.status_code == 400
    db_session.refresh(payment)
    db_session.refresh(booking)
    assert payment.status == PaymentStatus.PENDING.value
    assert booking.status == BookingStatus.AWAITING_PAYMENT.value

    # 3. Invalid signature rejected even with valid payload
    res_bad_sig = api_client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_bad_amt,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": "bad_sig"},
    )
    assert res_bad_sig.status_code == 400

    # 4. Valid paise->INR webhook confirms payment & booking; duplicate delivery is idempotent
    raw_ok, headers_ok = _signed_razorpay_webhook({
        "id": f"evt_ok_{uuid.uuid4().hex[:8]}",
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": gw_pay_id,
                    "order_id": payment.gateway_order_id,
                    "amount": 550000,
                    "currency": "INR",
                    "status": "captured",
                }
            }
        },
    })
    res_ok1 = api_client.post("/api/v1/webhooks/razorpay", content=raw_ok, headers=headers_ok)
    assert res_ok1.status_code == 200, res_ok1.text
    assert res_ok1.json()["status"] == "processed"

    res_ok2 = api_client.post("/api/v1/webhooks/razorpay", content=raw_ok, headers=headers_ok)
    assert res_ok2.status_code == 200
    assert res_ok2.json()["status"] == "duplicate"

    db_session.refresh(payment)
    db_session.refresh(booking)
    assert payment.status == PaymentStatus.SUCCESSFUL.value
    assert booking.status == BookingStatus.CONFIRMED.value
    tx_count = db_session.scalar(
        select(func.count(FinancialTransaction.id)).where(FinancialTransaction.payment_id == payment.id)
    )
    assert tx_count == 1


@pytest.mark.parametrize("restricted_env", ["staging", "production"])
def test_generic_gateway_webhook_disabled_in_staging_and_production(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    restricted_env: str,
):
    monkeypatch.setattr(settings, "environment", restricted_env)
    res = api_client.post(
        "/api/v1/webhooks/gateway",
        headers={
            "X-Gateway-Name": "MOCK",
            "X-Event-ID": f"evt_block_{uuid.uuid4().hex[:8]}",
            "X-Event-Type": "payment.captured",
        },
        json={"payment_id": "pay_1"},
    )
    assert res.status_code == 404
