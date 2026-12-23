from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import create_access_token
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

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app, raise_server_exceptions=False)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers_customer(customer_user: User):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_pricing_config(db_session: Session, test_car: Car) -> PricingConfiguration:
    """Fixture providing dedicated test pricing configuration for test_car."""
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
# 1. SELF_DRIVE TESTS
# ============================================================================

def test_self_drive_quote_short_duration(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """5-hour short rental: 5 * 200 = 1000 base rental."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()

    assert data["billable_hours"] == 5
    assert data["full_days"] == 0
    assert data["remainder_hours"] == 5
    assert data["base_rental_amount"] == "1000.00"
    assert data["driver_charge"] == "0.00"
    # 10% platform fee on 1000 = 100
    assert data["platform_fee"] == "100.00"
    assert data["security_deposit_amount"] == "2000.00"
    assert data["promotional_discount"] == "0.00"
    # obligation = 1000 + 0 - 0 + 100 + 2000 = 3100
    assert data["customer_obligation_amount"] == "3100.00"
    assert data["currency"] == "INR"
    assert data["payment_option"] == "FULL_100"


def test_self_drive_quote_exactly_one_day(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """Exactly 24 hours: 1 * 2400 = 2400 base rental."""
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(hours=24)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()

    assert data["billable_hours"] == 24
    assert data["full_days"] == 1
    assert data["remainder_hours"] == 0
    assert data["base_rental_amount"] == "2400.00"
    assert data["driver_charge"] == "0.00"
    # 10% of 2400 = 240.00
    assert data["platform_fee"] == "240.00"
    assert data["security_deposit_amount"] == "2000.00"
    assert data["customer_obligation_amount"] == "4640.00"


def test_self_drive_quote_slightly_above_one_day(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """25 hours: 1 day (2400) + 1 hour (200) = 2600.00."""
    start = datetime.now(timezone.utc) + timedelta(days=3)
    end = start + timedelta(hours=25)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()

    assert data["billable_hours"] == 25
    assert data["full_days"] == 1
    assert data["remainder_hours"] == 1
    assert data["base_rental_amount"] == "2600.00"
    # 10% of 2600 = 260.00
    assert data["platform_fee"] == "260.00"
    assert data["customer_obligation_amount"] == "4860.00"


def test_self_drive_quote_multi_day_with_cap(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """
    47 hours: 1 full day (2400) + 23 remainder hours.
    23 * 200 = 4600 > 2400 daily rate.
    Remainder is capped at 2400.
    Total base rental = 2400 + 2400 = 4800.00 (same as 2 full days).
    """
    start = datetime.now(timezone.utc) + timedelta(days=4)
    end = start + timedelta(hours=47)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()

    assert data["billable_hours"] == 47
    assert data["full_days"] == 1
    assert data["remainder_hours"] == 23
    assert data["base_rental_amount"] == "4800.00"
    assert data["platform_fee"] == "480.00"
    assert data["customer_obligation_amount"] == "7280.00"


def test_self_drive_quote_invalid_interval(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """start_time >= end_time must be rejected with 422."""
    now = datetime.now(timezone.utc)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": (now + timedelta(days=2)).isoformat(),
        "end_time": (now + timedelta(days=1)).isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 422
    assert "start_time must be strictly before end_time" in res.json()["message"]


def test_inactive_car_rejected(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    db_session: Session,
):
    """Inactive car must return 404."""
    test_car.is_active = False
    db_session.flush()

    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=10)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 404
    assert "not found or inactive" in res.json()["message"]


def test_unknown_car_rejected(
    api_client: TestClient,
    auth_headers_customer: dict,
):
    """Non-existent car ID must return 404."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=10)

    payload = {
        "car_id": str(uuid.uuid4()),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 404


# ============================================================================
# 2. WITH_DRIVER TESTS
# ============================================================================

def test_with_driver_quote_separation(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """
    5 hours WITH_DRIVER:
    - Base rental: 5 * 200 = 1000.00
    - Driver charge: 5 * 150 = 750.00 (separate and distinct from vehicle rental!)
    - Subtotal: 1750.00
    - Platform fee: 10% of 1750 = 175.00
    - Security deposit: 2000.00
    - Customer obligation: 1000 + 750 - 0 + 175 + 2000 = 3925.00
    """
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()

    assert data["booking_type"] == "WITH_DRIVER"
    assert data["base_rental_amount"] == "1000.00"
    assert data["driver_charge"] == "750.00"
    assert data["platform_fee"] == "175.00"
    assert data["security_deposit_amount"] == "2000.00"
    assert data["customer_obligation_amount"] == "3925.00"


def test_with_driver_daily_cap_protection(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """
    10 hours WITH_DRIVER:
    - Base rental: 10 * 200 = 2000.00
    - Driver charge: 10 * 150 = 1500, capped at driver daily rate 1200.00!
    - Subtotal: 3200.00
    - Platform fee: 10% of 3200 = 320.00
    - Security deposit: 2000.00
    - Customer obligation: 2000 + 1200 + 320 + 2000 = 5520.00
    """
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=10)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()

    assert data["driver_charge"] == "1200.00"
    assert data["platform_fee"] == "320.00"
    assert data["customer_obligation_amount"] == "5520.00"


def test_with_driver_no_driver_assignment(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
    db_session: Session,
):
    """Verify that quote endpoint does not query or assign any driver."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=6)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    # Response contains no driver_id field
    assert "driver_id" not in res.json()


# ============================================================================
# 3. FINANCIAL FORMULA AND DEPOSIT SEPARATION
# ============================================================================

def test_financial_formula_verification(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """
    obligation = base + driver - discount + platform_fee + deposit
    """
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(hours=36)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    d = res.json()

    base = Decimal(d["base_rental_amount"])
    driver = Decimal(d["driver_charge"])
    discount = Decimal(d["promotional_discount"])
    fee = Decimal(d["platform_fee"])
    deposit = Decimal(d["security_deposit_amount"])
    obligation = Decimal(d["customer_obligation_amount"])

    assert obligation == base + driver - discount + fee + deposit
    # Security deposit is distinct from commercial revenue
    assert deposit == Decimal("2000.00")


# ============================================================================
# 4. QUOTE BEHAVIOR (ZERO-WRITE INFORMATIVE READ)
# ============================================================================

def test_quote_does_not_create_database_records(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
    db_session: Session,
):
    """A quote must never create bookings, payments, or ledger entries."""
    booking_count_before = db_session.scalar(select(func.count(Booking.id)))
    payment_count_before = db_session.scalar(select(func.count(Payment.id)))
    tx_count_before = db_session.scalar(select(func.count(FinancialTransaction.id)))
    lines_count_before = db_session.scalar(select(func.count(FinancialTransactionLine.id)))

    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=12)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "WITH_DRIVER",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200

    booking_count_after = db_session.scalar(select(func.count(Booking.id)))
    payment_count_after = db_session.scalar(select(func.count(Payment.id)))
    tx_count_after = db_session.scalar(select(func.count(FinancialTransaction.id)))
    lines_count_after = db_session.scalar(select(func.count(FinancialTransactionLine.id)))

    assert booking_count_after == booking_count_before
    assert payment_count_after == payment_count_before
    assert tx_count_after == tx_count_before
    assert lines_count_after == lines_count_before


def test_repeated_quotes_are_deterministic(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """Consecutive quote calls with identical parameters return byte-for-byte identical numbers."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=8)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res1 = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    res2 = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)

    assert res1.status_code == 200
    assert res2.status_code == 200
    assert res1.json() == res2.json()


# ============================================================================
# 5. SECURITY & FORBIDDEN OVERRIDES
# ============================================================================

def test_client_cannot_override_server_pricing(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """Extra pricing fields supplied by client must be rejected with 422."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=8)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "base_rental_amount": "1.00",  # malicious client override
        "customer_obligation_amount": "1.00",
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 422


def test_quote_requires_authentication(
    api_client: TestClient,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """Unauthenticated requests must be rejected with 401."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=8)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload)
    assert res.status_code == 401


def test_no_private_owner_info_exposed(
    api_client: TestClient,
    auth_headers_customer: dict,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """Quote response must not leak owner email, phone, or internal financial accounts."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=5)

    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()
    for forbidden in ["owner_id", "owner_email", "owner_phone", "password", "chart_of_accounts"]:
        assert forbidden not in data


# ============================================================================
# 6. GLOBAL FALLBACK PRICING
# ============================================================================

def test_global_fallback_pricing(
    api_client: TestClient,
    auth_headers_customer: dict,
    owner_user: User,
    db_session: Session,
):
    """Car without dedicated pricing config falls back to global config where car_id IS NULL."""
    # Create new car without dedicated pricing config
    unconfigured_car = Car(
        owner_id=owner_user.id,
        make="Maruti",
        model="Swift",
        year=2023,
        license_plate="AP09XY9999",
        vin="VINSWIFT202309",
        color="Silky Silver",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="MANUAL",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(unconfigured_car)
    db_session.flush()

    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=10)

    payload = {
        "car_id": str(unconfigured_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 200
    data = res.json()
    # Global fallback rates: 200/hr, 2500/day -> 10 * 200 = 2000.00
    assert data["base_rental_amount"] == "2000.00"


# ============================================================================
# 7. PRICING CONFIGURATION UNIQUENESS HARDENING
# ============================================================================

def test_cannot_create_duplicate_active_global_pricing_config(db_session: Session):
    """Enforce that at most one active global pricing configuration can exist."""
    from sqlalchemy.exc import IntegrityError
    duplicate_global = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=None,
        hourly_rate=Decimal("150.00"),
        daily_rate=Decimal("1800.00"),
        is_active=True,
    )
    db_session.add(duplicate_global)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.flush()


def test_cannot_create_duplicate_active_car_pricing_config(
    db_session: Session,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
):
    """Enforce that at most one active pricing configuration can exist per vehicle."""
    from sqlalchemy.exc import IntegrityError
    duplicate_car_cfg = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("250.00"),
        daily_rate=Decimal("3000.00"),
        is_active=True,
    )
    db_session.add(duplicate_car_cfg)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.flush()


def test_multiple_inactive_configs_allowed(
    db_session: Session,
    test_car: Car,
):
    """Multiple historical inactive configurations are permitted without conflict."""
    cfg1 = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("100.00"),
        daily_rate=Decimal("1200.00"),
        is_active=False,
    )
    cfg2 = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("110.00"),
        daily_rate=Decimal("1300.00"),
        is_active=False,
    )
    db_session.add(cfg1)
    db_session.add(cfg2)
    db_session.flush()  # Must not raise


def test_pricing_quote_rejects_past_start_time(
    api_client: TestClient,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
    auth_headers_customer: dict[str, str],
):
    """Quotes for past start times are rejected cleanly with HTTP 422."""
    now = datetime.now(timezone.utc)
    payload = {
        "car_id": str(test_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": (now - timedelta(hours=2)).isoformat(),
        "end_time": (now + timedelta(hours=4)).isoformat(),
    }
    res = api_client.post("/api/v1/pricing/quote", json=payload, headers=auth_headers_customer)
    assert res.status_code == 422
    assert "past" in res.text.lower()
