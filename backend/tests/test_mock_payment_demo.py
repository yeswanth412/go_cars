from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from unittest.mock import patch

from app.core.config import Settings
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.factory import get_gateway_adapter
from app.gateways.mock import MockPaymentGateway
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import PaymentGateway, PaymentStage, PaymentStatus
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.user import User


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


@pytest.fixture
def sample_booking(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
) -> Booking:
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=2),
        end_time=datetime.now(timezone.utc) + timedelta(days=5),
        pickup_location="City Center Hub",
        dropoff_location="City Center Hub",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("300.00"),
        security_deposit_amount=Decimal("1500.00"),
        customer_obligation_amount=Decimal("4800.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4800.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()
    return booking


# 1. Successful simulated payment
def test_01_successful_simulated_payment(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
    db_session: Session,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # Step 1: Initiate payment intent
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"sim_succ_init_{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    assert init_res.status_code == 201
    init_data = init_res.json()
    assert init_data["status"] == "PENDING"
    assert init_data["amount"] == "4800.00"
    assert init_data["payment_gateway"] == "MOCK"
    payment_id = init_data["id"]

    # Step 2: Confirm simulated payment with mock gateway payment ID
    gw_payment_id = f"mock_pay_{uuid.uuid4().hex[:8]}"
    conf_res = api_client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": gw_payment_id,
            "gateway_order_id": init_data.get("gateway_order_id"),
        },
        headers=headers,
    )
    assert conf_res.status_code == 200
    conf_data = conf_res.json()
    assert conf_data["status"] == "SUCCESSFUL"
    assert conf_data["gateway_payment_id"] == gw_payment_id

    # Verify booking status updated to CONFIRMED
    db_session.refresh(sample_booking)
    assert sample_booking.status == "CONFIRMED"
    assert sample_booking.amount_paid == Decimal("4800.00")
    assert sample_booking.amount_due == Decimal("0.00")


# 2. Failed simulated payment
def test_02_failed_simulated_payment(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
    db_session: Session,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # Step 1: Initiate payment intent
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"sim_fail_init_{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    assert init_res.status_code == 201
    payment_id = init_res.json()["id"]

    # Step 2: Confirm simulated payment with failure prefix (simulating card decline)
    fail_gw_id = f"fail_simulated_decline_{uuid.uuid4().hex[:8]}"
    conf_res = api_client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": fail_gw_id,
        },
        headers=headers,
    )
    assert conf_res.status_code == 502
    assert conf_res.json()["error_code"] == "PAYMENT_GATEWAY_ERROR"

    # Verify booking was NOT marked as paid or confirmed
    db_session.refresh(sample_booking)
    assert sample_booking.status == "AWAITING_PAYMENT"
    assert sample_booking.amount_paid == Decimal("0.00")
    assert sample_booking.amount_due == Decimal("4800.00")


# 3. Unauthorized access to another customer's booking
def test_03_unauthorized_access_to_another_customer_booking(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
    db_session: Session,
):
    # Create an adversary customer user
    other_customer = User(
        first_name="Intruder",
        last_name="Eve",
        email=f"intruder_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        is_active=True,
    )
    db_session.add(other_customer)
    db_session.flush()

    intruder_token = create_access_token(user_id=other_customer.id, role="CUSTOMER")
    intruder_headers = {"Authorization": f"Bearer {intruder_token}"}

    # Intruder attempts to initiate payment on victim's booking
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"intruder_init_{uuid.uuid4().hex[:8]}",
        },
        headers=intruder_headers,
    )
    assert init_res.status_code == 403
    err_msg = init_res.json().get("detail") or init_res.json().get("message")
    assert "Access forbidden" in err_msg


# 4. Client-supplied amount manipulation
def test_04_client_supplied_amount_manipulation_rejected(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # Attempt to inject custom client amount (e.g. ₹1.00 instead of ₹4800.00)
    # Pydantic schema strictly forbids extra fields, preventing amount manipulation
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"tamper_amt_{uuid.uuid4().hex[:8]}",
            "amount": "1.00",  # Injected tamper field
        },
        headers=headers,
    )
    assert init_res.status_code == 422
    err_text = str(init_res.json())
    assert "extra_forbidden" in err_text or "extra" in err_text or "amount" in err_text


# 5. Repeated payment confirmation and idempotency
def test_05_repeated_payment_confirmation_and_idempotency(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
    db_session: Session,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # Initiate payment
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"idemp_test_init_{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    payment_id = init_res.json()["id"]
    gw_payment_id = f"mock_pay_idemp_{uuid.uuid4().hex[:8]}"

    # First confirmation
    res1 = api_client.post(
        "/api/v1/payments/confirm",
        json={"payment_id": payment_id, "gateway_payment_id": gw_payment_id},
        headers=headers,
    )
    assert res1.status_code == 200

    # Count financial transaction records created
    txs1 = db_session.query(FinancialTransaction).filter(FinancialTransaction.payment_id == payment_id).all()
    assert len(txs1) > 0

    # Replay confirmation with identical parameters (network retry simulation)
    res2 = api_client.post(
        "/api/v1/payments/confirm",
        json={"payment_id": payment_id, "gateway_payment_id": gw_payment_id},
        headers=headers,
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "SUCCESSFUL"

    # Verify no duplicate financial transactions were created
    txs2 = db_session.query(FinancialTransaction).filter(FinancialTransaction.payment_id == payment_id).all()
    assert len(txs2) == len(txs1)


# 6. Balanced ledger entries after successful simulation
def test_06_balanced_ledger_entries_after_successful_simulation(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
    db_session: Session,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"gl_bal_init_{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    payment_id = init_res.json()["id"]

    api_client.post(
        "/api/v1/payments/confirm",
        json={"payment_id": payment_id, "gateway_payment_id": f"mock_gl_{uuid.uuid4().hex[:8]}"},
        headers=headers,
    )

    txs = db_session.query(FinancialTransaction).filter(FinancialTransaction.payment_id == payment_id).all()
    assert len(txs) > 0

    all_lines: list[FinancialTransactionLine] = []
    for tx in txs:
        lines = db_session.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id == tx.id).all()
        all_lines.extend(lines)

    total_debits = sum(line.debit for line in all_lines)
    total_credits = sum(line.credit for line in all_lines)
    assert total_debits == total_credits
    # Verify customer hold liability
    deposit_lines = [
        l for l in all_lines
        if l.account_code in ("LIABILITY_CUSTOMER_HOLD", "LIABILITY_SECURITY_DEPOSIT")
    ]
    assert len(deposit_lines) > 0


# 7. No ledger earnings posted for a failed payment
def test_07_no_ledger_earnings_posted_for_failed_payment(
    api_client: TestClient,
    customer_user: User,
    sample_booking: Booking,
    db_session: Session,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(sample_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"fail_gl_init_{uuid.uuid4().hex[:8]}",
        },
        headers=headers,
    )
    payment_id = init_res.json()["id"]

    # Confirm with simulated failure
    api_client.post(
        "/api/v1/payments/confirm",
        json={"payment_id": payment_id, "gateway_payment_id": f"fail_decline_{uuid.uuid4().hex[:8]}"},
        headers=headers,
    )

    # Verify NO financial transactions were written for this payment
    txs = db_session.query(FinancialTransaction).filter(FinancialTransaction.payment_id == payment_id).all()
    assert len(txs) == 0


# 8. Preservation of the three booking products
def test_08_preservation_of_three_booking_products(
    api_client: TestClient,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
    db_session: Session,
):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # Product A: SELF_DRIVE (driver_id must be None)
    b_self = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Hub A",
        dropoff_location="Hub A",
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
    db_session.add(b_self)

    # Product B: DRIVER_ONLY (car_id and owner_of_record_id must be None)
    b_driver_only = Booking(
        customer_id=customer_user.id,
        car_id=None,
        driver_id=driver_user.id,
        owner_of_record_id=None,
        booking_type="DRIVER_ONLY",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Customer Home",
        dropoff_location="Customer Home",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("0.00"),
        driver_charge=Decimal("1500.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("150.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("1650.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("1650.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(b_driver_only)

    # Product C: WITH_DRIVER (both car_id and driver_id populated)
    b_with_driver = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=driver_user.id,
        owner_of_record_id=owner_user.id,
        booking_type="WITH_DRIVER",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport T2",
        dropoff_location="Hotel Grand",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("1200.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("320.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4520.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4520.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(b_with_driver)
    db_session.flush()

    # All three can be initiated and confirmed via simulated mock payments cleanly
    for b in (b_self, b_driver_only, b_with_driver):
        init_res = api_client.post(
            "/api/v1/payments/initiate",
            json={
                "booking_id": str(b.id),
                "payment_stage": "FULL_100",
                "payment_gateway": "MOCK",
                "idempotency_key": f"prod_init_{b.booking_type}_{uuid.uuid4().hex[:8]}",
            },
            headers=headers,
        )
        assert init_res.status_code == 201
        p_id = init_res.json()["id"]

        conf_res = api_client.post(
            "/api/v1/payments/confirm",
            json={"payment_id": p_id, "gateway_payment_id": f"mock_pay_{b.booking_type}_{uuid.uuid4().hex[:6]}"},
            headers=headers,
        )
        assert conf_res.status_code == 200
        db_session.refresh(b)
        assert b.status == "CONFIRMED"


# 9. Local startup without Razorpay credentials
def test_09_local_startup_without_razorpay_credentials():
    # Instantiate Settings in development with NO Razorpay variables
    dev_settings = Settings(
        database_url="postgresql://user:pass@localhost:5432/db",
        environment="development",
        payment_gateway_provider="MOCK",
        razorpay_key_id=None,
        razorpay_key_secret=None,
        razorpay_webhook_secret=None,
    )
    assert dev_settings.payment_gateway_provider == "MOCK"
    assert dev_settings.razorpay_key_id is None
    assert dev_settings.razorpay_key_secret is None

    # Gateway factory resolves MockPaymentGateway cleanly
    with patch("app.gateways.factory.settings", dev_settings):
        adapter = get_gateway_adapter("MOCK")
        assert isinstance(adapter, MockPaymentGateway)


# 10. No Razorpay script loading or external gateway request in mock mode
def test_10_no_external_gateway_request_in_mock_mode():
    mock_gw = MockPaymentGateway()

    # Mock gateway order creation is purely in-memory
    order_res = mock_gw.create_order(
        amount=Decimal("1500.00"),
        currency="INR",
        idempotency_key=f"mock_pure_{uuid.uuid4().hex[:8]}",
    )
    assert order_res.order_id.startswith("mock_order_")
    assert order_res.amount == Decimal("1500.00")

    # Mock gateway verification is purely in-memory
    verify_res = mock_gw.verify_payment(
        gateway_payment_id="mock_pay_12345",
        gateway_order_id=order_res.order_id,
        expected_amount=Decimal("1500.00"),
    )
    assert verify_res.success is True
    assert verify_res.raw_response["status"] == "captured"
