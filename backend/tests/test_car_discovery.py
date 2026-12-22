from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import BookingStatus
from app.models.user import User


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to transactional test session."""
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


TEST_CITY = f"City_{uuid.uuid4().hex[:8]}"
TEST_MAKE_1 = f"MakeA_{uuid.uuid4().hex[:6]}"
TEST_MAKE_2 = f"MakeB_{uuid.uuid4().hex[:6]}"
TEST_MAKE_3 = f"MakeC_{uuid.uuid4().hex[:6]}"


@pytest.fixture
def sample_cars(db_session: Session, owner_user: User) -> list[Car]:
    """Create a sample roster of cars for catalog discovery testing."""
    cars = [
        Car(
            owner_id=owner_user.id,
            make=TEST_MAKE_1,
            model="Model Alpha",
            year=2023,
            license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Polar White",
            seating_capacity=5,
            fuel_type="Petrol",
            transmission="Manual",
            location_city=TEST_CITY,
            rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            is_active=True,
            is_available=True,
        ),
        Car(
            owner_id=owner_user.id,
            make=TEST_MAKE_2,
            model="Model Beta EV",
            year=2024,
            license_plate=f"KA{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Teal Blue",
            seating_capacity=5,
            fuel_type="Electric",
            transmission="Automatic",
            location_city=TEST_CITY,
            rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            is_active=True,
            is_available=True,
        ),
        Car(
            owner_id=owner_user.id,
            make=TEST_MAKE_3,
            model="Model Gamma 7S",
            year=2022,
            license_plate=f"MH{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Silver",
            seating_capacity=7,
            fuel_type="Diesel",
            transmission="Automatic",
            location_city=TEST_CITY,
            rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
            is_active=True,
            is_available=True,
        ),
        Car(
            owner_id=owner_user.id,
            make=f"Inactive_{uuid.uuid4().hex[:6]}",
            model="Model Inactive",
            year=2023,
            license_plate=f"DL{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Red",
            seating_capacity=4,
            fuel_type="Diesel",
            transmission="Manual",
            location_city=TEST_CITY,
            is_active=False,  # Inactive - must be excluded from customer discovery
            is_available=True,
        ),
    ]
    for c in cars:
        db_session.add(c)
    db_session.flush()
    return cars


# ==============================================================================
# 1. Car Listing & Discovery Tests
# ==============================================================================

def test_list_cars_returns_active_cars_only(client: TestClient, sample_cars: list[Car]):
    """Listing returns customer-safe listings and strictly excludes inactive cars."""
    resp = client.get(f"/api/v1/cars?location_city={TEST_CITY}")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()

    assert "items" in data
    assert "total" in data
    assert data["total"] == 3  # 3 active cars in TEST_CITY, 1 inactive excluded
    assert len(data["items"]) == 3

    # Verify customer-safe schema: NO owner_id, NO VIN, NO license_plate, NO password/email
    first_car = data["items"][0]
    assert "id" in first_car
    assert "make" in first_car
    assert "model" in first_car
    assert "year" in first_car
    assert "seating_capacity" in first_car
    assert "fuel_type" in first_car
    assert "transmission" in first_car
    assert "location_city" in first_car
    assert "is_available" in first_car

    # Strict privacy assertions
    assert "owner_id" not in first_car
    assert "vin" not in first_car
    assert "license_plate" not in first_car
    assert "owner" not in first_car
    assert "password" not in first_car
    assert "password_hash" not in first_car
    assert "email" not in first_car


def test_list_cars_empty(client: TestClient):
    """Querying with no matching criteria returns 200 with total=0 and empty items list."""
    resp = client.get("/api/v1/cars?location_city=NonexistentCityXYZ")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["items"] == []
    assert data["total"] == 0


def test_list_cars_pagination(client: TestClient, sample_cars: list[Car]):
    """Pagination parameters limit and offset function accurately."""
    resp = client.get(f"/api/v1/cars?location_city={TEST_CITY}&limit=1&offset=0")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert len(data["items"]) == 1
    assert data["total"] == 3
    assert data["limit"] == 1
    assert data["offset"] == 0

    resp2 = client.get(f"/api/v1/cars?location_city={TEST_CITY}&limit=1&offset=1")
    assert resp2.status_code == status.HTTP_200_OK
    data2 = resp2.json()
    assert len(data2["items"]) == 1
    assert data2["items"][0]["id"] != data["items"][0]["id"]


def test_list_cars_filtering(client: TestClient, sample_cars: list[Car]):
    """Query parameters filter by city, fuel type, transmission, seating, and make."""
    # Filter by city
    resp_city = client.get(f"/api/v1/cars?location_city={TEST_CITY}")
    assert resp_city.status_code == status.HTTP_200_OK
    assert resp_city.json()["total"] == 3

    # Filter by fuel type
    resp_fuel = client.get(f"/api/v1/cars?location_city={TEST_CITY}&fuel_type=Electric")
    assert resp_fuel.status_code == status.HTTP_200_OK
    assert resp_fuel.json()["total"] == 1
    assert resp_fuel.json()["items"][0]["model"] == "Model Beta EV"

    # Filter by transmission
    resp_trans = client.get(f"/api/v1/cars?location_city={TEST_CITY}&transmission=Automatic")
    assert resp_trans.status_code == status.HTTP_200_OK
    assert resp_trans.json()["total"] == 2

    # Filter by seating capacity
    resp_seats = client.get(f"/api/v1/cars?location_city={TEST_CITY}&seating_capacity=7")
    assert resp_seats.status_code == status.HTTP_200_OK
    assert resp_seats.json()["total"] == 1
    assert resp_seats.json()["items"][0]["make"] == TEST_MAKE_3

    # Filter by make
    resp_make = client.get(f"/api/v1/cars?location_city={TEST_CITY}&make={TEST_MAKE_1}")
    assert resp_make.status_code == status.HTTP_200_OK
    assert resp_make.json()["total"] == 1


# ==============================================================================
# 2. Car Detail Tests
# ==============================================================================

def test_get_car_detail_success(client: TestClient, sample_cars: list[Car]):
    """Valid car ID returns customer-safe detail representation."""
    target_car = sample_cars[0]
    resp = client.get(f"/api/v1/cars/{target_car.id}")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()

    assert data["id"] == str(target_car.id)
    assert data["make"] == target_car.make
    assert data["model"] == target_car.model
    assert data["year"] == target_car.year
    assert data["location_city"] == target_car.location_city
    assert data["is_available"] is True
    assert "created_at" in data

    # Strict privacy assertions
    assert "owner_id" not in data
    assert "vin" not in data
    assert "license_plate" not in data
    assert "password_hash" not in data


def test_get_car_detail_unknown_uuid(client: TestClient):
    """Nonexistent UUID returns 404."""
    unknown_id = uuid.uuid4()
    resp = client.get(f"/api/v1/cars/{unknown_id}")
    assert resp.status_code == status.HTTP_404_NOT_FOUND
    assert f"Car '{unknown_id}' not found" in resp.json()["message"]


def test_get_car_detail_malformed_uuid(client: TestClient):
    """Malformed UUID path returns 422 validation error."""
    resp = client.get("/api/v1/cars/not-a-valid-uuid")
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_get_car_detail_inactive_returns_404(client: TestClient, sample_cars: list[Car]):
    """Inactive car returns 404 as it is not eligible for discovery."""
    inactive_car = sample_cars[3]  # Thar is_active=False
    resp = client.get(f"/api/v1/cars/{inactive_car.id}")
    assert resp.status_code == status.HTTP_404_NOT_FOUND


# ==============================================================================
# 3. Car Availability Tests
# ==============================================================================

def test_car_availability_no_bookings(client: TestClient, sample_cars: list[Car]):
    """Vehicle with zero bookings returns is_available=True for requested interval."""
    car = sample_cars[0]
    now = datetime.now(timezone.utc)
    start_str = (now + timedelta(days=1)).isoformat()
    end_str = (now + timedelta(days=3)).isoformat()

    resp = client.get(f"/api/v1/cars/{car.id}/availability?start_time={start_str}&end_time={end_str}")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["car_id"] == str(car.id)
    assert data["is_available"] is True
    assert "available" in data["message"].lower()


def test_car_availability_with_overlapping_confirmed_booking(
    client: TestClient,
    db_session: Session,
    sample_cars: list[Car],
    customer_user: User,
    owner_user: User,
):
    """Interval overlapping an active CONFIRMED booking returns is_available=False."""
    car = sample_cars[0]
    base_time = datetime.now(timezone.utc) + timedelta(days=5)
    booking_start = base_time
    booking_end = base_time + timedelta(days=2)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status=BookingStatus.CONFIRMED.value,
        start_time=booking_start,
        end_time=booking_end,
        pickup_location="Hyderabad Airport",
        dropoff_location="Hyderabad Airport",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("5000.00"),
        customer_obligation_amount=Decimal("5000.00"),
        amount_paid=Decimal("5000.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # Query directly overlapping interval
    query_start = (base_time + timedelta(hours=12)).isoformat()
    query_end = (base_time + timedelta(days=1, hours=12)).isoformat()

    resp = client.get(f"/api/v1/cars/{car.id}/availability?start_time={query_start}&end_time={query_end}")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["is_available"] is False
    assert "conflicting booking" in data["message"].lower()


def test_car_availability_half_open_interval_boundary(
    client: TestClient,
    db_session: Session,
    sample_cars: list[Car],
    customer_user: User,
    owner_user: User,
):
    """Interval [start, end) touching boundary exactly does NOT overlap."""
    car = sample_cars[0]
    base_time = datetime.now(timezone.utc) + timedelta(days=10)
    booking_start = base_time
    booking_end = base_time + timedelta(days=2)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status=BookingStatus.CONFIRMED.value,
        start_time=booking_start,
        end_time=booking_end,
        pickup_location="Hyderabad Hub",
        dropoff_location="Hyderabad Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        customer_obligation_amount=Decimal("4000.00"),
        amount_paid=Decimal("4000.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # Query interval starting EXACTLY at booking_end: [booking_end, booking_end + 1 day)
    query_start = booking_end.isoformat()
    query_end = (booking_end + timedelta(days=1)).isoformat()

    resp = client.get(f"/api/v1/cars/{car.id}/availability?start_time={query_start}&end_time={query_end}")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["is_available"] is True

    # Query interval ending EXACTLY at booking_start: [booking_start - 1 day, booking_start)
    query_start2 = (booking_start - timedelta(days=1)).isoformat()
    query_end2 = booking_start.isoformat()

    resp2 = client.get(f"/api/v1/cars/{car.id}/availability?start_time={query_start2}&end_time={query_end2}")
    assert resp2.status_code == status.HTTP_200_OK
    assert resp2.json()["is_available"] is True


def test_car_availability_cancelled_booking_does_not_block(
    client: TestClient,
    db_session: Session,
    sample_cars: list[Car],
    customer_user: User,
    owner_user: User,
):
    """A CANCELLED booking row does NOT make the car unavailable."""
    car = sample_cars[0]
    base_time = datetime.now(timezone.utc) + timedelta(days=15)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status=BookingStatus.CANCELLED.value,  # Cancelled!
        start_time=base_time,
        end_time=base_time + timedelta(days=2),
        pickup_location="Hyderabad Hub",
        dropoff_location="Hyderabad Hub",
        payment_stage="REFUNDED",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        customer_obligation_amount=Decimal("4000.00"),
        amount_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    query_start = (base_time + timedelta(hours=6)).isoformat()
    query_end = (base_time + timedelta(days=1)).isoformat()

    resp = client.get(f"/api/v1/cars/{car.id}/availability?start_time={query_start}&end_time={query_end}")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["is_available"] is True


def test_car_availability_completed_booking_does_not_block(
    client: TestClient,
    db_session: Session,
    sample_cars: list[Car],
    customer_user: User,
    owner_user: User,
):
    """A COMPLETED booking row does NOT block availability."""
    car = sample_cars[0]
    base_time = datetime.now(timezone.utc) + timedelta(days=20)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status=BookingStatus.COMPLETED.value,  # Completed!
        start_time=base_time,
        end_time=base_time + timedelta(days=2),
        pickup_location="Hyderabad Hub",
        dropoff_location="Hyderabad Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        customer_obligation_amount=Decimal("4000.00"),
        amount_paid=Decimal("4000.00"),
    )
    db_session.add(booking)
    db_session.flush()

    query_start = (base_time + timedelta(hours=6)).isoformat()
    query_end = (base_time + timedelta(days=1)).isoformat()

    resp = client.get(f"/api/v1/cars/{car.id}/availability?start_time={query_start}&end_time={query_end}")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["is_available"] is True


def test_car_availability_offline_car_returns_false(
    client: TestClient,
    db_session: Session,
    sample_cars: list[Car],
):
    """Vehicle with is_available=False returns is_available=False regardless of bookings."""
    car = sample_cars[0]
    car.is_available = False
    db_session.flush()

    now = datetime.now(timezone.utc)
    start_str = (now + timedelta(days=1)).isoformat()
    end_str = (now + timedelta(days=2)).isoformat()

    resp = client.get(f"/api/v1/cars/{car.id}/availability?start_time={start_str}&end_time={end_str}")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["is_available"] is False
    assert "currently unavailable" in resp.json()["message"]


def test_car_availability_invalid_interval(client: TestClient, sample_cars: list[Car]):
    """start_time >= end_time returns 422 validation error."""
    car = sample_cars[0]
    now = datetime.now(timezone.utc)
    time1 = now.isoformat()
    time2 = (now + timedelta(days=1)).isoformat()

    # start_time equal to end_time
    resp_equal = client.get(f"/api/v1/cars/{car.id}/availability?start_time={time1}&end_time={time1}")
    assert resp_equal.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # start_time after end_time
    resp_reversed = client.get(f"/api/v1/cars/{car.id}/availability?start_time={time2}&end_time={time1}")
    assert resp_reversed.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_car_availability_unknown_car(client: TestClient):
    """Availability check for unknown car UUID returns 404."""
    unknown_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    start_str = now.isoformat()
    end_str = (now + timedelta(days=1)).isoformat()

    resp = client.get(f"/api/v1/cars/{unknown_id}/availability?start_time={start_str}&end_time={end_str}")
    assert resp.status_code == status.HTTP_404_NOT_FOUND


# ==============================================================================
# 4. Catalog Regression Tests: Distinct Records, Flexible Search & Pagination
# ==============================================================================

def test_list_cars_distinct_records_no_duplicates(client: TestClient, sample_cars: list[Car]):
    """Catalog endpoint returns distinct records with unique identifiers and no accidental duplicates."""
    resp = client.get(f"/api/v1/cars?location_city={TEST_CITY}")
    assert resp.status_code == status.HTTP_200_OK
    items = resp.json()["items"]
    ids = [item["id"] for item in items]
    assert len(ids) == len(set(ids)), "Accidental duplicate cars found in catalog response"


def test_list_cars_flexible_make_and_city_search(client: TestClient, sample_cars: list[Car]):
    """Case-insensitive and substring search correctly locates vehicles by make and city."""
    # Substring / partial search for make
    partial_make = TEST_MAKE_1[:5].lower()
    resp = client.get(f"/api/v1/cars?location_city={TEST_CITY}&make={partial_make}")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["total"] >= 1
    assert any(item["make"] == TEST_MAKE_1 for item in resp.json()["items"])

    # Substring / partial search for city
    partial_city = TEST_CITY[:6].lower()
    resp_city = client.get(f"/api/v1/cars?location_city={partial_city}")
    assert resp_city.status_code == status.HTTP_200_OK
    assert resp_city.json()["total"] >= 3


def test_list_cars_pagination_disjoint_pages(client: TestClient, sample_cars: list[Car]):
    """Pagination does not repeat records across successive pages."""
    resp_p1 = client.get(f"/api/v1/cars?location_city={TEST_CITY}&limit=2&offset=0")
    assert resp_p1.status_code == status.HTTP_200_OK
    p1_items = resp_p1.json()["items"]
    assert len(p1_items) == 2

    resp_p2 = client.get(f"/api/v1/cars?location_city={TEST_CITY}&limit=2&offset=2")
    assert resp_p2.status_code == status.HTTP_200_OK
    p2_items = resp_p2.json()["items"]
    assert len(p2_items) == 1

    p1_ids = {item["id"] for item in p1_items}
    p2_ids = {item["id"] for item in p2_items}
    assert p1_ids.isdisjoint(p2_ids), "Pagination repeated records across pages"


def test_list_cars_inactive_exclusion_integrity(client: TestClient, sample_cars: list[Car]):
    """Inactive cars are strictly excluded from catalog discovery and search results."""
    resp = client.get(f"/api/v1/cars?location_city={TEST_CITY}")
    assert resp.status_code == status.HTTP_200_OK
    items = resp.json()["items"]
    assert all("Inactive" not in item["make"] for item in items)
    assert all("Model Inactive" not in item["model"] for item in items)

