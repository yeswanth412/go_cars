"""
Task 18 — GoCars Booking Inventory, Vehicle Compliance & Driver Availability Integrity Tests.
"""

import concurrent.futures
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi import status
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking, BookingStatusHistory
from app.models.car import Car, CarDocument, CarMaintenanceBlock
from app.models.dispatch import DispatchOffer
from app.models.driver import DriverProfile
from app.models.owner import OwnerProfile
from app.models.pricing import PricingConfiguration
from app.models.user import User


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


def _auth(user: User, role: str | None = None) -> dict[str, str]:
    tok = create_access_token(user_id=user.id, role=role or user.role)
    return {"Authorization": f"Bearer {tok}"}


def _make_user(db: Session, role: str, tag: str, is_active: bool = True) -> User:
    u = User(
        first_name=tag,
        last_name="T18",
        email=f"t18_{tag.lower()}_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role=role,
        is_active=is_active,
        email_verified=True,
    )
    db.add(u)
    db.flush()
    return u


def _make_driver(
    db: Session,
    tag: str,
    *,
    is_active: bool = True,
    is_verified: bool = True,
    is_available: bool = True,
    license_expiry_days: int = 365,
) -> tuple[User, DriverProfile]:
    u = _make_user(db, "DRIVER", tag, is_active=is_active)
    prof = DriverProfile(
        id=uuid.uuid4(),
        user_id=u.id,
        license_number=f"DL18{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=datetime.now(timezone.utc).date() + timedelta(days=license_expiry_days),
        experience_years=5,
        rating=Decimal("4.90"),
        is_verified=is_verified,
        is_available=is_available,
    )
    db.add(prof)
    db.flush()
    return u, prof


def _attach_pricing(db: Session, car_id: uuid.UUID | None = None) -> PricingConfiguration:
    if car_id is None:
        existing = db.execute(
            select(PricingConfiguration).where(
                PricingConfiguration.car_id.is_(None),
                PricingConfiguration.category.is_(None),
                PricingConfiguration.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
    cfg = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=car_id,
        hourly_rate=Decimal("200.00"),
        daily_rate=Decimal("2400.00"),
        driver_hourly_rate=Decimal("150.00"),
        driver_daily_rate=Decimal("1200.00"),
        security_deposit=Decimal("2000.00"),
        platform_fee_percentage=Decimal("10.00"),
        tax_percentage=Decimal("0.00"),
        is_active=True,
    )
    db.add(cfg)
    db.flush()
    return cfg


def _make_car(
    db: Session,
    owner_id: int,
    *,
    city: str | None = None,
    is_active: bool = True,
    is_available: bool = True,
    verification_status: str = "APPROVED",
    suspended_at: datetime | None = None,
    rc_expiry: date | None = None,
    insurance_expiry: date | None = None,
) -> Car:
    car = Car(
        id=uuid.uuid4(),
        owner_id=owner_id,
        make="Kia",
        model=f"Seltos_{uuid.uuid4().hex[:4]}",
        year=2024,
        category="SUV",
        license_plate=f"TS18{uuid.uuid4().hex[:5].upper()}",
        vin=f"VIN18{uuid.uuid4().hex[:12].upper()}",
        color="Gravity Grey",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city=city or f"City18_{uuid.uuid4().hex[:6]}",
        rc_expiry=rc_expiry,
        insurance_expiry=insurance_expiry,
        verification_status=verification_status,
        suspended_at=suspended_at,
        is_active=is_active,
        is_available=is_available,
    )
    db.add(car)
    db.flush()
    _attach_pricing(db, car.id)
    return car


# ==============================================================================
# 1. Vehicle Eligibility, Compliance, Maintenance, Past Time & Expired Holds
# ==============================================================================

def test_suspended_and_inactive_vehicles_blocked_everywhere(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    city = f"SuspCity_{uuid.uuid4().hex[:6]}"
    car_susp = _make_car(
        db_session, owner_user.id, city=city,
        verification_status="SUSPENDED", suspended_at=datetime.now(timezone.utc),
        is_available=True, rc_expiry=future_date, insurance_expiry=future_date,
    )
    car_inact = _make_car(
        db_session, owner_user.id, city=city,
        is_active=False, rc_expiry=future_date, insurance_expiry=future_date,
    )

    cat_res = api_client.get(f"/api/v1/cars?location_city={city}")
    assert cat_res.status_code == 200
    assert cat_res.json()["total"] == 0

    start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    avail_susp = api_client.get(f"/api/v1/cars/{car_susp.id}/availability", params={"start_time": start, "end_time": end})
    assert avail_susp.status_code == 200
    assert avail_susp.json()["is_available"] is False

    for target_car in (car_susp, car_inact):
        r_bk = api_client.post(
            "/api/v1/bookings",
            headers=_auth(customer_user),
            json={
                "car_id": str(target_car.id),
                "booking_type": "SELF_DRIVE",
                "start_time": start,
                "end_time": end,
            },
        )
        assert r_bk.status_code == 400


def test_missing_rejected_and_expired_rc_insurance_block_booking_and_availability(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    today = datetime.now(timezone.utc).date()
    future_date = today + timedelta(days=180)
    past_date = today - timedelta(days=2)
    city = f"CompCity_{uuid.uuid4().hex[:6]}"
    start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    # Missing RC
    c_no_rc = _make_car(db_session, owner_user.id, city=city, rc_expiry=None, insurance_expiry=future_date)
    # Missing Insurance
    c_no_ins = _make_car(db_session, owner_user.id, city=city, rc_expiry=future_date, insurance_expiry=None)
    # Expired RC
    c_exp_rc = _make_car(db_session, owner_user.id, city=city, rc_expiry=past_date, insurance_expiry=future_date)
    # Expired Insurance
    c_exp_ins = _make_car(db_session, owner_user.id, city=city, rc_expiry=future_date, insurance_expiry=past_date)
    # Rejected RC document (even with future rc_expiry on Car row)
    c_rej_rc = _make_car(db_session, owner_user.id, city=city, rc_expiry=future_date, insurance_expiry=future_date)
    db_session.add(CarDocument(
        car_id=c_rej_rc.id, doc_type="RC", document_id=uuid.uuid4(),
        expiry_date=future_date, verification_status="REJECTED", rejection_reason="Blurry scan",
    ))
    # Rejected Insurance document
    c_rej_ins = _make_car(db_session, owner_user.id, city=city, rc_expiry=future_date, insurance_expiry=future_date)
    db_session.add(CarDocument(
        car_id=c_rej_ins.id, doc_type="INSURANCE", document_id=uuid.uuid4(),
        expiry_date=future_date, verification_status="REJECTED", rejection_reason="Mismatch",
    ))
    # Compliant car via CarDocument rows
    c_doc_ok = _make_car(db_session, owner_user.id, city=city, rc_expiry=None, insurance_expiry=None)
    db_session.add_all([
        CarDocument(car_id=c_doc_ok.id, doc_type="RC", document_id=uuid.uuid4(), expiry_date=future_date, verification_status="APPROVED"),
        CarDocument(car_id=c_doc_ok.id, doc_type="INSURANCE", document_id=uuid.uuid4(), expiry_date=future_date, verification_status="APPROVED"),
    ])
    db_session.flush()

    cat_res = api_client.get(f"/api/v1/cars?location_city={city}")
    assert cat_res.status_code == 200
    assert cat_res.json()["total"] == 1
    assert cat_res.json()["items"][0]["id"] == str(c_doc_ok.id)

    for bad_car in (c_no_rc, c_no_ins, c_exp_rc, c_exp_ins, c_rej_rc, c_rej_ins):
        av = api_client.get(f"/api/v1/cars/{bad_car.id}/availability", params={"start_time": start, "end_time": end})
        assert av.status_code == 200
        assert av.json()["is_available"] is False

        det = api_client.get(f"/api/v1/cars/{bad_car.id}")
        assert det.status_code == 200
        assert det.json()["is_available"] is False

        bk = api_client.post(
            "/api/v1/bookings",
            headers=_auth(customer_user),
            json={
                "car_id": str(bad_car.id),
                "booking_type": "SELF_DRIVE",
                "start_time": start,
                "end_time": end,
            },
        )
        assert bk.status_code == 400

    bk_ok = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={
            "car_id": str(c_doc_ok.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start,
            "end_time": end,
        },
    )
    assert bk_ok.status_code == 201


def test_maintenance_block_prevents_overlapping_booking_and_discovery(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    city = f"MaintCity_{uuid.uuid4().hex[:6]}"
    car = _make_car(db_session, owner_user.id, city=city, rc_expiry=future_date, insurance_expiry=future_date)

    m_start = datetime.now(timezone.utc) + timedelta(days=4)
    m_end = m_start + timedelta(days=2)
    db_session.add(CarMaintenanceBlock(
        car_id=car.id,
        start_time=m_start,
        end_time=m_end,
        reason="Brake overhaul",
        status="SCHEDULED",
        created_by_user_id=owner_user.id,
    ))
    db_session.flush()

    req_start = (m_start + timedelta(hours=4)).isoformat()
    req_end = (m_end - timedelta(hours=4)).isoformat()

    cat_res = api_client.get(f"/api/v1/cars", params={"location_city": city, "start_time": req_start, "end_time": req_end})
    assert cat_res.status_code == 200
    assert cat_res.json()["total"] == 0

    av_res = api_client.get(f"/api/v1/cars/{car.id}/availability", params={"start_time": req_start, "end_time": req_end})
    assert av_res.json()["is_available"] is False

    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": req_start, "end_time": req_end},
    )
    assert bk_res.status_code == 409
    assert "maintenance" in bk_res.json()["message"].lower()


def test_past_start_time_and_invalid_intervals_rejected(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    car = _make_car(db_session, owner_user.id, rc_expiry=future_date, insurance_expiry=future_date)

    past_start = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    future_end = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()

    av_past = api_client.get(f"/api/v1/cars/{car.id}/availability", params={"start_time": past_start, "end_time": future_end})
    assert av_past.status_code == 200
    assert av_past.json()["is_available"] is False
    assert "past" in av_past.json()["message"].lower()

    bk_past = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": past_start, "end_time": future_end},
    )
    assert bk_past.status_code == 422

    # End before start
    s2 = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    e2 = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    bk_rev = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": s2, "end_time": e2},
    )
    assert bk_rev.status_code == 422


def test_expired_holds_do_not_block_availability_or_booking_while_confirmed_do(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    city = f"HoldCity_{uuid.uuid4().hex[:6]}"
    car = _make_car(db_session, owner_user.id, city=city, rc_expiry=future_date, insurance_expiry=future_date)
    other_cust = _make_user(db_session, "CUSTOMER", "HoldOther")

    now = datetime.now(timezone.utc)
    start = now + timedelta(days=6)
    end = start + timedelta(days=1)

    expired_hold = Booking(
        id=uuid.uuid4(),
        customer_id=other_cust.id,
        car_id=car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="PENDING",
        start_time=start,
        end_time=end,
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        customer_obligation_amount=Decimal("2400.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("2400.00"),
        created_at=now - timedelta(minutes=settings.payment_pending_timeout_minutes + 10),
    )
    db_session.add(expired_hold)
    db_session.flush()

    # Discovery & availability must ignore the expired hold
    cat_res = api_client.get("/api/v1/cars", params={"location_city": city, "start_time": start.isoformat(), "end_time": end.isoformat()})
    assert cat_res.status_code == 200
    assert cat_res.json()["total"] == 1

    av_res = api_client.get(f"/api/v1/cars/{car.id}/availability", params={"start_time": start.isoformat(), "end_time": end.isoformat()})
    assert av_res.json()["is_available"] is True

    # Booking succeeds and expires the stale hold
    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": start.isoformat(), "end_time": end.isoformat()},
    )
    assert bk_res.status_code == 201
    db_session.refresh(expired_hold)
    assert expired_hold.status == "CANCELLED"

    # Now active overlapping interval is blocked
    bk_dup = api_client.post(
        "/api/v1/bookings",
        headers=_auth(other_cust),
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": start.isoformat(), "end_time": end.isoformat()},
    )
    assert bk_dup.status_code == 409


# ==============================================================================
# 2. Concurrency Protection (Vehicle + Preferred Driver)
# ==============================================================================

def test_concurrent_preferred_driver_and_vehicle_double_booking_protected():
    """Simultaneous bookings targeting the same preferred driver allow only one success."""
    with SessionLocal() as session:
        owner = _make_user(session, "OWNER", "ConcOwn")
        drv, drv_prof = _make_driver(session, "ConcDrv")
        c1 = _make_user(session, "CUSTOMER", "ConcC1")
        c2 = _make_user(session, "CUSTOMER", "ConcC2")
        future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
        car1 = _make_car(session, owner.id, rc_expiry=future_date, insurance_expiry=future_date)
        car2 = _make_car(session, owner.id, rc_expiry=future_date, insurance_expiry=future_date)
        session.commit()

        tok1 = create_access_token(user_id=c1.id, role="CUSTOMER")
        tok2 = create_access_token(user_id=c2.id, role="CUSTOMER")
        drv_id = drv.id
        car1_id, car2_id = car1.id, car2.id
        c1_id, c2_id, owner_id = c1.id, c2.id, owner.id

    start = (datetime.now(timezone.utc) + timedelta(days=12)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=13)).isoformat()
    app.dependency_overrides.clear()

    def book(tok: str, cid: uuid.UUID):
        cli = TestClient(app, raise_server_exceptions=False)
        return cli.post(
            "/api/v1/bookings",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "car_id": str(cid),
                "booking_type": "WITH_DRIVER",
                "start_time": start,
                "end_time": end,
                "preferred_driver_id": drv_id,
            },
        )

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(book, tok1, car1_id)
            f2 = pool.submit(book, tok2, car2_id)
            r1, r2 = f1.result(), f2.result()

        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [201, 409], f"Expected [201, 409], got {(r1.status_code, r1.text)} & {(r2.status_code, r2.text)}"
    finally:
        clean = SessionLocal()
        clean.info["allow_test_cleanup"] = True
        try:
            clean.query(BookingStatusHistory).filter(
                BookingStatusHistory.booking_id.in_(
                    clean.query(Booking.id).filter(Booking.driver_id == drv_id)
                )
            ).delete(synchronize_session=False)
            clean.query(Booking).filter(Booking.driver_id == drv_id).delete(synchronize_session=False)
            clean.query(PricingConfiguration).filter(PricingConfiguration.car_id.in_([car1_id, car2_id])).delete(synchronize_session=False)
            clean.query(Car).filter(Car.id.in_([car1_id, car2_id])).delete(synchronize_session=False)
            clean.query(DriverProfile).filter(DriverProfile.user_id == drv_id).delete(synchronize_session=False)
            clean.query(User).filter(User.id.in_([owner_id, drv_id, c1_id, c2_id])).delete(synchronize_session=False)
            clean.commit()
        finally:
            clean.close()


# ==============================================================================
# 3. Driver Eligibility, Availability & Three Booking Models
# ==============================================================================

def test_preferred_driver_validation_preservation_and_booking_types(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    car = _make_car(db_session, owner_user.id, rc_expiry=future_date, insurance_expiry=future_date)
    _attach_pricing(db_session, car_id=None)

    drv_ok, _ = _make_driver(db_session, "PrefOk")
    drv_susp, _ = _make_driver(db_session, "PrefSusp", is_active=False)
    drv_unver, _ = _make_driver(db_session, "PrefUnver", is_verified=False)
    drv_unavail, _ = _make_driver(db_session, "PrefUnav", is_available=False)
    drv_exp, _ = _make_driver(db_session, "PrefExp", license_expiry_days=-5)

    now = datetime.now(timezone.utc)
    start = (now + timedelta(days=7)).isoformat()
    end = (now + timedelta(days=8)).isoformat()

    # 1. SELF_DRIVE forbids preferred_driver_id and requires car_id
    r_sd_bad = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={
            "car_id": str(car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start,
            "end_time": end,
            "preferred_driver_id": drv_ok.id,
        },
    )
    assert r_sd_bad.status_code == 422

    # 2. DRIVER_ONLY forbids car_id
    r_do_bad = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={
            "car_id": str(car.id),
            "booking_type": "DRIVER_ONLY",
            "start_time": start,
            "end_time": end,
            "preferred_driver_id": drv_ok.id,
        },
    )
    assert r_do_bad.status_code == 422

    # 3. Ineligible preferred drivers rejected
    for bad_drv in (drv_susp, drv_unver, drv_unavail, drv_exp):
        r_bad_drv = api_client.post(
            "/api/v1/bookings",
            headers=_auth(customer_user),
            json={
                "booking_type": "DRIVER_ONLY",
                "start_time": start,
                "end_time": end,
                "preferred_driver_id": bad_drv.id,
            },
        )
        assert r_bad_drv.status_code == 400

    # 4. Valid DRIVER_ONLY with preferred driver preserves selection & zero car rental charge
    r_do_ok = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": start,
            "end_time": end,
            "preferred_driver_id": drv_ok.id,
        },
    )
    assert r_do_ok.status_code == 201
    do_data = r_do_ok.json()
    assert do_data["driver_id"] == drv_ok.id
    assert do_data["car_id"] is None
    assert Decimal(do_data["base_rental_amount"]) == Decimal("0.00")

    # 5. Customer driver discovery excludes drv_ok for overlapping interval
    r_drv_list = api_client.get("/api/v1/customer/drivers", params={"start_time": start, "end_time": end, "limit": 100})
    assert r_drv_list.status_code == 200
    listed_user_ids = {item["user_id"] for item in r_drv_list.json()["items"]}
    assert drv_ok.id not in listed_user_ids
    assert drv_susp.id not in listed_user_ids
    assert drv_exp.id not in listed_user_ids

    # 6. Overlapping WITH_DRIVER booking targeting same preferred driver fails 409
    r_wd_conflict = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={
            "car_id": str(car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": start,
            "end_time": end,
            "preferred_driver_id": drv_ok.id,
        },
    )
    assert r_wd_conflict.status_code == 409

    # 7. Non-overlapping WITH_DRIVER charges driver once and preserves driver
    s_later_dt = now + timedelta(days=15)
    s_later = s_later_dt.isoformat()
    e_later = (s_later_dt + timedelta(days=1)).isoformat()
    r_wd_ok = api_client.post(
        "/api/v1/bookings",
        headers=_auth(customer_user),
        json={
            "car_id": str(car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": s_later,
            "end_time": e_later,
            "preferred_driver_id": drv_ok.id,
        },
    )
    assert r_wd_ok.status_code == 201
    wd_data = r_wd_ok.json()
    assert wd_data["driver_id"] == drv_ok.id
    assert Decimal(wd_data["driver_charge"]) == Decimal("1200.00")


# ==============================================================================
# 4. Dispatch Offers, Claims, Cancellation Cleanup & Audit History
# ==============================================================================

def test_cancelled_booking_closes_offers_and_blocks_stale_claims(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    car = _make_car(db_session, owner_user.id, rc_expiry=future_date, insurance_expiry=future_date)
    admin = _make_user(db_session, "ADMIN", "DispAdm")
    drv1, _ = _make_driver(db_session, "DispD1")
    drv2, _ = _make_driver(db_session, "DispD2")

    booking = Booking(
        id=uuid.uuid4(),
        customer_id=customer_user.id,
        car_id=car.id,
        owner_of_record_id=owner_user.id,
        booking_type="WITH_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=5),
        end_time=datetime.now(timezone.utc) + timedelta(days=6),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("2400.00"),
        driver_charge=Decimal("1200.00"),
        customer_obligation_amount=Decimal("3600.00"),
        amount_paid=Decimal("3600.00"),
        amount_due=Decimal("0.00"),
        net_paid=Decimal("3600.00"),
    )
    db_session.add(booking)
    db_session.flush()

    disp_res = api_client.post(
        f"/api/v1/admin/bookings/{booking.id}/dispatch",
        headers=_auth(admin),
        json={"driver_ids": [drv1.id, drv2.id], "timeout_minutes": 30},
    )
    assert disp_res.status_code == 201
    offer_d1 = next(o for o in disp_res.json() if o["driver_id"] == drv1.id)

    # Cancel booking
    canc_res = api_client.post(f"/api/v1/bookings/{booking.id}/cancel", headers=_auth(customer_user))
    assert canc_res.status_code == 200

    # Open offers must now be CANCELLED
    db_session.expire_all()
    offers = list(db_session.scalars(select(DispatchOffer).where(DispatchOffer.booking_id == booking.id)).all())
    assert all(o.status == "CANCELLED" for o in offers)

    # Stale offer accept & direct claim fail cleanly
    r_accept = api_client.post(f"/api/v1/drivers/offers/{offer_d1['id']}/accept", headers=_auth(drv1))
    assert r_accept.status_code == 400
    r_claim = api_client.post(f"/api/v1/drivers/me/bookings/{booking.id}/claim", headers=_auth(drv2))
    assert r_claim.status_code == 400


def test_claim_reject_reassign_close_offers_and_record_status_history(
    api_client: TestClient, db_session: Session, customer_user: User, owner_user: User
):
    admin = _make_user(db_session, "ADMIN", "HistAdm")
    drv1, _ = _make_driver(db_session, "HistD1")
    drv2, _ = _make_driver(db_session, "HistD2")
    drv3, _ = _make_driver(db_session, "HistD3")

    booking = Booking(
        id=uuid.uuid4(),
        customer_id=customer_user.id,
        booking_type="DRIVER_ONLY",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=9),
        end_time=datetime.now(timezone.utc) + timedelta(days=10),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        driver_charge=Decimal("1200.00"),
        customer_obligation_amount=Decimal("1200.00"),
        amount_paid=Decimal("1200.00"),
        amount_due=Decimal("0.00"),
        net_paid=Decimal("1200.00"),
    )
    db_session.add(booking)
    db_session.flush()

    disp_res = api_client.post(
        f"/api/v1/admin/bookings/{booking.id}/dispatch",
        headers=_auth(admin),
        json={"driver_ids": [drv1.id, drv2.id], "timeout_minutes": 30},
    )
    assert disp_res.status_code == 201
    offer1 = next(o for o in disp_res.json() if o["driver_id"] == drv1.id)
    offer2 = next(o for o in disp_res.json() if o["driver_id"] == drv2.id)

    # Driver 1 rejects offer -> recorded in BookingStatusHistory
    r_rej = api_client.post(f"/api/v1/drivers/offers/{offer1['id']}/reject", headers=_auth(drv1))
    assert r_rej.status_code == 200
    assert r_rej.json()["status"] == "REJECTED"

    # Driver 2 claims directly -> closes offer2 as ACCEPTED & records claim history
    r_claim = api_client.post(f"/api/v1/drivers/me/bookings/{booking.id}/claim", headers=_auth(drv2))
    assert r_claim.status_code == 200
    assert r_claim.json()["driver_id"] == drv2.id

    # Duplicate claim by Driver 3 fails 409
    r_dup_claim = api_client.post(f"/api/v1/drivers/me/bookings/{booking.id}/claim", headers=_auth(drv3))
    assert r_dup_claim.status_code == 409

    # Admin reassigns to Driver 3 -> records reassignment history
    r_re = api_client.post(
        f"/api/v1/admin/bookings/{booking.id}/reassign-driver",
        headers=_auth(admin),
        json={"new_driver_id": drv3.id, "reason": "Closer chauffeur"},
    )
    assert r_re.status_code == 200
    assert r_re.json()["driver_id"] == drv3.id

    db_session.expire_all()
    offer2_db = db_session.get(DispatchOffer, uuid.UUID(offer2["id"]))
    assert offer2_db.status == "ACCEPTED"

    histories = list(
        db_session.scalars(
            select(BookingStatusHistory)
            .where(BookingStatusHistory.booking_id == booking.id)
            .order_by(BookingStatusHistory.created_at.asc())
        ).all()
    )
    reasons = [h.reason or "" for h in histories]
    assert any("rejected dispatch offer" in r for r in reasons)
    assert any("claimed booking" in r for r in reasons)
    assert any("reassigned driver" in r for r in reasons)


# ==============================================================================
# 5. Owner Vehicle Availability Controls & Compliance Bypass Prevention
# ==============================================================================

def test_owner_cannot_bypass_approval_compliance_or_active_bookings(
    api_client: TestClient, db_session: Session, customer_user: User
):
    owner = _make_user(db_session, "OWNER", "AvailOwn")
    owner_profile = OwnerProfile(
        user_id=owner.id,
        business_name="Unapproved Fleet",
        verification_status="SUBMITTED",
        is_verified=False,
    )
    db_session.add(owner_profile)
    db_session.flush()

    future_date = datetime.now(timezone.utc).date() + timedelta(days=365)
    car = _make_car(
        db_session,
        owner.id,
        verification_status="DRAFT",
        is_available=False,
        rc_expiry=None,
        insurance_expiry=future_date,
    )

    # 1. Unapproved owner cannot toggle availability on via availability endpoint or PATCH /owner/cars/{id}
    r1 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}/availability",
        headers=_auth(owner),
        json={"is_available": True},
    )
    assert r1.status_code == 403

    r2 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}",
        headers=_auth(owner),
        json={"is_available": True},
    )
    assert r2.status_code == 403

    # 2. Even after owner is approved, unapproved/missing-RC car still cannot go online
    owner_profile.verification_status = "APPROVED"
    owner_profile.is_verified = True
    db_session.flush()

    r3 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}/availability",
        headers=_auth(owner),
        json={"is_available": True},
    )
    assert r3.status_code == 409

    # 3. Approve car, but RC is still missing -> blocked 422
    car.verification_status = "APPROVED"
    db_session.flush()
    r4 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}/availability",
        headers=_auth(owner),
        json={"is_available": True},
    )
    assert r4.status_code == 422

    # 4. Supply valid RC -> owner can mark vehicle online
    car.rc_expiry = future_date
    db_session.flush()
    r5 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}/availability",
        headers=_auth(owner),
        json={"is_available": True},
    )
    assert r5.status_code == 200
    assert r5.json()["is_available"] is True

    # 5. Once an active booking exists, owner cannot mark unavailable via EITHER endpoint
    db_session.add(Booking(
        id=uuid.uuid4(),
        customer_id=customer_user.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=3),
        end_time=datetime.now(timezone.utc) + timedelta(days=4),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        customer_obligation_amount=Decimal("2400.00"),
        amount_paid=Decimal("2400.00"),
        amount_due=Decimal("0.00"),
    ))
    db_session.flush()

    r6 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}/availability",
        headers=_auth(owner),
        json={"is_available": False},
    )
    assert r6.status_code == 409

    r7 = api_client.patch(
        f"/api/v1/owner/cars/{car.id}",
        headers=_auth(owner),
        json={"is_available": False},
    )
    assert r7.status_code == 409
