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
from app.models.car import Car, CarDocument, CarMaintenanceBlock
from app.models.enums import BookingStatus, BookingType
from app.models.owner import OwnerProfile
from app.models.pricing import PricingConfiguration
from app.models.user import User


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
        last_name="Super",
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
def owner_user(db_session: Session) -> User:
    user = User(
        first_name="Fleet",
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
def owner_other(db_session: Session) -> User:
    user = User(
        first_name="Other",
        last_name="Owner",
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def customer_user(db_session: Session) -> User:
    user = User(
        first_name="Test",
        last_name="Customer",
        email=f"cust_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


def get_error_msg(res) -> str:
    data = res.json()
    return (data.get("message") or data.get("detail") or "").lower()


def auth_header(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, role=user.role)
    return {"Authorization": f"Bearer {token}"}


# ==============================================================================
# 1. Owner Profile Lifecycle & Administrative Review
# ==============================================================================

def test_owner_profile_crud_submission_and_admin_approval(
    client: TestClient,
    owner_user: User,
    admin_user: User,
):
    """Owner creates profile, submits for verification, and admin approves."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    # 1. Initially 404
    r_get = client.get("/api/v1/owner/profile", headers=owner_headers)
    assert r_get.status_code == status.HTTP_404_NOT_FOUND

    # 2. Create profile
    payload = {
        "business_name": "GoCars Fleet Ltd",
        "business_type": "COMPANY",
        "contact_email": "fleet@gocars.local",
        "contact_phone": "+919876543210",
        "address_line1": "100 MG Road",
        "city": "Bangalore",
        "state": "Karnataka",
        "postal_code": "560001",
        "pan_number": "ABCDE1234F",
        "gst_number": "29ABCDE1234F1Z5",
        "id_proof_doc_id": str(uuid.uuid4()),
        "address_proof_doc_id": str(uuid.uuid4()),
    }
    r_create = client.post("/api/v1/owner/profile", json=payload, headers=owner_headers)
    assert r_create.status_code == status.HTTP_200_OK
    data = r_create.json()
    assert data["business_name"] == "GoCars Fleet Ltd"
    assert data["verification_status"] == "NOT_STARTED"
    assert data["is_verified"] is False

    # 3. Update profile
    update_payload = {"city": "Bengaluru"}
    r_put = client.put("/api/v1/owner/profile", json=update_payload, headers=owner_headers)
    assert r_put.status_code == status.HTTP_200_OK
    assert r_put.json()["city"] == "Bengaluru"

    # 4. Submit profile for review
    r_submit = client.post("/api/v1/owner/profile/submit", headers=owner_headers)
    assert r_submit.status_code == status.HTTP_200_OK
    assert r_submit.json()["verification_status"] == "SUBMITTED"

    # 5. Admin lists pending owners
    r_pending = client.get("/api/v1/admin/owners/pending", headers=admin_headers)
    assert r_pending.status_code == status.HTTP_200_OK
    pending_list = r_pending.json()
    assert any(o["owner_id"] == owner_user.id for o in pending_list)

    # 6. Admin approves owner profile
    r_approve = client.post(f"/api/v1/admin/owners/{owner_user.id}/approve", headers=admin_headers)
    assert r_approve.status_code == status.HTTP_200_OK
    approved_data = r_approve.json()
    assert approved_data["verification_status"] == "APPROVED"
    assert approved_data["is_verified"] is True
    assert approved_data["verified_at"] is not None


def test_admin_cannot_approve_own_owner_profile(
    client: TestClient,
    admin_user: User,
):
    """Admin cannot approve their own owner profile."""
    admin_headers = auth_header(admin_user)

    # Admin creates owner profile
    payload = {
        "business_name": "Admin Fleet",
        "business_type": "INDIVIDUAL",
        "pan_number": "ADMIN1234F",
    }
    client.post("/api/v1/owner/profile", json=payload, headers=admin_headers)
    client.post("/api/v1/owner/profile/submit", headers=admin_headers)

    # Admin attempts to approve self
    r_approve = client.post(f"/api/v1/admin/owners/{admin_user.id}/approve", headers=admin_headers)
    assert r_approve.status_code == status.HTTP_403_FORBIDDEN
    assert "cannot approve their own" in get_error_msg(r_approve)


def test_admin_rejects_owner_profile(
    client: TestClient,
    owner_user: User,
    admin_user: User,
):
    """Admin can reject an owner profile with a documented reason."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    client.post("/api/v1/owner/profile", json={"business_name": "Invalid Fleet"}, headers=owner_headers)
    client.post("/api/v1/owner/profile/submit", headers=owner_headers)

    r_reject = client.post(
        f"/api/v1/admin/owners/{owner_user.id}/reject",
        json={"reason": "Invalid PAN certificate submitted."},
        headers=admin_headers,
    )
    assert r_reject.status_code == status.HTTP_200_OK
    rejected_data = r_reject.json()
    assert rejected_data["verification_status"] == "REJECTED"
    assert rejected_data["rejection_reason"] == "Invalid PAN certificate submitted."
    assert rejected_data["is_verified"] is False


def test_admin_suspend_and_reactivate_owner_and_fleet(
    client: TestClient,
    owner_user: User,
    admin_user: User,
    db_session: Session,
):
    """Admin suspends an owner, deactivating the user and suspending all cars. Reactivation restores access."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    # Create approved profile and approved car
    client.post("/api/v1/owner/profile", json={"business_name": "Fleet Corp"}, headers=owner_headers)
    client.post(f"/api/v1/admin/owners/{owner_user.id}/approve", headers=admin_headers)

    car_payload = {
        "make": "Toyota",
        "model": "Innova Crysta",
        "year": 2023,
        "category": "SUV",
        "license_plate": f"KA-05-{uuid.uuid4().hex[:4].upper()}",
        "vin": f"VIN{uuid.uuid4().hex[:12].upper()}",
        "seating_capacity": 7,
        "fuel_type": "DIESEL",
        "transmission": "AUTOMATIC",
        "location_city": "Bangalore",
        "insurance_expiry": (date.today() + timedelta(days=180)).isoformat(),
    }
    r_car = client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    assert r_car.status_code == status.HTTP_201_CREATED
    car_id = r_car.json()["id"]

    # Approve car
    client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=admin_headers)

    # Suspend owner
    r_susp = client.post(
        f"/api/v1/admin/owners/{owner_user.id}/suspend",
        json={"reason": "Terms of service violation."},
        headers=admin_headers,
    )
    assert r_susp.status_code == status.HTTP_200_OK

    # Verify car is suspended and unavailable
    car_db = db_session.get(Car, uuid.UUID(car_id))
    db_session.refresh(car_db)
    assert car_db.verification_status == "SUSPENDED"
    assert car_db.is_available is False
    assert "Terms of service violation" in (car_db.suspension_reason or "")

    # Reactivate owner
    r_react = client.post(f"/api/v1/admin/owners/{owner_user.id}/reactivate", headers=admin_headers)
    assert r_react.status_code == status.HTTP_200_OK


# ==============================================================================
# 2. Vehicle Registration & Plate/VIN Uniqueness
# ==============================================================================

def test_vehicle_registration_extended_metadata_and_plate_uniqueness(
    client: TestClient,
    owner_user: User,
):
    """Owner registers car with category, odometer, service area, and plate normalization uniqueness is enforced."""
    owner_headers = auth_header(owner_user)

    plate_raw = f"MH-12-PQ-{uuid.uuid4().hex[:4].upper()}"
    payload = {
        "make": "Hyundai",
        "model": "Verna",
        "year": 2024,
        "category": "SEDAN",
        "license_plate": plate_raw,
        "vin": f"VIN{uuid.uuid4().hex[:12].upper()}",
        "odometer_km": 15000,
        "service_area": "Pune Municipal Area",
        "rc_number": "RC-MH12-9999",
        "rc_expiry": (date.today() + timedelta(days=365)).isoformat(),
        "insurance_policy_number": "POL-999988",
        "insurance_expiry": (date.today() + timedelta(days=200)).isoformat(),
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "MANUAL",
        "location_city": "Pune",
    }
    r_create = client.post("/api/v1/owner/cars", json=payload, headers=owner_headers)
    assert r_create.status_code == status.HTTP_201_CREATED
    car_data = r_create.json()
    assert car_data["category"] == "SEDAN"
    assert car_data["odometer_km"] == 15000
    assert car_data["service_area"] == "Pune Municipal Area"
    assert car_data["rc_number"] == "RC-MH12-9999"
    assert car_data["insurance_policy_number"] == "POL-999988"
    assert car_data["verification_status"] == "DRAFT"
    assert car_data["is_active"] is True

    # Attempt duplicate license plate with different casing/spacing (e.g. lowercase without hyphens)
    normalized_variant = plate_raw.replace("-", "").lower()
    dup_payload = dict(payload)
    dup_payload["license_plate"] = normalized_variant
    dup_payload["vin"] = f"VIN{uuid.uuid4().hex[:12].upper()}"
    r_dup_plate = client.post("/api/v1/owner/cars", json=dup_payload, headers=owner_headers)
    assert r_dup_plate.status_code == status.HTTP_409_CONFLICT
    assert "already registered" in get_error_msg(r_dup_plate)

    # Attempt duplicate VIN
    dup_vin_payload = dict(payload)
    dup_vin_payload["license_plate"] = f"MH-14-{uuid.uuid4().hex[:4].upper()}"
    r_dup_vin = client.post("/api/v1/owner/cars", json=dup_vin_payload, headers=owner_headers)
    assert r_dup_vin.status_code == status.HTTP_409_CONFLICT
    assert "vin" in get_error_msg(r_dup_vin)


def test_vehicle_update_resets_verification_status(
    client: TestClient,
    owner_user: User,
    admin_user: User,
):
    """Updating license plate or VIN on an approved car resets verification status to DRAFT."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    car_payload = {
        "make": "Maruti",
        "model": "Swift",
        "year": 2023,
        "category": "HATCHBACK",
        "license_plate": f"DL-01-{uuid.uuid4().hex[:4].upper()}",
        "vin": f"VIN{uuid.uuid4().hex[:12].upper()}",
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "MANUAL",
        "location_city": "Delhi",
        "insurance_expiry": (date.today() + timedelta(days=200)).isoformat(),
    }
    r = client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    car_id = r.json()["id"]

    # Admin approves car
    client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=admin_headers)

    # Owner updates license plate
    new_plate = f"DL-02-{uuid.uuid4().hex[:4].upper()}"
    r_update = client.patch(f"/api/v1/owner/cars/{car_id}", json={"license_plate": new_plate}, headers=owner_headers)
    assert r_update.status_code == status.HTTP_200_OK
    updated = r_update.json()
    assert updated["verification_status"] == "DRAFT"
    assert updated["is_available"] is False


# ==============================================================================
# 3. Vehicle Compliance Documents
# ==============================================================================

def test_car_compliance_documents_lifecycle_and_tenant_isolation(
    client: TestClient,
    owner_user: User,
    owner_other: User,
    admin_user: User,
):
    """Document upload, expiry check, tenant isolation, and admin review."""
    owner_headers = auth_header(owner_user)
    other_headers = auth_header(owner_other)
    admin_headers = auth_header(admin_user)

    car_payload = {
        "make": "Tata",
        "model": "Harrier",
        "year": 2023,
        "license_plate": f"KA-03-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 5,
        "fuel_type": "DIESEL",
        "transmission": "MANUAL",
        "location_city": "Bangalore",
    }
    r_car = client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    car_id = r_car.json()["id"]

    # 1. Attach valid RC document
    doc_payload = {
        "doc_type": "RC",
        "document_id": str(uuid.uuid4()),
        "document_number": "KA03RC9988",
        "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
    }
    r_doc = client.post(f"/api/v1/owner/cars/{car_id}/documents", json=doc_payload, headers=owner_headers)
    assert r_doc.status_code == status.HTTP_201_CREATED
    doc_data = r_doc.json()
    doc_id = doc_data["id"]
    assert doc_data["doc_type"] == "RC"
    assert doc_data["verification_status"] == "PENDING"

    # 2. Reject expired document
    expired_doc_payload = {
        "doc_type": "INSURANCE",
        "document_id": str(uuid.uuid4()),
        "expiry_date": (date.today() - timedelta(days=10)).isoformat(),
    }
    r_exp = client.post(f"/api/v1/owner/cars/{car_id}/documents", json=expired_doc_payload, headers=owner_headers)
    assert r_exp.status_code in (status.HTTP_400_BAD_REQUEST, status.HTTP_422_UNPROCESSABLE_ENTITY)
    assert "expired" in get_error_msg(r_exp)

    # 3. Tenant isolation: Owner B cannot list or add documents to Owner A's car
    r_iso = client.get(f"/api/v1/owner/cars/{car_id}/documents", headers=other_headers)
    assert r_iso.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)

    # 4. Admin verifies document
    r_verify = client.post(
        f"/api/v1/admin/cars/{car_id}/documents/{doc_id}/verify",
        json={"is_approved": True},
        headers=admin_headers,
    )
    assert r_verify.status_code == status.HTTP_200_OK
    assert r_verify.json()["verification_status"] == "APPROVED"

    # 5. Owner lists documents
    r_list = client.get(f"/api/v1/owner/cars/{car_id}/documents", headers=owner_headers)
    assert r_list.status_code == status.HTTP_200_OK
    assert len(r_list.json()) == 1

    # 6. Delete document
    r_del = client.delete(f"/api/v1/owner/cars/{car_id}/documents/{doc_id}", headers=owner_headers)
    assert r_del.status_code == status.HTTP_200_OK


# ==============================================================================
# 4. Vehicle Verification Lifecycle & Self-Approval Prevention
# ==============================================================================

def test_vehicle_verification_submission_admin_review_and_self_approval_check(
    client: TestClient,
    owner_user: User,
    admin_user: User,
):
    """Owner submits car, admin approves/rejects/suspends, admin cannot self-approve."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    car_payload = {
        "make": "Honda",
        "model": "City",
        "year": 2024,
        "category": "SEDAN",
        "license_plate": f"KA-51-{uuid.uuid4().hex[:4].upper()}",
        "vin": f"VIN{uuid.uuid4().hex[:12].upper()}",
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "AUTOMATIC",
        "location_city": "Bangalore",
        "insurance_expiry": (date.today() + timedelta(days=300)).isoformat(),
    }
    r_car = client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    car_id = r_car.json()["id"]

    # 1. Submit for verification
    r_sub = client.post(f"/api/v1/owner/cars/{car_id}/submit", headers=owner_headers)
    assert r_sub.status_code == status.HTTP_200_OK
    assert r_sub.json()["verification_status"] == "SUBMITTED"

    # 2. Admin approves
    r_app = client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=admin_headers)
    assert r_app.status_code == status.HTTP_200_OK
    assert r_app.json()["verification_status"] == "APPROVED"
    assert r_app.json()["is_available"] is True

    # 3. Admin suspends car
    r_susp = client.post(
        f"/api/v1/admin/cars/{car_id}/suspend",
        json={"reason": "Safety recall pending."},
        headers=admin_headers,
    )
    assert r_susp.status_code == status.HTTP_200_OK
    assert r_susp.json()["verification_status"] == "SUSPENDED"
    assert r_susp.json()["is_available"] is False

    # 4. Admin reactivates car
    r_react = client.post(f"/api/v1/admin/cars/{car_id}/reactivate", headers=admin_headers)
    assert r_react.status_code == status.HTTP_200_OK
    assert r_react.json()["verification_status"] == "APPROVED"
    assert r_react.json()["is_available"] is True

    # 5. Prevent admin self-approval
    admin_car_payload = dict(car_payload)
    admin_car_payload["license_plate"] = f"KA-52-{uuid.uuid4().hex[:4].upper()}"
    admin_car_payload["vin"] = f"VIN{uuid.uuid4().hex[:12].upper()}"
    r_adm_car = client.post("/api/v1/owner/cars", json=admin_car_payload, headers=admin_headers)
    adm_car_id = r_adm_car.json()["id"]

    r_self_app = client.post(f"/api/v1/admin/cars/{adm_car_id}/approve", headers=admin_headers)
    assert r_self_app.status_code == status.HTTP_403_FORBIDDEN
    assert "cannot approve their own" in get_error_msg(r_self_app)


# ==============================================================================
# 5. Vehicle Availability & Maintenance Scheduling Conflicts
# ==============================================================================

def test_maintenance_scheduling_conflict_and_customer_availability_block(
    client: TestClient,
    owner_user: User,
    customer_user: User,
    admin_user: User,
    db_session: Session,
):
    """Maintenance block overlaps prevent bookings, and conflicting bookings prevent scheduling maintenance."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    # Create and approve car
    car_payload = {
        "make": "Mahindra",
        "model": "XUV700",
        "year": 2024,
        "category": "SUV",
        "license_plate": f"KA-04-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 7,
        "fuel_type": "DIESEL",
        "transmission": "AUTOMATIC",
        "location_city": "Bangalore",
        "rc_expiry": (date.today() + timedelta(days=365)).isoformat(),
        "insurance_expiry": (date.today() + timedelta(days=365)).isoformat(),
    }
    r = client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    car_id = r.json()["id"]
    client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=admin_headers)

    now = datetime.now(timezone.utc)
    t1 = now + timedelta(days=2)
    t2 = now + timedelta(days=5)

    # 1. Create a confirmed booking overlapping t1 to t2
    booking = Booking(
        customer_id=customer_user.id,
        car_id=uuid.UUID(car_id),
        owner_of_record_id=owner_user.id,
        booking_type=BookingType.SELF_DRIVE.value,
        status=BookingStatus.CONFIRMED.value,
        start_time=t1,
        end_time=t2,
        payment_option="FULL_PREPAYMENT",
        base_rental_amount=Decimal("3000.00"),
        pickup_location="Bangalore",
        dropoff_location="Bangalore",
    )
    db_session.add(booking)
    db_session.flush()

    # 2. Attempt to schedule maintenance block overlapping booking [t1 + 1 day, t2 + 1 day]
    conflict_maint_payload = {
        "start_time": (t1 + timedelta(days=1)).isoformat(),
        "end_time": (t2 + timedelta(days=1)).isoformat(),
        "reason": "Routine 10k Oil Service",
    }
    r_conf = client.post(
        f"/api/v1/owner/cars/{car_id}/maintenance",
        json=conflict_maint_payload,
        headers=owner_headers,
    )
    assert r_conf.status_code == status.HTTP_409_CONFLICT
    assert "conflicting booking" in get_error_msg(r_conf)

    # 3. Schedule maintenance in a free interval [now + 10 days, now + 12 days]
    m_start = now + timedelta(days=10)
    m_end = now + timedelta(days=12)
    valid_maint_payload = {
        "start_time": m_start.isoformat(),
        "end_time": m_end.isoformat(),
        "reason": "Scheduled Brake Inspection",
    }
    r_maint = client.post(
        f"/api/v1/owner/cars/{car_id}/maintenance",
        json=valid_maint_payload,
        headers=owner_headers,
    )
    assert r_maint.status_code == status.HTTP_201_CREATED
    block_id = r_maint.json()["id"]

    # 4. Customer checks availability during maintenance interval: must return is_available=False
    q_start = (m_start + timedelta(hours=2)).isoformat()
    q_end = (m_end - timedelta(hours=2)).isoformat()
    r_avail = client.get(f"/api/v1/cars/{car_id}/availability?start_time={q_start}&end_time={q_end}")
    assert r_avail.status_code == status.HTTP_200_OK
    assert r_avail.json()["is_available"] is False
    assert "scheduled for maintenance" in r_avail.json()["message"]

    # 5. Cancel maintenance block
    r_cancel = client.delete(f"/api/v1/owner/cars/{car_id}/maintenance/{block_id}", headers=owner_headers)
    assert r_cancel.status_code == status.HTTP_200_OK
    assert r_cancel.json()["status"] == "CANCELLED"

    # 6. Customer checks availability again: now available
    r_avail_after = client.get(f"/api/v1/cars/{car_id}/availability?start_time={q_start}&end_time={q_end}")
    assert r_avail_after.status_code == status.HTTP_200_OK
    assert r_avail_after.json()["is_available"] is True


# ==============================================================================
# 6. Authoritative Platform Pricing Schedule View
# ==============================================================================

def test_owner_platform_pricing_view_and_rate_setting_protection(
    client: TestClient,
    owner_user: User,
):
    """Owners view platform pricing and cannot set rental rates."""
    owner_headers = auth_header(owner_user)

    # Attempting to supply daily_rate in payload must be rejected by pydantic extra="forbid"
    forbidden_payload = {
        "make": "Skoda",
        "model": "Slavia",
        "year": 2024,
        "license_plate": f"KA-09-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "MANUAL",
        "location_city": "Bangalore",
        "daily_rate": 2500,  # Forbidden
    }
    r_bad = client.post("/api/v1/owner/cars", json=forbidden_payload, headers=owner_headers)
    assert r_bad.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # Create without rate
    del forbidden_payload["daily_rate"]
    r_ok = client.post("/api/v1/owner/cars", json=forbidden_payload, headers=owner_headers)
    assert r_ok.status_code == status.HTTP_201_CREATED
    car_id = r_ok.json()["id"]

    # View authoritative platform pricing
    r_price = client.get(f"/api/v1/owner/cars/{car_id}/pricing", headers=owner_headers)
    assert r_price.status_code == status.HTTP_200_OK
    pdata = r_price.json()
    assert "base_daily_rate" in pdata
    assert "driver_daily_charge" in pdata
    assert "platform_fee_percent" in pdata
    assert Decimal(str(pdata["base_daily_rate"])) > 0


# ==============================================================================
# 7. Customer Discovery Exclusion of Unapproved/Suspended/Expired Cars
# ==============================================================================

def test_customer_catalog_strictly_excludes_unapproved_and_expired_vehicles(
    client: TestClient,
    owner_user: User,
    admin_user: User,
    db_session: Session,
):
    """Cars that are DRAFT, SUSPENDED, or have expired insurance are not listed for customers."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)
    unique_city = f"TestCity_{uuid.uuid4().hex[:6]}"

    # Car 1: Approved with valid insurance -> Should be listed
    c1_payload = {
        "make": "ApprovedCar",
        "model": "Model 1",
        "year": 2023,
        "license_plate": f"TS-01-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "MANUAL",
        "location_city": unique_city,
        "rc_expiry": (date.today() + timedelta(days=365)).isoformat(),
        "insurance_expiry": (date.today() + timedelta(days=100)).isoformat(),
    }
    r1 = client.post("/api/v1/owner/cars", json=c1_payload, headers=owner_headers)
    c1_id = r1.json()["id"]
    client.post(f"/api/v1/admin/cars/{c1_id}/approve", headers=admin_headers)

    # Car 2: Draft (not approved) -> Should NOT be listed
    c2_payload = {
        "make": "DraftCar",
        "model": "Model 2",
        "year": 2023,
        "license_plate": f"TS-02-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 5,
        "fuel_type": "PETROL",
        "transmission": "MANUAL",
        "location_city": unique_city,
        "insurance_expiry": (date.today() + timedelta(days=100)).isoformat(),
    }
    client.post("/api/v1/owner/cars", json=c2_payload, headers=owner_headers)

    # Car 3: Approved but expired insurance -> Should NOT be listed
    c3 = Car(
        owner_id=owner_user.id,
        make="ExpiredInsuranceCar",
        model="Model 3",
        year=2023,
        license_plate=f"TS-03-{uuid.uuid4().hex[:4].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="MANUAL",
        location_city=unique_city,
        is_active=True,
        is_available=True,
        verification_status="APPROVED",
        rc_expiry=date.today() + timedelta(days=365),
        insurance_expiry=date.today() - timedelta(days=5),
    )
    db_session.add(c3)
    db_session.flush()

    # Query customer catalog
    r_cat = client.get(f"/api/v1/cars?location_city={unique_city}")
    assert r_cat.status_code == status.HTTP_200_OK
    catalog = r_cat.json()
    assert catalog["total"] == 1
    assert catalog["items"][0]["make"] == "ApprovedCar"


# ==============================================================================
# 8. Fleet Trips, Reservations & Earnings Summary
# ==============================================================================

def test_fleet_trips_reservations_and_car_earnings(
    client: TestClient,
    owner_user: User,
    customer_user: User,
    admin_user: User,
    db_session: Session,
):
    """Owner queries reservations, active/completed trips, and vehicle earnings."""
    owner_headers = auth_header(owner_user)
    admin_headers = auth_header(admin_user)

    car_payload = {
        "make": "Kia",
        "model": "Seltos",
        "year": 2024,
        "license_plate": f"KA-02-{uuid.uuid4().hex[:4].upper()}",
        "seating_capacity": 5,
        "fuel_type": "DIESEL",
        "transmission": "AUTOMATIC",
        "location_city": "Bangalore",
    }
    r = client.post("/api/v1/owner/cars", json=car_payload, headers=owner_headers)
    car_id = r.json()["id"]
    client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=admin_headers)

    now = datetime.now(timezone.utc)
    # Active booking
    b_active = Booking(
        customer_id=customer_user.id,
        car_id=uuid.UUID(car_id),
        owner_of_record_id=owner_user.id,
        booking_type=BookingType.SELF_DRIVE.value,
        status=BookingStatus.IN_PROGRESS.value,
        start_time=now - timedelta(hours=10),
        end_time=now + timedelta(hours=14),
        payment_option="FULL_PREPAYMENT",
        base_rental_amount=Decimal("2500.00"),
        pickup_location="Bangalore",
        dropoff_location="Bangalore",
    )
    # Completed booking
    b_completed = Booking(
        customer_id=customer_user.id,
        car_id=uuid.UUID(car_id),
        owner_of_record_id=owner_user.id,
        booking_type=BookingType.SELF_DRIVE.value,
        status=BookingStatus.COMPLETED.value,
        start_time=now - timedelta(days=5),
        end_time=now - timedelta(days=3),
        payment_option="FULL_PREPAYMENT",
        base_rental_amount=Decimal("5000.00"),
        pickup_location="Bangalore",
        dropoff_location="Bangalore",
    )
    db_session.add_all([b_active, b_completed])
    db_session.flush()

    # 1. Car bookings list
    r_books = client.get(f"/api/v1/owner/cars/{car_id}/bookings", headers=owner_headers)
    assert r_books.status_code == status.HTTP_200_OK
    assert len(r_books.json()) == 2

    # 2. Active trips
    r_act = client.get("/api/v1/owner/trips/active", headers=owner_headers)
    assert r_act.status_code == status.HTTP_200_OK
    assert any(t["booking_id"] == str(b_active.id) for t in r_act.json())

    # 3. Completed trips
    r_comp = client.get("/api/v1/owner/trips/completed", headers=owner_headers)
    assert r_comp.status_code == status.HTTP_200_OK
    assert any(t["booking_id"] == str(b_completed.id) for t in r_comp.json())

    # 4. Car earnings
    r_earn = client.get(f"/api/v1/owner/cars/{car_id}/earnings", headers=owner_headers)
    assert r_earn.status_code == status.HTTP_200_OK
    earn_data = r_earn.json()
    assert earn_data["completed_trips_count"] == 1
    assert Decimal(str(earn_data["total_gross_earnings"])) == Decimal("5000.00")
