from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment
from app.models.pricing import PricingConfiguration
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
    test_client = TestClient(app, raise_server_exceptions=False)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def customer_headers(customer_user: User):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def customer_b(db_session: Session) -> User:
    user = User(
        first_name="OtherCustomer",
        last_name="Test",
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_other",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def other_customer_headers(customer_b: User):
    token = create_access_token(user_id=customer_b.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def setup_pricing(db_session: Session, test_car: Car) -> PricingConfiguration:
    config = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("200.00"),
        daily_rate=Decimal("2000.00"),
        driver_hourly_rate=Decimal("100.00"),
        driver_daily_rate=Decimal("1000.00"),
        security_deposit=Decimal("1500.00"),
        platform_fee_percentage=Decimal("10.00"),
        is_active=True,
    )
    db_session.add(config)
    db_session.flush()
    return config


def test_full_payment_flow_e2e(
    api_client: TestClient,
    db_session: Session,
    test_car: Car,
    customer_user: User,
    customer_headers: dict,
    setup_pricing: PricingConfiguration,
):
    """
    Test the complete Journey:
    1. Create Booking (PENDING, UNPAID, 0 ledger entries)
    2. Initiate Payment (FULL_100, MOCK gateway) -> Returns payment order
    3. Confirm Payment (gw_pay_id) -> SUCCESSFUL
    4. Assert Booking updated to CONFIRMED and FULLY_PAID
    5. Assert General Ledger postings: DR ASSET_CASH_GATEWAY, CR LIABILITY_CUSTOMER_HOLD
    """
    now = datetime.now(timezone.utc)
    start_time = now + timedelta(days=5)
    end_time = start_time + timedelta(days=2)  # 2 days

    # 1. Create booking
    booking_payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "pickup_location": "Airport Terminal",
        "payment_option": "FULL_100",
    }
    create_res = api_client.post("/api/v1/bookings", json=booking_payload, headers=customer_headers)
    assert create_res.status_code == 201, create_res.text
    booking_data = create_res.json()
    booking_id = booking_data["id"]
    obligation = Decimal(str(booking_data["customer_obligation_amount"]))
    assert booking_data["status"] == "PENDING"
    assert booking_data["payment_stage"] == "UNPAID"
    assert obligation > Decimal("0.00")

    # 2. Initiate Payment for FULL_100
    initiate_payload = {
        "booking_id": booking_id,
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": f"init_{uuid.uuid4().hex[:12]}",
    }
    init_res = api_client.post("/api/v1/payments/initiate", json=initiate_payload, headers=customer_headers)
    assert init_res.status_code == 201, init_res.text
    payment_data = init_res.json()
    payment_id = payment_data["id"]
    assert Decimal(str(payment_data["amount"])) == obligation
    assert payment_data["status"] == "PENDING"
    assert payment_data["gateway_order_id"] is not None

    # Idempotent replay of initiate payment
    replay_init = api_client.post("/api/v1/payments/initiate", json=initiate_payload, headers=customer_headers)
    assert replay_init.status_code == 201
    assert replay_init.json()["id"] == payment_id

    # 3. Confirm Payment capture
    gw_payment_id = f"mock_gw_{uuid.uuid4().hex[:8]}"
    confirm_payload = {
        "payment_id": payment_id,
        "gateway_payment_id": gw_payment_id,
    }
    confirm_res = api_client.post("/api/v1/payments/confirm", json=confirm_payload, headers=customer_headers)
    assert confirm_res.status_code == 200, confirm_res.text
    confirm_data = confirm_res.json()
    assert confirm_data["status"] == "SUCCESSFUL"
    assert confirm_data["gateway_payment_id"] == gw_payment_id

    # 4. Fetch booking details to verify confirmed state
    get_res = api_client.get(f"/api/v1/bookings/{booking_id}", headers=customer_headers)
    assert get_res.status_code == 200
    updated_booking = get_res.json()
    assert updated_booking["status"] == "CONFIRMED"
    assert updated_booking["payment_stage"] == "FULLY_PAID"
    assert Decimal(str(updated_booking["amount_paid"])) == obligation
    assert Decimal(str(updated_booking["amount_due"])) == Decimal("0.00")

    # 5. Verify General Ledger entries
    txs = db_session.execute(
        select(FinancialTransaction)
        .where(FinancialTransaction.booking_id == uuid.UUID(booking_id))
    ).scalars().all()
    assert len(txs) == 1
    tx = txs[0]
    assert tx.transaction_type == "CUSTOMER_PAYMENT"

    lines = tx.lines
    assert len(lines) == 3

    debit_lines = [l for l in lines if l.debit > 0]
    credit_lines = {l.account_code: l.credit for l in lines if l.credit > 0}
    assert len(debit_lines) == 1
    assert debit_lines[0].account_code == "ASSET_CASH_GATEWAY"
    assert debit_lines[0].debit == obligation

    deposit_amt = setup_pricing.security_deposit
    assert credit_lines == {
        "LIABILITY_CUSTOMER_HOLD": obligation - deposit_amt,
        "LIABILITY_SECURITY_DEPOSIT": deposit_amt,
    }


def test_payment_initiate_unauthorized_user_forbidden(
    api_client: TestClient,
    test_car: Car,
    customer_headers: dict,
    other_customer_headers: dict,
    setup_pricing: PricingConfiguration,
):
    """Verify that a customer cannot initiate payment on another customer's booking."""
    now = datetime.now(timezone.utc)
    booking_payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": (now + timedelta(days=10)).isoformat(),
        "end_time": (now + timedelta(days=12)).isoformat(),
        "pickup_location": "Airport",
        "payment_option": "FULL_100",
    }
    create_res = api_client.post("/api/v1/bookings", json=booking_payload, headers=customer_headers)
    assert create_res.status_code == 201
    booking_id = create_res.json()["id"]

    # Customer B attempts to initiate payment on Customer A's booking
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": booking_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": "hijack_pay_attempt",
        },
        headers=other_customer_headers,
    )
    assert init_res.status_code == 403
    assert "not the customer" in init_res.text.lower() or "forbidden" in init_res.text.lower()


def test_advance_and_balance_payment_flow(
    api_client: TestClient,
    db_session: Session,
    test_car: Car,
    customer_headers: dict,
    setup_pricing: PricingConfiguration,
):
    """
    Test 2-step payment journey:
    1. Create booking with ADVANCE_20
    2. Initiate and confirm ADVANCE_20 -> status becomes CONFIRMED, payment_stage PARTIALLY_PAID
    3. Initiate and confirm REMAINING balance -> status remains CONFIRMED, payment_stage FULLY_PAID
    """
    now = datetime.now(timezone.utc)
    start_time = now + timedelta(days=15)
    end_time = start_time + timedelta(days=1)

    booking_payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "pickup_location": "City Hub",
        "payment_option": "ADVANCE_20",
    }
    create_res = api_client.post("/api/v1/bookings", json=booking_payload, headers=customer_headers)
    assert create_res.status_code == 201
    booking_data = create_res.json()
    booking_id = booking_data["id"]

    # Step 1: Pay Advance 20%
    init_advance = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": booking_id,
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "MOCK",
            "idempotency_key": f"adv_init_{uuid.uuid4().hex[:8]}",
        },
        headers=customer_headers,
    )
    assert init_advance.status_code == 201
    advance_pay_id = init_advance.json()["id"]
    advance_amount = Decimal(str(init_advance.json()["amount"]))
    assert advance_amount > Decimal("0.00")

    # Confirm advance
    conf_advance = api_client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": advance_pay_id,
            "gateway_payment_id": f"mock_adv_gw_{uuid.uuid4().hex[:8]}",
        },
        headers=customer_headers,
    )
    assert conf_advance.status_code == 200

    # Booking should be CONFIRMED and PARTIALLY_PAID
    bk_res1 = api_client.get(f"/api/v1/bookings/{booking_id}", headers=customer_headers)
    bk1 = bk_res1.json()
    assert bk1["status"] == "CONFIRMED"
    assert bk1["payment_stage"] == "PARTIALLY_PAID"
    assert Decimal(str(bk1["amount_paid"])) == advance_amount
    assert Decimal(str(bk1["amount_due"])) > Decimal("0.00")

    # Step 2: Pay REMAINING balance
    init_rem = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": booking_id,
            "payment_stage": "REMAINING",
            "payment_gateway": "MOCK",
            "idempotency_key": f"rem_init_{uuid.uuid4().hex[:8]}",
        },
        headers=customer_headers,
    )
    assert init_rem.status_code == 201
    rem_pay_id = init_rem.json()["id"]
    assert Decimal(str(init_rem.json()["amount"])) == Decimal(str(bk1["amount_due"]))

    # Confirm remaining balance
    conf_rem = api_client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": rem_pay_id,
            "gateway_payment_id": f"mock_rem_gw_{uuid.uuid4().hex[:8]}",
        },
        headers=customer_headers,
    )
    assert conf_rem.status_code == 200

    # Final verification
    bk_res2 = api_client.get(f"/api/v1/bookings/{booking_id}", headers=customer_headers)
    bk2 = bk_res2.json()
    assert bk2["status"] == "CONFIRMED"
    assert bk2["payment_stage"] == "FULLY_PAID"
    assert Decimal(str(bk2["amount_due"])) == Decimal("0.00")
