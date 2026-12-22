from concurrent.futures import ThreadPoolExecutor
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
from app.models.enums import BookingStatus
from app.models.pricing import PricingConfiguration
from app.models.trip import TripHandoff, TripReturn
from app.models.user import User
from app.services.car_service import CarService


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
def other_customer(db_session: Session) -> User:
    user = User(
        first_name="OtherCustomer",
        last_name="Test",
        email=f"other_cust_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_other",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def other_customer_headers(other_customer: User):
    token = create_access_token(user_id=other_customer.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def driver_headers(driver_user: User):
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def setup_pricing(db_session: Session, test_car: Car) -> PricingConfiguration:
    config = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("200.00"),
        daily_rate=Decimal("2000.00"),
        driver_hourly_rate=Decimal("100.00"),
        driver_daily_rate=Decimal("1000.00"),
        security_deposit=Decimal("1500.00"),
        platform_fee_percentage=Decimal("10.00"),
        is_active=True,
    )
    db_session.add(config)
    db_session.flush()
    return config


def create_test_trip_booking(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    status: str = "CONFIRMED",
    amount_due: Decimal = Decimal("0.00"),
    amount_paid: Decimal = Decimal("5000.00"),
    booking_type: str = "SELF_DRIVE",
    driver_user: User | None = None,
) -> Booking:
    now = datetime.now(timezone.utc)
    b = Booking(
        id=uuid.uuid4(),
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=driver_user.id if driver_user else None,
        owner_of_record_id=owner_user.id,
        cancellation_policy_id=None,
        booking_type=booking_type,
        status=status,
        start_time=now + timedelta(days=2),
        end_time=now + timedelta(days=4),
        pickup_location="Airport Hub",
        dropoff_location="Airport Hub",
        payment_stage="FULLY_PAID" if amount_due == Decimal("0.00") else "UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00") if booking_type == "SELF_DRIVE" else Decimal("1000.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("500.00"),
        customer_obligation_amount=amount_paid + amount_due,
        amount_collected_by_gocars=amount_paid,
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=amount_paid,
        amount_due=amount_due,
        amount_refunded=Decimal("0.00"),
        net_paid=amount_paid,
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00"),
    )
    db_session.add(b)
    db_session.flush()

    if status in ("CONFIRMED", "IN_PROGRESS") and test_car:
        handoff = TripHandoff(
            booking_id=b.id,
            car_id=test_car.id,
            start_odometer=Decimal("12000.00"),
            start_fuel_percentage=Decimal("95.00"),
            inspection_checklist={"lights": True, "brakes": True, "clean_interior": True},
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=customer_user.id if booking_type == "SELF_DRIVE" else (driver_user.id if driver_user else owner_user.id),
        )
        db_session.add(handoff)
        db_session.flush()

    return b


# ==============================================================================
# START TRIP TESTS
# ==============================================================================


def test_start_trip_confirmed_and_fully_paid_succeeds(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """CONFIRMED + fully paid (amount_due == 0) SELF_DRIVE booking successfully starts trip."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["id"] == str(booking.id)
    assert data["status"] == "IN_PROGRESS"
    assert Decimal(str(data["amount_due"])) == Decimal("0.00")

    # DB verification
    db_session.expire_all()
    reloaded = db_session.get(Booking, booking.id)
    assert reloaded.status == "IN_PROGRESS"


def test_start_trip_pending_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """Booking in PENDING status cannot be started."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="PENDING", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 400
    assert "must be confirmed" in res.text.lower()


def test_start_trip_awaiting_payment_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """Booking in AWAITING_PAYMENT status cannot be started."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="AWAITING_PAYMENT", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 400
    assert "must be confirmed" in res.text.lower()


def test_start_trip_amount_due_positive_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """CONFIRMED booking with outstanding amount_due > 0 cannot be started."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("1500.00"), amount_paid=Decimal("3500.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 400
    assert "outstanding" in res.text.lower() or "payment is required" in res.text.lower()


def test_start_trip_cancelled_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """CANCELLED booking cannot be started."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CANCELLED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 400
    assert "cancelled" in res.text.lower()


def test_start_trip_completed_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """COMPLETED booking cannot be restarted."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="COMPLETED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 400
    assert "already completed" in res.text.lower()


def test_start_trip_unauthenticated_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    """Unauthenticated request is rejected with 401."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start")
    assert res.status_code == 401


def test_start_trip_other_customer_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    other_customer_headers: dict,
):
    """Customer B cannot start Customer A's trip (403 Forbidden)."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=other_customer_headers)
    assert res.status_code == 403
    assert "not the customer" in res.text.lower() or "forbidden" in res.text.lower()


def test_start_trip_with_driver_unassigned_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """Customer cannot start a WITH_DRIVER trip (requires assigned driver partner)."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("0.00"),
        booking_type="WITH_DRIVER", driver_user=None
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/start", headers=customer_headers)
    assert res.status_code == 403
    assert "assigned driver" in res.text.lower()


# ==============================================================================
# COMPLETE TRIP TESTS
# ==============================================================================


def test_complete_trip_in_progress_succeeds(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """IN_PROGRESS booking can be completed by the booking customer after return inspection."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="IN_PROGRESS", amount_due=Decimal("0.00")
    )
    trip_return = TripReturn(
        booking_id=booking.id,
        car_id=test_car.id,
        end_odometer=Decimal("10100.00"),
        end_fuel_percentage=Decimal("85.00"),
        return_condition="GOOD",
        new_damage_charge=Decimal("0.00"),
        claimed_damage_charge=Decimal("0.00"),
        damage_review_status="NONE",
        total_distance_km=Decimal("100.00"),
        excess_distance_km=Decimal("0.00"),
        excess_mileage_charge=Decimal("0.00"),
        late_return_hours=Decimal("0.00"),
        late_return_charge=Decimal("0.00"),
        photos=[],
        customer_acknowledged=True,
        responsible_user_id=customer_user.id,
        returned_at=datetime.now(timezone.utc),
    )
    db_session.add(trip_return)
    db_session.flush()

    res = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=customer_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["status"] == "COMPLETED"

    db_session.expire_all()
    reloaded = db_session.get(Booking, booking.id)
    assert reloaded.status == "COMPLETED"


def test_complete_trip_confirmed_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """CONFIRMED booking cannot jump directly to COMPLETED."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=customer_headers)
    assert res.status_code == 400
    assert "must be in_progress" in res.text.lower() or "not been started" in res.text.lower()


def test_complete_trip_pending_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """PENDING booking cannot be completed."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="PENDING", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=customer_headers)
    assert res.status_code == 400
    assert "must be in_progress" in res.text.lower()


def test_complete_trip_cancelled_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """CANCELLED booking cannot be completed."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CANCELLED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=customer_headers)
    assert res.status_code == 400
    assert "cancelled" in res.text.lower()


def test_complete_trip_already_completed_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_headers: dict,
):
    """COMPLETED booking cannot be completed again."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="COMPLETED", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=customer_headers)
    assert res.status_code == 400
    assert "already completed" in res.text.lower()


def test_complete_trip_other_customer_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    other_customer_headers: dict,
):
    """Customer B cannot complete Customer A's in-progress trip."""
    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="IN_PROGRESS", amount_due=Decimal("0.00")
    )

    res = api_client.post(f"/api/v1/trips/{booking.id}/complete", headers=other_customer_headers)
    assert res.status_code == 403


# ==============================================================================
# CONCURRENCY AND CAR AVAILABILITY
# ==============================================================================


def test_concurrent_start_trip_serialized():
    """Two concurrent start requests safely serialize under row locks: exactly 1 succeeds (200) and 1 fails (400)."""
    with SessionLocal() as session:
        owner = User(
            first_name="ConcOwner",
            last_name="Test",
            email=f"conc_own_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CAR_OWNER",
            is_active=True,
        )
        session.add(owner)
        session.flush()

        car = Car(
            owner_id=owner.id,
            make="Toyota",
            model="Camry",
            year=2024,
            license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="Black",
            seating_capacity=5,
            fuel_type="PETROL",
            transmission="AUTOMATIC",
            location_city="Hyderabad",
            is_active=True,
            is_available=True,
        )
        session.add(car)
        session.flush()

        cust = User(
            first_name="ConcCust",
            last_name="Test",
            email=f"conc_c_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CUSTOMER",
            is_active=True,
        )
        session.add(cust)
        session.flush()

        b = Booking(
            id=uuid.uuid4(),
            customer_id=cust.id,
            car_id=car.id,
            driver_id=None,
            owner_of_record_id=owner.id,
            booking_type="SELF_DRIVE",
            status="CONFIRMED",
            start_time=datetime.now(timezone.utc) + timedelta(days=5),
            end_time=datetime.now(timezone.utc) + timedelta(days=7),
            pickup_location="Hub",
            dropoff_location="Hub",
            payment_stage="FULLY_PAID",
            payment_option="FULL_100",
            base_rental_amount=Decimal("3000.00"),
            driver_charge=Decimal("0.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("300.00"),
            security_deposit_amount=Decimal("500.00"),
            customer_obligation_amount=Decimal("3800.00"),
            amount_collected_by_gocars=Decimal("3800.00"),
            amount_collected_by_driver=Decimal("0.00"),
            amount_paid=Decimal("3800.00"),
            amount_due=Decimal("0.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("3800.00"),
            cancellation_fee=Decimal("0.00"),
            refund_amount=Decimal("0.00"),
        )
        session.add(b)
        handoff = TripHandoff(
            booking_id=b.id,
            car_id=car.id,
            start_odometer=Decimal("10000.00"),
            start_fuel_percentage=Decimal("90.00"),
            inspection_checklist={"lights": True, "brakes": True},
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=cust.id,
        )
        session.add(handoff)
        trip_return = TripReturn(
            booking_id=b.id,
            car_id=car.id,
            end_odometer=Decimal("10120.00"),
            end_fuel_percentage=Decimal("85.00"),
            return_condition="GOOD",
            new_damage_charge=Decimal("0.00"),
            claimed_damage_charge=Decimal("0.00"),
            damage_review_status="NONE",
            total_distance_km=Decimal("120.00"),
            excess_distance_km=Decimal("0.00"),
            excess_mileage_charge=Decimal("0.00"),
            late_return_hours=Decimal("0.00"),
            late_return_charge=Decimal("0.00"),
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=cust.id,
            returned_at=datetime.now(timezone.utc),
        )
        session.add(trip_return)
        session.commit()
        booking_id = b.id
        car_id = car.id
        owner_id = owner.id
        cust_id = cust.id
        token = create_access_token(user_id=cust.id, role="CUSTOMER")
        headers = {"Authorization": f"Bearer {token}"}

    app.dependency_overrides.clear()

    def execute_start():
        client = TestClient(app, raise_server_exceptions=False)
        return client.post(f"/api/v1/trips/{booking_id}/start", headers=headers)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(execute_start)
            f2 = executor.submit(execute_start)
            r1, r2 = f1.result(), f2.result()

        statuses = [r1.status_code, r2.status_code]
        assert 200 in statuses, f"Expected one 200, got: {statuses}"
        assert 400 in statuses, f"Expected loser to get 400, got: {statuses}"
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_concurrent_complete_trip_serialized():
    """Two concurrent complete requests safely serialize under row locks: exactly 1 succeeds (200) and 1 fails (400)."""
    with SessionLocal() as session:
        owner = User(
            first_name="ConcOwner2",
            last_name="Test",
            email=f"conc_own2_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CAR_OWNER",
            is_active=True,
        )
        session.add(owner)
        session.flush()

        car = Car(
            owner_id=owner.id,
            make="Toyota",
            model="Fortuner",
            year=2024,
            license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
            vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
            color="White",
            seating_capacity=7,
            fuel_type="DIESEL",
            transmission="AUTOMATIC",
            location_city="Hyderabad",
            is_active=True,
            is_available=True,
        )
        session.add(car)
        session.flush()

        cust = User(
            first_name="ConcCust2",
            last_name="Test",
            email=f"conc_c2_{uuid.uuid4().hex[:8]}@example.com",
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pw",
            role="CUSTOMER",
            is_active=True,
        )
        session.add(cust)
        session.flush()

        b = Booking(
            id=uuid.uuid4(),
            customer_id=cust.id,
            car_id=car.id,
            driver_id=None,
            owner_of_record_id=owner.id,
            booking_type="SELF_DRIVE",
            status="IN_PROGRESS",
            start_time=datetime.now(timezone.utc) + timedelta(days=5),
            end_time=datetime.now(timezone.utc) + timedelta(days=7),
            pickup_location="Hub",
            dropoff_location="Hub",
            payment_stage="FULLY_PAID",
            payment_option="FULL_100",
            base_rental_amount=Decimal("3000.00"),
            driver_charge=Decimal("0.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("300.00"),
            security_deposit_amount=Decimal("500.00"),
            customer_obligation_amount=Decimal("3800.00"),
            amount_collected_by_gocars=Decimal("3800.00"),
            amount_collected_by_driver=Decimal("0.00"),
            amount_paid=Decimal("3800.00"),
            amount_due=Decimal("0.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("3800.00"),
            cancellation_fee=Decimal("0.00"),
            refund_amount=Decimal("0.00"),
        )
        session.add(b)
        handoff = TripHandoff(
            booking_id=b.id,
            car_id=car.id,
            start_odometer=Decimal("10000.00"),
            start_fuel_percentage=Decimal("90.00"),
            inspection_checklist={"lights": True, "brakes": True},
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=cust.id,
        )
        session.add(handoff)
        trip_return = TripReturn(
            booking_id=b.id,
            car_id=car.id,
            end_odometer=Decimal("10120.00"),
            end_fuel_percentage=Decimal("85.00"),
            return_condition="GOOD",
            new_damage_charge=Decimal("0.00"),
            claimed_damage_charge=Decimal("0.00"),
            damage_review_status="NONE",
            total_distance_km=Decimal("120.00"),
            excess_distance_km=Decimal("0.00"),
            excess_mileage_charge=Decimal("0.00"),
            late_return_hours=Decimal("0.00"),
            late_return_charge=Decimal("0.00"),
            photos=[],
            customer_acknowledged=True,
            responsible_user_id=cust.id,
            returned_at=datetime.now(timezone.utc),
        )
        session.add(trip_return)
        session.commit()
        booking_id = b.id
        car_id = car.id
        owner_id = owner.id
        cust_id = cust.id
        token = create_access_token(user_id=cust.id, role="CUSTOMER")
        headers = {"Authorization": f"Bearer {token}"}

    app.dependency_overrides.clear()

    def execute_complete():
        client = TestClient(app, raise_server_exceptions=False)
        return client.post(f"/api/v1/trips/{booking_id}/complete", headers=headers)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(execute_complete)
            f2 = executor.submit(execute_complete)
            r1, r2 = f1.result(), f2.result()

        statuses = [r1.status_code, r2.status_code]
        assert 200 in statuses, f"Expected one 200, got: {statuses}"
        assert 400 in statuses, f"Expected loser to get 400, got: {statuses}"
    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_car_availability_blocks_in_progress_and_frees_completed(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    """
    Verify car availability check:
    - CONFIRMED -> blocks overlapping interval
    - IN_PROGRESS -> blocks overlapping interval
    - COMPLETED -> releases interval (available == True)
    """
    car_service = CarService(db_session)
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=30)
    end = start + timedelta(days=2)

    booking = create_test_trip_booking(
        db_session, customer_user, owner_user, test_car,
        status="CONFIRMED", amount_due=Decimal("0.00")
    )
    booking.start_time = start
    booking.end_time = end
    db_session.flush()

    # 1. While CONFIRMED: not available
    chk1 = car_service.check_availability(test_car.id, start, end)
    assert chk1.is_available is False

    # 2. While IN_PROGRESS: still not available
    booking.status = "IN_PROGRESS"
    db_session.flush()
    chk2 = car_service.check_availability(test_car.id, start, end)
    assert chk2.is_available is False

    # 3. Once COMPLETED: available again
    booking.status = "COMPLETED"
    db_session.flush()
    chk3 = car_service.check_availability(test_car.id, start, end)
    assert chk3.is_available is True
