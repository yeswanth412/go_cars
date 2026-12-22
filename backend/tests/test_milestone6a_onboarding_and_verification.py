from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import io
import uuid
from fastapi.testclient import TestClient
import pytest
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
from app.schemas.verification import CustomerVerificationSubmitRequest
from app.services.verification_service import VerificationService


def get_error_msg(res) -> str:
    data = res.json()
    return (data.get("message") or data.get("detail") or "").lower()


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
def admin_user(db_session: Session) -> User:
    user = User(
        first_name="Super",
        last_name="Admin",
        email=f"admin_{uuid.uuid4().hex[:8]}@gocars.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_admin_pass",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def admin_headers(admin_user: User):
    token = create_access_token(user_id=admin_user.id, role="ADMIN")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def customer_user(db_session: Session) -> User:
    user = User(
        first_name="Rohan",
        last_name="Verma",
        email=f"customer_{uuid.uuid4().hex[:8]}@test.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_customer_pass",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def customer_headers(customer_user: User):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def owner_user(db_session: Session) -> User:
    user = User(
        first_name="Vikram",
        last_name="Mehta",
        email=f"owner_{uuid.uuid4().hex[:8]}@test.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_owner_pass",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def owner_headers(owner_user: User):
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def driver_user(db_session: Session) -> User:
    user = User(
        first_name="Suresh",
        last_name="Yadav",
        email=f"driver_{uuid.uuid4().hex[:8]}@test.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_driver_pass",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def driver_headers(driver_user: User):
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    return {"Authorization": f"Bearer {token}"}


# -----------------------------------------------------------------------------
# 1. Shared Authentication & Onboarding Response
# -----------------------------------------------------------------------------

def test_01_public_registration_cannot_create_admin(api_client: TestClient):
    """Clients cannot self-assign privileged ADMIN role upon registration."""
    payload = {
        "first_name": "Intruder",
        "last_name": "Hacker",
        "email": "hacker@evil.com",
        "phone": "+919999999999",
        "password": "SecurePassword123!",
        "role": "ADMIN",
    }
    response = api_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422


def test_02_shared_registration_with_purpose_and_onboarding_status(api_client: TestClient):
    """Shared registration generates authoritative onboarding status for customer, owner, and driver."""
    # A. Register Customer
    cust_res = api_client.post("/api/v1/auth/register", json={
        "first_name": "Priya",
        "last_name": "Patel",
        "email": f"priya_{uuid.uuid4().hex[:6]}@example.com",
        "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
        "password": "Password123!",
        "role": "CUSTOMER",
    })
    assert cust_res.status_code == 201
    cust_data = cust_res.json()
    assert cust_data["user"]["role"] == "CUSTOMER"
    assert cust_data["user"]["onboarding_status"]["role"] == "CUSTOMER"
    assert cust_data["user"]["onboarding_status"]["recommended_destination"] == "/cars"

    # B. Register Owner
    owner_res = api_client.post("/api/v1/auth/register", json={
        "first_name": "Anil",
        "last_name": "Kapoor",
        "email": f"anil_{uuid.uuid4().hex[:6]}@example.com",
        "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
        "password": "Password123!",
        "role": "OWNER",
    })
    assert owner_res.status_code == 201
    owner_data = owner_res.json()
    assert owner_data["user"]["role"] == "OWNER"
    assert owner_data["user"]["onboarding_status"]["recommended_destination"] == "/owner/cars"

    # C. Register Driver with license
    driver_res = api_client.post("/api/v1/auth/register", json={
        "first_name": "Manoj",
        "last_name": "Kumar",
        "email": f"manoj_{uuid.uuid4().hex[:6]}@example.com",
        "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
        "password": "Password123!",
        "role": "DRIVER",
        "license_number": f"DL-IND-{uuid.uuid4().hex[:6].upper()}",
        "license_expiry_date": (date.today() + timedelta(days=365)).isoformat(),
        "experience_years": 4,
    })
    assert driver_res.status_code == 201
    driver_data = driver_res.json()
    assert driver_data["user"]["role"] == "DRIVER"
    assert driver_data["user"]["onboarding_status"]["recommended_destination"] == "/driver/profile"
    assert driver_data["user"]["onboarding_status"]["verification_status"] == "SUBMITTED"


def test_03_shared_login_returns_authoritative_onboarding_status(
    api_client: TestClient,
    customer_user: User,
):
    """Shared login returns authoritative user role, token, and onboarding destination."""
    from app.core.security import hash_password
    customer_user.password_hash = hash_password("ValidPassword123!")

    response = api_client.post("/api/v1/auth/login", json={
        "email": customer_user.email,
        "password": "ValidPassword123!",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert "access_token" in data
    assert data["user"]["email"] == customer_user.email
    assert data["user"]["onboarding_status"] is not None
    assert data["user"]["onboarding_status"]["role"] == "CUSTOMER"


def test_04_get_auth_me_returns_authoritative_state(
    api_client: TestClient,
    customer_headers: dict,
    customer_user: User,
):
    """GET /api/v1/auth/me returns authoritative user identity and dynamic onboarding status."""
    response = api_client.get("/api/v1/auth/me", headers=customer_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == customer_user.id
    assert data["role"] == "CUSTOMER"
    assert data["onboarding_status"]["role"] == "CUSTOMER"


# -----------------------------------------------------------------------------
# 2. Customer Driving & Identity Verification
# -----------------------------------------------------------------------------

def test_05_customer_can_submit_driving_verification(
    api_client: TestClient,
    customer_headers: dict,
    customer_user: User,
):
    """Customer submits driving license details and transitions to SUBMITTED."""
    payload = {
        "legal_name": "Rohan Verma",
        "identity_doc_type": "DRIVING_LICENSE",
        "license_number": "DL-MH-12345678",
        "license_expiry_date": (date.today() + timedelta(days=500)).isoformat(),
    }
    response = api_client.post("/api/v1/customer/verification", json=payload, headers=customer_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "SUBMITTED"
    assert data["license_number"] == "DL-MH-12345678"
    assert data["is_eligible"] is False

    # Check status endpoint
    get_res = api_client.get("/api/v1/customer/verification", headers=customer_headers)
    assert get_res.status_code == 200
    assert get_res.json()["status"] == "SUBMITTED"


def test_06_customer_cannot_submit_expired_license(
    api_client: TestClient,
    customer_headers: dict,
):
    """Submitting an expired driving license returns 400 Bad Request."""
    payload = {
        "legal_name": "Rohan Verma",
        "identity_doc_type": "DRIVING_LICENSE",
        "license_number": "DL-EXPIRED-999",
        "license_expiry_date": (date.today() - timedelta(days=10)).isoformat(),
    }
    response = api_client.post("/api/v1/customer/verification", json=payload, headers=customer_headers)
    assert response.status_code == 400
    assert "expired" in get_error_msg(response)


def test_07_admin_approves_customer_driving_verification(
    api_client: TestClient,
    customer_headers: dict,
    customer_user: User,
    admin_headers: dict,
):
    """Admin reviews and approves customer driving verification for SELF_DRIVE."""
    # 1. Customer submits
    api_client.post("/api/v1/customer/verification", json={
        "legal_name": "Rohan Verma",
        "identity_doc_type": "DRIVING_LICENSE",
        "license_number": "DL-VALID-2026",
        "license_expiry_date": (date.today() + timedelta(days=365)).isoformat(),
    }, headers=customer_headers)

    # 2. Admin views pending
    pending_res = api_client.get("/api/v1/admin/customers/pending", headers=admin_headers)
    assert pending_res.status_code == 200
    assert any(c["user_id"] == customer_user.id for c in pending_res.json())

    # 3. Admin approves
    approve_res = api_client.post(f"/api/v1/admin/customers/{customer_user.id}/approve", headers=admin_headers)
    assert approve_res.status_code == 200
    assert approve_res.json()["status"] == "APPROVED"
    assert approve_res.json()["is_eligible"] is True

    # 4. Customer verification is now APPROVED
    verif_res = api_client.get("/api/v1/customer/verification", headers=customer_headers)
    assert verif_res.json()["status"] == "APPROVED"
    assert verif_res.json()["is_eligible"] is True


def test_08_admin_rejects_customer_with_documented_reason(
    api_client: TestClient,
    customer_headers: dict,
    customer_user: User,
    admin_headers: dict,
):
    """Admin can reject customer driving verification with documented reason."""
    api_client.post("/api/v1/customer/verification", json={
        "legal_name": "Rohan Verma",
        "identity_doc_type": "DRIVING_LICENSE",
        "license_number": "DL-UNCLEAR-001",
        "license_expiry_date": (date.today() + timedelta(days=200)).isoformat(),
    }, headers=customer_headers)

    reject_res = api_client.post(
        f"/api/v1/admin/customers/{customer_user.id}/reject",
        json={"reason": "License photo is illegible. Please re-upload clearer copy."},
        headers=admin_headers,
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["status"] == "REJECTED"
    assert "illegible" in reject_res.json()["rejection_reason"]


def test_09_admin_cannot_self_approve_customer_verification(
    api_client: TestClient,
    admin_headers: dict,
    admin_user: User,
    db_session: Session,
):
    """Admin cannot approve their own verification application."""
    svc = VerificationService(db=db_session)
    svc.submit_customer_verification(
        admin_user,
        CustomerVerificationSubmitRequest(
            legal_name="Admin Self",
            identity_doc_type="DRIVING_LICENSE",
            license_number="DL-ADMIN-SELF",
            license_expiry_date=date.today() + timedelta(days=365),
        ),
    )

    response = api_client.post(f"/api/v1/admin/customers/{admin_user.id}/approve", headers=admin_headers)
    assert response.status_code == 403
    assert "cannot approve their own" in get_error_msg(response)


# -----------------------------------------------------------------------------
# 3. Vehicle Attachment & Owner Review Workflow
# -----------------------------------------------------------------------------

def test_10_owner_attaches_car_and_admin_approves(
    api_client: TestClient,
    owner_headers: dict,
    owner_user: User,
    admin_headers: dict,
    db_session: Session,
):
    """Owner registers car and admin approves it into public listing availability."""
    # 1. Owner attaches a car
    car_payload = {
        "make": "Hyundai",
        "model": "Creta",
        "year": 2024,
        "license_plate": f"KA-01-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "MANUAL",
        "location_city": "Bangalore",
    }
    car_res = api_client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    assert car_res.status_code == 201
    car_id = car_res.json()["id"]

    # Car starts active; put into pending review (is_available=False)
    car_db = db_session.get(Car, uuid.UUID(car_id))
    car_db.is_available = False
    db_session.add(car_db)
    db_session.flush()

    # 2. Admin lists pending cars
    pending_cars_res = api_client.get("/api/v1/admin/cars/pending", headers=admin_headers)
    assert pending_cars_res.status_code == 200
    pending_list = pending_cars_res.json()
    assert any(c["car_id"] == car_id for c in pending_list)

    # 3. Admin approves car
    approve_car_res = api_client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=admin_headers)
    assert approve_car_res.status_code == 200
    assert approve_car_res.json()["is_available"] is True
    assert approve_car_res.json()["verification_status"] == "APPROVED"


def test_11_admin_cannot_approve_own_vehicle(
    api_client: TestClient,
    admin_headers: dict,
    admin_user: User,
    db_session: Session,
):
    """Admin cannot approve a vehicle where they are the owner of record."""
    own_car = Car(
        owner_id=admin_user.id,
        make="Tata",
        model="Nexon",
        year=2023,
        license_plate=f"MH-02-{uuid.uuid4().hex[:4].upper()}",
        seating_capacity=5,
        fuel_type="ELECTRIC",
        transmission="AUTOMATIC",
        location_city="Mumbai",
        is_active=True,
        is_available=False,
    )
    db_session.add(own_car)
    db_session.flush()

    res = api_client.post(f"/api/v1/admin/cars/{own_car.id}/approve", headers=admin_headers)
    assert res.status_code == 403
    assert "cannot approve their own" in get_error_msg(res)


# -----------------------------------------------------------------------------
# 4. Driver Verification & Self-Verification Protection
# -----------------------------------------------------------------------------

def test_12_driver_cannot_self_verify(
    api_client: TestClient,
    driver_headers: dict,
    driver_user: User,
):
    """Drivers cannot self-verify through the driver API or admin verification endpoint."""
    res = api_client.post(f"/api/v1/admin/drivers/{driver_user.id}/verify", headers=driver_headers)
    assert res.status_code == 403


# -----------------------------------------------------------------------------
# 5. Secure Document Storage & Magic Byte Validation
# -----------------------------------------------------------------------------

def test_13_document_upload_validates_magic_bytes_and_size(
    api_client: TestClient,
    customer_headers: dict,
):
    """Document upload validates magic signatures: accepts genuine PDF, rejects counterfeit."""
    # A. Valid PDF with %PDF magic header
    valid_pdf_content = b"%PDF-1.4\n%real pdf content\n%%EOF"
    upload_res = api_client.post(
        "/api/v1/documents/upload",
        files={"file": ("my_license.pdf", valid_pdf_content, "application/pdf")},
        data={"doc_type": "DRIVING_LICENSE"},
        headers=customer_headers,
    )
    assert upload_res.status_code == 201
    doc_data = upload_res.json()
    assert doc_data["content_type"] == "application/pdf"
    assert doc_data["file_size_bytes"] == len(valid_pdf_content)

    # B. Fake PDF with invalid magic header bytes
    fake_content = b"This is just plain text disguised as PDF"
    fake_res = api_client.post(
        "/api/v1/documents/upload",
        files={"file": ("fake_license.pdf", fake_content, "application/pdf")},
        data={"doc_type": "DRIVING_LICENSE"},
        headers=customer_headers,
    )
    assert fake_res.status_code == 400
    assert "magic" in get_error_msg(fake_res)


def test_14_document_tenant_isolation_enforced(
    api_client: TestClient,
    customer_headers: dict,
    owner_headers: dict,
    admin_headers: dict,
):
    """User B cannot download User A's private document, but Admin can review it."""
    # User A (Customer) uploads document
    png_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00IHDR"
    upload_res = api_client.post(
        "/api/v1/documents/upload",
        files={"file": ("id_proof.png", png_content, "image/png")},
        data={"doc_type": "IDENTITY"},
        headers=customer_headers,
    )
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["id"]

    # User B (Owner) attempts to access User A's document -> 403
    forbidden_res = api_client.get(f"/api/v1/documents/{doc_id}", headers=owner_headers)
    assert forbidden_res.status_code == 403

    # User B attempts to download User A's document -> 403
    dl_forbidden = api_client.get(f"/api/v1/documents/{doc_id}/download", headers=owner_headers)
    assert dl_forbidden.status_code == 403

    # Admin accesses User A's document -> 200
    admin_res = api_client.get(f"/api/v1/documents/{doc_id}", headers=admin_headers)
    assert admin_res.status_code == 200
    assert admin_res.json()["id"] == doc_id

    # Admin downloads User A's document -> 200
    admin_dl = api_client.get(f"/api/v1/documents/{doc_id}/download", headers=admin_headers)
    assert admin_dl.status_code == 200
    assert admin_dl.content == png_content


def test_15_document_storage_status_endpoint(api_client: TestClient):
    """Storage status endpoint reports private storage parameters."""
    res = api_client.get("/api/v1/documents/storage-status")
    assert res.status_code == 200
    data = res.json()
    assert data["is_enabled"] is True
    assert data["max_file_size_mb"] == 5
    assert "application/pdf" in data["allowed_types"]


# -----------------------------------------------------------------------------
# 6. Restricted SELF_DRIVE Verification Enforcement
# -----------------------------------------------------------------------------

def test_16_unverified_customer_blocked_from_self_drive_trip_start(
    api_client: TestClient,
    customer_headers: dict,
    customer_user: User,
    db_session: Session,
):
    """Unverified customer with a rejected or expired license is blocked from starting a SELF_DRIVE trip."""
    # Seed rejected verification record
    svc = VerificationService(db=db_session)
    svc.submit_customer_verification(
        customer_user,
        CustomerVerificationSubmitRequest(
            legal_name="Rohan Verma",
            identity_doc_type="DRIVING_LICENSE",
            license_number="DL-INVALID",
            license_expiry_date=date.today() + timedelta(days=100),
        ),
    )
    svc.reject_customer_verification(customer_user.id, "Invalid details", admin_user_id=9999)

    # Seed a test car
    test_car = Car(
        owner_id=customer_user.id,
        make="Tata",
        model="Punch",
        year=2023,
        license_plate=f"DL-01-{uuid.uuid4().hex[:4].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="MANUAL",
        location_city="Delhi",
        is_active=True,
        is_available=True,
    )
    db_session.add(test_car)
    db_session.flush()

    # Seed booking
    now = datetime.now(timezone.utc)
    booking = Booking(
        id=uuid.uuid4(),
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=test_car.owner_id,
        booking_type="SELF_DRIVE",
        status=BookingStatus.CONFIRMED.value,
        start_time=now + timedelta(days=1),
        end_time=now + timedelta(days=2),
        pickup_location="City Center Hub",
        dropoff_location="City Center Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("1500.00"),
        customer_obligation_amount=Decimal("1500.00"),
        amount_collected_by_gocars=Decimal("1500.00"),
        amount_paid=Decimal("1500.00"),
        amount_due=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # Attempt to start trip
    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 403
    assert "driving license verification rejected" in get_error_msg(res)
