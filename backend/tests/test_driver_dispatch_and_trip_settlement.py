"""
GoCars Task 2 Test Suite:
Driver Allocation, Dispatch Queue, Trip Handoff, Telemetry, Return & Post-Trip Settlement
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking, BookingStatusHistory
from app.models.car import Car
from app.models.dispatch import DispatchOffer
from app.models.driver import DriverProfile
from app.models.enums import (
    BookingStatus,
    BookingType,
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentOption,
    PaymentStage,
    PayoutEffect,
)
from app.models.ledger import FinancialTransaction
from app.models.pricing import PricingConfiguration
from app.models.settlement import SettlementAdjustment
from app.models.trip import TripHandoff, TripReturn, TripTelemetry
from app.models.user import User
from app.schemas.dispatch import (
    AdminDispatchCreateRequest,
    AdminDriverAssignRequest,
    AdminDriverReassignRequest,
)
from app.schemas.trip import (
    TripHandoffCreateRequest,
    TripReturnCreateRequest,
    TripTelemetryCreateRequest,
)
from app.services.dispatch_service import DispatchService
from app.services.driver_service import DriverService
from app.services.operational_runner import OperationalSweepService
from app.services.payment_service import PaymentService
from app.services.trip_service import TripService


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
def customer_token(customer_user: User) -> str:
    return create_access_token(user_id=customer_user.id, role="CUSTOMER")


@pytest.fixture
def owner_token(owner_user: User) -> str:
    return create_access_token(user_id=owner_user.id, role="CAR_OWNER")


@pytest.fixture
def admin_user(db_session: Session) -> User:
    user = User(
        first_name="Admin",
        last_name="Test",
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
def admin_token(admin_user: User) -> str:
    return create_access_token(user_id=admin_user.id, role="ADMIN")


@pytest.fixture
def driver_token(driver_user: User) -> str:
    return create_access_token(user_id=driver_user.id, role="DRIVER")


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
def second_driver_token(second_driver_user: User) -> str:
    return create_access_token(user_id=second_driver_user.id, role="DRIVER")


def create_paid_booking(
    db_session: Session,
    customer: User,
    owner: User,
    car: Car | None,
    booking_type: str = "SELF_DRIVE",
    driver: User | None = None,
    deposit: Decimal = Decimal("500.00"),
    start_offset_days: int = 2,
    duration_days: int = 2,
) -> Booking:
    now = datetime.now(timezone.utc)
    base_rental = Decimal("4000.00") if booking_type != "DRIVER_ONLY" else Decimal("0.00")
    drv_charge = Decimal("1000.00") if booking_type != "SELF_DRIVE" else Decimal("0.00")
    total_amount = base_rental + drv_charge + deposit

    b = Booking(
        id=uuid.uuid4(),
        customer_id=customer.id,
        car_id=car.id if car and booking_type != "DRIVER_ONLY" else None,
        driver_id=driver.id if driver else None,
        owner_of_record_id=owner.id if car and booking_type != "DRIVER_ONLY" else None,
        booking_type=booking_type,
        status="CONFIRMED",
        start_time=now + timedelta(days=start_offset_days),
        end_time=now + timedelta(days=start_offset_days + duration_days),
        pickup_location="Hub A",
        dropoff_location="Hub B",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=base_rental,
        driver_charge=drv_charge,
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=deposit,
        customer_obligation_amount=total_amount,
        amount_collected_by_gocars=total_amount,
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=total_amount,
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=total_amount,
    )
    db_session.add(b)
    db_session.flush()
    return b


# ==============================================================================
# 1. Driver Availability & Allocation Tests
# ==============================================================================

def test_driver_availability_toggle_and_eligibility(
    client: TestClient,
    driver_user: User,
    driver_token: str,
    db_session: Session,
):
    """Driver can toggle availability status; unverified/expired drivers fail eligibility."""
    # Toggle to False
    res = client.patch(
        "/api/v1/drivers/me/availability",
        headers={"Authorization": f"Bearer {driver_token}"},
        json={"is_available": False},
    )
    assert res.status_code == 200
    assert res.json()["is_available"] is False

    # Check eligibility is False
    profile = db_session.execute(
        select(DriverProfile).where(DriverProfile.user_id == driver_user.id)
    ).scalar_one_or_none()
    is_ok, reason = DriverService.check_eligibility(profile)
    assert is_ok is False
    assert "unavailable" in reason.lower()

    # Toggle back to True
    res2 = client.patch(
        "/api/v1/drivers/me/availability",
        headers={"Authorization": f"Bearer {driver_token}"},
        json={"is_available": True},
    )
    assert res2.status_code == 200
    assert res2.json()["is_available"] is True


def test_driver_schedule_overlap_validation(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
):
    """Driver cannot claim or be assigned to two overlapping bookings."""
    # Create booking 1 for driver
    b1 = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="WITH_DRIVER", driver=driver_user,
        start_offset_days=3, duration_days=2,
    )

    # Create booking 2 awaiting driver with overlapping interval
    b2 = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="WITH_DRIVER", driver=None,
        start_offset_days=4, duration_days=2,
    )

    # Attempt to claim b2 -> Conflict
    driver_svc = DriverService(db_session)
    with pytest.raises(HTTPException) as exc:
        driver_svc.claim_booking(driver_id=driver_user.id, booking_id=b2.id)
    assert exc.value.status_code == 409
    assert "conflicting" in exc.value.detail.lower()


# ==============================================================================
# 2. Driver Dispatch Queue & Offer Workflow
# ==============================================================================

def test_admin_broadcast_dispatch_offers_and_driver_discovery(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
    admin_token: str,
    driver_token: str,
):
    """Admin broadcasts dispatch offers; eligible driver sees them in their offer feed."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="WITH_DRIVER", driver=None,
    )

    # Admin dispatches offers
    res_dispatch = client.post(
        f"/api/v1/admin/bookings/{booking.id}/dispatch",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"timeout_minutes": 30},
    )
    assert res_dispatch.status_code == 201
    offers = res_dispatch.json()
    assert len(offers) >= 1
    assert any(o["driver_id"] == driver_user.id for o in offers)

    # Driver views offers
    res_offers = client.get(
        "/api/v1/drivers/offers",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert res_offers.status_code == 200
    driver_feed = res_offers.json()
    matching_offer = next((o for o in driver_feed if o["booking_id"] == str(booking.id)), None)
    assert matching_offer is not None
    assert matching_offer["status"] == "OFFERED"
    assert matching_offer["booking_type"] == "WITH_DRIVER"


def test_driver_accept_offer_atomically_assigns_and_cancels_other_offers(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    second_driver_user: User,
    test_car: Car,
    admin_token: str,
    driver_token: str,
    second_driver_token: str,
):
    """Driver acceptance assigns booking and cancels other drivers' pending offers."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="WITH_DRIVER", driver=None,
    )

    # Dispatch to both drivers
    dispatch_svc = DispatchService(db_session)
    offers = dispatch_svc.create_dispatch_offers(
        booking_id=booking.id,
        driver_ids=[driver_user.id, second_driver_user.id],
    )
    assert len(offers) == 2

    driver1_offer = next(o for o in offers if o.driver_id == driver_user.id)
    driver2_offer = next(o for o in offers if o.driver_id == second_driver_user.id)

    # Driver 1 accepts
    res_accept = client.post(
        f"/api/v1/drivers/offers/{driver1_offer.id}/accept",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert res_accept.status_code == 200
    assert res_accept.json()["driver_id"] == driver_user.id

    # Check driver 2's offer was cancelled
    db_session.expire_all()
    reloaded_d2_offer = db_session.get(DispatchOffer, driver2_offer.id)
    assert reloaded_d2_offer.status == "CANCELLED"

    # Driver 2 attempting to accept now gets 409 Conflict
    res_d2_accept = client.post(
        f"/api/v1/drivers/offers/{driver2_offer.id}/accept",
        headers={"Authorization": f"Bearer {second_driver_token}"},
    )
    assert res_d2_accept.status_code in (400, 409)


def test_driver_reject_offer(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
    driver_token: str,
):
    """Driver can explicitly reject an offer."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="DRIVER_ONLY", driver=None,
    )
    dispatch_svc = DispatchService(db_session)
    offers = dispatch_svc.create_dispatch_offers(booking_id=booking.id, driver_ids=[driver_user.id])
    offer = offers[0]

    res_reject = client.post(
        f"/api/v1/drivers/offers/{offer.id}/reject",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert res_reject.status_code == 200
    assert res_reject.json()["status"] == "REJECTED"


def test_concurrent_offer_acceptance_protection():
    """Two drivers accepting offers for the same booking concurrently: exactly 1 succeeds, 1 fails."""
    with SessionLocal() as session:
        cust = User(first_name="C", last_name="T", email=f"c_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="pw", role="CUSTOMER", is_active=True)
        drv1 = User(first_name="D1", last_name="T", email=f"d1_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="pw", role="DRIVER", is_active=True)
        drv2 = User(first_name="D2", last_name="T", email=f"d2_{uuid.uuid4().hex[:6]}@t.com", phone=f"+91{uuid.uuid4().int % 10000000000:010d}", password_hash="pw", role="DRIVER", is_active=True)
        session.add_all([cust, drv1, drv2])
        session.flush()

        p1 = DriverProfile(user_id=drv1.id, license_number=f"DL_{uuid.uuid4().hex[:6]}", license_expiry_date=date(2030, 1, 1), is_verified=True, is_available=True)
        p2 = DriverProfile(user_id=drv2.id, license_number=f"DL_{uuid.uuid4().hex[:6]}", license_expiry_date=date(2030, 1, 1), is_verified=True, is_available=True)
        session.add_all([p1, p2])
        session.flush()

        b = Booking(
            id=uuid.uuid4(),
            customer_id=cust.id,
            booking_type="DRIVER_ONLY",
            status="CONFIRMED",
            start_time=datetime.now(timezone.utc) + timedelta(days=2),
            end_time=datetime.now(timezone.utc) + timedelta(days=3),
            pickup_location="Hub",
            dropoff_location="Hub",
            payment_stage="FULLY_PAID",
            payment_option="FULL_100",
            driver_charge=Decimal("800.00"),
            customer_obligation_amount=Decimal("800.00"),
            amount_paid=Decimal("800.00"),
            amount_due=Decimal("0.00"),
            net_paid=Decimal("800.00"),
        )
        session.add(b)
        session.flush()

        o1 = DispatchOffer(booking_id=b.id, driver_id=drv1.id, status="OFFERED", expires_at=datetime.now(timezone.utc) + timedelta(minutes=15))
        o2 = DispatchOffer(booking_id=b.id, driver_id=drv2.id, status="OFFERED", expires_at=datetime.now(timezone.utc) + timedelta(minutes=15))
        session.add_all([o1, o2])
        session.commit()

        b_id = b.id
        o1_id = o1.id
        o2_id = o2.id
        t1 = create_access_token(user_id=drv1.id, role="DRIVER")
        t2 = create_access_token(user_id=drv2.id, role="DRIVER")

    def accept(offer_id, token):
        c = TestClient(app, raise_server_exceptions=False)
        return c.post(f"/api/v1/drivers/offers/{offer_id}/accept", headers={"Authorization": f"Bearer {token}"})

    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(accept, o1_id, t1)
        f2 = executor.submit(accept, o2_id, t2)
        r1, r2 = f1.result(), f2.result()

    statuses = [r1.status_code, r2.status_code]
    assert 200 in statuses
    assert (409 in statuses or 400 in statuses)


def test_admin_manual_assignment_and_reassignment(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    second_driver_user: User,
    test_car: Car,
    admin_token: str,
):
    """Admin can directly assign and reassign drivers with audit history."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="WITH_DRIVER", driver=None,
    )

    # 1. Admin assigns driver 1
    res_assign = client.post(
        f"/api/v1/admin/bookings/{booking.id}/assign-driver",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"driver_id": driver_user.id},
    )
    assert res_assign.status_code == 200
    assert res_assign.json()["driver_id"] == driver_user.id

    # 2. Admin reassigns to driver 2
    res_reassign = client.post(
        f"/api/v1/admin/bookings/{booking.id}/reassign-driver",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "new_driver_id": second_driver_user.id,
            "reason": "Driver 1 vehicle breakdown emergency replacement",
        },
    )
    assert res_reassign.status_code == 200
    assert res_reassign.json()["driver_id"] == second_driver_user.id

    # Audit history check
    histories = db_session.execute(
        select(BookingStatusHistory)
        .where(BookingStatusHistory.booking_id == booking.id)
        .order_by(BookingStatusHistory.created_at.asc())
    ).scalars().all()
    reassign_entry = next((h for h in histories if "reassigned" in (h.reason or "")), None)
    assert reassign_entry is not None
    assert "breakdown" in reassign_entry.reason


# ==============================================================================
# 3. Vehicle Handoff & Pre-Trip Inspection Tests
# ==============================================================================

def test_mandatory_handoff_blocks_start_trip_if_skipped(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_token: str,
):
    """SELF_DRIVE booking cannot start without pre-trip handoff inspection (HTTP 400)."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="SELF_DRIVE",
    )

    # Attempt to start trip without handoff
    res_start = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert res_start.status_code == 400
    assert "mandatory vehicle handoff inspection" in res_start.text.lower()


def test_vehicle_handoff_submission_and_trip_start(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_token: str,
):
    """Submitting valid handoff inspection unlocks trip start and creates START telemetry."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="SELF_DRIVE",
    )

    # Submit handoff
    res_handoff = client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={
            "start_odometer": 25000,
            "start_fuel_percentage": 95,
            "existing_damage": "Minor scratch on rear bumper",
            "inspection_checklist": {
                "lights": True,
                "brakes": True,
                "clean_interior": True,
                "spare_tire": True,
                "documents": True,
            },
            "photos": ["https://storage.gocars.local/handoff_1.jpg"],
            "customer_acknowledged": True,
        },
    )
    assert res_handoff.status_code == 201
    handoff_data = res_handoff.json()
    assert Decimal(str(handoff_data["start_odometer"])) == Decimal("25000.00")
    assert Decimal(str(handoff_data["start_fuel_percentage"])) == Decimal("95.00")

    # Now trip start succeeds
    res_start = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert res_start.status_code == 200
    assert res_start.json()["status"] == "IN_PROGRESS"


def test_handoff_validation_rules(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_token: str,
):
    """Handoff rejects negative odometer and invalid fuel percentage."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="SELF_DRIVE",
    )

    # Negative odometer
    res_neg = client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"start_odometer": -100, "start_fuel_percentage": 80},
    )
    assert res_neg.status_code == 422

    # Fuel percentage > 100
    res_fuel = client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"start_odometer": 10000, "start_fuel_percentage": 120},
    )
    assert res_fuel.status_code == 422


def test_driver_only_workflow_skips_vehicle_handoff(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    driver_token: str,
):
    """DRIVER_ONLY booking does not require vehicle handoff and starts directly."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, None,
        booking_type="DRIVER_ONLY", driver=driver_user,
    )

    # Start trip directly succeeds without handoff
    res_start = client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert res_start.status_code == 200
    assert res_start.json()["status"] == "IN_PROGRESS"


# ==============================================================================
# 4. Trip Telemetry & Operations Tests
# ==============================================================================

def test_trip_telemetry_recording_and_authorization(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_token: str,
    driver_token: str,
):
    """Participants can record and inspect telemetry; non-participants are blocked."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="SELF_DRIVE",
    )

    # Handoff + Start
    client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"start_odometer": 30000, "start_fuel_percentage": 100},
    )
    client.post(f"/api/v1/trips/{booking.id}/start", headers={"Authorization": f"Bearer {customer_token}"})

    # Unrelated driver tries to submit telemetry -> 403
    res_unauth = client.post(
        f"/api/v1/trips/{booking.id}/telemetry",
        headers={"Authorization": f"Bearer {driver_token}"},
        json={"current_odometer": 30050, "latitude": 17.3850, "longitude": 78.4867},
    )
    assert res_unauth.status_code == 403

    # Customer submits telemetry
    res_telem = client.post(
        f"/api/v1/trips/{booking.id}/telemetry",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={
            "current_odometer": 30050,
            "latitude": 17.3850,
            "longitude": 78.4867,
            "event_type": "LOCATION_PING",
            "notes": "Cruising on Outer Ring Road",
        },
    )
    assert res_telem.status_code == 201

    # Check telemetry history includes START + Ping
    res_hist = client.get(
        f"/api/v1/trips/{booking.id}/telemetry",
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert res_hist.status_code == 200
    pings = res_hist.json()
    assert len(pings) >= 2
    types = [p["event_type"] for p in pings]
    assert "START" in types
    assert "LOCATION_PING" in types


# ==============================================================================
# 5. Vehicle Return & Post-Trip Financial Settlement Tests
# ==============================================================================

def test_vehicle_return_and_post_trip_settlement_posting(
    client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    customer_token: str,
    owner_token: str,
    admin_token: str,
):
    """
    Trip completes with excess distance (300 km over allowed 500 km for 2 days = 300 * 12 = 3600)
    and admin-approved damage charges (500.00) captured from held deposit, with remaining 900.00 released.
    Verifies balanced GL postings and owner SettlementAdjustment.
    """
    from app.services.payment_service import PaymentService

    db_session.add(
        PricingConfiguration(
            id=uuid.uuid4(),
            car_id=test_car.id,
            hourly_rate=Decimal("200.00"),
            daily_rate=Decimal("2000.00"),
            driver_hourly_rate=Decimal("100.00"),
            driver_daily_rate=Decimal("500.00"),
            security_deposit=Decimal("5000.00"),
            platform_fee_percentage=Decimal("10.00"),
            tax_percentage=Decimal("0.00"),
            included_km_per_day=250,
            included_km_per_hour=20,
            extra_km_rate=Decimal("12.00"),
            is_active=True,
        )
    )
    db_session.flush()

    base_dt = datetime.now(timezone.utc)
    booking = Booking(
        id=uuid.uuid4(),
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="PENDING",
        start_time=base_dt,
        end_time=base_dt + timedelta(days=2),
        pickup_location="Hub A",
        dropoff_location="Hub B",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=Decimal("5000.00"),
        customer_obligation_amount=Decimal("9400.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("9400.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    pay_svc = PaymentService(db_session)
    payment = pay_svc.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"ret_pay_{uuid.uuid4().hex[:10]}",
    )
    pay_svc.confirm_online_payment(payment.id, gateway_payment_id=f"gw_ret_{uuid.uuid4().hex[:8]}")

    # 1. Handoff
    client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"start_odometer": 10000, "start_fuel_percentage": 100},
    )

    # 2. Start
    client.post(f"/api/v1/trips/{booking.id}/start", headers={"Authorization": f"Bearer {customer_token}"})

    # 3. Vehicle Return submitted by owner: traveled 800 km (allowed = 2 days * 250 = 500 km; excess = 300 km * 12 = 3600)
    # Plus claimed damage charge of 500.00 -> awaits admin approval
    res_return = client.post(
        f"/api/v1/trips/{booking.id}/return",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "end_odometer": 10800,
            "end_fuel_percentage": 80,
            "return_condition": "DAMAGED",
            "new_damage_observations": "Dent on left side door",
            "new_damage_charge": 500.00,
        },
    )
    assert res_return.status_code == 201, res_return.text
    ret_data = res_return.json()
    assert Decimal(str(ret_data["total_distance_km"])) == Decimal("800.00")
    assert Decimal(str(ret_data["excess_distance_km"])) == Decimal("300.00")
    assert Decimal(str(ret_data["excess_mileage_charge"])) == Decimal("3600.00")  # 300 * 12
    assert ret_data["damage_review_status"] == "PENDING_REVIEW"
    assert Decimal(str(ret_data["claimed_damage_charge"])) == Decimal("500.00")
    assert Decimal(str(ret_data["new_damage_charge"])) == Decimal("0.00")

    # 3b. Completion blocked while damage review is PENDING_REVIEW
    res_blocked = client.post(
        f"/api/v1/trips/{booking.id}/complete",
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert res_blocked.status_code == 409

    # 3c. Admin approves damage claim
    res_review = client.post(
        f"/api/v1/admin/trips/{booking.id}/damage-review",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "decision": "APPROVED",
            "approved_damage_charge": 500.00,
            "review_notes": "Verified dent on left door",
        },
    )
    assert res_review.status_code == 200, res_review.text
    rev_data = res_review.json()
    assert rev_data["damage_review_status"] == "APPROVED"
    assert Decimal(str(rev_data["new_damage_charge"])) == Decimal("500.00")
    assert Decimal(str(rev_data["total_additional_charges"])) == Decimal("4100.00")

    # 4. Complete trip
    res_complete = client.post(
        f"/api/v1/trips/{booking.id}/complete",
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert res_complete.status_code == 200, res_complete.text
    complete_data = res_complete.json()
    assert complete_data["status"] == "COMPLETED"
    assert complete_data["deposit_status"] == "PARTIALLY_CAPTURED"
    assert Decimal(str(complete_data["security_deposit_captured_amount"])) == Decimal("4100.00")
    assert Decimal(str(complete_data["security_deposit_released_amount"])) == Decimal("900.00")

    # 5. Verify General Ledger balanced transaction posted
    tx = db_session.execute(
        select(FinancialTransaction).where(
            FinancialTransaction.booking_id == booking.id,
            FinancialTransaction.transaction_type == FinancialTransactionType.SETTLEMENT_ADJUSTMENT,
        )
    ).scalar_one_or_none()
    assert tx is not None

    total_debits = sum(line.debit for line in tx.lines)
    total_credits = sum(line.credit for line in tx.lines)
    assert total_debits == Decimal("4100.00")
    assert total_credits == Decimal("4100.00")
    assert total_debits == total_credits  # Invariant: balanced double-entry

    # 6. Verify SettlementAdjustment created for owner
    adj = db_session.execute(
        select(SettlementAdjustment).where(
            SettlementAdjustment.recipient_id == owner_user.id,
            SettlementAdjustment.reference_id == str(booking.id),
        )
    ).scalar_one_or_none()
    assert adj is not None
    assert adj.payout_effect == PayoutEffect.INCREASE.value
    # Owner gets 90% of excess mileage (3600 - 360 = 3240) + 100% of damage (500) = 3740.00
    assert adj.amount == Decimal("3740.00")


def test_stale_dispatch_offer_expiry_sweep(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
):
    """OperationalSweepService expires offers that have passed their expires_at timestamp."""
    booking = create_paid_booking(
        db_session, customer_user, owner_user, test_car,
        booking_type="WITH_DRIVER", driver=None,
    )

    # Create stale offer
    stale_offer = DispatchOffer(
        booking_id=booking.id,
        driver_id=driver_user.id,
        status="OFFERED",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    db_session.add(stale_offer)
    db_session.flush()

    # Run operational sweep
    sweep_svc = OperationalSweepService(db_session)
    result = sweep_svc.execute_sweep(commit_on_success=False)
    assert result.expired_offers_count >= 1

    db_session.refresh(stale_offer)
    assert stale_offer.status == "EXPIRED"
