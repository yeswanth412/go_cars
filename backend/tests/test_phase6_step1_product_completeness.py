from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import PaymentValidationError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import PaymentGateway, PaymentStage, PaymentStatus, RecipientType
from app.models.user import User
from app.repositories.booking_repo import BookingRepository
from app.schemas.financial import PaymentInitiateRequest
from app.services.financial_calculator import FinancialCalculator
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService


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


# ==============================================================================
# 1. SELF_DRIVE Lifecycle & Database Constraint Boundary
# ==============================================================================

def test_01_self_drive_lifecycle_contract_and_driver_exclusion(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """
    Verify SELF_DRIVE bookings strictly prohibit driver assignment and driver charges
    via database constraint chk_bookings_self_drive_driver.
    """
    # 1. Valid SELF_DRIVE booking
    self_drive_booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=5),
        end_time=datetime.now(timezone.utc) + timedelta(days=7),
        pickup_location="Indira Nagar",
        dropoff_location="Indira Nagar",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("5500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("5500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(self_drive_booking)
    db_session.flush()
    assert self_drive_booking.id is not None

    # 2. Attempting to assign a driver to SELF_DRIVE violates constraint
    sp1 = db_session.begin_nested()
    invalid_driver_booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=driver_user.id,  # Invalid for SELF_DRIVE
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=10),
        end_time=datetime.now(timezone.utc) + timedelta(days=12),
        pickup_location="Indira Nagar",
        dropoff_location="Indira Nagar",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        customer_obligation_amount=Decimal("3000.00"),
        amount_due=Decimal("3000.00"),
    )
    db_session.add(invalid_driver_booking)
    with pytest.raises(IntegrityError) as exc:
        db_session.flush()
    assert "chk_bookings_self_drive_driver" in str(exc.value)
    sp1.rollback()

    # 3. Attempting to add driver_charge to SELF_DRIVE violates constraint
    sp2 = db_session.begin_nested()
    invalid_charge_booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=10),
        end_time=datetime.now(timezone.utc) + timedelta(days=12),
        pickup_location="Indira Nagar",
        dropoff_location="Indira Nagar",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("500.00"),  # Invalid for SELF_DRIVE
        customer_obligation_amount=Decimal("3500.00"),
        amount_due=Decimal("3500.00"),
    )
    db_session.add(invalid_charge_booking)
    with pytest.raises(IntegrityError) as exc:
        db_session.flush()
    assert "chk_bookings_self_drive_driver" in str(exc.value)
    sp2.rollback()


# ==============================================================================
# 2. Car Availability Overlap Detection & Terminal State Non-Interference
# ==============================================================================

def test_02_car_availability_overlap_detection_logic(
    db_session: Session, customer_user: User, owner_user: User, test_car: Car
):
    """
    Verify temporal overlap detection on car bookings:
    - Active bookings (CONFIRMED, IN_PROGRESS, PENDING) conflict with overlapping windows.
    - Terminal bookings (CANCELLED, COMPLETED) do NOT conflict or block availability.
    """
    now = datetime.now(timezone.utc)
    t_start = now + timedelta(days=2)
    t_end = now + timedelta(days=5)

    # Active booking on car
    booking1 = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=t_start,
        end_time=t_end,
        pickup_location="Loc A",
        dropoff_location="Loc A",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("1000.00"),
        amount_due=Decimal("1000.00"),
    )
    db_session.add(booking1)
    db_session.flush()

    # Query helper for car overlap detection:
    # Overlap condition: (existing.start < req.end) AND (existing.end > req.start)
    def check_car_overlap(car_id: uuid.UUID, start: datetime, end: datetime) -> list[Booking]:
        non_terminal_statuses = ("PENDING", "CONFIRMED", "AWAITING_PAYMENT", "IN_PROGRESS")
        return (
            db_session.query(Booking)
            .filter(
                Booking.car_id == car_id,
                Booking.status.in_(non_terminal_statuses),
                Booking.start_time < end,
                Booking.end_time > start,
            )
            .all()
        )

    # Case 1: Identical interval -> conflict
    conflicts = check_car_overlap(test_car.id, t_start, t_end)
    assert len(conflicts) == 1
    assert conflicts[0].id == booking1.id

    # Case 2: Partial overlap (starts during booking1) -> conflict
    conflicts = check_car_overlap(test_car.id, t_start + timedelta(days=1), t_end + timedelta(days=1))
    assert len(conflicts) == 1

    # Case 3: Completely disjoint (after booking1 ends) -> no conflict
    conflicts = check_car_overlap(test_car.id, t_end + timedelta(hours=1), t_end + timedelta(days=2))
    assert len(conflicts) == 0

    # Case 4: Terminal status: CANCELLED does not block
    booking1.status = "CANCELLED"
    db_session.flush()
    conflicts = check_car_overlap(test_car.id, t_start, t_end)
    assert len(conflicts) == 0


def test_03_car_double_booking_concurrency_vulnerability_audit(
    db_session: Session, customer_user: User, owner_user: User, test_car: Car
):
    """
    Audit finding: The authoritative schema does NOT contain a PostgreSQL EXCLUDE constraint
    on (car_id, tstzrange(start_time, end_time)).
    Therefore, concurrent booking creation requires explicit row locking (e.g. SELECT FOR UPDATE on Car)
    in the application layer to prevent conflicting simultaneous inserts.
    """
    now = datetime.now(timezone.utc)
    t1 = now + timedelta(days=10)
    t2 = now + timedelta(days=12)

    # Insert booking A
    b1 = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=t1,
        end_time=t2,
        pickup_location="Loc A",
        dropoff_location="Loc A",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("1000.00"),
        amount_due=Decimal("1000.00"),
    )
    db_session.add(b1)
    db_session.flush()

    # Raw database allows second overlapping insert without app-level lock
    # This proves the vulnerability: DB does not have GiST exclusion constraint.
    b2 = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=t1,
        end_time=t2,
        pickup_location="Loc B",
        dropoff_location="Loc B",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("1000.00"),
        amount_due=Decimal("1000.00"),
    )
    db_session.add(b2)
    db_session.flush()  # Flushes successfully because no DB-level exclusion constraint exists
    assert b1.id != b2.id
    assert b1.car_id == b2.car_id


# ==============================================================================
# 3. WITH_DRIVER Lifecycle & Driver Availability Boundaries
# ==============================================================================

def test_04_driver_eligibility_and_verification_boundary(
    db_session: Session, driver_user: User
):
    """
    Verify driver eligibility rules:
    - Must possess DriverProfile
    - DriverProfile must have is_verified=True
    - DriverProfile must have is_available=True
    - License expiry date must be in future
    """
    profile = db_session.query(DriverProfile).filter(DriverProfile.user_id == driver_user.id).first()
    assert profile is not None
    assert profile.is_verified is True
    assert profile.is_available is True
    assert profile.license_expiry_date > date.today()

    def is_driver_eligible(user_id: int) -> bool:
        dp = db_session.query(DriverProfile).filter(DriverProfile.user_id == user_id).first()
        if not dp:
            return False
        return dp.is_verified and dp.is_available and dp.license_expiry_date > date.today()

    assert is_driver_eligible(driver_user.id) is True

    # Inactive/unverified driver is not eligible
    profile.is_verified = False
    db_session.flush()
    assert is_driver_eligible(driver_user.id) is False

    profile.is_verified = True
    profile.is_available = False
    db_session.flush()
    assert is_driver_eligible(driver_user.id) is False

    profile.is_available = True
    profile.license_expiry_date = date.today() - timedelta(days=1)
    db_session.flush()
    assert is_driver_eligible(driver_user.id) is False


def test_05_driver_concurrent_trip_overlap_boundary(
    db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car
):
    """
    Verify driver overlap detection:
    A driver cannot simultaneously operate two overlapping non-terminal bookings.
    """
    now = datetime.now(timezone.utc)
    t_start = now + timedelta(days=1)
    t_end = now + timedelta(days=3)

    b1 = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=driver_user.id,
        owner_of_record_id=owner_user.id,
        booking_type="WITH_DRIVER",
        status="CONFIRMED",
        start_time=t_start,
        end_time=t_end,
        pickup_location="Station",
        dropoff_location="Hotel",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("1000.00"),
        customer_obligation_amount=Decimal("3000.00"),
        amount_due=Decimal("3000.00"),
    )
    db_session.add(b1)
    db_session.flush()

    def check_driver_overlap(driver_id: int, start: datetime, end: datetime) -> list[Booking]:
        return (
            db_session.query(Booking)
            .filter(
                Booking.driver_id == driver_id,
                Booking.status.in_(("PENDING", "CONFIRMED", "AWAITING_PAYMENT", "IN_PROGRESS")),
                Booking.start_time < end,
                Booking.end_time > start,
            )
            .all()
        )

    conflicts = check_driver_overlap(driver_user.id, t_start + timedelta(hours=6), t_end)
    assert len(conflicts) == 1
    assert conflicts[0].id == b1.id


# ==============================================================================
# 4. Pricing & Anti-Tampering Boundaries
# ==============================================================================

def test_06_pricing_derivation_and_anti_tampering(
    db_session: Session, test_booking: Booking, customer_user: User
):
    """
    Verify server-side pricing derivation invariants:
    - Customer obligation is strictly derived from base + driver - promo + fee + deposit.
    - Payment initiation derives exact payment amount on server; client cannot inject amount.
    """
    obligation = FinancialCalculator.calculate_customer_obligation(
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("1500.00"),
        promotional_discount=Decimal("500.00"),
        platform_fee=Decimal("1000.00"),
        security_deposit_amount=Decimal("2000.00"),
    )
    assert obligation == Decimal("8000.00")

    # PaymentInitiateRequest schema strictly forbids client-supplied amount
    req_dict = {
        "booking_id": str(test_booking.id),
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": "idemp_test_amt",
        "amount": "1.00",  # Tampered client field
    }
    with pytest.raises(Exception):
        PaymentInitiateRequest.model_validate(req_dict)

    # Service derives exact amount authoritative server-side
    payment_svc = PaymentService(db_session)
    payment = payment_svc.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key="idemp_amt_server_side",
    )
    assert payment.amount == Decimal("8000.00")  # Exact full obligation, NOT tampered


# ==============================================================================
# 5. Trip State Machine & Payment Gate
# ==============================================================================

def test_07_payment_gate_enforcement_on_trip_start(
    db_session: Session, test_booking: Booking
):
    """
    Verify payment gate:
    A booking CANNOT transition to IN_PROGRESS while amount_due > 0.00.
    """
    assert test_booking.amount_due == Decimal("8000.00")
    with pytest.raises(ValueError) as exc:
        test_booking.status = "IN_PROGRESS"
    assert "cannot transition to IN_PROGRESS while amount_due (8000.00) > 0.00" in str(exc.value)

    # When amount_due is fully paid, transition is allowed
    test_booking.amount_paid = Decimal("8000.00")
    test_booking.amount_due = Decimal("0.00")
    test_booking.status = "IN_PROGRESS"
    db_session.flush()
    assert test_booking.status == "IN_PROGRESS"


def test_08_trip_state_machine_invalid_transitions(
    db_session: Session, customer_user: User, owner_user: User, test_car: Car
):
    """
    Verify strict state machine rules:
    - PENDING cannot transition to IN_PROGRESS directly
    - CONFIRMED cannot transition to COMPLETED without IN_PROGRESS
    - COMPLETED cannot restart or cancel
    - CANCELLED cannot restart
    - IN_PROGRESS cannot cancel (mid-trip cancellation unsupported)
    """
    b = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="PENDING",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Loc A",
        dropoff_location="Loc A",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("1000.00"),
        amount_paid=Decimal("1000.00"),
        amount_due=Decimal("0.00"),
    )
    db_session.add(b)
    db_session.flush()

    # PENDING -> IN_PROGRESS rejected
    with pytest.raises(ValueError):
        b.status = "IN_PROGRESS"

    # CONFIRMED -> COMPLETED rejected
    b.status = "CONFIRMED"
    db_session.flush()
    with pytest.raises(ValueError):
        b.status = "COMPLETED"

    # CONFIRMED -> IN_PROGRESS -> COMPLETED valid
    b.status = "IN_PROGRESS"
    db_session.flush()

    # IN_PROGRESS -> CANCELLED rejected
    with pytest.raises(ValueError) as exc:
        b.status = "CANCELLED"
    assert "Mid-trip cancellation is not supported" in str(exc.value)

    # Complete trip
    b.status = "COMPLETED"
    db_session.flush()

    # COMPLETED is terminal
    with pytest.raises(ValueError):
        b.status = "IN_PROGRESS"
    with pytest.raises(ValueError):
        b.status = "CANCELLED"


# ==============================================================================
# 6. Authorization & Role Boundaries
# ==============================================================================

def test_09_customer_authorization_boundary_on_payments_and_refunds(
    client: TestClient, db_session: Session, test_booking: Booking
):
    """
    Verify customer authorization boundaries:
    Customer B cannot initiate or confirm payment, or issue refund for Customer A's booking.
    """
    other_customer = User(
        first_name="Other",
        last_name="Customer",
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pwd",
        is_active=True,
    )
    db_session.add(other_customer)
    db_session.flush()

    token_b = create_access_token(user_id=other_customer.id, role="CUSTOMER")

    # Payment initiation rejected
    resp = client.post(
        "/api/v1/payments/initiate",
        headers={"Authorization": f"Bearer {token_b}"},
        json={
            "booking_id": str(test_booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "idempotency_key": "idemp_b_intruder",
        },
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "not the customer" in resp.json()["message"]

    # Refund rejected
    resp_ref = client.post(
        "/api/v1/refunds",
        headers={"Authorization": f"Bearer {token_b}"},
        json={
            "booking_id": str(test_booking.id),
            "amount": "100.00",
            "reason": "Intruder refund",
            "idempotency_key": "idemp_ref_intruder",
        },
    )
    assert resp_ref.status_code == status.HTTP_403_FORBIDDEN


def test_10_driver_authorization_boundary_on_collections(
    client: TestClient, db_session: Session, test_booking: Booking, customer_user: User
):
    """
    Verify driver collection boundaries:
    - Customer cannot call driver-collect (403 RequireRole)
    - Unassigned Driver cannot collect for another driver's booking (403 require_booking_driver)
    """
    token_cust = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    resp_cust = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token_cust}"},
        json={
            "booking_id": str(test_booking.id),
            "idempotency_key": "idemp_driver_cust",
        },
    )
    assert resp_cust.status_code == status.HTTP_403_FORBIDDEN

    # Another driver cannot collect
    other_driver = User(
        first_name="Driver2",
        last_name="Test",
        email=f"driver2_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pwd",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(other_driver)
    db_session.flush()

    token_d2 = create_access_token(user_id=other_driver.id, role="DRIVER")
    resp_d2 = client.post(
        "/api/v1/payments/driver-collect",
        headers={"Authorization": f"Bearer {token_d2}"},
        json={
            "booking_id": str(test_booking.id),
            "idempotency_key": "idemp_d2_intruder",
        },
    )
    assert resp_d2.status_code == status.HTTP_403_FORBIDDEN
    assert "not the assigned driver" in resp_d2.json()["message"]


def test_11_partner_route_authorization_boundary(
    client: TestClient, customer_user: User
):
    """
    Verify partner endpoints reject non-partner (CUSTOMER) users.
    """
    token_cust = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    resp_bal = client.get(
        "/api/v1/partners/me/balance",
        headers={"Authorization": f"Bearer {token_cust}"},
    )
    assert resp_bal.status_code == status.HTTP_403_FORBIDDEN
    assert "registered partner role required" in resp_bal.json()["message"]

    resp_settle = client.get(
        "/api/v1/partners/me/settlements",
        headers={"Authorization": f"Bearer {token_cust}"},
    )
    assert resp_settle.status_code == status.HTTP_403_FORBIDDEN
