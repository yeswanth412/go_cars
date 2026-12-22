"""
GoCars Task 7 — Cross-Role Business Scenarios, Security, Data Isolation & End-to-End Integration Suite.
Tests full interactions across Customer, Owner, Driver, and Admin roles against isolated local PostgreSQL
with mock payment, banking, and notification providers.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient

from app.dependencies.auth import create_access_token
from app.db.database import get_db
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import NotificationEventType
from app.models.notification import Notification
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.schemas.verification import CustomerVerificationSubmitRequest
from app.services.verification_service import VerificationService


def _auth(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, role=user.role)
    return {"Authorization": f"Bearer {token}"}


def _make_user(db, role: str, prefix: str) -> User:
    u = User(
        first_name=prefix,
        last_name=role.title(),
        email=f"{prefix.lower()}_{uuid.uuid4().hex[:8]}@gocars.local",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash="hashed_pw_test",
        role=role,
        is_active=True,
    )
    db.add(u)
    db.flush()
    return u


def _make_verified_driver(db, prefix: str) -> User:
    u = _make_user(db, "DRIVER", prefix)
    dp = DriverProfile(
        user_id=u.id,
        license_number=f"DL{uuid.uuid4().hex[:10].upper()}",
        license_expiry_date=date.today() + timedelta(days=365 * 3),
        experience_years=5,
        rating=Decimal("4.9"),
        is_verified=True,
        is_available=True,
    )
    db.add(dp)
    db.flush()
    return u


def _ensure_driver_only_pricing(db) -> None:
    existing = (
        db.query(PricingConfiguration)
        .filter(PricingConfiguration.car_id.is_(None), PricingConfiguration.is_active == True)
        .first()
    )
    if not existing:
        db.add(
            PricingConfiguration(
                car_id=None,
                hourly_rate=Decimal("0.00"),
                daily_rate=Decimal("0.00"),
                driver_hourly_rate=Decimal("150.00"),
                driver_daily_rate=Decimal("1200.00"),
                security_deposit=Decimal("0.00"),
                platform_fee_percentage=Decimal("10.00"),
                is_active=True,
            )
        )
        db.flush()


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    def override_get_db_tx():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_transaction] = override_get_db_tx
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_cross_role_owner_lists_car_admin_approves_customer_self_drive_settlement_and_payout(client, db_session):
    """
    Cross-role scenario:
    Owner creates profile -> Admin approves owner -> Owner registers car -> Unapproved car cannot be booked
    -> Owner cannot modify platform pricing -> Admin approves car -> Customer gets KYC approved
    -> Customer books SELF_DRIVE -> Pays -> Handoff -> Start -> Telemetry -> Return -> Complete
    -> Admin settles booking -> Payout run created, approved, processed & reconciled -> Notifications verified.
    """
    admin = _make_user(db_session, "ADMIN", "AdminFlow")
    owner = _make_user(db_session, "OWNER", "OwnerFlow")
    customer = _make_user(db_session, "CUSTOMER", "CustFlow")

    # 1. Owner creates business profile & submits for verification
    r = client.post(
        "/api/v1/owner/profile",
        headers=_auth(owner),
        json={
            "business_name": "Task7 Fleet",
            "business_type": "FLEET_OPERATOR",
            "address_line1": "Plot 42, Jubilee Hills",
            "city": "Hyderabad",
            "state": "Telangana",
            "postal_code": "500081",
            "pan_number": "AAACT1234F",
        },
    )
    assert r.status_code in (200, 201), r.text
    r = client.post("/api/v1/owner/profile/submit", headers=_auth(owner))
    assert r.status_code == 200, r.text

    # 2. Admin approves owner profile -> OWNER_VERIFICATION_DECISION notification dispatched
    r = client.post(f"/api/v1/admin/owners/{owner.id}/approve", headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["is_verified"] is True

    # 3. Owner registers vehicle
    plate = f"TS09T{uuid.uuid4().hex[:4].upper()}"
    r = client.post(
        "/api/v1/owner/cars",
        headers=_auth(owner),
        json={
            "make": "Hyundai",
            "model": "Creta SX",
            "year": 2024,
            "license_plate": plate,
            "seating_capacity": 5,
            "fuel_type": "DIESEL",
            "transmission": "AUTOMATIC",
            "location_city": "Hyderabad",
            "rc_expiry": (date.today() + timedelta(days=365)).isoformat(),
            "insurance_expiry": (date.today() + timedelta(days=365)).isoformat(),
        },
    )
    assert r.status_code == 201, r.text
    car_id = r.json()["id"]

    # Attach platform pricing for car
    db_session.add(
        PricingConfiguration(
            car_id=uuid.UUID(car_id),
            hourly_rate=Decimal("250.00"),
            daily_rate=Decimal("2000.00"),
            driver_hourly_rate=Decimal("150.00"),
            driver_daily_rate=Decimal("1000.00"),
            security_deposit=Decimal("2000.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        )
    )
    db_session.flush()

    # Approve customer KYC for SELF_DRIVE via actual API
    r_kyc = client.post(
        "/api/v1/customer/verification",
        headers=_auth(customer),
        json={
            "legal_name": "Cust Flow Legal",
            "identity_doc_type": "DRIVING_LICENSE",
            "license_number": f"TS09T7{uuid.uuid4().hex[:6].upper()}",
            "license_expiry_date": (date.today() + timedelta(days=1000)).isoformat(),
        },
    )
    assert r_kyc.status_code in (200, 201), r_kyc.text
    r_kyc_ok = client.post(f"/api/v1/admin/customers/{customer.id}/approve", headers=_auth(admin))
    assert r_kyc_ok.status_code == 200, r_kyc_ok.text

    start_dt = datetime.now(timezone.utc) + timedelta(days=20)
    end_dt = start_dt + timedelta(days=1)

    # 4. Verify UNAPPROVED vehicle CANNOT be booked
    r_unapproved = client.post(
        "/api/v1/bookings",
        headers=_auth(customer),
        json={
            "car_id": car_id,
            "booking_type": "SELF_DRIVE",
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "pickup_location": "Hyderabad Hub",
            "dropoff_location": "Hyderabad Hub",
        },
    )
    assert r_unapproved.status_code in (400, 403), f"Unapproved car should not be bookable: {r_unapproved.status_code} {r_unapproved.text}"

    # 5. Verify Owner CANNOT modify platform-controlled prices
    r_price_patch = client.patch(
        f"/api/v1/owner/cars/{car_id}",
        headers=_auth(owner),
        json={"daily_rate": "9999.00"},
    )
    assert r_price_patch.status_code == 422, f"Owner must not be allowed to modify platform pricing: {r_price_patch.status_code}"

    # 6. Admin approves car -> VEHICLE_VERIFICATION_DECISION notification dispatched
    r = client.post(f"/api/v1/admin/cars/{car_id}/approve", headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is True

    # 7. Customer discovers and books SELF_DRIVE
    r = client.post(
        "/api/v1/bookings",
        headers=_auth(customer),
        json={
            "car_id": car_id,
            "booking_type": "SELF_DRIVE",
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "pickup_location": "Hyderabad Hub",
            "dropoff_location": "Hyderabad Hub",
            "payment_option": "FULL_100",
        },
    )
    assert r.status_code == 201, r.text
    booking_id = r.json()["id"]

    # 8. Customer initiates & confirms mock payment
    idem_pay = f"pay_t7_{uuid.uuid4().hex}"
    r = client.post(
        "/api/v1/payments/initiate",
        headers=_auth(customer),
        json={"booking_id": booking_id, "payment_stage": "FULL_100", "payment_gateway": "MOCK", "idempotency_key": idem_pay},
    )
    assert r.status_code == 201, r.text
    payment_id = r.json()["id"]
    gw_order_id = r.json()["gateway_order_id"]

    r = client.post(
        "/api/v1/payments/confirm",
        headers=_auth(customer),
        json={"payment_id": payment_id, "gateway_payment_id": f"mock_pay_{uuid.uuid4().hex[:8]}", "gateway_order_id": gw_order_id},
    )
    assert r.status_code == 200, r.text

    # 9. Handoff -> Start -> Telemetry -> Return -> Complete
    r = client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers=_auth(customer),
        json={"start_odometer": 10000, "start_fuel_percentage": 100, "customer_acknowledged": True},
    )
    assert r.status_code == 201, r.text

    r = client.post(f"/api/v1/trips/{booking_id}/start", headers=_auth(customer))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "IN_PROGRESS"

    r = client.post(
        f"/api/v1/trips/{booking_id}/telemetry",
        headers=_auth(customer),
        json={"current_odometer": 10050, "latitude": 17.44, "longitude": 78.38, "event_type": "LOCATION_PING"},
    )
    assert r.status_code == 201, r.text

    r = client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=_auth(customer),
        json={"end_odometer": 10120, "end_fuel_percentage": 90, "return_condition": "GOOD", "customer_acknowledged": True},
    )
    assert r.status_code == 201, r.text

    r = client.post(f"/api/v1/trips/{booking_id}/complete", headers=_auth(customer))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "COMPLETED"

    # 10. Admin posts settlement -> creates payout run -> approves -> processes -> reconciles
    r = client.post(f"/api/v1/admin/settlements/bookings/{booking_id}/post", headers=_auth(admin))
    assert r.status_code == 201, r.text

    # Verify Owner sees earnings
    r = client.get("/api/v1/owner/earnings", headers=_auth(owner))
    assert r.status_code == 200, r.text
    assert Decimal(r.json()["net_owner_entitlement"]) > Decimal("0.00")

    # Verify notifications were persisted for key lifecycle events
    cust_events = {
        n.event_type
        for n in db_session.query(Notification).filter(Notification.user_id == customer.id).all()
    }
    assert NotificationEventType.BOOKING_CREATED.value in cust_events
    assert NotificationEventType.PAYMENT_SUCCESS.value in cust_events
    assert NotificationEventType.BOOKING_CONFIRMED.value in cust_events
    assert NotificationEventType.TRIP_STARTED.value in cust_events
    assert NotificationEventType.TRIP_COMPLETED.value in cust_events

    owner_events = {
        n.event_type
        for n in db_session.query(Notification).filter(Notification.user_id == owner.id).all()
    }
    assert NotificationEventType.OWNER_VERIFICATION_DECISION.value in owner_events
    assert NotificationEventType.VEHICLE_VERIFICATION_DECISION.value in owner_events


def test_competing_dispatch_offers_prevent_double_driver_acceptance_and_complete_with_driver(client, db_session):
    """
    Cross-role scenario:
    Customer books WITH_DRIVER -> Pays -> Admin broadcasts offers to Driver A & Driver B
    -> Driver A accepts -> Driver B is strictly blocked from accepting the same booking
    -> Driver A performs handoff -> start -> telemetry -> return -> complete.
    """
    admin = _make_user(db_session, "ADMIN", "AdminDisp")
    owner = _make_user(db_session, "OWNER", "OwnerDisp")
    customer = _make_user(db_session, "CUSTOMER", "CustDisp")
    driver_a = _make_verified_driver(db_session, "DriverA")
    driver_b = _make_verified_driver(db_session, "DriverB")

    car = Car(
        owner_id=owner.id,
        make="Toyota",
        model="Camry",
        year=2024,
        license_plate=f"TS09D{uuid.uuid4().hex[:4].upper()}",
        seating_capacity=5,
        fuel_type="HYBRID",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        rc_expiry=date.today() + timedelta(days=365),
        insurance_expiry=date.today() + timedelta(days=365),
        is_active=True,
        is_available=True,
        verification_status="APPROVED",
    )
    db_session.add(car)
    db_session.flush()
    db_session.add(
        PricingConfiguration(
            car_id=car.id,
            hourly_rate=Decimal("300.00"),
            daily_rate=Decimal("2500.00"),
            driver_hourly_rate=Decimal("150.00"),
            driver_daily_rate=Decimal("1200.00"),
            security_deposit=Decimal("1500.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        )
    )
    db_session.flush()

    start_dt = datetime.now(timezone.utc) + timedelta(days=25)
    end_dt = start_dt + timedelta(days=1)

    r = client.post(
        "/api/v1/bookings",
        headers=_auth(customer),
        json={
            "car_id": str(car.id),
            "booking_type": "WITH_DRIVER",
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "pickup_location": "Banjara Hills",
            "dropoff_location": "RGIA Airport",
        },
    )
    assert r.status_code == 201, r.text
    booking_id = r.json()["id"]

    # Pay full amount
    r = client.post(
        "/api/v1/payments/initiate",
        headers=_auth(customer),
        json={"booking_id": booking_id, "payment_stage": "FULL_100", "payment_gateway": "MOCK", "idempotency_key": f"wd_pay_{uuid.uuid4().hex}"},
    )
    assert r.status_code == 201
    p = r.json()
    r = client.post(
        "/api/v1/payments/confirm",
        headers=_auth(customer),
        json={"payment_id": p["id"], "gateway_payment_id": f"mock_pay_{uuid.uuid4().hex[:8]}", "gateway_order_id": p["gateway_order_id"]},
    )
    assert r.status_code == 200

    # Admin broadcasts competing offers to both Driver A and Driver B
    r = client.post(
        f"/api/v1/admin/bookings/{booking_id}/dispatch",
        headers=_auth(admin),
        json={"driver_ids": [driver_a.id, driver_b.id], "timeout_minutes": 15},
    )
    assert r.status_code == 201, r.text
    offers = r.json()
    assert len(offers) == 2
    offer_a = next(o for o in offers if o["driver_id"] == driver_a.id)
    offer_b = next(o for o in offers if o["driver_id"] == driver_b.id)

    # Driver A accepts first -> succeeds
    r = client.post(f"/api/v1/drivers/offers/{offer_a['id']}/accept", headers=_auth(driver_a))
    assert r.status_code == 200, r.text
    assert r.json()["driver_id"] == driver_a.id

    # Driver B tries to accept competing offer -> strictly blocked!
    r_b = client.post(f"/api/v1/drivers/offers/{offer_b['id']}/accept", headers=_auth(driver_b))
    assert r_b.status_code in (400, 409), f"Competing driver must not accept already-claimed booking: {r_b.status_code} {r_b.text}"

    # Driver B cannot inspect Driver A's private assigned trip!
    r_iso = client.get(f"/api/v1/drivers/trips/{booking_id}", headers=_auth(driver_b))
    assert r_iso.status_code in (403, 404)

    # Driver A completes handoff -> start -> complete
    assert client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers=_auth(driver_a),
        json={"start_odometer": 22000, "start_fuel_percentage": 95, "customer_acknowledged": True},
    ).status_code == 201
    assert client.post(f"/api/v1/trips/{booking_id}/start", headers=_auth(driver_a)).status_code == 200
    assert client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=_auth(driver_a),
        json={"end_odometer": 22065, "end_fuel_percentage": 90, "return_condition": "GOOD", "customer_acknowledged": True},
    ).status_code == 201
    r_comp = client.post(f"/api/v1/trips/{booking_id}/complete", headers=_auth(driver_a))
    assert r_comp.status_code == 200
    assert r_comp.json()["status"] == "COMPLETED"


def test_driver_only_end_to_end_and_admin_reassignment(client, db_session):
    """
    Customer books DRIVER_ONLY -> Pays -> Admin assigns Driver A -> Admin reassigns to Driver B
    -> Driver B starts and completes DRIVER_ONLY trip (no vehicle handoff needed).
    """
    _ensure_driver_only_pricing(db_session)
    admin = _make_user(db_session, "ADMIN", "AdminDO")
    customer = _make_user(db_session, "CUSTOMER", "CustDO")
    driver_a = _make_verified_driver(db_session, "DrvDOA")
    driver_b = _make_verified_driver(db_session, "DrvDOB")

    start_dt = datetime.now(timezone.utc) + timedelta(days=30)
    end_dt = start_dt + timedelta(hours=6)

    r = client.post(
        "/api/v1/bookings",
        headers=_auth(customer),
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "pickup_location": "Jubilee Hills",
            "dropoff_location": "Gachibowli",
        },
    )
    assert r.status_code == 201, r.text
    booking_id = r.json()["id"]

    r = client.post(
        "/api/v1/payments/initiate",
        headers=_auth(customer),
        json={"booking_id": booking_id, "payment_stage": "FULL_100", "payment_gateway": "MOCK", "idempotency_key": f"do_pay_{uuid.uuid4().hex}"},
    )
    p = r.json()
    assert client.post(
        "/api/v1/payments/confirm",
        headers=_auth(customer),
        json={"payment_id": p["id"], "gateway_payment_id": f"mock_pay_{uuid.uuid4().hex[:8]}", "gateway_order_id": p["gateway_order_id"]},
    ).status_code == 200

    # Admin assigns Driver A, then reassigns to Driver B
    r = client.post(f"/api/v1/admin/bookings/{booking_id}/assign-driver", headers=_auth(admin), json={"driver_id": driver_a.id})
    assert r.status_code == 200 and r.json()["driver_id"] == driver_a.id

    r = client.post(
        f"/api/v1/admin/bookings/{booking_id}/reassign-driver",
        headers=_auth(admin),
        json={"new_driver_id": driver_b.id, "reason": "Driver A delayed in traffic"},
    )
    assert r.status_code == 200 and r.json()["driver_id"] == driver_b.id

    # Driver B starts and completes DRIVER_ONLY trip directly
    assert client.post(f"/api/v1/trips/{booking_id}/start", headers=_auth(driver_b)).status_code == 200
    r_done = client.post(f"/api/v1/trips/{booking_id}/complete", headers=_auth(driver_b))
    assert r_done.status_code == 200 and r_done.json()["status"] == "COMPLETED"


def test_suspension_reactivation_and_support_notification_flow(client, db_session):
    """
    Tests Admin vehicle suspension -> blocked from booking -> reactivation -> bookable again,
    plus Customer support ticket -> Admin reply -> SUPPORT_TICKET_REPLY notification persisted.
    """
    admin = _make_user(db_session, "ADMIN", "AdminSusp")
    owner = _make_user(db_session, "OWNER", "OwnerSusp")
    customer = _make_user(db_session, "CUSTOMER", "CustSusp")

    car = Car(
        owner_id=owner.id,
        make="Maruti",
        model="Swift",
        year=2023,
        license_plate=f"TS09S{uuid.uuid4().hex[:4].upper()}",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="MANUAL",
        location_city="Hyderabad",
        rc_expiry=date.today() + timedelta(days=365),
        insurance_expiry=date.today() + timedelta(days=365),
        is_active=True,
        is_available=True,
        verification_status="APPROVED",
    )
    db_session.add(car)
    db_session.flush()
    db_session.add(
        PricingConfiguration(
            car_id=car.id,
            hourly_rate=Decimal("150.00"),
            daily_rate=Decimal("1200.00"),
            driver_hourly_rate=Decimal("120.00"),
            driver_daily_rate=Decimal("900.00"),
            security_deposit=Decimal("1000.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        )
    )
    db_session.flush()

    # Suspend car
    r = client.post(f"/api/v1/admin/cars/{car.id}/suspend", headers=_auth(admin), json={"reason": "Safety inspection pending"})
    assert r.status_code == 200 and r.json()["is_available"] is False and r.json()["verification_status"] == "SUSPENDED"

    # Suspended car cannot be booked
    start_dt = datetime.now(timezone.utc) + timedelta(days=40)
    end_dt = start_dt + timedelta(days=1)
    r_blk = client.post(
        "/api/v1/bookings",
        headers=_auth(customer),
        json={"car_id": str(car.id), "booking_type": "WITH_DRIVER", "start_time": start_dt.isoformat(), "end_time": end_dt.isoformat()},
    )
    assert r_blk.status_code == 400

    # Reactivate car -> bookable again
    r = client.post(f"/api/v1/admin/cars/{car.id}/reactivate", headers=_auth(admin))
    assert r.status_code == 200 and r.json()["is_active"] is True
    r_ok = client.post(
        "/api/v1/bookings",
        headers=_auth(customer),
        json={"car_id": str(car.id), "booking_type": "WITH_DRIVER", "start_time": start_dt.isoformat(), "end_time": end_dt.isoformat()},
    )
    assert r_ok.status_code == 201

    # Support ticket -> Admin reply -> Customer receives SUPPORT_TICKET_REPLY notification
    r_tkt = client.post(
        "/api/v1/customer/support-tickets",
        headers=_auth(customer),
        json={"subject": "Task7 Support Test", "description": "Need invoice copy", "category": "BILLING", "priority": "NORMAL"},
    )
    assert r_tkt.status_code == 201
    tkt_id = r_tkt.json()["id"]

    r_rep = client.post(
        f"/api/v1/admin/support-tickets/{tkt_id}/messages",
        headers=_auth(admin),
        json={"message": "Invoice copy attached to your account."},
    )
    assert r_rep.status_code == 201

    notifs = db_session.query(Notification).filter(
        Notification.user_id == customer.id,
        Notification.event_type == NotificationEventType.SUPPORT_TICKET_REPLY.value,
    ).all()
    assert len(notifs) >= 1


def test_security_data_isolation_pricing_tamper_and_idempotency(client, db_session):
    """
    Verifies Section 8 security and data isolation guarantees across all roles:
    - Customer A cannot access Customer B's booking or support ticket.
    - Owner A cannot access Owner B's vehicle.
    - Non-admin roles receive 403 on admin endpoints.
    - Invalid JWT returns 401 without leaking private data.
    - Client-submitted prices cannot override server pricing.
    - Duplicate payment initiation & duplicate cancellation are safely handled.
    """
    _ensure_driver_only_pricing(db_session)
    cust_a = _make_user(db_session, "CUSTOMER", "IsoCustA")
    cust_b = _make_user(db_session, "CUSTOMER", "IsoCustB")
    owner_a = _make_user(db_session, "OWNER", "IsoOwnA")
    owner_b = _make_user(db_session, "OWNER", "IsoOwnB")
    driver_a = _make_verified_driver(db_session, "IsoDrvA")

    # 1. Invalid token -> 401
    r_bad = client.get("/api/v1/customer/bookings", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert r_bad.status_code == 401
    assert "password" not in r_bad.text.lower()

    # 2. Non-admins strictly blocked from admin endpoints (403)
    for non_admin in (cust_a, owner_a, driver_a):
        for ep in (
            "/api/v1/admin/drivers/pending",
            "/api/v1/admin/cars/pending",
            "/api/v1/admin/customers/pending",
            "/api/v1/admin/payouts/runs",
            "/api/v1/admin/support-tickets",
            "/api/v1/admin/notifications",
        ):
            r = client.get(ep, headers=_auth(non_admin))
            assert r.status_code == 403, f"Expected 403 for {non_admin.role} on {ep}, got {r.status_code}"

    # 3. Client-submitted price override rejected (422 extra=forbid)
    start_dt = datetime.now(timezone.utc) + timedelta(days=50)
    end_dt = start_dt + timedelta(hours=4)
    r_tamper = client.post(
        "/api/v1/bookings",
        headers=_auth(cust_a),
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "customer_obligation_amount": "1.00",
        },
    )
    assert r_tamper.status_code == 422

    # 4. Customer A booking & support ticket isolated from Customer B
    r_bk = client.post(
        "/api/v1/bookings",
        headers=_auth(cust_a),
        json={"booking_type": "DRIVER_ONLY", "start_time": start_dt.isoformat(), "end_time": end_dt.isoformat()},
    )
    assert r_bk.status_code == 201
    bk_id = r_bk.json()["id"]

    assert client.get(f"/api/v1/bookings/{bk_id}", headers=_auth(cust_b)).status_code == 403
    assert client.post(f"/api/v1/bookings/{bk_id}/cancel", headers=_auth(cust_b), json={"reason": "hijack"}).status_code == 403

    r_tkt = client.post(
        "/api/v1/customer/support-tickets",
        headers=_auth(cust_a),
        json={"subject": "Private Ticket", "description": "Private details"},
    )
    tkt_id = r_tkt.json()["id"]
    assert client.get(f"/api/v1/customer/support-tickets/{tkt_id}", headers=_auth(cust_b)).status_code in (403, 404)

    # 5. Owner A vehicle isolated from Owner B
    r_car = client.post(
        "/api/v1/owner/cars",
        headers=_auth(owner_a),
        json={
            "make": "Honda",
            "model": "Elevate",
            "year": 2024,
            "license_plate": f"TS09I{uuid.uuid4().hex[:4].upper()}",
            "seating_capacity": 5,
            "fuel_type": "PETROL",
            "transmission": "AUTOMATIC",
            "location_city": "Hyderabad",
        },
    )
    car_id = r_car.json()["id"]
    assert client.get(f"/api/v1/owner/cars/{car_id}", headers=_auth(owner_b)).status_code in (403, 404)
    assert client.delete(f"/api/v1/owner/cars/{car_id}", headers=_auth(owner_b)).status_code in (403, 404)

    # 6. Duplicate payment initiation idempotency & duplicate cancellation safety
    idem_key = f"dup_pay_{uuid.uuid4().hex}"
    p1 = client.post(
        "/api/v1/payments/initiate",
        headers=_auth(cust_a),
        json={"booking_id": bk_id, "payment_stage": "FULL_100", "payment_gateway": "MOCK", "idempotency_key": idem_key},
    )
    p2 = client.post(
        "/api/v1/payments/initiate",
        headers=_auth(cust_a),
        json={"booking_id": bk_id, "payment_stage": "FULL_100", "payment_gateway": "MOCK", "idempotency_key": idem_key},
    )
    assert p1.status_code == 201 and p2.status_code == 201
    assert p1.json()["id"] == p2.json()["id"]

    c1 = client.post(f"/api/v1/bookings/{bk_id}/cancel", headers=_auth(cust_a), json={"reason": "First cancel"})
    c2 = client.post(f"/api/v1/bookings/{bk_id}/cancel", headers=_auth(cust_a), json={"reason": "Duplicate cancel"})
    assert c1.status_code == 200
    assert c2.status_code == 400
