from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.user import User


@pytest.fixture
def db_session():
    """Provide a transactional database session rolled back after each test."""
    session: Session = SessionLocal()
    trans = session.begin_nested()
    yield session
    trans.rollback()
    session.close()


@pytest.fixture
def customer_user(db_session: Session) -> User:
    user = User(
        first_name="Customer",
        last_name="Test",
        email=f"customer_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def owner_user(db_session: Session) -> User:
    user = User(
        first_name="Owner",
        last_name="Test",
        email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="CAR_OWNER",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def driver_user(db_session: Session) -> User:
    user = User(
        first_name="Driver",
        last_name="Test",
        email=f"driver_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="DRIVER",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()

    driver_profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL_{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        experience_years=5,
        rating=Decimal("4.80"),
        is_available=True,
        is_verified=True
    )
    db_session.add(driver_profile)
    db_session.flush()
    return user


@pytest.fixture
def test_car(db_session: Session, owner_user: User) -> Car:
    car = Car(
        owner_id=owner_user.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        rc_number=f"RC{uuid.uuid4().hex[:8].upper()}",
        rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        insurance_policy_number=f"INS{uuid.uuid4().hex[:8].upper()}",
        insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        is_active=True,
        is_available=True
    )
    db_session.add(car)
    db_session.flush()
    return car


@pytest.fixture
def test_booking(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car
) -> Booking:
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=driver_user.id,
        owner_of_record_id=owner_user.id,
        booking_type="WITH_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=3),
        pickup_location="Airport Terminal 1",
        dropoff_location="Hitec City",
        payment_stage="UNPAID",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("1500.00"),
        promotional_discount=Decimal("500.00"),
        platform_fee=Decimal("1000.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("8000.00"),  # 4000+1500-500+1000+2000
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("8000.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00")
    )
    db_session.add(booking)
    db_session.flush()
    return booking
