from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dependencies.auth import create_access_token
from app.main import app
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.services.driver_service import DriverService
from app.services.pricing_service import PricingService


from app.db.database import get_db
from app.dependencies.transaction import get_db_transaction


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
def canonical_owner_user(db_session: Session) -> User:
    user = User(
        first_name="Canonical",
        last_name="Owner",
        email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def second_owner_user(db_session: Session) -> User:
    user = User(
        first_name="Second",
        last_name="Owner",
        email=f"owner2_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def unprofiled_driver_user(db_session: Session) -> User:
    user = User(
        first_name="NewDriver",
        last_name="Test",
        email=f"newdriver_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


# =============================================================================
# OWNER TESTS (1 - 10)
# =============================================================================

def test_01_canonical_owner_role_accepted_at_registration(client: TestClient, db_session: Session):
    """1. Canonical owner role is accepted and persisted as OWNER."""
    email = f"owner_reg_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 10000000000:010d}"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Kiran",
            "last_name": "Kumar",
            "email": email,
            "phone": phone,
            "password": "Password123!",
            "role": "OWNER",
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()
    assert data["user"]["role"] == "OWNER"

    db_user = db_session.query(User).filter(User.email == email).first()
    assert db_user is not None
    assert db_user.role == "OWNER"


def test_02_legacy_owner_role_normalized_consistently(client: TestClient, canonical_owner_user: User):
    """2. Legacy CAR_OWNER role is normalized to canonical OWNER across registration, JWT, and access."""
    # Register with CAR_OWNER
    email = f"legacy_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 10000000000:010d}"
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Legacy",
            "last_name": "Owner",
            "email": email,
            "phone": phone,
            "password": "Password123!",
            "role": "CAR_OWNER",
        },
    )
    assert reg_resp.status_code == status.HTTP_201_CREATED
    assert reg_resp.json()["user"]["role"] == "OWNER"

    # Token minted with CAR_OWNER is recognized as OWNER
    legacy_token = create_access_token(user_id=canonical_owner_user.id, role="CAR_OWNER")
    resp = client.get("/api/v1/owner/cars", headers={"Authorization": f"Bearer {legacy_token}"})
    assert resp.status_code == status.HTTP_200_OK


def test_03_customer_cannot_access_owner_car_management(client: TestClient, customer_user: User):
    """3. Customer role is forbidden from owner car management endpoints."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # GET /owner/cars -> 403
    resp_get = client.get("/api/v1/owner/cars", headers=headers)
    assert resp_get.status_code == status.HTTP_403_FORBIDDEN

    # POST /owner/cars -> 403
    resp_post = client.post(
        "/api/v1/owner/cars",
        headers=headers,
        json={
            "make": "Toyota",
            "model": "Innova",
            "year": 2022,
            "license_plate": f"TS{uuid.uuid4().hex[:6].upper()}",
            "seating_capacity": 7,
            "fuel_type": "DIESEL",
            "transmission": "MANUAL",
            "location_city": "Hyderabad",
        },
    )
    assert resp_post.status_code == status.HTTP_403_FORBIDDEN


def test_04_driver_cannot_access_owner_car_management(client: TestClient, driver_user: User):
    """4. Driver role is forbidden from owner car management endpoints."""
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}

    resp_get = client.get("/api/v1/owner/cars", headers=headers)
    assert resp_get.status_code == status.HTTP_403_FORBIDDEN

    resp_post = client.post(
        "/api/v1/owner/cars",
        headers=headers,
        json={
            "make": "Toyota",
            "model": "Innova",
            "year": 2022,
            "license_plate": f"TS{uuid.uuid4().hex[:6].upper()}",
            "seating_capacity": 7,
            "fuel_type": "DIESEL",
            "transmission": "MANUAL",
            "location_city": "Hyderabad",
        },
    )
    assert resp_post.status_code == status.HTTP_403_FORBIDDEN


def test_05_owner_can_list_their_own_cars(client: TestClient, canonical_owner_user: User, test_car: Car, db_session: Session):
    """5. Authenticated owner can list their own registered cars."""
    # Ensure test_car belongs to canonical_owner_user
    test_car.owner_id = canonical_owner_user.id
    db_session.flush()
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.get("/api/v1/owner/cars", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 1
    car_ids = [item["id"] for item in data["items"]]
    assert str(test_car.id) in car_ids


def test_06_owner_can_create_a_car(client: TestClient, canonical_owner_user: User, db_session: Session):
    """6. Owner can successfully register a new car with required fields."""
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    headers = {"Authorization": f"Bearer {token}"}
    plate = f"TS09{uuid.uuid4().hex[:6].upper()}"

    resp = client.post(
        "/api/v1/owner/cars",
        headers=headers,
        json={
            "make": "Maruti",
            "model": "Ertiga",
            "year": 2023,
            "license_plate": plate,
            "color": "Magma Grey",
            "seating_capacity": 7,
            "fuel_type": "CNG",
            "transmission": "MANUAL",
            "location_city": "Hyderabad",
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()
    assert data["make"] == "Maruti"
    assert data["model"] == "Ertiga"
    assert data["license_plate"] == plate
    assert data["owner_id"] == canonical_owner_user.id
    assert data["is_active"] is True
    assert data["is_available"] is True


def test_07_owner_cannot_assign_another_owner_id(client: TestClient, canonical_owner_user: User, second_owner_user: User):
    """7. Owner request body cannot supply owner_id (extra fields forbidden -> 422)."""
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/api/v1/owner/cars",
        headers=headers,
        json={
            "owner_id": second_owner_user.id,  # Client attempting to spoof or assign another owner
            "make": "Honda",
            "model": "City",
            "year": 2021,
            "license_plate": f"TS{uuid.uuid4().hex[:6].upper()}",
            "seating_capacity": 5,
            "fuel_type": "PETROL",
            "transmission": "AUTOMATIC",
            "location_city": "Hyderabad",
        },
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_08_owner_a_cannot_access_owner_b_car_data(
    client: TestClient,
    canonical_owner_user: User,
    second_owner_user: User,
    db_session: Session
):
    """8. Tenant isolation: Owner A cannot access Owner B's vehicle details."""
    car_b = Car(
        owner_id=second_owner_user.id,
        make="Tata",
        model="Nexon",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        seating_capacity=5,
        fuel_type="ELECTRIC",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car_b)
    db_session.flush()

    # Owner A attempts to access Owner B's car
    token_a = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    resp = client.get(f"/api/v1/owner/cars/{car_b.id}", headers={"Authorization": f"Bearer {token_a}"})
    assert resp.status_code == status.HTTP_403_FORBIDDEN


def test_09_newly_created_car_has_correct_authenticated_owner_id(
    client: TestClient,
    canonical_owner_user: User,
    db_session: Session
):
    """9. Newly created car is strictly bound to the authenticated owner's ID in database."""
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    headers = {"Authorization": f"Bearer {token}"}
    plate = f"TS{uuid.uuid4().hex[:6].upper()}"

    resp = client.post(
        "/api/v1/owner/cars",
        headers=headers,
        json={
            "make": "Kia",
            "model": "Seltos",
            "year": 2022,
            "license_plate": plate,
            "seating_capacity": 5,
            "fuel_type": "DIESEL",
            "transmission": "AUTOMATIC",
            "location_city": "Hyderabad",
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED
    car_id = resp.json()["id"]

    db_car = db_session.get(Car, uuid.UUID(car_id))
    assert db_car is not None
    assert db_car.owner_id == canonical_owner_user.id


def test_10_owner_car_creation_does_not_create_unnecessary_pricing_rows(
    client: TestClient,
    canonical_owner_user: User,
    db_session: Session
):
    """10. Free-tier DB safety: Owner car creation must NOT insert extra pricing configuration rows."""
    pricing_count_before = db_session.scalar(select(func.count(PricingConfiguration.id))) or 0

    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    resp = client.post(
        "/api/v1/owner/cars",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "make": "Mahindra",
            "model": "XUV700",
            "year": 2023,
            "license_plate": f"TS{uuid.uuid4().hex[:6].upper()}",
            "seating_capacity": 7,
            "fuel_type": "DIESEL",
            "transmission": "AUTOMATIC",
            "location_city": "Hyderabad",
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED

    pricing_count_after = db_session.scalar(select(func.count(PricingConfiguration.id))) or 0
    assert pricing_count_after == pricing_count_before


# =============================================================================
# DRIVER TESTS (11 - 20)
# =============================================================================

def test_11_driver_can_create_their_own_profile(
    client: TestClient,
    unprofiled_driver_user: User,
    db_session: Session
):
    """11. Authenticated driver can create their onboarding driver profile."""
    token = create_access_token(user_id=unprofiled_driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}
    lic_num = f"DL{uuid.uuid4().hex[:8].upper()}"

    resp = client.post(
        "/api/v1/drivers/profile",
        headers=headers,
        json={
            "license_number": lic_num,
            "license_expiry_date": str((date.today() + timedelta(days=730))),
            "experience_years": 4,
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()
    assert data["license_number"] == lic_num
    assert data["user_id"] == unprofiled_driver_user.id
    assert data["is_available"] is True
    assert data["is_verified"] is False  # Cannot self-verify


def test_12_duplicate_driver_profile_creation_rejected_safely(
    client: TestClient,
    unprofiled_driver_user: User
):
    """12. Idempotency/uniqueness: Duplicate profile creation returns HTTP 409 Conflict."""
    token = create_access_token(user_id=unprofiled_driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "license_number": f"DL{uuid.uuid4().hex[:8].upper()}",
        "license_expiry_date": str((date.today() + timedelta(days=365))),
        "experience_years": 3,
    }

    # First attempt succeeds
    resp1 = client.post("/api/v1/drivers/profile", headers=headers, json=payload)
    assert resp1.status_code == status.HTTP_201_CREATED

    # Second attempt returns 409 Conflict
    resp2 = client.post(
        "/api/v1/drivers/profile",
        headers=headers,
        json={
            "license_number": f"DL_NEW_{uuid.uuid4().hex[:6].upper()}",
            "license_expiry_date": str((date.today() + timedelta(days=500))),
            "experience_years": 5,
        },
    )
    assert resp2.status_code == status.HTTP_409_CONFLICT


def test_13_customer_cannot_create_driver_profile(client: TestClient, customer_user: User):
    """13. Customer role cannot create a driver profile."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/api/v1/drivers/profile",
        headers=headers,
        json={
            "license_number": f"DL{uuid.uuid4().hex[:8].upper()}",
            "license_expiry_date": str((date.today() + timedelta(days=365))),
            "experience_years": 2,
        },
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN


def test_14_owner_cannot_create_driver_profile(client: TestClient, canonical_owner_user: User):
    """14. Owner role cannot create a driver profile."""
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/api/v1/drivers/profile",
        headers=headers,
        json={
            "license_number": f"DL{uuid.uuid4().hex[:8].upper()}",
            "license_expiry_date": str((date.today() + timedelta(days=365))),
            "experience_years": 2,
        },
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN


def test_15_driver_can_retrieve_their_own_profile(client: TestClient, driver_user: User):
    """15. Authenticated driver can retrieve their own profile via GET /api/v1/drivers/me."""
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.get("/api/v1/drivers/me", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["user_id"] == driver_user.id
    assert "license_number" in data
    assert "is_available" in data


def test_16_driver_can_toggle_availability(client: TestClient, driver_user: User):
    """16. Driver can toggle their operational availability status."""
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}

    # Mark UNAVAILABLE
    resp_off = client.patch(
        "/api/v1/drivers/me/availability",
        headers=headers,
        json={"is_available": False},
    )
    assert resp_off.status_code == status.HTTP_200_OK
    assert resp_off.json()["is_available"] is False

    # Mark AVAILABLE
    resp_on = client.patch(
        "/api/v1/drivers/me/availability",
        headers=headers,
        json={"is_available": True},
    )
    assert resp_on.status_code == status.HTTP_200_OK
    assert resp_on.json()["is_available"] is True


def test_17_customer_cannot_toggle_driver_availability(client: TestClient, customer_user: User):
    """17. Customer cannot modify driver availability."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.patch(
        "/api/v1/drivers/me/availability",
        headers=headers,
        json={"is_available": False},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN


def test_18_owner_cannot_toggle_driver_availability(client: TestClient, canonical_owner_user: User):
    """18. Owner cannot modify driver availability."""
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.patch(
        "/api/v1/drivers/me/availability",
        headers=headers,
        json={"is_available": False},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN


def test_19_driver_cannot_self_verify(client: TestClient, unprofiled_driver_user: User):
    """19. Drivers cannot self-assign is_verified (extra fields forbidden -> 422)."""
    token = create_access_token(user_id=unprofiled_driver_user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/api/v1/drivers/profile",
        headers=headers,
        json={
            "license_number": f"DL{uuid.uuid4().hex[:8].upper()}",
            "license_expiry_date": str((date.today() + timedelta(days=365))),
            "experience_years": 3,
            "is_verified": True,  # Attempting self-verification
        },
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_20_unverified_driver_is_not_operationally_eligible(
    client: TestClient,
    unprofiled_driver_user: User,
    db_session: Session
):
    """20. Driver eligibility check strictly rejects unverified or expired drivers."""
    # Create an unverified driver profile directly
    profile = DriverProfile(
        user_id=unprofiled_driver_user.id,
        license_number=f"DL{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=date.today() + timedelta(days=365),
        experience_years=2,
        is_available=True,
        is_verified=False,  # Unverified
    )
    db_session.add(profile)
    db_session.flush()

    eligible, reason = DriverService.check_eligibility(profile)
    assert eligible is False
    assert "not verified" in reason.lower()

    # If verified but unavailable
    profile.is_verified = True
    profile.is_available = False
    eligible, reason = DriverService.check_eligibility(profile)
    assert eligible is False
    assert "unavailable" in reason.lower()

    # If verified, available, but expired license
    profile.is_available = True
    profile.license_expiry_date = date.today() - timedelta(days=1)
    eligible, reason = DriverService.check_eligibility(profile)
    assert eligible is False
    assert "expired" in reason.lower()

    # Fully eligible driver
    profile.license_expiry_date = date.today() + timedelta(days=180)
    eligible, reason = DriverService.check_eligibility(profile)
    assert eligible is True
    assert reason is None


# =============================================================================
# PRICING RELATIONSHIP (21 - 22)
# =============================================================================

def test_21_owner_created_car_uses_global_pricing_fallback(
    client: TestClient,
    canonical_owner_user: User,
    db_session: Session
):
    """21. Owner-created vehicle automatically resolves global pricing configuration without per-car row."""
    token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    resp = client.post(
        "/api/v1/owner/cars",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "make": "Volkswagen",
            "model": "Virtus",
            "year": 2023,
            "license_plate": f"TS{uuid.uuid4().hex[:6].upper()}",
            "seating_capacity": 5,
            "fuel_type": "PETROL",
            "transmission": "AUTOMATIC",
            "location_city": "Hyderabad",
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED
    car_id = uuid.UUID(resp.json()["id"])

    pricing_service = PricingService(db_session)
    config = pricing_service.get_pricing_configuration(car_id)
    assert config is not None
    assert config.is_active is True
    assert config.car_id is None  # Global fallback


def test_22_pricing_quote_works_seamlessly_for_owner_car(
    client: TestClient,
    canonical_owner_user: User,
    customer_user: User,
    db_session: Session
):
    """22. Customer can request quote for an owner-created car using global fallback pricing."""
    owner_token = create_access_token(user_id=canonical_owner_user.id, role="OWNER")
    resp_car = client.post(
        "/api/v1/owner/cars",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "make": "Skoda",
            "model": "Slavia",
            "year": 2023,
            "license_plate": f"TS{uuid.uuid4().hex[:6].upper()}",
            "seating_capacity": 5,
            "fuel_type": "PETROL",
            "transmission": "MANUAL",
            "location_city": "Hyderabad",
        },
    )
    assert resp_car.status_code == status.HTTP_201_CREATED
    car_id = resp_car.json()["id"]

    # Customer queries quote for this owner car
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(days=2)

    resp_quote = client.post(
        "/api/v1/pricing/quote",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": car_id,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    assert resp_quote.status_code == status.HTTP_200_OK
    quote_data = resp_quote.json()
    assert quote_data["car_id"] == car_id
    assert quote_data["booking_type"] == "SELF_DRIVE"
    assert Decimal(str(quote_data["customer_obligation_amount"])) > 0


# =============================================================================
# REGRESSION TESTS (23 - 30)
# =============================================================================

def test_23_existing_self_drive_quote_works(client: TestClient, customer_user: User, test_car: Car):
    """23. Regression: Existing SELF_DRIVE quote continues to compute accurately."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(days=2)

    resp = client.post(
        "/api/v1/pricing/quote",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(test_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["booking_type"] == "SELF_DRIVE"
    assert Decimal(str(data["driver_charge"])) == Decimal("0.00")
    assert Decimal(str(data["customer_obligation_amount"])) > 0


def test_24_existing_driver_only_quote_works(client: TestClient, customer_user: User):
    """24. Regression: Existing DRIVER_ONLY quote continues to compute accurately."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(days=1)

    resp = client.post(
        "/api/v1/pricing/quote",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_type": "DRIVER_ONLY",
            "car_id": None,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["booking_type"] == "DRIVER_ONLY"
    assert Decimal(str(data["base_rental_amount"])) == Decimal("0.00")
    assert Decimal(str(data["driver_charge"])) > 0


def test_25_existing_with_driver_quote_works(client: TestClient, customer_user: User, test_car: Car):
    """25. Regression: Existing WITH_DRIVER quote computes base rental and driver charge."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(days=2)

    resp = client.post(
        "/api/v1/pricing/quote",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(test_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["booking_type"] == "WITH_DRIVER"
    assert Decimal(str(data["base_rental_amount"])) > 0
    assert Decimal(str(data["driver_charge"])) > 0


def test_26_existing_booking_creation_works(client: TestClient, customer_user: User, test_car: Car):
    """26. Regression: Customer can create booking with server-derived pricing."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=5)
    end = start + timedelta(days=7)

    resp = client.post(
        "/api/v1/bookings",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(test_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "pickup_location": "Airport Terminal",
            "dropoff_location": "Tech Hub",
            "payment_option": "FULL_100",
        },
    )
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()
    assert data["booking_type"] == "SELF_DRIVE"
    assert data["status"] in ("PENDING", "AWAITING_PAYMENT")


def test_27_existing_payment_flow_works(client: TestClient, customer_user: User, test_car: Car):
    """27. Regression: Customer can execute mock payment to confirm booking."""
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=10)
    end = start + timedelta(days=12)

    booking_resp = client.post(
        "/api/v1/bookings",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(test_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "pickup_location": "Secunderabad",
            "dropoff_location": "Gachibowli",
            "payment_option": "FULL_100",
        },
    )
    assert booking_resp.status_code == status.HTTP_201_CREATED
    booking_id = booking_resp.json()["id"]

    # Initiate payment
    init_res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "booking_id": booking_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"init_{uuid.uuid4().hex[:12]}",
        },
    )
    assert init_res.status_code == status.HTTP_201_CREATED
    payment_id = init_res.json()["id"]

    # Confirm payment
    confirm_res = client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"mock_gw_{uuid.uuid4().hex[:8]}",
        },
    )
    assert confirm_res.status_code == status.HTTP_200_OK
    assert confirm_res.json()["status"] == "SUCCESSFUL"


def test_28_existing_trip_lifecycle_works(
    client: TestClient,
    customer_user: User,
    test_car: Car
):
    """28. Regression: Trip can start and complete through authoritative lifecycle."""
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    start = datetime.now(timezone.utc) + timedelta(days=15)
    end = start + timedelta(days=17)

    # Create & pay booking
    booking_resp = client.post(
        "/api/v1/bookings",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(test_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "pickup_location": "Station",
            "dropoff_location": "Airport",
            "payment_option": "FULL_100",
        },
    )
    booking_id = booking_resp.json()["id"]

    init_res = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "booking_id": booking_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": f"init_{uuid.uuid4().hex[:12]}",
        },
    )
    assert init_res.status_code == status.HTTP_201_CREATED
    payment_id = init_res.json()["id"]

    confirm_res = client.post(
        "/api/v1/payments/confirm",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"mock_gw_{uuid.uuid4().hex[:8]}",
        },
    )
    assert confirm_res.status_code == status.HTTP_200_OK

    # Pre-trip vehicle handoff inspection
    handoff_res = client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "start_odometer": 10000,
            "start_fuel_percentage": 100,
        },
    )
    assert handoff_res.status_code == status.HTTP_201_CREATED

    # Start trip
    start_resp = client.post(
        f"/api/v1/trips/{booking_id}/start",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert start_resp.status_code == status.HTTP_200_OK
    assert start_resp.json()["status"] == "IN_PROGRESS"

    # Submit mandatory vehicle return inspection
    ret_resp = client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "end_odometer": 10020,
            "end_fuel_percentage": 90,
            "return_condition": "GOOD",
        },
    )
    assert ret_resp.status_code == status.HTTP_201_CREATED, ret_resp.text

    # Complete trip
    comp_resp = client.post(
        f"/api/v1/trips/{booking_id}/complete",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert comp_resp.status_code == status.HTTP_200_OK
    assert comp_resp.json()["status"] == "COMPLETED"


def test_29_existing_customer_car_discovery_works(client: TestClient):
    """29. Regression: Public customer catalog returns safe projection."""
    resp = client.get("/api/v1/cars")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert "items" in data
    assert "total" in data
    if data["items"]:
        item = data["items"][0]
        assert "id" in item
        assert "make" in item
        assert "model" in item
        assert "license_plate" not in item  # Privacy preserved!
        assert "owner_id" not in item  # Privacy preserved!


def test_30_existing_authorization_security_enforced(client: TestClient):
    """30. Regression: Unauthenticated access to protected endpoints is rejected with 401."""
    assert client.get("/api/v1/owner/cars").status_code == status.HTTP_401_UNAUTHORIZED
    assert client.post("/api/v1/owner/cars", json={}).status_code == status.HTTP_401_UNAUTHORIZED
    assert client.get("/api/v1/drivers/me").status_code == status.HTTP_401_UNAUTHORIZED
    assert client.post("/api/v1/drivers/profile", json={}).status_code == status.HTTP_401_UNAUTHORIZED
    assert client.get("/api/v1/bookings/me").status_code == status.HTTP_401_UNAUTHORIZED

