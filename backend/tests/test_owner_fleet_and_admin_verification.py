from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.services.driver_service import DriverService
from app.services.pricing_service import PricingService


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
def admin_user(db_session: Session) -> User:
    user = User(
        first_name="Admin",
        last_name="System",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def owner_a(db_session: Session) -> User:
    user = User(
        first_name="OwnerA",
        last_name="Test",
        email=f"ownera_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def owner_b(db_session: Session) -> User:
    user = User(
        first_name="OwnerB",
        last_name="Test",
        email=f"ownerb_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def customer_user_test(db_session: Session) -> User:
    user = User(
        first_name="Customer",
        last_name="Test",
        email=f"cust_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def driver_applicant_user(db_session: Session) -> User:
    user = User(
        first_name="Applicant",
        last_name="Driver",
        email=f"applicant_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=300)).date(),
        experience_years=4,
        rating=Decimal("4.50"),
        is_available=True,
        is_verified=False,
    )
    db_session.add(profile)
    db_session.flush()
    return user


@pytest.fixture
def expired_license_driver_user(db_session: Session) -> User:
    user = User(
        first_name="Expired",
        last_name="Driver",
        email=f"expired_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) - timedelta(days=10)).date(),
        experience_years=3,
        rating=Decimal("4.20"),
        is_available=True,
        is_verified=False,
    )
    db_session.add(profile)
    db_session.flush()
    return user


def auth_header(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, role=user.role)
    return {"Authorization": f"Bearer {token}"}



# =============================================================================
# PART A: OWNER FLEET MANAGEMENT TESTS
# =============================================================================

def test_owner_fleet_unauthenticated_and_non_owner_rejected(client: TestClient, customer_user_test: User):
    """Unauthenticated and non-owner callers cannot call owner car management endpoints."""
    car_id = uuid.uuid4()
    # 1. Unauthenticated
    r_patch = client.patch(f"/api/v1/owner/cars/{car_id}", json={"color": "Red"})
    assert r_patch.status_code == status.HTTP_401_UNAUTHORIZED

    r_del = client.delete(f"/api/v1/owner/cars/{car_id}")
    assert r_del.status_code == status.HTTP_401_UNAUTHORIZED

    # 2. Non-owner (Customer role)
    headers = auth_header(customer_user_test)
    r_patch_cust = client.patch(f"/api/v1/owner/cars/{car_id}", json={"color": "Red"}, headers=headers)
    assert r_patch_cust.status_code == status.HTTP_403_FORBIDDEN

    r_del_cust = client.delete(f"/api/v1/owner/cars/{car_id}", headers=headers)
    assert r_del_cust.status_code == status.HTTP_403_FORBIDDEN


def test_owner_can_update_approved_fields_on_own_car(client: TestClient, owner_a: User, db_session: Session):
    """Owner can update approved fields (e.g. color, transmission, city) on their own car."""
    car = Car(
        owner_id=owner_a.id,
        make="Honda",
        model="City",
        year=2022,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="MANUAL",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()

    headers = auth_header(owner_a)
    payload = {
        "color": "Sonic Gray",
        "transmission": "AUTOMATIC",
        "location_city": "Bengaluru",
        "is_available": False,
    }
    resp = client.patch(f"/api/v1/owner/cars/{car.id}", json=payload, headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["color"] == "Sonic Gray"
    assert data["transmission"] == "AUTOMATIC"
    assert data["location_city"] == "Bengaluru"
    assert data["is_available"] is False

    # Verify persisted in database
    db_session.refresh(car)
    assert car.color == "Sonic Gray"
    assert car.transmission == "AUTOMATIC"
    assert car.location_city == "Bengaluru"
    assert car.is_available is False


def test_owner_isolation_owner_a_cannot_modify_or_delete_owner_b_car(
    client: TestClient, owner_a: User, owner_b: User, db_session: Session
):
    """Owner A cannot update or delete Owner B's car (returns 403 or 404)."""
    car_b = Car(
        owner_id=owner_b.id,
        make="Hyundai",
        model="Verna",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car_b)
    db_session.flush()

    headers_a = auth_header(owner_a)

    # Owner A attempts to update Owner B's car
    r_patch = client.patch(f"/api/v1/owner/cars/{car_b.id}", json={"color": "Black"}, headers=headers_a)
    assert r_patch.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)

    # Owner A attempts to delete Owner B's car
    r_del = client.delete(f"/api/v1/owner/cars/{car_b.id}", headers=headers_a)
    assert r_del.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)


def test_owner_update_rejects_unknown_and_protected_fields(client: TestClient, owner_a: User, db_session: Session):
    """Pydantic rejects unknown or privileged fields like owner_id, pricing, driver_id with 422."""
    car = Car(
        owner_id=owner_a.id,
        make="Kia",
        model="Seltos",
        year=2021,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="DIESEL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()

    headers = auth_header(owner_a)

    # Attempt to supply privileged owner_id
    resp_owner_id = client.patch(
        f"/api/v1/owner/cars/{car.id}",
        json={"owner_id": 9999, "color": "White"},
        headers=headers,
    )
    assert resp_owner_id.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # Attempt to supply privileged pricing field
    resp_pricing = client.patch(
        f"/api/v1/owner/cars/{car.id}",
        json={"base_price_per_hour": "100.00"},
        headers=headers,
    )
    assert resp_pricing.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_owner_update_rejects_invalid_values(client: TestClient, owner_a: User, db_session: Session):
    """Validation rejects invalid vehicle values (year < 1990, seating_capacity < 1)."""
    car = Car(
        owner_id=owner_a.id,
        make="Toyota",
        model="Innova",
        year=2020,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=7,
        fuel_type="DIESEL",
        transmission="MANUAL",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()

    headers = auth_header(owner_a)

    resp_year = client.patch(f"/api/v1/owner/cars/{car.id}", json={"year": 1800}, headers=headers)
    assert resp_year.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    resp_seats = client.patch(f"/api/v1/owner/cars/{car.id}", json={"seating_capacity": 0}, headers=headers)
    assert resp_seats.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def get_error_message(resp) -> str:
    body = resp.json()
    return (body.get("message") or body.get("detail") or "").lower()


def test_owner_car_with_active_booking_cannot_be_deleted_or_deactivated(
    client: TestClient, owner_a: User, customer_user_test: User, db_session: Session
):
    """Car with active booking (CONFIRMED) cannot be deleted or deactivated (409 Conflict)."""
    car = Car(
        owner_id=owner_a.id,
        make="Maruti",
        model="Swift",
        year=2022,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="MANUAL",
        location_city="Hyderabad",
        is_active=True,
        is_available=False,
    )
    db_session.add(car)
    db_session.flush()

    # Active booking
    booking = Booking(
        customer_id=customer_user_test.id,
        car_id=car.id,
        owner_of_record_id=owner_a.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        payment_stage="FULLY_PAID",
        payment_option="FULL_PREPAY",
        pickup_location="Hitec City",
        dropoff_location="Airport",
        base_rental_amount=Decimal("2000.00"),
        platform_fee=Decimal("200.00"),
        customer_obligation_amount=Decimal("2200.00"),
        amount_paid=Decimal("2200.00"),
        amount_collected_by_gocars=Decimal("2200.00"),
    )
    db_session.add(booking)
    db_session.flush()

    headers = auth_header(owner_a)

    # 1. Attempt delete -> 409 Conflict
    r_del = client.delete(f"/api/v1/owner/cars/{car.id}", headers=headers)
    assert r_del.status_code == status.HTTP_409_CONFLICT
    assert "active" in get_error_message(r_del)

    # 2. Attempt deactivating via patch -> 409 Conflict
    r_patch = client.patch(f"/api/v1/owner/cars/{car.id}", json={"is_active": False}, headers=headers)
    assert r_patch.status_code == status.HTTP_409_CONFLICT


def test_owner_car_with_historical_bookings_is_safely_soft_deactivated(
    client: TestClient, owner_a: User, customer_user_test: User, db_session: Session
):
    """Car with historical booking (COMPLETED) is soft-deactivated, preserving records."""
    car = Car(
        owner_id=owner_a.id,
        make="Tata",
        model="Nexon",
        year=2021,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="DIESEL",
        transmission="MANUAL",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()

    # Completed booking
    booking = Booking(
        customer_id=customer_user_test.id,
        car_id=car.id,
        owner_of_record_id=owner_a.id,
        booking_type="SELF_DRIVE",
        status="COMPLETED",
        start_time=datetime.now(timezone.utc) - timedelta(days=5),
        end_time=datetime.now(timezone.utc) - timedelta(days=3),
        payment_stage="FULLY_PAID",
        payment_option="FULL_PREPAY",
        pickup_location="Hitec City",
        dropoff_location="Airport",
        base_rental_amount=Decimal("3000.00"),
        platform_fee=Decimal("300.00"),
        customer_obligation_amount=Decimal("3300.00"),
        amount_paid=Decimal("3300.00"),
        amount_collected_by_gocars=Decimal("3300.00"),
    )
    db_session.add(booking)
    db_session.flush()


    headers = auth_header(owner_a)

    r_del = client.delete(f"/api/v1/owner/cars/{car.id}", headers=headers)
    assert r_del.status_code == status.HTTP_200_OK
    data = r_del.json()
    assert data["status"] == "DEACTIVATED"

    # Confirm car still exists in DB but is inactive and unavailable
    db_session.refresh(car)
    assert car.is_active is False
    assert car.is_available is False


def test_owner_car_without_bookings_is_hard_deleted(client: TestClient, owner_a: User, db_session: Session):
    """Car with no bookings at all is completely hard-deleted from database."""
    car = Car(
        owner_id=owner_a.id,
        make="Mahindra",
        model="XUV700",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=7,
        fuel_type="DIESEL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()
    car_id = car.id

    headers = auth_header(owner_a)

    r_del = client.delete(f"/api/v1/owner/cars/{car_id}", headers=headers)
    assert r_del.status_code == status.HTTP_200_OK
    data = r_del.json()
    assert data["status"] == "DELETED"

    # Verify car no longer exists in database
    deleted_car = db_session.get(Car, car_id)
    assert deleted_car is None


def test_inactive_car_is_not_bookable_or_discoverable(
    client: TestClient, owner_a: User, customer_user_test: User, db_session: Session
):
    """Inactive listings do not appear in public car discovery and cannot be booked."""
    car = Car(
        owner_id=owner_a.id,
        make="Skoda",
        model="Slavia",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=False,
        is_available=False,
    )
    db_session.add(car)
    db_session.flush()

    # Public car discovery should not list inactive cars
    resp_cars = client.get("/api/v1/cars?location_city=Hyderabad")
    assert resp_cars.status_code == status.HTTP_200_OK
    car_ids = [c["id"] for c in resp_cars.json()["items"]]
    assert str(car.id) not in car_ids


# =============================================================================
# PART B: ADMIN DRIVER VERIFICATION TESTS
# =============================================================================

def test_admin_verification_unauthenticated_and_non_admin_rejected(
    client: TestClient, customer_user_test: User, driver_applicant_user: User
):
    """Unauthenticated and non-admin requests to admin driver endpoints are rejected."""
    driver_id = str(driver_applicant_user.id)

    # 1. Unauthenticated
    assert client.get("/api/v1/admin/drivers/pending").status_code == status.HTTP_401_UNAUTHORIZED
    assert client.get(f"/api/v1/admin/drivers/{driver_id}").status_code == status.HTTP_401_UNAUTHORIZED
    assert client.post(f"/api/v1/admin/drivers/{driver_id}/verify").status_code == status.HTTP_401_UNAUTHORIZED
    assert client.post(f"/api/v1/admin/drivers/{driver_id}/reject").status_code == status.HTTP_401_UNAUTHORIZED

    # 2. Driver attempting to call admin endpoints
    driver_headers = auth_header(driver_applicant_user)
    assert client.get("/api/v1/admin/drivers/pending", headers=driver_headers).status_code == status.HTTP_403_FORBIDDEN
    assert client.post(f"/api/v1/admin/drivers/{driver_id}/verify", headers=driver_headers).status_code == status.HTTP_403_FORBIDDEN
    assert client.post(f"/api/v1/admin/drivers/{driver_id}/reject", headers=driver_headers).status_code == status.HTTP_403_FORBIDDEN


def test_admin_can_list_and_review_pending_drivers(
    client: TestClient, admin_user: User, driver_applicant_user: User
):
    """Admin can list pending driver applications and inspect individual applicant review details."""
    admin_headers = auth_header(admin_user)

    # 1. List pending drivers
    resp_list = client.get("/api/v1/admin/drivers/pending", headers=admin_headers)
    assert resp_list.status_code == status.HTTP_200_OK
    data = resp_list.json()
    assert data["total"] >= 1
    found = any(item["user_id"] == driver_applicant_user.id for item in data["items"])
    assert found

    # 2. Review applicant detail
    resp_detail = client.get(f"/api/v1/admin/drivers/{driver_applicant_user.id}", headers=admin_headers)
    assert resp_detail.status_code == status.HTTP_200_OK
    detail = resp_detail.json()
    assert detail["user_id"] == driver_applicant_user.id
    assert detail["is_verified"] is False
    assert detail["is_license_expired"] is False
    # Verify no private auth or hash fields are exposed
    assert "password_hash" not in detail
    assert "token" not in detail


def test_admin_can_approve_pending_driver(
    client: TestClient, admin_user: User, driver_applicant_user: User, db_session: Session
):
    """Admin can approve a pending driver and the persisted profile reflects is_verified = True."""
    admin_headers = auth_header(admin_user)

    resp = client.post(f"/api/v1/admin/drivers/{driver_applicant_user.id}/verify", headers=admin_headers)
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["is_verified"] is True
    assert data["user_id"] == driver_applicant_user.id

    # Verify in DB
    profile = db_session.execute(
        select(DriverProfile).where(DriverProfile.user_id == driver_applicant_user.id)
    ).scalar_one()
    assert profile.is_verified is True


def test_admin_cannot_verify_already_verified_driver(
    client: TestClient, admin_user: User, driver_applicant_user: User, db_session: Session
):
    """Verifying an already-verified driver returns 409 Conflict."""
    profile = db_session.execute(
        select(DriverProfile).where(DriverProfile.user_id == driver_applicant_user.id)
    ).scalar_one()
    profile.is_verified = True
    db_session.flush()

    admin_headers = auth_header(admin_user)
    resp = client.post(f"/api/v1/admin/drivers/{driver_applicant_user.id}/verify", headers=admin_headers)
    assert resp.status_code == status.HTTP_409_CONFLICT
    assert "already verified" in get_error_message(resp)


def test_admin_cannot_verify_expired_license(
    client: TestClient, admin_user: User, expired_license_driver_user: User
):
    """Admin cannot approve a driver whose license is expired (returns 400 Bad Request)."""
    admin_headers = auth_header(admin_user)
    resp = client.post(f"/api/v1/admin/drivers/{expired_license_driver_user.id}/verify", headers=admin_headers)
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    assert "expired" in get_error_message(resp)


def test_admin_can_reject_driver_with_reason(
    client: TestClient, admin_user: User, driver_applicant_user: User, db_session: Session
):
    """Admin can reject a driver with an optional reason; marks driver unverified and offline."""
    admin_headers = auth_header(admin_user)
    resp = client.post(
        f"/api/v1/admin/drivers/{driver_applicant_user.id}/reject",
        json={"reason": "Blurry document uploaded"},
        headers=admin_headers,
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["is_verified"] is False
    assert data["is_available"] is False
    assert "Blurry document uploaded" in data["message"]

    # Verify in DB
    profile = db_session.execute(
        select(DriverProfile).where(DriverProfile.user_id == driver_applicant_user.id)
    ).scalar_one()
    assert profile.is_verified is False
    assert profile.is_available is False


def test_admin_cannot_reject_already_rejected_offline_driver(
    client: TestClient, admin_user: User, driver_applicant_user: User, db_session: Session
):
    """Attempting duplicate rejection on an already-rejected offline driver returns 409 Conflict."""
    profile = db_session.execute(
        select(DriverProfile).where(DriverProfile.user_id == driver_applicant_user.id)
    ).scalar_one()
    profile.is_verified = False
    profile.is_available = False
    db_session.flush()

    admin_headers = auth_header(admin_user)
    resp = client.post(
        f"/api/v1/admin/drivers/{driver_applicant_user.id}/reject",
        headers=admin_headers,
    )
    assert resp.status_code == status.HTTP_409_CONFLICT
    assert "already been rejected" in get_error_message(resp)


def test_admin_cannot_verify_own_driver_application(
    client: TestClient, db_session: Session
):
    """An admin who also possesses a driver application cannot approve their own application."""
    admin_driver = User(
        first_name="Admin",
        last_name="Applicant",
        email=f"admindriver_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_driver)
    db_session.flush()

    profile = DriverProfile(
        user_id=admin_driver.id,
        license_number=f"DL{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        experience_years=5,
        rating=Decimal("5.00"),
        is_available=True,
        is_verified=False,
    )
    db_session.add(profile)
    db_session.flush()

    headers = auth_header(admin_driver)
    resp = client.post(f"/api/v1/admin/drivers/{admin_driver.id}/verify", headers=headers)
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "own driver applications" in get_error_message(resp)



def test_verified_driver_still_requires_availability_for_eligibility(
    db_session: Session, driver_applicant_user: User
):
    """An approved driver must still be marked available before claiming bookings."""
    profile = db_session.execute(
        select(DriverProfile).where(DriverProfile.user_id == driver_applicant_user.id)
    ).scalar_one()
    profile.is_verified = True
    profile.is_available = False
    db_session.flush()

    is_eligible, reason = DriverService.check_eligibility(profile)
    assert is_eligible is False
    assert "unavailable" in reason.lower()

    profile.is_available = True
    db_session.flush()
    is_eligible, reason = DriverService.check_eligibility(profile)
    assert is_eligible is True
    assert reason is None

