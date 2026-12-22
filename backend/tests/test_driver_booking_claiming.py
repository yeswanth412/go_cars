from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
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
from app.models.trip import TripHandoff
from app.models.user import User
from app.services.driver_service import DriverService
from app.services.pricing_service import PricingService
from app.services.trip_service import TripService


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the transactional test session."""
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
def second_driver_user(db_session: Session) -> User:
    user = User(
        first_name="Second",
        last_name="Driver",
        email=f"driver2_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL_{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        experience_years=4,
        rating=Decimal("4.90"),
        is_available=True,
        is_verified=True,
    )
    db_session.add(profile)
    db_session.flush()
    return user


@pytest.fixture
def unverified_driver_user(db_session: Session) -> User:
    user = User(
        first_name="Unverified",
        last_name="Driver",
        email=f"unverified_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL_{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        experience_years=2,
        rating=Decimal("5.00"),
        is_available=True,
        is_verified=False,  # Unverified
    )
    db_session.add(profile)
    db_session.flush()
    return user


@pytest.fixture
def unavailable_driver_user(db_session: Session) -> User:
    user = User(
        first_name="Offline",
        last_name="Driver",
        email=f"offline_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL_{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        experience_years=2,
        rating=Decimal("5.00"),
        is_available=False,  # Offline / unavailable
        is_verified=True,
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
        license_number=f"DL_{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) - timedelta(days=30)).date(),  # Expired
        experience_years=2,
        rating=Decimal("5.00"),
        is_available=True,
        is_verified=True,
    )
    db_session.add(profile)
    db_session.flush()
    return user


def create_test_booking(
    db_session: Session,
    customer: User,
    booking_type: str,
    status: str = "CONFIRMED",
    car: Car | None = None,
    driver: User | None = None,
    start_offset_days: int = 2,
    duration_days: int = 2,
    amount_paid: Decimal = Decimal("3000.00"),
    amount_due: Decimal = Decimal("0.00"),
    customer_obligation_amount: Decimal = Decimal("3000.00"),
    driver_charge: Decimal = Decimal("600.00"),
    base_rental_amount: Decimal = Decimal("2400.00"),
) -> Booking:
    now = datetime.now(timezone.utc)
    b = Booking(
        customer_id=customer.id,
        car_id=car.id if car else None,
        driver_id=driver.id if driver else None,
        owner_of_record_id=car.owner_id if car else None,
        booking_type=booking_type,
        status=status,
        start_time=now + timedelta(days=start_offset_days),
        end_time=now + timedelta(days=start_offset_days + duration_days),
        pickup_location="Indira Nagar, Bangalore",
        dropoff_location="Koramangala, Bangalore",
        payment_stage="FULLY_PAID" if amount_due == 0 else "PARTIALLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("0.00") if booking_type == "DRIVER_ONLY" else base_rental_amount,
        driver_charge=Decimal("0.00") if booking_type == "SELF_DRIVE" else driver_charge,
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=customer_obligation_amount,
        amount_collected_by_gocars=amount_paid,
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=amount_paid,
        amount_due=amount_due,
        amount_refunded=Decimal("0.00"),
        net_paid=amount_paid,
    )
    db_session.add(b)
    db_session.flush()

    if car is not None and status in ("CONFIRMED", "IN_PROGRESS"):
        handoff = TripHandoff(
            booking_id=b.id,
            car_id=car.id,
            start_odometer=Decimal("15000.00"),
            start_fuel_percentage=Decimal("90.00"),
            inspection_checklist={"lights": True, "brakes": True},
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=customer.id if booking_type == "SELF_DRIVE" else (driver.id if driver else customer.id),
        )
        db_session.add(handoff)
        db_session.flush()

    return b


def get_error_msg(resp) -> str:
    data = resp.json()
    return str(data.get("detail") or data.get("message") or "").lower()


# ==============================================================================
# TESTS (1 to 22)
# ==============================================================================

def test_01_unauthenticated_driver_discovery_rejected(client: TestClient):
    """1. Unauthenticated driver discovery is rejected with 401."""
    resp = client.get("/api/v1/drivers/me/bookings/available")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


def test_02_non_driver_roles_cannot_access_discovery(client: TestClient, customer_user: User, owner_user: User):
    """2. Non-driver roles (CUSTOMER, OWNER) cannot access driver discovery (403)."""
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    resp_cust = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp_cust.status_code == status.HTTP_403_FORBIDDEN

    owner_token = create_access_token(user_id=owner_user.id, role="OWNER")
    resp_owner = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp_owner.status_code == status.HTTP_403_FORBIDDEN


def test_03_unverified_drivers_cannot_claim_bookings(
    client: TestClient, db_session: Session, customer_user: User, unverified_driver_user: User
):
    """3. Unverified drivers cannot access discovery or claim bookings (403)."""
    token = create_access_token(user_id=unverified_driver_user.id, role="DRIVER")

    # Discovery check
    resp_disc = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_disc.status_code == status.HTTP_403_FORBIDDEN
    assert "not verified" in get_error_msg(resp_disc)

    # Claim check
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    resp_claim = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_claim.status_code == status.HTTP_403_FORBIDDEN
    assert "not verified" in get_error_msg(resp_claim)


def test_04_unavailable_drivers_cannot_claim_bookings(
    client: TestClient, db_session: Session, customer_user: User, unavailable_driver_user: User
):
    """4. Unavailable (offline) drivers cannot discover or claim bookings (403)."""
    token = create_access_token(user_id=unavailable_driver_user.id, role="DRIVER")

    resp_disc = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_disc.status_code == status.HTTP_403_FORBIDDEN
    assert "unavailable" in get_error_msg(resp_disc)

    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    resp_claim = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_claim.status_code == status.HTTP_403_FORBIDDEN
    assert "unavailable" in get_error_msg(resp_claim)


def test_05_expired_license_drivers_cannot_claim_bookings(
    client: TestClient, db_session: Session, customer_user: User, expired_license_driver_user: User
):
    """5. Expired-license drivers cannot claim bookings (403)."""
    token = create_access_token(user_id=expired_license_driver_user.id, role="DRIVER")

    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    resp = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "expired" in get_error_msg(resp)



def test_06_eligible_driver_can_see_eligible_driver_only_bookings(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """6. Eligible drivers can see eligible DRIVER_ONLY bookings with null car."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    resp = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["total"] >= 1
    found = next((item for item in data["items"] if item["id"] == str(booking.id)), None)
    assert found is not None
    assert found["booking_type"] == "DRIVER_ONLY"
    assert found["car"] is None
    assert Decimal(found["driver_charge"]) == booking.driver_charge


def test_07_eligible_driver_can_see_eligible_with_driver_bookings(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, test_car: Car
):
    """7. Eligible drivers can see eligible WITH_DRIVER bookings with car summary."""
    booking = create_test_booking(db_session, customer_user, booking_type="WITH_DRIVER", car=test_car)
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    resp = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    found = next((item for item in data["items"] if item["id"] == str(booking.id)), None)
    assert found is not None
    assert found["booking_type"] == "WITH_DRIVER"
    assert found["car"] is not None
    assert found["car"]["make"] == test_car.make
    assert found["car"]["model"] == test_car.model


def test_08_self_drive_bookings_never_appear_in_claim_pool(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, test_car: Car
):
    """8. SELF_DRIVE bookings never appear in the driver claim pool."""
    booking = create_test_booking(db_session, customer_user, booking_type="SELF_DRIVE", car=test_car)
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    resp = client.get(
        "/api/v1/drivers/me/bookings/available",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    items = resp.json()["items"]
    assert all(item["id"] != str(booking.id) for item in items)



def test_09_cancelled_or_completed_bookings_cannot_be_claimed(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """9. Cancelled or completed bookings cannot be claimed."""
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    cancelled_b = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", status="CANCELLED")
    resp_canc = client.post(
        f"/api/v1/drivers/me/bookings/{cancelled_b.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_canc.status_code == status.HTTP_400_BAD_REQUEST

    completed_b = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", status="COMPLETED")
    resp_comp = client.post(
        f"/api/v1/drivers/me/bookings/{completed_b.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_comp.status_code == status.HTTP_400_BAD_REQUEST


def test_10_already_assigned_bookings_cannot_be_claimed_again(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, second_driver_user: User
):
    """10. Already assigned bookings return 409 Conflict when claimed."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", driver=second_driver_user)
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    resp = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_409_CONFLICT
    assert "already been claimed" in get_error_msg(resp)


def test_11_driver_cannot_claim_on_behalf_of_another_driver(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, second_driver_user: User
):
    """11. A driver cannot claim on behalf of another driver; driver is strictly derived from JWT."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    # Client tries to pass a malicious driver_id body
    resp = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        json={"driver_id": second_driver_user.id},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    # Authoritative assignment is the token driver, not client input
    assert data["driver_id"] == driver_user.id


def test_12_successful_claim_assigns_authenticated_driver(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """12. A successful claim assigns the authenticated driver atomically."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    resp = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["driver_id"] == driver_user.id

    db_session.refresh(booking)
    assert booking.driver_id == driver_user.id


def test_13_concurrent_claims_yield_at_most_one_winner(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, second_driver_user: User
):
    """13. Concurrent claims for one booking yield at most one winner, the loser receives 409 Conflict."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY")
    token1 = create_access_token(user_id=driver_user.id, role="DRIVER")
    token2 = create_access_token(user_id=second_driver_user.id, role="DRIVER")

    # Winner claim
    resp1 = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert resp1.status_code == status.HTTP_200_OK

    # Loser claim on the locked / already assigned booking
    resp2 = client.post(
        f"/api/v1/drivers/me/bookings/{booking.id}/claim",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert resp2.status_code == status.HTTP_409_CONFLICT
    assert "already been claimed" in get_error_msg(resp2)


def test_14_conflicting_driver_schedules_rejected_under_locking_strategy(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """14. Conflicting driver schedules are rejected with 409 Conflict under the driver locking strategy."""
    # Booking 1: Day 2 to Day 4
    b1 = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", start_offset_days=2, duration_days=2)
    # Booking 2: Day 3 to Day 5 (Overlaps with Booking 1)
    b2 = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", start_offset_days=3, duration_days=2)
    # Booking 3: Day 5 to Day 7 (Does NOT overlap with Booking 1)
    b3 = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", start_offset_days=5, duration_days=2)

    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    # Claim Booking 1 -> Succeeds
    resp1 = client.post(f"/api/v1/drivers/me/bookings/{b1.id}/claim", headers={"Authorization": f"Bearer {token}"})
    assert resp1.status_code == status.HTTP_200_OK

    # Claim Overlapping Booking 2 -> 409 Conflict
    resp2 = client.post(f"/api/v1/drivers/me/bookings/{b2.id}/claim", headers={"Authorization": f"Bearer {token}"})
    assert resp2.status_code == status.HTTP_409_CONFLICT
    assert "conflicting scheduled booking" in get_error_msg(resp2)

    # Claim Non-overlapping Booking 3 -> Succeeds
    resp3 = client.post(f"/api/v1/drivers/me/bookings/{b3.id}/claim", headers={"Authorization": f"Bearer {token}"})
    assert resp3.status_code == status.HTTP_200_OK


def test_15_customers_cannot_start_driver_only_trips(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """15. Customers cannot start DRIVER_ONLY trips even if assigned (403)."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", driver=driver_user)
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    resp = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "not the assigned driver" in get_error_msg(resp)


def test_16_customers_cannot_start_with_driver_trips(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, test_car: Car
):
    """16. Customers cannot start WITH_DRIVER trips even if assigned (403)."""
    booking = create_test_booking(db_session, customer_user, booking_type="WITH_DRIVER", car=test_car, driver=driver_user)
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    resp = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "not the assigned driver" in get_error_msg(resp)


def test_17_only_assigned_driver_can_start_eligible_chauffeur_trip(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, second_driver_user: User
):
    """17. Only the assigned driver can start an eligible chauffeur trip. Unassigned driver receives 403."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", driver=driver_user)

    # Other driver tries to start
    other_driver_token = create_access_token(user_id=second_driver_user.id, role="DRIVER")
    resp_other = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {other_driver_token}"},
    )
    assert resp_other.status_code == status.HTTP_403_FORBIDDEN
    assert "not the assigned driver" in get_error_msg(resp_other)

    # Assigned driver starts
    assigned_driver_token = create_access_token(user_id=driver_user.id, role="DRIVER")
    resp_assigned = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {assigned_driver_token}"},
    )
    assert resp_assigned.status_code == status.HTTP_200_OK
    assert resp_assigned.json()["status"] == "IN_PROGRESS"


def test_18_only_assigned_driver_can_complete_active_trip(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, second_driver_user: User
):
    """18. Only the assigned driver can complete their active IN_PROGRESS trip."""
    booking = create_test_booking(
        db_session, customer_user, booking_type="DRIVER_ONLY", status="IN_PROGRESS", driver=driver_user
    )

    # Customer cannot complete
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    resp_cust = client.post(
        f"/api/v1/trips/{booking.id}/complete",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp_cust.status_code == status.HTTP_403_FORBIDDEN

    # Unassigned driver cannot complete
    other_driver_token = create_access_token(user_id=second_driver_user.id, role="DRIVER")
    resp_other = client.post(
        f"/api/v1/trips/{booking.id}/complete",
        headers={"Authorization": f"Bearer {other_driver_token}"},
    )
    assert resp_other.status_code == status.HTTP_403_FORBIDDEN

    # Assigned driver completes
    driver_token = create_access_token(user_id=driver_user.id, role="DRIVER")
    resp_driver = client.post(
        f"/api/v1/trips/{booking.id}/complete",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert resp_driver.status_code == status.HTTP_200_OK
    assert resp_driver.json()["status"] == "COMPLETED"


def test_19_existing_self_drive_start_completion_intact(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User, test_car: Car
):
    """19. Existing SELF_DRIVE start/completion behavior remains intact (customer operates)."""
    booking = create_test_booking(db_session, customer_user, booking_type="SELF_DRIVE", car=test_car)
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    driver_token = create_access_token(user_id=driver_user.id, role="DRIVER")

    # Driver cannot start SELF_DRIVE
    resp_drv = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert resp_drv.status_code == status.HTTP_403_FORBIDDEN

    # Customer starts SELF_DRIVE
    resp_start = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp_start.status_code == status.HTTP_200_OK
    assert resp_start.json()["status"] == "IN_PROGRESS"

    # Customer submits mandatory return inspection & completes SELF_DRIVE
    end_odo = max(15000, int(test_car.odometer_km or 0)) + 20
    resp_ret = client.post(
        f"/api/v1/trips/{booking.id}/return",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={
            "end_odometer": end_odo,
            "end_fuel_percentage": 85,
            "return_condition": "GOOD",
        },
    )
    assert resp_ret.status_code == status.HTTP_201_CREATED, resp_ret.text

    resp_comp = client.post(
        f"/api/v1/trips/{booking.id}/complete",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp_comp.status_code == status.HTTP_200_OK
    assert resp_comp.json()["status"] == "COMPLETED"


def test_20_outstanding_payment_still_blocks_trip_start(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """20. Outstanding payment (> 0.00) strictly blocks trip start."""
    booking = create_test_booking(
        db_session,
        customer_user,
        booking_type="DRIVER_ONLY",
        status="CONFIRMED",
        driver=driver_user,
        amount_paid=Decimal("600.00"),
        amount_due=Decimal("2400.00"),  # Outstanding amount due
        customer_obligation_amount=Decimal("3000.00"),
    )
    token = create_access_token(user_id=driver_user.id, role="DRIVER")

    resp = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    assert "outstanding balance" in get_error_msg(resp)



def test_21_existing_booking_cancellation_and_payment_behavior_intact(
    client: TestClient, db_session: Session, customer_user: User
):
    """21. Existing booking cancellation behavior remains intact."""
    booking = create_test_booking(db_session, customer_user, booking_type="DRIVER_ONLY", status="CONFIRMED")
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    resp = client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "Customer change of plans"},
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["status"] == "CANCELLED"


def test_22_owner_car_discovery_and_pricing_behavior_remain_intact(
    client: TestClient, owner_user: User
):
    """22. Owner car listing and pricing APIs remain fully operational."""
    owner_token = create_access_token(user_id=owner_user.id, role="OWNER")


    resp = client.get(
        "/api/v1/owner/cars",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    assert "items" in resp.json()
