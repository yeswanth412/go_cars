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
from app.models.cancellation_policy import CancellationPolicy
from app.models.car import Car, CarDocument, CarMaintenanceBlock
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType, PaymentGateway, PaymentOption, PaymentStage, PaymentStatus
from app.models.pricing import PricingConfiguration
from app.models.support import SupportMessage, SupportTicket
from app.models.trip import TripHandoff, TripReturn, TripTelemetry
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
def customer_user_1(db_session: Session) -> User:
    user = User(
        first_name="Alice",
        last_name="Customer",
        email=f"alice_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="CUSTOMER",
        is_active=True,
        emergency_contact_name="Bob Contact",
        emergency_contact_phone="+919876543210",
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def customer_user_2(db_session: Session) -> User:
    user = User(
        first_name="Charlie",
        last_name="Customer",
        email=f"charlie_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="CUSTOMER",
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
def driver_user(db_session: Session) -> User:
    user = User(
        first_name="David",
        last_name="Driver",
        email=f"driver_{uuid.uuid4().hex[:8]}@example.com",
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
        license_expiry_date=date.today() + timedelta(days=365),
        experience_years=5,
        rating=Decimal("4.85"),
        is_available=True,
        is_verified=True,
    )
    db_session.add(profile)
    db_session.flush()
    return user


@pytest.fixture
def sample_car(db_session: Session, owner_user: User) -> Car:
    car = Car(
        owner_id=owner_user.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"KA01AB{uuid.uuid4().int % 10000:04d}",
        category="SUV",
        color="Polar White",
        seating_capacity=5,
        fuel_type="Petrol",
        transmission="Automatic",
        location_city="Bengaluru",
        service_area="Bengaluru South",
        is_available=True,
        is_active=True,
        verification_status="APPROVED",
        insurance_expiry=date.today() + timedelta(days=180),
        rc_expiry=date.today() + timedelta(days=365),
    )
    db_session.add(car)
    db_session.flush()

    pricing = PricingConfiguration(
        car_id=car.id,
        hourly_rate=Decimal("150.00"),
        daily_rate=Decimal("2000.00"),
        driver_hourly_rate=Decimal("100.00"),
        driver_daily_rate=Decimal("800.00"),
        security_deposit=Decimal("5000.00"),
        platform_fee_percentage=Decimal("10.00"),
        is_active=True,
    )
    db_session.add(pricing)
    db_session.flush()
    return car


def auth_header(user: User) -> dict[str, str]:
    role = getattr(user, "current_role", user.role)
    token = create_access_token(user_id=user.id, role=role)
    return {"Authorization": f"Bearer {token}"}


# ==============================================================================
# 1. Customer Profile Retrieval and Updates
# ==============================================================================

def test_customer_profile_get_and_update(client: TestClient, customer_user_1: User):
    headers = auth_header(customer_user_1)

    # 1. Retrieve profile
    res = client.get("/api/v1/customer/profile", headers=headers)
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    assert data["id"] == customer_user_1.id
    assert data["first_name"] == "Alice"
    assert data["emergency_contact_name"] == "Bob Contact"
    assert data["emergency_contact_phone"] == "+919876543210"
    assert data["is_active"] is True

    # 2. Update profile
    patch_payload = {
        "first_name": "AliceUpdated",
        "emergency_contact_name": "New Emergency Contact",
        "emergency_contact_phone": "+919999988888",
    }
    res_patch = client.patch("/api/v1/customer/profile", headers=headers, json=patch_payload)
    assert res_patch.status_code == status.HTTP_200_OK
    updated_data = res_patch.json()
    assert updated_data["first_name"] == "AliceUpdated"
    assert updated_data["emergency_contact_name"] == "New Emergency Contact"
    assert updated_data["emergency_contact_phone"] == "+919999988888"


def test_customer_profile_duplicate_phone_conflict(client: TestClient, customer_user_1: User, customer_user_2: User):
    headers = auth_header(customer_user_1)
    res = client.patch(
        "/api/v1/customer/profile",
        headers=headers,
        json={"phone": customer_user_2.phone},
    )
    assert res.status_code == status.HTTP_409_CONFLICT
    err_msg = res.json().get("detail") or res.json().get("message", "")
    assert "already in use" in err_msg.lower()


# ==============================================================================
# 2. Customer Data Isolation
# ==============================================================================

def test_customer_data_isolation(client: TestClient, customer_user_1: User, customer_user_2: User, db_session: Session):
    # Customer 1 creates a support ticket
    t = SupportTicket(
        id=uuid.uuid4(),
        user_id=customer_user_1.id,
        subject="Private Ticket",
        description="Confidential information",
        status="OPEN",
        category="GENERAL",
    )
    db_session.add(t)
    db_session.flush()

    # Customer 2 attempts to access Customer 1's ticket
    headers_c2 = auth_header(customer_user_2)
    res = client.get(f"/api/v1/customer/support-tickets/{t.id}", headers=headers_c2)
    assert res.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)

    # Customer 2 attempts to message Customer 1's ticket
    res_msg = client.post(
        f"/api/v1/customer/support-tickets/{t.id}/messages",
        headers=headers_c2,
        json={"message": "Hacking in"},
    )
    assert res_msg.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)


# ==============================================================================
# 3. Vehicle Discovery and Filtering
# ==============================================================================

def test_vehicle_discovery_and_filtering(client: TestClient, sample_car: Car, db_session: Session, owner_user: User):
    # Unapproved car (should NOT appear in discovery)
    unapproved_car = Car(
        owner_id=owner_user.id,
        make="Maruti",
        model="Swift",
        year=2022,
        license_plate=f"KA02CD{uuid.uuid4().int % 10000:04d}",
        category="HATCHBACK",
        seating_capacity=4,
        fuel_type="Diesel",
        transmission="Manual",
        location_city="Bengaluru",
        is_available=True,
        is_active=True,
        verification_status="PENDING",
    )
    db_session.add(unapproved_car)
    db_session.flush()

    # Query with filters
    res = client.get("/api/v1/cars?category=SUV&location_city=Bengaluru&fuel_type=Petrol")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    car_ids = [c["id"] for c in data["items"]]
    assert str(sample_car.id) in car_ids
    assert str(unapproved_car.id) not in car_ids

    # Query with interval filter when maintenance block exists
    maint_start = datetime.now(timezone.utc) + timedelta(days=2)
    maint_end = maint_start + timedelta(hours=4)
    maint_block = CarMaintenanceBlock(
        id=uuid.uuid4(),
        car_id=sample_car.id,
        start_time=maint_start,
        end_time=maint_end,
        reason="Scheduled 20k service",
        status="SCHEDULED",
        created_by_user_id=owner_user.id,
    )
    db_session.add(maint_block)
    db_session.flush()

    iso_start = maint_start.isoformat().replace("+00:00", "Z")
    iso_end = maint_end.isoformat().replace("+00:00", "Z")

    # Discover cars overlapping maintenance interval -> sample_car should be excluded
    res_maint = client.get(f"/api/v1/cars?start_time={iso_start}&end_time={iso_end}")
    assert res_maint.status_code == status.HTTP_200_OK
    maint_car_ids = [c["id"] for c in res_maint.json()["items"]]
    assert str(sample_car.id) not in maint_car_ids


# ==============================================================================
# 4. Driver Discovery and Eligibility
# ==============================================================================

def test_driver_discovery_and_eligibility(client: TestClient, driver_user: User, db_session: Session):
    # Create an ineligible driver (expired license)
    ineligible_user = User(
        first_name="Expired",
        last_name="Driver",
        email=f"expired_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(ineligible_user)
    db_session.flush()
    ineligible_profile = DriverProfile(
        user_id=ineligible_user.id,
        license_number=f"EXP{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=date.today() - timedelta(days=10),  # Expired
        experience_years=2,
        rating=Decimal("3.50"),
        is_available=True,
        is_verified=True,
    )
    db_session.add(ineligible_profile)
    db_session.flush()

    res = client.get("/api/v1/customer/drivers?min_experience_years=3")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    user_ids = [d["user_id"] for d in data["items"]]
    assert driver_user.id in user_ids
    assert ineligible_user.id not in user_ids


# ==============================================================================
# 5. All Three Booking Types (SELF_DRIVE, DRIVER_ONLY, WITH_DRIVER)
# ==============================================================================

def test_booking_types_creation(
    client: TestClient,
    customer_user_1: User,
    admin_user: User,
    sample_car: Car,
    db_session: Session,
):
    headers = auth_header(customer_user_1)
    # Grant SELF_DRIVE verification
    customer_user_1.is_active = True
    from app.schemas.verification import CustomerVerificationSubmitRequest
    from app.services.verification_service import VerificationService
    v_svc = VerificationService(db=db_session)
    v_svc.submit_customer_verification(
        customer_user_1,
        CustomerVerificationSubmitRequest(
            legal_name="Alice Customer",
            identity_doc_type="DRIVING_LICENSE",
            license_number=f"DL{uuid.uuid4().hex[:8].upper()}",
            license_expiry_date=date.today() + timedelta(days=365),
        ),
    )
    v_svc.approve_customer_verification(
        customer_user_id=customer_user_1.id,
        admin_user_id=admin_user.id,
    )

    now = datetime.now(timezone.utc)
    # 1. DRIVER_ONLY Booking (no car_id)
    t1_start = now + timedelta(days=5)
    t1_end = t1_start + timedelta(hours=4)
    res_driver_only = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": t1_start.isoformat(),
            "end_time": t1_end.isoformat(),
            "pickup_location": "Customer Home",
            "dropoff_location": "Customer Destination",
            "payment_option": "FULL_100",
        },
    )
    assert res_driver_only.status_code == status.HTTP_201_CREATED
    b_do = res_driver_only.json()
    assert b_do["booking_type"] == "DRIVER_ONLY"
    assert b_do["car_id"] is None
    assert Decimal(str(b_do["customer_obligation_amount"])) > Decimal("0.00")

    # 2. WITH_DRIVER Booking (with car_id)
    t2_start = now + timedelta(days=7)
    t2_end = t2_start + timedelta(hours=6)
    res_with_driver = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": t2_start.isoformat(),
            "end_time": t2_end.isoformat(),
            "pickup_location": "Bengaluru Airport",
            "dropoff_location": "City Center",
            "payment_option": "FULL_100",
        },
    )
    assert res_with_driver.status_code == status.HTTP_201_CREATED
    b_wd = res_with_driver.json()
    assert b_wd["booking_type"] == "WITH_DRIVER"
    assert b_wd["car_id"] == str(sample_car.id)
    assert Decimal(str(b_wd["driver_charge"])) > Decimal("0.00")

    # 3. SELF_DRIVE Booking (with car_id, no driver charge)
    t3_start = now + timedelta(days=10)
    t3_end = t3_start + timedelta(hours=8)
    res_self_drive = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(sample_car.id),
            "start_time": t3_start.isoformat(),
            "end_time": t3_end.isoformat(),
            "pickup_location": "Koramangala Hub",
            "dropoff_location": "Koramangala Hub",
            "payment_option": "FULL_100",
        },
    )
    assert res_self_drive.status_code == status.HTTP_201_CREATED
    b_sd = res_self_drive.json()
    assert b_sd["booking_type"] == "SELF_DRIVE"
    assert b_sd["car_id"] == str(sample_car.id)
    assert Decimal(str(b_sd["driver_charge"])) == Decimal("0.00")


# ==============================================================================
# 6. Invalid Booking Requests
# ==============================================================================

def test_invalid_booking_requests(client: TestClient, customer_user_1: User, sample_car: Car):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)

    # 1. Start time after end time
    res = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": (now + timedelta(days=2)).isoformat(),
            "end_time": (now + timedelta(days=1)).isoformat(),
        },
    )
    assert res.status_code in (status.HTTP_422_UNPROCESSABLE_ENTITY, status.HTTP_400_BAD_REQUEST)

    # 2. DRIVER_ONLY with car_id
    res_do = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "DRIVER_ONLY",
            "car_id": str(sample_car.id),
            "start_time": (now + timedelta(days=1)).isoformat(),
            "end_time": (now + timedelta(days=2)).isoformat(),
        },
    )
    assert res_do.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ==============================================================================
# 7. Availability Conflicts and Concurrent Booking Attempts
# ==============================================================================

def test_booking_conflict_prevention(client: TestClient, customer_user_1: User, sample_car: Car):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=12)
    end = start + timedelta(hours=5)

    # First booking succeeds
    res1 = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    assert res1.status_code == status.HTTP_201_CREATED

    # Second overlapping booking must fail with 409 Conflict
    res2 = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": (start + timedelta(hours=1)).isoformat(),
            "end_time": (end + timedelta(hours=1)).isoformat(),
        },
    )
    assert res2.status_code == status.HTTP_409_CONFLICT
    err_msg = res2.json().get("detail") or res2.json().get("message", "")
    assert "not available" in err_msg.lower()


# ==============================================================================
# 8. Authoritative Pricing and Frozen Price Snapshots
# ==============================================================================

def test_pricing_quote_and_snapshot(client: TestClient, customer_user_1: User, sample_car: Car):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=15)
    end = start + timedelta(hours=6)

    # Quote request
    res_quote = client.post(
        "/api/v1/pricing/quote",
        headers=headers,
        json={
            "car_id": str(sample_car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    assert res_quote.status_code == status.HTTP_200_OK
    quote = res_quote.json()
    assert Decimal(str(quote["customer_obligation_amount"])) > Decimal("0.00")

    # Client passes arbitrary prices in create request (forbidden extra fields / ignored)
    res_book = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "base_rental_amount": "1.00",  # malicious attempt to inject price
        },
    )
    # Extra field is forbidden by Pydantic ConfigDict(extra="forbid")
    assert res_book.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ==============================================================================
# 9 & 10. Payment Initiation, Status Retrieval, and Duplicate Payment Protection
# ==============================================================================

def test_payment_initiation_and_duplicate_protection(
    client: TestClient,
    customer_user_1: User,
    sample_car: Car,
):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=18)
    end = start + timedelta(hours=4)

    # 1. Create booking
    res_b = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert res_b.status_code == status.HTTP_201_CREATED
    booking_id = res_b.json()["id"]

    # 2. Initiate payment
    idem_key = f"pay_{uuid.uuid4().hex}"
    init_res = client.post(
        "/api/v1/payments/initiate",
        headers=headers,
        json={
            "booking_id": booking_id,
            "stage": "FULL_100",
            "gateway": "MOCK",
            "idempotency_key": idem_key,
        },
    )
    assert init_res.status_code == status.HTTP_201_CREATED
    pay_data = init_res.json()
    payment_id = pay_data["id"]
    assert pay_data["status"] == "PENDING"

    # 3. Idempotent re-initiation with same key
    init_repeat = client.post(
        "/api/v1/payments/initiate",
        headers=headers,
        json={
            "booking_id": booking_id,
            "stage": "FULL_100",
            "gateway": "MOCK",
            "idempotency_key": idem_key,
        },
    )
    assert init_repeat.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED)
    assert init_repeat.json()["id"] == payment_id

    # 4. View payment status & history via new endpoints
    res_get_pay = client.get(f"/api/v1/payments/{payment_id}", headers=headers)
    assert res_get_pay.status_code == status.HTTP_200_OK
    assert res_get_pay.json()["id"] == payment_id

    res_b_pays = client.get(f"/api/v1/payments/booking/{booking_id}", headers=headers)
    assert res_b_pays.status_code == status.HTTP_200_OK
    assert len(res_b_pays.json()) >= 1

    # 5. Confirm payment
    confirm_res = client.post(
        "/api/v1/payments/confirm",
        headers=headers,
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"pay_mock_{uuid.uuid4().hex[:8]}",
            "gateway_order_id": pay_data.get("gateway_order_id"),
        },
    )
    assert confirm_res.status_code == status.HTTP_200_OK
    assert confirm_res.json()["status"] == "SUCCESSFUL"


# ==============================================================================
# 11. Upcoming, Completed and Cancelled Booking History
# ==============================================================================

def test_customer_booking_history_filtering(client: TestClient, customer_user_1: User, sample_car: Car):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)

    # Create and cancel one booking
    b_cancel = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": (now + timedelta(days=20)).isoformat(),
            "end_time": (now + timedelta(days=21)).isoformat(),
        },
    ).json()

    client.post(
        f"/api/v1/bookings/{b_cancel['id']}/cancel",
        headers=headers,
        json={"reason": "Plans changed"},
    )

    # Filter CANCELLED
    res_cancelled = client.get("/api/v1/customer/bookings?status_filter=CANCELLED", headers=headers)
    assert res_cancelled.status_code == status.HTTP_200_OK
    cancelled_ids = [b["id"] for b in res_cancelled.json()["items"]]
    assert b_cancel["id"] in cancelled_ids

    # Filter UPCOMING
    res_upcoming = client.get("/api/v1/customer/bookings?status_filter=UPCOMING", headers=headers)
    assert res_upcoming.status_code == status.HTTP_200_OK
    upcoming_ids = [b["id"] for b in res_upcoming.json()["items"]]
    assert b_cancel["id"] not in upcoming_ids


# ==============================================================================
# 12. Booking and Trip Access Control
# ==============================================================================

def test_customer_trip_progress_access_control(
    client: TestClient,
    customer_user_1: User,
    customer_user_2: User,
    sample_car: Car,
    db_session: Session,
):
    now = datetime.now(timezone.utc)
    # Create booking for Customer 1
    booking = Booking(
        id=uuid.uuid4(),
        customer_id=customer_user_1.id,
        car_id=sample_car.id,
        booking_type="SELF_DRIVE",
        status="IN_PROGRESS",
        payment_stage="FULL_PAID",
        payment_option="FULL_100",
        start_time=now - timedelta(hours=1),
        end_time=now + timedelta(hours=3),
        pickup_location="Hub",
        dropoff_location="Hub",
        base_rental_amount=Decimal("1000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("100.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("3100.00"),
        amount_collected_by_gocars=Decimal("3100.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("3100.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("3100.00"),
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # Add handoff inspection
    handoff = TripHandoff(
        id=uuid.uuid4(),
        booking_id=booking.id,
        car_id=sample_car.id,
        start_odometer=Decimal("12000.00"),
        start_fuel_percentage=Decimal("95.00"),
        customer_acknowledged=True,
        responsible_user_id=customer_user_1.id,
        created_at=now - timedelta(minutes=55),
    )
    db_session.add(handoff)

    # Add telemetry
    telemetry = TripTelemetry(
        id=uuid.uuid4(),
        booking_id=booking.id,
        recorded_by_user_id=customer_user_1.id,
        current_odometer=Decimal("12025.00"),
        latitude=Decimal("12.971600"),
        longitude=Decimal("77.594600"),
        event_type="LOCATION_PING",
        recorded_at=now - timedelta(minutes=20),
    )
    db_session.add(telemetry)
    db_session.flush()

    # Customer 1 can view trip progress
    res_c1 = client.get(f"/api/v1/customer/bookings/{booking.id}/trip", headers=auth_header(customer_user_1))
    assert res_c1.status_code == status.HTTP_200_OK
    trip_data = res_c1.json()
    assert Decimal(str(trip_data["handoff"]["start_odometer"])) == Decimal("12000.00")
    assert Decimal(str(trip_data["latest_telemetry"]["current_odometer"])) == Decimal("12025.00")

    # Customer 2 is blocked (403 or 404)
    res_c2 = client.get(f"/api/v1/customer/bookings/{booking.id}/trip", headers=auth_header(customer_user_2))
    assert res_c2.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)


# ==============================================================================
# 13 & 14. Cancellation Eligibility and Refund Calculation
# ==============================================================================

def test_cancellation_and_refund_policy(
    client: TestClient,
    customer_user_1: User,
    sample_car: Car,
    db_session: Session,
):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=25)
    end = start + timedelta(hours=5)

    # 1. Create booking
    b_res = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
    )
    b_id = b_res.json()["id"]

    # 2. Cancel booking (more than 48 hours before start -> 100% refund entitlement)
    cancel_res = client.post(
        f"/api/v1/bookings/{b_id}/cancel",
        headers=headers,
        json={"reason": "Customer cancellation"},
    )
    assert cancel_res.status_code == status.HTTP_200_OK
    assert cancel_res.json()["status"] == "CANCELLED"

    # Re-cancelling already cancelled booking must return HTTP 400
    cancel_repeat = client.post(
        f"/api/v1/bookings/{b_id}/cancel",
        headers=headers,
        json={"reason": "Repeat cancel"},
    )
    assert cancel_repeat.status_code == status.HTTP_400_BAD_REQUEST


# ==============================================================================
# 15. Customer Support Creation and Access Control
# ==============================================================================

def test_customer_support_workflow_and_triage(
    client: TestClient,
    customer_user_1: User,
    customer_user_2: User,
    admin_user: User,
):
    headers_c1 = auth_header(customer_user_1)
    headers_admin = auth_header(admin_user)

    # 1. Customer 1 creates a ticket
    ticket_payload = {
        "subject": "Need help with invoice",
        "description": "Please send the GST invoice for my last trip.",
        "category": "PAYMENT",
        "priority": "HIGH",
    }
    res_create = client.post("/api/v1/customer/support-tickets", headers=headers_c1, json=ticket_payload)
    assert res_create.status_code == status.HTTP_201_CREATED
    ticket = res_create.json()
    ticket_id = ticket["id"]
    assert ticket["status"] == "OPEN"
    assert ticket["priority"] == "HIGH"

    # 2. Customer 1 adds a follow-up message
    res_msg = client.post(
        f"/api/v1/customer/support-tickets/{ticket_id}/messages",
        headers=headers_c1,
        json={"message": "Here is my GSTIN: 29AAAAA0000A1Z5"},
    )
    assert res_msg.status_code == status.HTTP_201_CREATED
    assert res_msg.json()["message"] == "Here is my GSTIN: 29AAAAA0000A1Z5"

    # 3. Customer 1 views own ticket with message thread
    res_get = client.get(f"/api/v1/customer/support-tickets/{ticket_id}", headers=headers_c1)
    assert res_get.status_code == status.HTTP_200_OK
    assert len(res_get.json()["messages"]) == 1

    # 4. Admin lists tickets and triages Customer 1's ticket
    res_admin_list = client.get("/api/v1/admin/support-tickets?category_filter=PAYMENT", headers=headers_admin)
    assert res_admin_list.status_code == status.HTTP_200_OK
    admin_tickets = res_admin_list.json()["items"]
    assert any(t["id"] == ticket_id for t in admin_tickets)

    # Admin responds to ticket
    res_admin_reply = client.post(
        f"/api/v1/admin/support-tickets/{ticket_id}/messages",
        headers=headers_admin,
        json={"message": "We have generated your invoice and emailed it to you."},
    )
    assert res_admin_reply.status_code == status.HTTP_201_CREATED

    # Admin updates ticket status to RESOLVED
    res_admin_update = client.patch(
        f"/api/v1/admin/support-tickets/{ticket_id}",
        headers=headers_admin,
        json={"status": "RESOLVED", "admin_notes": "Invoice emailed successfully."},
    )
    assert res_admin_update.status_code == status.HTTP_200_OK
    assert res_admin_update.json()["status"] == "RESOLVED"
    assert res_admin_update.json()["resolved_at"] is not None

    # 5. Customer 2 cannot access Customer 1's support ticket
    res_c2 = client.get(f"/api/v1/customer/support-tickets/{ticket_id}", headers=auth_header(customer_user_2))
    assert res_c2.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)


def test_support_ticket_cross_customer_booking_link_blocked(
    client: TestClient,
    customer_user_1: User,
    customer_user_2: User,
    sample_car: Car,
):
    headers_c1 = auth_header(customer_user_1)
    headers_c2 = auth_header(customer_user_2)
    now = datetime.now(timezone.utc)

    # Customer 2 creates a booking
    b2 = client.post(
        "/api/v1/bookings",
        headers=headers_c2,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": (now + timedelta(days=30)).isoformat(),
            "end_time": (now + timedelta(days=31)).isoformat(),
        },
    ).json()

    # Customer 1 attempts to create a support ticket linked to Customer 2's booking
    res_fraud = client.post(
        "/api/v1/customer/support-tickets",
        headers=headers_c1,
        json={
            "booking_id": b2["id"],
            "subject": "Unauthorized access attempt",
            "description": "Trying to link to another customer's booking",
        },
    )
    assert res_fraud.status_code == status.HTTP_403_FORBIDDEN


def test_unpaid_booking_cannot_start_trip(
    client: TestClient,
    customer_user_1: User,
    sample_car: Car,
):
    headers = auth_header(customer_user_1)
    now = datetime.now(timezone.utc)

    # 1. Create booking (remains unpaid)
    b_res = client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(sample_car.id),
            "start_time": (now + timedelta(days=35)).isoformat(),
            "end_time": (now + timedelta(days=36)).isoformat(),
        },
    ).json()

    # 2. Attempt to start trip without payment
    res_start = client.post(
        f"/api/v1/trips/{b_res['id']}/start",
        headers=headers,
    )
    assert res_start.status_code in (status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN)

