from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi import status
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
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
    client = TestClient(app, raise_server_exceptions=False)
    yield client
    app.dependency_overrides.clear()


def _make_user(db: Session, role: str, tag: str) -> User:
    u = User(
        first_name="Task12",
        last_name=tag,
        email=f"t12_{tag.lower()}_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash=hash_password("Task12Pass!123"),
        role=role,
        is_active=True,
        email_verified=True,
    )
    db.add(u)
    db.flush()
    return u


def _make_approved_car_and_pricing(db: Session, owner_id: int) -> Car:
    car = Car(
        id=uuid.uuid4(),
        owner_id=owner_id,
        make="Toyota",
        model="Glanza V",
        year=2024,
        license_plate=f"TS09T{uuid.uuid4().hex[:5].upper()}",
        category="HATCHBACK",
        color="Silver",
        seating_capacity=5,
        fuel_type="Petrol",
        transmission="Automatic",
        location_city="Hyderabad",
        rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        verification_status="APPROVED",
        is_active=True,
        is_available=True,
    )
    db.add(car)
    db.flush()
    db.add(
        PricingConfiguration(
            id=uuid.uuid4(),
            car_id=car.id,
            category="HATCHBACK",
            hourly_rate=Decimal("180.00"),
            daily_rate=Decimal("1800.00"),
            driver_hourly_rate=Decimal("140.00"),
            driver_daily_rate=Decimal("1000.00"),
            security_deposit=Decimal("0.00"),
            platform_fee_percentage=Decimal("10.00"),
            tax_percentage=Decimal("5.00"),
            is_active=True,
        )
    )
    db.flush()
    return car


def _ensure_driver_only_pricing(db: Session) -> None:
    existing = db.execute(
        select(PricingConfiguration).where(
            PricingConfiguration.car_id.is_(None),
            PricingConfiguration.category.is_(None),
            PricingConfiguration.is_active == True,
        )
    ).scalars().first()
    if not existing:
        db.add(
            PricingConfiguration(
                id=uuid.uuid4(),
                car_id=None,
                category=None,
                hourly_rate=Decimal("200.00"),
                daily_rate=Decimal("2000.00"),
                driver_hourly_rate=Decimal("150.00"),
                driver_daily_rate=Decimal("1200.00"),
                security_deposit=Decimal("0.00"),
                platform_fee_percentage=Decimal("10.00"),
                tax_percentage=Decimal("5.00"),
                is_active=True,
            )
        )
        db.flush()


def _make_verified_driver(db: Session, tag: str) -> User:
    u = _make_user(db, "DRIVER", tag)
    prof = DriverProfile(
        id=uuid.uuid4(),
        user_id=u.id,
        license_number=f"DLT12{uuid.uuid4().hex[:8].upper()}",
        license_expiry_date=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        experience_years=5,
        is_verified=True,
        is_available=True,
    )
    db.add(prof)
    db.flush()
    return u


def _pay_booking_success(api_client: TestClient, cust_h: dict, booking_id: str, suffix: str) -> None:
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        headers=cust_h,
        json={
            "booking_id": booking_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t12_pay_{suffix}_{uuid.uuid4().hex[:6]}",
        },
    )
    assert init_res.status_code == status.HTTP_201_CREATED, init_res.text
    payment_id = init_res.json()["id"]
    sim_res = api_client.post(
        f"/api/v1/payments/{payment_id}/demo-outcome",
        headers=cust_h,
        json={
            "outcome": "SUCCESS",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t12_ok_{suffix}_{uuid.uuid4().hex[:6]}",
        },
    )
    assert sim_res.status_code == status.HTTP_200_OK, sim_res.text


def test_task12_earnings_exclude_cancelled_and_unpaid_bookings(
    api_client: TestClient,
    db_session: Session,
):
    """Owner & Driver earnings totals must exclude cancelled, unpaid, or refunded bookings."""
    customer = _make_user(db_session, "CUSTOMER", "EarnCust")
    owner = _make_user(db_session, "CAR_OWNER", "EarnOwner")
    driver = _make_verified_driver(db_session, "EarnDrv")
    car = _make_approved_car_and_pricing(db_session, owner.id)

    now = datetime.now(timezone.utc)
    # Owner bookings: 1 COMPLETED (2500), 1 CANCELLED (4000), 1 PENDING unpaid (3000)
    db_session.add_all([
        Booking(
            id=uuid.uuid4(),
            customer_id=customer.id,
            car_id=car.id,
            owner_of_record_id=owner.id,
            booking_type="SELF_DRIVE",
            status="COMPLETED",
            start_time=now - timedelta(days=3),
            end_time=now - timedelta(days=2),
            pickup_location="Hyd",
            dropoff_location="Hyd",
            payment_option="FULL_100",
            payment_stage="FULLY_PAID",
            base_rental_amount=Decimal("2500.00"),
            driver_charge=Decimal("0.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("250.00"),
            security_deposit_amount=Decimal("0.00"),
            customer_obligation_amount=Decimal("2750.00"),
            amount_collected_by_gocars=Decimal("2750.00"),
            amount_paid=Decimal("2750.00"),
            amount_due=Decimal("0.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("2750.00"),
        ),
        Booking(
            id=uuid.uuid4(),
            customer_id=customer.id,
            car_id=car.id,
            owner_of_record_id=owner.id,
            booking_type="SELF_DRIVE",
            status="CANCELLED",
            start_time=now + timedelta(days=3),
            end_time=now + timedelta(days=5),
            pickup_location="Hyd",
            dropoff_location="Hyd",
            payment_option="FULL_100",
            payment_stage="REFUNDED",
            base_rental_amount=Decimal("4000.00"),
            driver_charge=Decimal("0.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("400.00"),
            security_deposit_amount=Decimal("0.00"),
            customer_obligation_amount=Decimal("4400.00"),
            amount_collected_by_gocars=Decimal("4400.00"),
            amount_paid=Decimal("4400.00"),
            amount_due=Decimal("0.00"),
            amount_refunded=Decimal("4400.00"),
            net_paid=Decimal("0.00"),
        ),
        Booking(
            id=uuid.uuid4(),
            customer_id=customer.id,
            car_id=car.id,
            owner_of_record_id=owner.id,
            booking_type="SELF_DRIVE",
            status="PENDING",
            start_time=now + timedelta(days=7),
            end_time=now + timedelta(days=9),
            pickup_location="Hyd",
            dropoff_location="Hyd",
            payment_option="FULL_100",
            payment_stage="UNPAID",
            base_rental_amount=Decimal("3000.00"),
            driver_charge=Decimal("0.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("300.00"),
            security_deposit_amount=Decimal("0.00"),
            customer_obligation_amount=Decimal("3300.00"),
            amount_collected_by_gocars=Decimal("0.00"),
            amount_paid=Decimal("0.00"),
            amount_due=Decimal("3300.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("0.00"),
        ),
        # Driver bookings: 1 COMPLETED (1200), 1 CANCELLED (2000)
        Booking(
            id=uuid.uuid4(),
            customer_id=customer.id,
            driver_id=driver.id,
            booking_type="DRIVER_ONLY",
            status="COMPLETED",
            start_time=now - timedelta(days=4),
            end_time=now - timedelta(days=3),
            pickup_location="Hyd",
            dropoff_location="Hyd",
            payment_option="FULL_100",
            payment_stage="FULLY_PAID",
            base_rental_amount=Decimal("0.00"),
            driver_charge=Decimal("1200.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("120.00"),
            security_deposit_amount=Decimal("0.00"),
            customer_obligation_amount=Decimal("1320.00"),
            amount_collected_by_gocars=Decimal("1320.00"),
            amount_paid=Decimal("1320.00"),
            amount_due=Decimal("0.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("1320.00"),
        ),
        Booking(
            id=uuid.uuid4(),
            customer_id=customer.id,
            driver_id=driver.id,
            booking_type="DRIVER_ONLY",
            status="CANCELLED",
            start_time=now + timedelta(days=4),
            end_time=now + timedelta(days=6),
            pickup_location="Hyd",
            dropoff_location="Hyd",
            payment_option="FULL_100",
            payment_stage="UNPAID",
            base_rental_amount=Decimal("0.00"),
            driver_charge=Decimal("2000.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("200.00"),
            security_deposit_amount=Decimal("0.00"),
            customer_obligation_amount=Decimal("2200.00"),
            amount_collected_by_gocars=Decimal("0.00"),
            amount_paid=Decimal("0.00"),
            amount_due=Decimal("2200.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("0.00"),
        ),
    ])
    db_session.flush()

    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id, 'OWNER')}"}
    driver_h = {"Authorization": f"Bearer {create_access_token(driver.id, 'DRIVER')}"}

    own_res = api_client.get("/api/v1/owner/earnings", headers=owner_h)
    assert own_res.status_code == 200
    own_data = own_res.json()
    assert own_data["total_bookings"] == 1
    assert Decimal(str(own_data["gross_rental_earnings"])) == Decimal("2500.00")
    assert Decimal(str(own_data["net_owner_entitlement"])) == Decimal("2500.00")
    assert Decimal(str(own_data["remaining_payable_amount"])) == Decimal("2500.00")

    drv_res = api_client.get("/api/v1/drivers/me/earnings", headers=driver_h)
    assert drv_res.status_code == 200
    drv_data = drv_res.json()
    assert drv_data["total_bookings"] == 1
    assert Decimal(str(drv_data["total_driver_charges"])) == Decimal("1200.00")
    assert Decimal(str(drv_data["net_driver_entitlement"])) == Decimal("1200.00")
    assert Decimal(str(drv_data["remaining_payable_amount"])) == Decimal("1200.00")


def test_task12_cancellation_fee_cap_ledger_recognition_and_refund_rbac(
    api_client: TestClient,
    db_session: Session,
):
    """Cancellation within 6h retains fee in REVENUE_PLATFORM_COMMISSION, blocks excess refunds, and enforces RBAC on GET refunds."""
    _ensure_driver_only_pricing(db_session)
    customer = _make_user(db_session, "CUSTOMER", "CancCust")
    other_customer = _make_user(db_session, "CUSTOMER", "CancOther")
    admin = _make_user(db_session, "ADMIN", "CancAdmin")

    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}
    other_h = {"Authorization": f"Bearer {create_access_token(other_customer.id, 'CUSTOMER')}"}
    admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    # Booking starting in 3 hours triggers fallback 50% cancellation fee / 50% refund
    start_dt = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(second=0, microsecond=0)
    end_dt = start_dt + timedelta(hours=4)

    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "pickup_location": "Madhapur",
            "dropoff_location": "Gachibowli",
            "payment_option": "FULL_100",
        },
    )
    assert bk_res.status_code == 201, bk_res.text
    booking_id = bk_res.json()["id"]
    paid_amount = Decimal(bk_res.json()["customer_obligation_amount"])
    _pay_booking_success(api_client, cust_h, booking_id, "canc_fee")

    canc_res = api_client.post(
        f"/api/v1/bookings/{booking_id}/cancel",
        headers=cust_h,
        json={"reason": "Last minute schedule conflict"},
    )
    assert canc_res.status_code == 200, canc_res.text
    canc_data = canc_res.json()
    fee = Decimal(canc_data["cancellation_fee"])
    eligible_refund = Decimal(canc_data["refund_amount"])
    assert fee > Decimal("0.00")
    assert eligible_refund > Decimal("0.00")
    assert fee + eligible_refund == paid_amount

    # Process eligible refund with fixed idempotency key
    ref_key = f"t12_ref_{uuid.uuid4().hex[:8]}"
    r1 = api_client.post(
        "/api/v1/refunds",
        headers=cust_h,
        json={
            "booking_id": booking_id,
            "amount": str(eligible_refund),
            "reason": "Last minute schedule conflict",
            "idempotency_key": ref_key,
        },
    )
    assert r1.status_code == 200, r1.text
    assert Decimal(r1.json()["amount"]) == eligible_refund

    # Idempotent replay returns identical record without duplicate ledger entry
    r_replay = api_client.post(
        "/api/v1/refunds",
        headers=cust_h,
        json={
            "booking_id": booking_id,
            "amount": str(eligible_refund),
            "reason": "Last minute schedule conflict",
            "idempotency_key": ref_key,
        },
    )
    assert r_replay.status_code == 200
    assert r_replay.json()["id"] == r1.json()["id"]

    # Attempting to refund the retained cancellation fee with a NEW key is rejected
    r_excess = api_client.post(
        "/api/v1/refunds",
        headers=cust_h,
        json={
            "booking_id": booking_id,
            "amount": str(fee),
            "reason": "Attempt fee refund",
            "idempotency_key": f"t12_fee_hijack_{uuid.uuid4().hex[:6]}",
        },
    )
    assert r_excess.status_code in (400, 422)

    # Ledger balance reconciliation: customer hold == 0, platform revenue == fee, cash == fee
    hold_bal = db_session.execute(
        select(func.coalesce(func.sum(FinancialTransactionLine.credit - FinancialTransactionLine.debit), Decimal("0.00")))
        .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
        .where(
            FinancialTransaction.booking_id == uuid.UUID(booking_id),
            FinancialTransactionLine.account_code == "LIABILITY_CUSTOMER_HOLD",
        )
    ).scalar_one()
    rev_bal = db_session.execute(
        select(func.coalesce(func.sum(FinancialTransactionLine.credit - FinancialTransactionLine.debit), Decimal("0.00")))
        .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
        .where(
            FinancialTransaction.booking_id == uuid.UUID(booking_id),
            FinancialTransactionLine.account_code == "REVENUE_PLATFORM_COMMISSION",
        )
    ).scalar_one()
    assert hold_bal == Decimal("0.00")
    assert rev_bal == fee

    # GET /api/v1/refunds/booking/{booking_id}: owner customer & admin allowed; other customer 403
    assert len(api_client.get(f"/api/v1/refunds/booking/{booking_id}", headers=cust_h).json()) == 1
    assert len(api_client.get(f"/api/v1/refunds/booking/{booking_id}", headers=admin_h).json()) == 1
    assert api_client.get(f"/api/v1/refunds/booking/{booking_id}", headers=other_h).status_code == 403


def test_task12_three_booking_models_settlement_and_payout_materialization(
    api_client: TestClient,
    db_session: Session,
):
    """Completed SELF_DRIVE, DRIVER_ONLY, and WITH_DRIVER bookings settle cleanly and materialize into PayoutRuns without manual Settlement creation."""
    _ensure_driver_only_pricing(db_session)
    customer = _make_user(db_session, "CUSTOMER", "AllCust")
    owner = _make_user(db_session, "CAR_OWNER", "AllOwner")
    driver = _make_verified_driver(db_session, "AllDrv")
    admin = _make_user(db_session, "ADMIN", "AllAdmin")
    car = _make_approved_car_and_pricing(db_session, owner.id)

    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}
    drv_h = {"Authorization": f"Bearer {create_access_token(driver.id, 'DRIVER')}"}
    admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    base_t = (datetime.now(timezone.utc) + timedelta(days=20)).replace(minute=0, second=0, microsecond=0)

    # 1. SELF_DRIVE lifecycle
    b_self = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(car.id),
            "start_time": base_t.isoformat(),
            "end_time": (base_t + timedelta(days=1)).isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert b_self.status_code == 201, b_self.text
    self_id = b_self.json()["id"]
    _pay_booking_success(api_client, cust_h, self_id, "self")
    assert api_client.post(f"/api/v1/trips/{self_id}/handoff", headers=cust_h, json={"start_odometer": 1000, "start_fuel_percentage": 100, "customer_acknowledged": True}).status_code in (200, 201)
    assert api_client.post(f"/api/v1/trips/{self_id}/start", headers=cust_h).status_code == 200
    assert api_client.post(f"/api/v1/trips/{self_id}/return", headers=cust_h, json={"end_odometer": 1080, "end_fuel_percentage": 90, "return_condition": "GOOD", "customer_acknowledged": True}).status_code in (200, 201)
    assert api_client.post(f"/api/v1/trips/{self_id}/complete", headers=cust_h).status_code == 200

    # 2. DRIVER_ONLY lifecycle (must NOT require car handoff/return)
    b_drv = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": (base_t + timedelta(days=3)).isoformat(),
            "end_time": (base_t + timedelta(days=4)).isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert b_drv.status_code == 201, b_drv.text
    drv_id = b_drv.json()["id"]
    assert b_drv.json()["car_id"] is None
    _pay_booking_success(api_client, cust_h, drv_id, "drv")
    assert api_client.post(f"/api/v1/admin/bookings/{drv_id}/assign-driver", headers=admin_h, json={"driver_id": driver.id}).status_code == 200
    assert api_client.post(f"/api/v1/trips/{drv_id}/start", headers=drv_h).status_code == 200
    assert api_client.post(f"/api/v1/trips/{drv_id}/complete", headers=drv_h).status_code == 200

    # 3. WITH_DRIVER lifecycle
    b_with = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "WITH_DRIVER",
            "car_id": str(car.id),
            "start_time": (base_t + timedelta(days=6)).isoformat(),
            "end_time": (base_t + timedelta(days=7)).isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert b_with.status_code == 201, b_with.text
    with_id = b_with.json()["id"]
    _pay_booking_success(api_client, cust_h, with_id, "with")
    assert api_client.post(f"/api/v1/admin/bookings/{with_id}/assign-driver", headers=admin_h, json={"driver_id": driver.id}).status_code == 200
    assert api_client.post(f"/api/v1/trips/{with_id}/handoff", headers=drv_h, json={"start_odometer": 2000, "start_fuel_percentage": 100, "customer_acknowledged": True}).status_code in (200, 201)
    assert api_client.post(f"/api/v1/trips/{with_id}/start", headers=drv_h).status_code == 200
    assert api_client.post(f"/api/v1/trips/{with_id}/telemetry", headers=drv_h, json={"current_odometer": 2030, "event_type": "GPS_CHECKPOINT", "notes": "En route"}).status_code in (200, 201)
    assert api_client.post(f"/api/v1/trips/{with_id}/return", headers=drv_h, json={"end_odometer": 2090, "end_fuel_percentage": 85, "return_condition": "GOOD", "customer_acknowledged": True}).status_code in (200, 201)
    assert api_client.post(f"/api/v1/trips/{with_id}/complete", headers=drv_h).status_code == 200

    # Settle all 3 bookings
    s_self = api_client.post(f"/api/v1/admin/settlements/bookings/{self_id}/post", headers=admin_h)
    s_drv = api_client.post(f"/api/v1/admin/settlements/bookings/{drv_id}/post", headers=admin_h)
    s_with = api_client.post(f"/api/v1/admin/settlements/bookings/{with_id}/post", headers=admin_h)
    assert s_self.status_code == 201 and s_drv.status_code == 201 and s_with.status_code == 201

    assert Decimal(s_self.json()["owner_payable_recorded"]) == Decimal("1800.00")
    assert Decimal(s_self.json()["driver_payable_recorded"]) == Decimal("0.00")
    assert Decimal(s_drv.json()["owner_payable_recorded"]) == Decimal("0.00")
    assert Decimal(s_drv.json()["driver_payable_recorded"]) == Decimal("1200.00")
    assert Decimal(s_with.json()["owner_payable_recorded"]) == Decimal("1800.00")
    assert Decimal(s_with.json()["driver_payable_recorded"]) == Decimal("1000.00")

    # Create Payout Run -> auto-materializes settlements -> Approve -> Process -> Reconcile
    p_start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    p_end = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    run_res = api_client.post(
        "/api/v1/admin/payouts/runs",
        headers=admin_h,
        json={"period_start": p_start, "period_end": p_end, "currency": "INR"},
    )
    assert run_res.status_code == 201, run_res.text
    run_id = run_res.json()["id"]
    assert run_res.json()["total_partners"] == 2
    assert Decimal(str(run_res.json()["total_net_amount"])) == Decimal("5800.00")

    assert api_client.post(f"/api/v1/admin/payouts/runs/{run_id}/approve", headers=admin_h).status_code == 200
    proc_res = api_client.post(f"/api/v1/admin/payouts/runs/{run_id}/process", headers=admin_h)
    assert proc_res.status_code == 200, proc_res.text
    assert proc_res.json()["status"] == "SETTLED"

    # Reconcile via empty confirmations payload (default UI behavior) -> matches both banking refs cleanly
    rec_res = api_client.post(f"/api/v1/admin/payouts/runs/{run_id}/reconcile", headers=admin_h, json={"confirmations": []})
    assert rec_res.status_code == 200, rec_res.text
    assert rec_res.json()["matched_count"] == 2
    assert rec_res.json()["mismatch_count"] == 0

    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id, 'OWNER')}"}
    own_payouts = api_client.get("/api/v1/owner/payouts", headers=owner_h).json()
    drv_payouts = api_client.get("/api/v1/drivers/payouts", headers=drv_h).json()
    assert len(own_payouts) == 1 and Decimal(str(own_payouts[0]["net_amount"])) == Decimal("3600.00")
    assert len(drv_payouts) == 1 and Decimal(str(drv_payouts[0]["net_amount"])) == Decimal("2200.00")

    # Verify GL balance holds across all financial transactions for these bookings
    for bid_str in (self_id, drv_id, with_id):
        txs = db_session.scalars(
            select(FinancialTransaction).where(FinancialTransaction.booking_id == uuid.UUID(bid_str))
        ).all()
        assert len(txs) >= 2
        for tx in txs:
            assert sum(l.debit for l in tx.lines) == sum(l.credit for l in tx.lines)

    # Ineligible cancellation of COMPLETED bookings must be rejected
    assert api_client.post(f"/api/v1/bookings/{self_id}/cancel", headers=cust_h, json={"reason": "Too late"}).status_code == 400
    assert api_client.post(f"/api/v1/bookings/{drv_id}/cancel", headers=cust_h, json={"reason": "Too late"}).status_code == 400

    # Payment lifecycle outcomes & idempotent retry verification on fresh booking
    b_pay = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "DRIVER_ONLY",
            "start_time": (base_t + timedelta(days=10)).isoformat(),
            "end_time": (base_t + timedelta(days=11)).isoformat(),
            "payment_option": "FULL_100",
        },
    ).json()
    pay_bk_id = b_pay["id"]

    # FAILED + CANCELLED must NOT confirm booking
    for idx, outcome in enumerate(("FAILED", "CANCELLED")):
        p_try = api_client.post(
            "/api/v1/payments/initiate",
            headers=cust_h,
            json={
                "booking_id": pay_bk_id,
                "payment_stage": "FULL_100",
                "payment_gateway": "MOCK",
                "payment_method": "DEMO_UPI",
                "idempotency_key": f"t12_o_{idx}_{uuid.uuid4().hex[:6]}",
            },
        )
        assert p_try.status_code == 201
        res_o = api_client.post(
            f"/api/v1/payments/{p_try.json()['id']}/demo-outcome",
            headers=cust_h,
            json={"outcome": outcome, "payment_method": "DEMO_UPI"},
        )
        assert res_o.status_code == 200
        assert res_o.json()["status"] == outcome
        bk_state = api_client.get(f"/api/v1/bookings/{pay_bk_id}", headers=cust_h).json()
        assert bk_state["status"] in ("PENDING", "AWAITING_PAYMENT")
        assert Decimal(bk_state["amount_paid"]) == Decimal("0.00")

    # PENDING -> retry -> SUCCESS -> duplicate SUCCESS replay
    p_retry = api_client.post(
        "/api/v1/payments/initiate",
        headers=cust_h,
        json={
            "booking_id": pay_bk_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t12_pend_{uuid.uuid4().hex[:6]}",
        },
    ).json()
    assert api_client.post(
        f"/api/v1/payments/{p_retry['id']}/demo-outcome",
        headers=cust_h,
        json={"outcome": "PENDING", "payment_method": "DEMO_CARD"},
    ).json()["status"] == "PENDING"
    assert api_client.get(f"/api/v1/bookings/{pay_bk_id}", headers=cust_h).json()["status"] in ("PENDING", "AWAITING_PAYMENT")

    ok_idem = f"t12_ok_replay_{uuid.uuid4().hex[:6]}"
    s1 = api_client.post(
        f"/api/v1/payments/{p_retry['id']}/demo-outcome",
        headers=cust_h,
        json={"outcome": "SUCCESS", "payment_method": "DEMO_CARD", "idempotency_key": ok_idem},
    )
    s2 = api_client.post(
        f"/api/v1/payments/{p_retry['id']}/demo-outcome",
        headers=cust_h,
        json={"outcome": "SUCCESS", "payment_method": "DEMO_CARD", "idempotency_key": ok_idem},
    )
    assert s1.status_code == 200 and s2.status_code == 200
    assert s1.json()["id"] == s2.json()["id"]
    final_bk = api_client.get(f"/api/v1/bookings/{pay_bk_id}", headers=cust_h).json()
    assert final_bk["status"] == "CONFIRMED"
    assert Decimal(final_bk["amount_paid"]) == Decimal(final_bk["customer_obligation_amount"])
    assert db_session.execute(
        select(func.count(FinancialTransaction.id)).where(
            FinancialTransaction.booking_id == uuid.UUID(pay_bk_id),
            FinancialTransaction.transaction_type == "CUSTOMER_PAYMENT",
        )
    ).scalar_one() == 1
