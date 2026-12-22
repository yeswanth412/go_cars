import concurrent.futures
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import BookingPaymentStage, BookingStatus, BookingType, PaymentStage, PaymentStatus
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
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
def available_car(test_car: Car) -> Car:
    return test_car


@pytest.fixture
def driver_headers(driver_user: User):
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def active_global_pricing(db_session: Session) -> PricingConfiguration:
    # Ensure there is an active global pricing configuration
    cfg = db_session.execute(
        select(PricingConfiguration).where(
            PricingConfiguration.car_id.is_(None),
            PricingConfiguration.category.is_(None),
            PricingConfiguration.is_active.is_(True),
        )
    ).scalar_one_or_none()

    if not cfg:
        cfg = PricingConfiguration(
            car_id=None,
            hourly_rate=Decimal("100.00"),
            daily_rate=Decimal("1500.00"),
            driver_hourly_rate=Decimal("50.00"),
            driver_daily_rate=Decimal("500.00"),
            platform_fee_percentage=Decimal("10.00"),
            security_deposit=Decimal("2000.00"),
            is_active=True,
        )
        db_session.add(cfg)
        db_session.flush()
    return cfg


# =========================================================================
# PHASE 9 TESTS: Booking Types (1 - 10)
# =========================================================================

def test_1_self_drive_remains_valid(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """1. SELF_DRIVE remains valid and creates booking with car attached."""
    now = datetime.now(timezone.utc) + timedelta(days=2)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=5)).isoformat()

    payload = {
        "car_id": str(available_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": start_time,
        "end_time": end_time,
        "pickup_location": "Airport",
        "dropoff_location": "Airport",
        "payment_option": "FULL_100",
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["booking_type"] == "SELF_DRIVE"
    assert data["car_id"] == str(available_car.id)
    assert Decimal(data["driver_charge"]) == Decimal("0.00")
    assert Decimal(data["base_rental_amount"]) > Decimal("0.00")


def test_2_driver_only_can_be_quoted(
    api_client: TestClient,
    customer_headers: dict,
    active_global_pricing: PricingConfiguration,
):
    """2. DRIVER_ONLY can be quoted without car_id."""
    now = datetime.now(timezone.utc) + timedelta(days=2)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=6)).isoformat()

    payload = {
        "booking_type": "DRIVER_ONLY",
        "start_time": start_time,
        "end_time": end_time,
    }
    resp = api_client.post("/api/v1/pricing/quote", json=payload, headers=customer_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["booking_type"] == "DRIVER_ONLY"
    assert data["car_id"] is None
    assert Decimal(data["base_rental_amount"]) == Decimal("0.00")
    assert Decimal(data["driver_charge"]) > Decimal("0.00")
    assert Decimal(data["security_deposit_amount"]) == Decimal("0.00")
    assert data["is_available"] is True


def test_3_driver_only_can_be_created_without_car(
    api_client: TestClient,
    customer_headers: dict,
    active_global_pricing: PricingConfiguration,
):
    """3. DRIVER_ONLY can be created without a car."""
    now = datetime.now(timezone.utc) + timedelta(days=2)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=8)).isoformat()

    payload = {
        "booking_type": "DRIVER_ONLY",
        "start_time": start_time,
        "end_time": end_time,
        "pickup_location": "Customer Residence",
        "dropoff_location": "Customer Residence",
        "payment_option": "FULL_100",
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["booking_type"] == "DRIVER_ONLY"
    assert data["car_id"] is None
    assert data["car"] is None
    assert Decimal(data["base_rental_amount"]) == Decimal("0.00")
    assert Decimal(data["driver_charge"]) > Decimal("0.00")
    assert Decimal(data["security_deposit_amount"]) == Decimal("0.00")


def test_4_driver_only_cannot_contain_car(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """4. DRIVER_ONLY cannot contain a car."""
    now = datetime.now(timezone.utc) + timedelta(days=2)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=4)).isoformat()

    payload = {
        "car_id": str(available_car.id),
        "booking_type": "DRIVER_ONLY",
        "start_time": start_time,
        "end_time": end_time,
    }
    # Schema validation must reject this
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 422
    assert "car_id must be null for DRIVER_ONLY bookings" in resp.text


def test_5_with_driver_requires_car(
    api_client: TestClient,
    customer_headers: dict,
    active_global_pricing: PricingConfiguration,
):
    """5. WITH_DRIVER requires a car."""
    now = datetime.now(timezone.utc) + timedelta(days=2)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=4)).isoformat()

    payload = {
        "booking_type": "WITH_DRIVER",
        "start_time": start_time,
        "end_time": end_time,
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 422
    assert "car_id is required" in resp.text


def test_6_self_drive_cannot_contain_driver(
    db_session: Session,
    customer_user: User,
    available_car: Car,
    driver_user: User,
):
    """6. SELF_DRIVE DB constraint chk_bookings_self_drive_driver forbids non-null driver_id."""
    sp = db_session.begin_nested()
    now = datetime.now(timezone.utc)
    booking = Booking(
        customer_id=customer_user.id,
        car_id=available_car.id,
        owner_of_record_id=available_car.owner_id,
        driver_id=driver_user.id,  # Invalid for SELF_DRIVE!
        booking_type=BookingType.SELF_DRIVE.value,
        start_time=now,
        end_time=now + timedelta(hours=4),
        payment_option="FULL_100",
        base_rental_amount=Decimal("400.00"),
        driver_charge=Decimal("0.00"),
        platform_fee=Decimal("40.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("2440.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("2440.00"),
        pickup_location="Hub",
        dropoff_location="Hub",
    )
    db_session.add(booking)
    with pytest.raises(Exception) as exc_info:
        db_session.flush()
    assert "chk_bookings_self_drive_driver" in str(exc_info.value)
    sp.rollback()


def test_7_self_drive_has_zero_driver_charge(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """7. SELF_DRIVE has zero driver charge."""
    now = datetime.now(timezone.utc) + timedelta(days=3)
    payload = {
        "car_id": str(available_car.id),
        "booking_type": "SELF_DRIVE",
        "start_time": now.isoformat(),
        "end_time": (now + timedelta(hours=6)).isoformat(),
        "payment_option": "FULL_100",
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert Decimal(data["driver_charge"]) == Decimal("0.00")


def test_8_driver_only_has_zero_base_rental(
    api_client: TestClient,
    customer_headers: dict,
    active_global_pricing: PricingConfiguration,
):
    """8. DRIVER_ONLY has zero base rental."""
    now = datetime.now(timezone.utc) + timedelta(days=3)
    payload = {
        "booking_type": "DRIVER_ONLY",
        "start_time": now.isoformat(),
        "end_time": (now + timedelta(hours=6)).isoformat(),
        "payment_option": "FULL_100",
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert Decimal(data["base_rental_amount"]) == Decimal("0.00")
    assert Decimal(data["driver_charge"]) > Decimal("0.00")


def test_9_client_cannot_inject_monetary_values(
    api_client: TestClient,
    customer_headers: dict,
    active_global_pricing: PricingConfiguration,
):
    """9. Client cannot inject monetary values (extra fields forbidden)."""
    now = datetime.now(timezone.utc) + timedelta(days=3)
    payload = {
        "booking_type": "DRIVER_ONLY",
        "start_time": now.isoformat(),
        "end_time": (now + timedelta(hours=4)).isoformat(),
        "base_rental_amount": "1.00",
        "customer_obligation_amount": "5.00",
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 422
    assert "extra_forbidden" in resp.text


def test_10_pricing_snapshot_remains_immutable(
    api_client: TestClient,
    customer_headers: dict,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """10. Pricing snapshot on booking remains immutable when active pricing config changes."""
    now = datetime.now(timezone.utc) + timedelta(days=4)
    payload = {
        "booking_type": "DRIVER_ONLY",
        "start_time": now.isoformat(),
        "end_time": (now + timedelta(hours=4)).isoformat(),
        "payment_option": "FULL_100",
    }
    resp = api_client.post("/api/v1/bookings", json=payload, headers=customer_headers)
    assert resp.status_code == 201
    booking_id = resp.json()["id"]
    original_charge = Decimal(resp.json()["driver_charge"])

    # Mutate active pricing configuration in DB session
    active_global_pricing.driver_hourly_rate = Decimal("999.00")
    db_session.flush()

    # Re-fetch booking details
    detail_resp = api_client.get(f"/api/v1/bookings/{booking_id}", headers=customer_headers)
    assert detail_resp.status_code == 200
    assert Decimal(detail_resp.json()["driver_charge"]) == original_charge


# =========================================================================
# PHASE 9 TESTS: Availability (11 - 13)
# =========================================================================

def test_11_driver_only_does_not_consume_car_availability(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """11. DRIVER_ONLY does not consume car availability."""
    now = datetime.now(timezone.utc) + timedelta(days=5)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=6)).isoformat()

    # Create DRIVER_ONLY booking during this interval
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": start_time,
            "end_time": end_time,
            "payment_option": "FULL_100",
        },
        headers={**customer_headers},
    )
    assert resp.status_code == 201

    # Check vehicle availability - it must still be available!
    avail_resp = api_client.get(
        f"/api/v1/cars/{available_car.id}/availability",
        params={"start_time": start_time, "end_time": end_time},
    )
    assert avail_resp.status_code == 200
    assert avail_resp.json()["is_available"] is True


def test_12_self_drive_blocks_overlapping_car_bookings(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """12. SELF_DRIVE still blocks overlapping car bookings."""
    now = datetime.now(timezone.utc) + timedelta(days=6)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=6)).isoformat()

    # Book car as SELF_DRIVE
    resp1 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start_time,
            "end_time": end_time,
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp1.status_code == 201

    # Overlapping attempt must be rejected with 409 Conflict
    resp2 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": (now + timedelta(hours=2)).isoformat(),
            "end_time": (now + timedelta(hours=8)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp2.status_code == 409
    assert "not available" in resp2.text.lower() or "conflict" in resp2.text.lower()


def test_13_with_driver_blocks_overlapping_car_bookings(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """13. WITH_DRIVER still blocks overlapping car bookings."""
    now = datetime.now(timezone.utc) + timedelta(days=7)
    start_time = now.isoformat()
    end_time = (now + timedelta(hours=6)).isoformat()

    # Book car as WITH_DRIVER
    resp1 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": start_time,
            "end_time": end_time,
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp1.status_code == 201

    # Overlapping attempt on that car must be rejected with 409 Conflict
    resp2 = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start_time,
            "end_time": end_time,
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp2.status_code == 409


# =========================================================================
# PHASE 9 TESTS: Trip Authorization (14 - 20)
# =========================================================================

def _confirm_booking_with_full_payment(
    db_session: Session,
    booking_id: uuid.UUID,
):
    """Helper to mock payment and confirm a booking."""
    booking = db_session.get(Booking, booking_id)
    assert booking is not None
    booking.amount_paid = booking.customer_obligation_amount
    booking.amount_due = Decimal("0.00")
    booking.status = BookingStatus.CONFIRMED.value
    booking.payment_stage = BookingPaymentStage.FULLY_PAID.value
    db_session.flush()


def test_14_self_drive_customer_can_start_after_payment(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """14. SELF_DRIVE customer can start trip after full payment."""
    now = datetime.now(timezone.utc) + timedelta(days=8)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    b_id = uuid.UUID(resp.json()["id"])

    _confirm_booking_with_full_payment(db_session, b_id)

    # Submit vehicle handoff
    api_client.post(
        f"/api/v1/trips/{b_id}/handoff",
        headers=customer_headers,
        json={"start_odometer": 10000, "start_fuel_percentage": 100},
    )

    # Customer starts trip
    start_resp = api_client.post(f"/api/v1/trips/{b_id}/start", headers=customer_headers)
    assert start_resp.status_code == 200, start_resp.text
    assert start_resp.json()["status"] == "IN_PROGRESS"


def test_15_self_drive_customer_can_complete_after_start(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """15. SELF_DRIVE customer can complete trip after start."""
    now = datetime.now(timezone.utc) + timedelta(days=9)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    b_id = uuid.UUID(resp.json()["id"])
    _confirm_booking_with_full_payment(db_session, b_id)

    # Submit vehicle handoff
    api_client.post(
        f"/api/v1/trips/{b_id}/handoff",
        headers=customer_headers,
        json={"start_odometer": 10000, "start_fuel_percentage": 100},
    )

    api_client.post(f"/api/v1/trips/{b_id}/start", headers=customer_headers)
    return_resp = api_client.post(
        f"/api/v1/trips/{b_id}/return",
        headers=customer_headers,
        json={"end_odometer": 10020, "end_fuel_percentage": 90, "return_condition": "GOOD"},
    )
    assert return_resp.status_code == 201, return_resp.text
    complete_resp = api_client.post(f"/api/v1/trips/{b_id}/complete", headers=customer_headers)
    assert complete_resp.status_code == 200, complete_resp.text
    assert complete_resp.json()["status"] == "COMPLETED"


def test_16_driver_only_customer_cannot_start(
    api_client: TestClient,
    customer_headers: dict,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """16. DRIVER_ONLY customer cannot start trip (403 Forbidden)."""
    now = datetime.now(timezone.utc) + timedelta(days=10)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    b_id = uuid.UUID(resp.json()["id"])
    _confirm_booking_with_full_payment(db_session, b_id)

    start_resp = api_client.post(f"/api/v1/trips/{b_id}/start", headers=customer_headers)
    assert start_resp.status_code == 403
    assert "driver partner" in start_resp.text.lower()


def test_17_driver_only_customer_cannot_complete(
    api_client: TestClient,
    customer_headers: dict,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """17. DRIVER_ONLY customer cannot complete trip (403 Forbidden)."""
    now = datetime.now(timezone.utc) + timedelta(days=11)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    b_id = uuid.UUID(resp.json()["id"])
    _confirm_booking_with_full_payment(db_session, b_id)

    # Even if status is manually set to IN_PROGRESS in DB:
    booking = db_session.get(Booking, b_id)
    booking.status = BookingStatus.IN_PROGRESS.value
    db_session.flush()

    comp_resp = api_client.post(f"/api/v1/trips/{b_id}/complete", headers=customer_headers)
    assert comp_resp.status_code == 403
    assert "driver partner" in comp_resp.text.lower()


def test_18_with_driver_customer_cannot_start(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """18. WITH_DRIVER customer cannot start trip (403 Forbidden)."""
    now = datetime.now(timezone.utc) + timedelta(days=12)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    b_id = uuid.UUID(resp.json()["id"])
    _confirm_booking_with_full_payment(db_session, b_id)

    start_resp = api_client.post(f"/api/v1/trips/{b_id}/start", headers=customer_headers)
    assert start_resp.status_code == 403
    assert "driver partner" in start_resp.text.lower()


def test_19_with_driver_customer_cannot_complete(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """19. WITH_DRIVER customer cannot complete trip (403 Forbidden)."""
    now = datetime.now(timezone.utc) + timedelta(days=13)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    b_id = uuid.UUID(resp.json()["id"])
    _confirm_booking_with_full_payment(db_session, b_id)

    booking = db_session.get(Booking, b_id)
    booking.status = BookingStatus.IN_PROGRESS.value
    db_session.flush()

    comp_resp = api_client.post(f"/api/v1/trips/{b_id}/complete", headers=customer_headers)
    assert comp_resp.status_code == 403
    assert "driver partner" in comp_resp.text.lower()


def test_20_assigned_driver_authorization_intact(
    api_client: TestClient,
    driver_headers: dict,
    driver_user: User,
    available_car: Car,
    customer_user: User,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """20. When a driver is legitimately assigned, that driver can start and complete trip."""
    now = datetime.now(timezone.utc) + timedelta(days=14)
    # Create booking directly with assigned driver
    booking = Booking(
        customer_id=customer_user.id,
        car_id=available_car.id,
        owner_of_record_id=available_car.owner_id,
        driver_id=driver_user.id,
        booking_type=BookingType.WITH_DRIVER.value,
        start_time=now,
        end_time=now + timedelta(hours=4),
        payment_option="FULL_100",
        base_rental_amount=Decimal("400.00"),
        driver_charge=Decimal("200.00"),
        platform_fee=Decimal("60.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("2660.00"),
        amount_paid=Decimal("2660.00"),
        amount_due=Decimal("0.00"),
        status=BookingStatus.CONFIRMED.value,
        payment_stage=BookingPaymentStage.FULLY_PAID.value,
        pickup_location="Hub",
        dropoff_location="Hub",
    )
    db_session.add(booking)
    db_session.flush()

    # Submit vehicle handoff
    api_client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers=driver_headers,
        json={"start_odometer": 10000, "start_fuel_percentage": 100},
    )

    # Assigned driver starts trip
    start_resp = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=driver_headers)
    assert start_resp.status_code == 200, start_resp.text
    assert start_resp.json()["status"] == "IN_PROGRESS"

    # Assigned driver submits mandatory vehicle return inspection
    return_resp = api_client.post(
        f"/api/v1/trips/{booking.id}/return",
        headers=driver_headers,
        json={"end_odometer": 10020, "end_fuel_percentage": 90, "return_condition": "GOOD"},
    )
    assert return_resp.status_code == 201, return_resp.text

    # Assigned driver completes trip
    comp_resp = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=driver_headers)
    assert comp_resp.status_code == 200, comp_resp.text
    assert comp_resp.json()["status"] == "COMPLETED"


# =========================================================================
# PHASE 9 TESTS: Concurrency & Regression (21 - 25)
# =========================================================================

def test_21_concurrent_self_drive_booking_protection():
    """21. Existing SELF_DRIVE concurrent booking protection still works (row locking)."""
    with SessionLocal() as session:
        owner = User(
            first_name="ConcOwner",
            last_name="Test",
            email=f"conc_own_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="OWNER",
            is_active=True,
        )
        session.add(owner)
        session.flush()

        car = Car(
            owner_id=owner.id,
            make="Honda",
            model="City",
            year=2023,
            license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Red",
            seating_capacity=5,
            fuel_type="PETROL",
            transmission="AUTOMATIC",
            location_city="Hyderabad",
            rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            is_active=True,
            is_available=True,
        )
        session.add(car)
        session.flush()

        cfg = PricingConfiguration(
            car_id=car.id,
            hourly_rate=Decimal("150.00"),
            daily_rate=Decimal("1800.00"),
            driver_hourly_rate=Decimal("100.00"),
            driver_daily_rate=Decimal("800.00"),
            security_deposit=Decimal("2000.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        )
        session.add(cfg)

        cust_a = User(
            first_name="CustA",
            last_name="Test",
            email=f"ca_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CUSTOMER",
            is_active=True,
        )
        cust_b = User(
            first_name="CustB",
            last_name="Test",
            email=f"cb_{uuid.uuid4().hex[:8]}@example.com",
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

    start = datetime.now(timezone.utc) + timedelta(days=35)
    end = start + timedelta(hours=6)

    payload = {
        "car_id": str(car_id),
        "booking_type": "SELF_DRIVE",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "payment_option": "FULL_100",
    }

    app.dependency_overrides.clear()

    def attempt_booking(headers: dict):
        c = TestClient(app, raise_server_exceptions=False)
        return c.post("/api/v1/bookings", json=payload, headers=headers)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f_a = executor.submit(attempt_booking, headers_a)
            f_b = executor.submit(attempt_booking, headers_b)
            res_a = f_a.result()
            res_b = f_b.result()

        statuses = [res_a.status_code, res_b.status_code]
        assert 201 in statuses, f"Expected one 201, got {statuses}"
        assert 409 in statuses, f"Expected one 409, got {statuses}"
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


def test_22_existing_payment_flow_works(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """22. Existing payment flow via /api/v1/payments/initiate and /confirm works smoothly."""
    now = datetime.now(timezone.utc) + timedelta(days=15)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    booking_id = resp.json()["id"]

    # Initiate payment
    init_payload = {
        "booking_id": booking_id,
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": f"init_{uuid.uuid4().hex[:12]}",
    }
    init_res = api_client.post("/api/v1/payments/initiate", json=init_payload, headers=customer_headers)
    assert init_res.status_code == 201, init_res.text
    payment_id = init_res.json()["id"]

    # Confirm payment
    confirm_payload = {
        "payment_id": payment_id,
        "gateway_payment_id": f"mock_gw_{uuid.uuid4().hex[:8]}",
    }
    confirm_res = api_client.post("/api/v1/payments/confirm", json=confirm_payload, headers=customer_headers)
    assert confirm_res.status_code == 200, confirm_res.text
    assert confirm_res.json()["status"] == "SUCCESSFUL"

    # Booking must now be CONFIRMED and FULLY_PAID
    b_resp = api_client.get(f"/api/v1/bookings/{booking_id}", headers=customer_headers)
    assert b_resp.status_code == 200
    assert b_resp.json()["status"] == "CONFIRMED"
    assert b_resp.json()["payment_stage"] == "FULLY_PAID"


def test_23_existing_cancellation_flow_works(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    active_global_pricing: PricingConfiguration,
):
    """23. Existing cancellation flow works smoothly."""
    now = datetime.now(timezone.utc) + timedelta(days=16)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    booking_id = resp.json()["id"]

    # Cancel booking
    cancel_resp = api_client.post(
        f"/api/v1/bookings/{booking_id}/cancel",
        json={"reason": "Customer change of travel schedule"},
        headers=customer_headers,
    )
    assert cancel_resp.status_code == 200, cancel_resp.text
    assert cancel_resp.json()["status"] == "CANCELLED"


def test_24_existing_car_availability_behavior_works(
    api_client: TestClient,
    available_car: Car,
):
    """24. Existing car availability endpoint /api/v1/cars/{id}/availability works."""
    now = datetime.now(timezone.utc) + timedelta(days=17)
    resp = api_client.get(
        f"/api/v1/cars/{available_car.id}/availability",
        params={
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=5)).isoformat(),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "is_available" in data
    assert data["is_available"] is True


def test_25_financial_ledger_integrity_maintained(
    api_client: TestClient,
    customer_headers: dict,
    available_car: Car,
    db_session: Session,
    active_global_pricing: PricingConfiguration,
):
    """25. Payment for a booking posts balanced ledger lines in double-entry accounting."""
    now = datetime.now(timezone.utc) + timedelta(days=18)
    resp = api_client.post(
        "/api/v1/bookings",
        json={
            "car_id": str(available_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "payment_option": "FULL_100",
        },
        headers=customer_headers,
    )
    assert resp.status_code == 201
    booking_id = resp.json()["id"]

    # Initiate payment
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": booking_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"init_{uuid.uuid4().hex[:12]}",
        },
        headers=customer_headers,
    )
    assert init_res.status_code == 201
    payment_id = init_res.json()["id"]

    # Confirm payment
    confirm_res = api_client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"mock_gw_{uuid.uuid4().hex[:8]}",
        },
        headers=customer_headers,
    )
    assert confirm_res.status_code == 200

    # Query financial transactions for this booking
    txs = list(
        db_session.scalars(
            select(FinancialTransaction).where(FinancialTransaction.booking_id == uuid.UUID(booking_id))
        ).all()
    )
    assert len(txs) >= 1
    for tx in txs:
        # Sum debits and credits
        lines = tx.lines
        total_debit = sum(line.debit for line in lines)
        total_credit = sum(line.credit for line in lines)
        assert total_debit == total_credit, f"Ledger unbalanced: debit {total_debit} != credit {total_credit}"
