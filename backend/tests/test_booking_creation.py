import concurrent.futures
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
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
def customer_a_headers(customer_user: User):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def customer_b(db_session: Session) -> User:
    user = User(
        first_name="CustomerB",
        last_name="Test",
        email=f"customer_b_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test_b",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def customer_b_headers(customer_b: User):
    token = create_access_token(user_id=customer_b.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def dedicated_pricing_config(db_session: Session, test_car: Car) -> PricingConfiguration:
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


# ============================================================================
# 1. BOOKING CREATION SUCCESS & LIFECYCLE TESTS
# ============================================================================

def test_create_self_drive_booking_success(
    api_client: TestClient,
    customer_a_headers: dict,
    customer_user: User,
    test_car: Car,
    owner_user: User,
    dedicated_pricing_config: PricingConfiguration,
):
    """Customer creates valid SELF_DRIVE booking: verify pricing, initial state, and relations."""
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(hours=24)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "pickup_location": "Hyderabad Airport Terminal 1",
        "dropoff_location": "Hitec City Cyber Towers",
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 201, res.text
    data = res.json()

    assert data["booking_type"] == "SELF_DRIVE"
    assert data["status"] == "PENDING"
    assert data["payment_stage"] == "UNPAID"
    assert data["payment_option"] == "FULL_100"

    # Server-derived commercial pricing snapshot: 24 hrs -> 2400.00 base, 0 driver, 240 fee, 2000 deposit -> 4640 obligation
    assert data["base_rental_amount"] == "2400.00"
    assert data["driver_charge"] == "0.00"
    assert data["platform_fee"] == "240.00"
    assert data["security_deposit_amount"] == "2000.00"
    assert data["promotional_discount"] == "0.00"
    assert data["customer_obligation_amount"] == "4640.00"

    # Balances
    assert data["amount_paid"] == "0.00"
    assert data["amount_due"] == "4640.00"
    assert data["amount_refunded"] == "0.00"
    assert data["net_paid"] == "0.00"

    # Car summary
    assert data["car"]["id"] == str(test_car.id)
    assert data["car"]["make"] == test_car.make


def test_create_with_driver_booking_success(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
):
    """Customer creates WITH_DRIVER booking: driver charge included, driver_id remains unassigned."""
    start = datetime.now(timezone.utc) + timedelta(days=5)
    end = start + timedelta(hours=5)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 201, res.text
    data = res.json()

    assert data["booking_type"] == "WITH_DRIVER"
    # 5 hours: 5*200 = 1000 base, 5*150 = 750 driver, 1750 subtotal * 10% = 175 fee, 2000 deposit = 3925 obligation
    assert data["base_rental_amount"] == "1000.00"
    assert data["driver_charge"] == "750.00"
    assert data["platform_fee"] == "175.00"
    assert data["security_deposit_amount"] == "2000.00"
    assert data["customer_obligation_amount"] == "3925.00"


# ============================================================================
# 2. VALIDATION & SECURITY REJECTIONS
# ============================================================================

def test_unauthenticated_booking_creation_rejected(
    api_client: TestClient,
    test_car: Car,
):
    """Unauthenticated booking request must return 401."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload)
    assert res.status_code == 401


def test_create_booking_unknown_car_rejected(
    api_client: TestClient,
    customer_a_headers: dict,
):
    """Non-existent car ID must return 404."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)
    payload = {
        "car_id": str(uuid.uuid4()),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 404


def test_create_booking_inactive_car_rejected(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
    db_session: Session,
):
    test_car.is_active = False
    db_session.flush()

    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 400


def test_create_booking_unavailable_car_rejected(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
    db_session: Session,
):
    test_car.is_available = False
    db_session.flush()

    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 400


def test_create_booking_invalid_interval_rejected(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
):
    now = datetime.now(timezone.utc)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": (now + timedelta(days=2)).isoformat(),
        "end_time": (now + timedelta(days=1)).isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 422


def test_client_cannot_inject_monetary_fields(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
):
    """Malicious attempt to supply low price must be rejected by extra='forbid'."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "base_rental_amount": "1.00",
        "customer_obligation_amount": "1.00",
        "platform_fee": "0.00",
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 422


# ============================================================================
# 3. PRICING SNAPSHOT & ZERO LEDGER WRITE VERIFICATION
# ============================================================================

def test_quote_price_equals_booking_price(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
):
    """For identical parameters and unchanged config, quote price == booking price."""
    start = datetime.now(timezone.utc) + timedelta(days=10)
    end = start + timedelta(hours=12)

    quote_payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    quote_res = api_client.post("/api/v1/pricing/quote", json=quote_payload, headers=customer_a_headers)
    assert quote_res.status_code == 200
    quote_data = quote_res.json()

    booking_payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    bk_res = api_client.post("/api/v1/bookings", json=booking_payload, headers=customer_a_headers)
    assert bk_res.status_code == 201
    bk_data = bk_res.json()

    assert bk_data["base_rental_amount"] == quote_data["base_rental_amount"]
    assert bk_data["driver_charge"] == quote_data["driver_charge"]
    assert bk_data["platform_fee"] == quote_data["platform_fee"]
    assert bk_data["security_deposit_amount"] == quote_data["security_deposit_amount"]
    assert bk_data["customer_obligation_amount"] == quote_data["customer_obligation_amount"]


def test_booking_creation_creates_zero_ledger_entries(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
    db_session: Session,
):
    """Booking creation must never post financial transactions or ledger entries."""
    tx_count_before = db_session.scalar(select(func.count(FinancialTransaction.id)))
    lines_count_before = db_session.scalar(select(func.count(FinancialTransactionLine.id)))

    start = datetime.now(timezone.utc) + timedelta(days=12)
    end = start + timedelta(hours=6)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 201

    tx_count_after = db_session.scalar(select(func.count(FinancialTransaction.id)))
    lines_count_after = db_session.scalar(select(func.count(FinancialTransactionLine.id)))

    assert tx_count_after == tx_count_before
    assert lines_count_after == lines_count_before


def test_booking_snapshot_immutable_to_config_changes(
    api_client: TestClient,
    customer_a_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
    db_session: Session,
):
    """After booking creation, changing active pricing config does not alter booking snapshot."""
    start = datetime.now(timezone.utc) + timedelta(days=15)
    end = start + timedelta(hours=24)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/bookings", json=payload, headers=customer_a_headers)
    assert res.status_code == 201
    booking_id = res.json()["id"]
    snapshot_obligation = res.json()["customer_obligation_amount"]

    # Mutate active pricing configuration (e.g. rate hike)
    dedicated_pricing_config.daily_rate = Decimal("9999.00")
    db_session.flush()

    # Re-fetch booking detail: stored snapshot must remain identical!
    detail_res = api_client.get(f"/api/v1/bookings/{booking_id}", headers=customer_a_headers)
    assert detail_res.status_code == 200
    assert detail_res.json()["customer_obligation_amount"] == snapshot_obligation


# ============================================================================
# 4. AVAILABILITY, CONCURRENCY & BOUNDARY TESTS
# ============================================================================

def test_overlapping_booking_rejected(
    api_client: TestClient,
    customer_a_headers: dict,
    customer_b_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
):
    """Customer B cannot book overlapping interval already reserved by Customer A."""
    start = datetime.now(timezone.utc) + timedelta(days=20)
    end = start + timedelta(hours=24)

    # Booking 1
    res1 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=customer_a_headers,
    )
    assert res1.status_code == 201

    # Booking 2 (overlaps by 6 hours)
    res2 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": (start + timedelta(hours=18)).isoformat(),
            "end_time": (end + timedelta(hours=6)).isoformat(),
        },
        headers=customer_b_headers,
    )
    assert res2.status_code == 409
    assert "not available" in res2.json()["message"]


def test_cancelled_booking_does_not_block(
    api_client: TestClient,
    customer_a_headers: dict,
    customer_b_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
):
    """Once a booking is cancelled, another customer can reserve that interval."""
    start = datetime.now(timezone.utc) + timedelta(days=22)
    end = start + timedelta(hours=10)

    # Create Booking
    res1 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=customer_a_headers,
    )
    assert res1.status_code == 201
    b_id = res1.json()["id"]

    # Cancel Booking
    cancel_res = api_client.post(f"/api/v1/bookings/{b_id}/cancel", headers=customer_a_headers)
    assert cancel_res.status_code == 200

    # Customer B books the same interval
    res2 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=customer_b_headers,
    )
    assert res2.status_code == 201


def test_back_to_back_boundary_touching_allowed(
    api_client: TestClient,
    customer_a_headers: dict,
    customer_b_headers: dict,
    test_car: Car,
    dedicated_pricing_config: PricingConfiguration,
):
    """
    Back-to-back half-open intervals [start, end) do not overlap:
    Booking A: 10:00 -> 14:00
    Booking B: 14:00 -> 18:00
    Both must succeed.
    """
    start_a = datetime.now(timezone.utc) + timedelta(days=25)
    end_a = start_a + timedelta(hours=4)

    start_b = end_a  # boundary touching
    end_b = start_b + timedelta(hours=4)

    res_a = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start_a.isoformat(),
            "end_time": end_a.isoformat(),
        },
        headers=customer_a_headers,
    )
    assert res_a.status_code == 201

    res_b = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start_b.isoformat(),
            "end_time": end_b.isoformat(),
        },
        headers=customer_b_headers,
    )
    assert res_b.status_code == 201


def test_concurrent_overlapping_booking_attempts():
    """
    CRITICAL CONCURRENCY TEST:
    Two concurrent booking attempts for the exact same vehicle and interval.
    Real PostgreSQL row-level lock ensures exactly one succeeds (201) and one conflicts (409).
    """
    with SessionLocal() as session:
        # Create committed owner
        owner = User(
            first_name="ConcOwner",
            last_name="Test",
            email=f"conc_owner_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CAR_OWNER",
            is_active=True,
        )
        session.add(owner)
        session.flush()

        # Create committed car
        car = Car(
            owner_id=owner.id,
            make="Toyota",
            model="Innova",
            year=2024,
            license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Silver",
            seating_capacity=7,
            fuel_type="DIESEL",
            transmission="AUTOMATIC",
            location_city="Hyderabad",
            rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            is_active=True,
            is_available=True,
        )
        session.add(car)
        session.flush()

        # Create pricing config
        cfg = PricingConfiguration(
            id=uuid.uuid4(),
            car_id=car.id,
            hourly_rate=Decimal("200.00"),
            daily_rate=Decimal("2400.00"),
            driver_hourly_rate=Decimal("150.00"),
            driver_daily_rate=Decimal("1200.00"),
            security_deposit=Decimal("2000.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        )
        session.add(cfg)

        # Create committed customers A & B
        cust_a = User(
            first_name="ConcCustA",
            last_name="Test",
            email=f"conc_a_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CUSTOMER",
            is_active=True,
        )
        cust_b = User(
            first_name="ConcCustB",
            last_name="Test",
            email=f"conc_b_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CUSTOMER",
            is_active=True,
        )
        session.add(cust_a)
        session.add(cust_b)
        session.commit()

        owner_id = owner.id
        cust_a_id = cust_a.id
        cust_b_id = cust_b.id
        token_a = create_access_token(user_id=cust_a.id, role="CUSTOMER")
        token_b = create_access_token(user_id=cust_b.id, role="CUSTOMER")
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}
        car_id = car.id

    start = datetime.now(timezone.utc) + timedelta(days=30)
    end = start + timedelta(hours=10)

    payload_a = {
        "car_id": str(car_id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    payload_b = {
        "car_id": str(car_id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }

    # Ensure no dependency overrides so real DB sessions run concurrently
    app.dependency_overrides.clear()

    def attempt_booking(headers: dict, payload: dict):
        c = TestClient(app, raise_server_exceptions=False)
        return c.post("/api/v1/bookings", json=payload, headers=headers)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f_a = executor.submit(attempt_booking, headers_a, payload_a)
            f_b = executor.submit(attempt_booking, headers_b, payload_b)
            res_a = f_a.result()
            res_b = f_b.result()

        statuses = [res_a.status_code, res_b.status_code]
        assert 201 in statuses, f"Expected one 201, got statuses {statuses}"
        assert 409 in statuses, f"Expected one 409, got statuses {statuses}"
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(Booking).filter(Booking.car_id == car_id).delete()
            clean_sess.query(PricingConfiguration).filter(PricingConfiguration.car_id == car_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([owner_id, cust_a_id, cust_b_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()
