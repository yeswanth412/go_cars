"""
GoCars Task 19 Regression Test Suite:
Financial & Post-Trip Integrity Hardening.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi import status
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import IdempotencyConflictError, RefundError, RefundExceedsPaymentError
from app.core.security import hash_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentStage,
    PayoutEffect,
    RecipientType,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.pricing import PricingConfiguration
from app.models.settlement import SettlementAdjustment
from app.models.trip import TripHandoff, TripReturn
from app.models.user import User
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate
from app.services.ledger_service import LedgerService
from app.services.owner_service import OwnerService
from app.services.payout_service import PayoutService
from app.services.refund_service import RefundService
from app.services.settlement_service import SettlementService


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
        first_name="Task19",
        last_name=tag,
        email=f"t19_{tag.lower()}_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash=hash_password("Task19Pass!123"),
        role=role,
        is_active=True,
        email_verified=True,
    )
    db.add(u)
    db.flush()
    return u


def _make_car_with_pricing(
    db: Session,
    owner_id: int,
    *,
    category: str = "SUV",
    daily_rate: Decimal = Decimal("3000.00"),
    hourly_rate: Decimal = Decimal("300.00"),
    included_km_per_day: int = 280,
    included_km_per_hour: int = 22,
    extra_km_rate: Decimal = Decimal("18.00"),
    platform_fee_pct: Decimal = Decimal("10.00"),
    tax_pct: Decimal = Decimal("5.00"),
    security_deposit: Decimal = Decimal("2500.00"),
    odometer_km: int = 10000,
) -> Car:
    car = Car(
        id=uuid.uuid4(),
        owner_id=owner_id,
        make="Mahindra",
        model="XUV700",
        year=2024,
        license_plate=f"TS19{uuid.uuid4().hex[:5].upper()}",
        vin=f"VIN19{uuid.uuid4().hex[:11].upper()}",
        category=category,
        color="White",
        seating_capacity=7,
        fuel_type="Diesel",
        transmission="Automatic",
        location_city="Hyderabad",
        odometer_km=odometer_km,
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
            category=category,
            hourly_rate=hourly_rate,
            daily_rate=daily_rate,
            driver_hourly_rate=Decimal("150.00"),
            driver_daily_rate=Decimal("1200.00"),
            security_deposit=security_deposit,
            platform_fee_percentage=platform_fee_pct,
            tax_percentage=tax_pct,
            included_km_per_day=included_km_per_day,
            included_km_per_hour=included_km_per_hour,
            extra_km_rate=extra_km_rate,
            is_active=True,
        )
    )
    db.flush()
    return car


def _pay_booking_full_demo(api_client: TestClient, headers: dict, booking_id: str, stage: str = "FULL_100") -> dict:
    init_res = api_client.post(
        "/api/v1/payments/initiate",
        headers=headers,
        json={
            "booking_id": booking_id,
            "payment_stage": stage,
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t19_init_{stage}_{uuid.uuid4().hex[:10]}",
        },
    )
    assert init_res.status_code == 201, init_res.text
    pay_id = init_res.json()["id"]
    demo_res = api_client.post(
        f"/api/v1/payments/{pay_id}/demo-outcome",
        headers=headers,
        json={
            "outcome": "SUCCESS",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t19_demo_{stage}_{uuid.uuid4().hex[:10]}",
        },
    )
    assert demo_res.status_code == 200, demo_res.text
    return demo_res.json()


def _acct_balance_for_booking(db: Session, booking_id: uuid.UUID, account_code: str) -> Decimal:
    return db.execute(
        select(func.coalesce(func.sum(FinancialTransactionLine.credit - FinancialTransactionLine.debit), Decimal("0.00")))
        .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
        .where(
            FinancialTransaction.booking_id == booking_id,
            FinancialTransactionLine.account_code == account_code,
        )
    ).scalar_one()


# ==============================================================================
# 1. Damage Approval, Inspection Immutability & Mandatory Return Tests
# ==============================================================================


def test_task19_customer_cannot_approve_own_damage_and_admin_review_gating(
    api_client: TestClient,
    db_session: Session,
):
    customer = _make_user(db_session, "CUSTOMER", "DmgCust")
    owner = _make_user(db_session, "CAR_OWNER", "DmgOwn")
    admin = _make_user(db_session, "ADMIN", "DmgAdm")
    car = _make_car_with_pricing(db_session, owner.id, security_deposit=Decimal("2500.00"))

    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}
    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id, 'OWNER')}"}
    admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    start_dt = (datetime.now(timezone.utc) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=1)

    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(car.id),
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert bk_res.status_code == 201, bk_res.text
    booking_id = bk_res.json()["id"]
    _pay_booking_full_demo(api_client, cust_h, booking_id)

    assert api_client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers=cust_h,
        json={"start_odometer": 10000, "start_fuel_percentage": 100, "customer_acknowledged": True},
    ).status_code == 201
    assert api_client.post(f"/api/v1/trips/{booking_id}/start", headers=cust_h).status_code == 200

    # Customer cannot bypass mandatory return inspection via ?require_return=false
    r_bypass = api_client.post(f"/api/v1/trips/{booking_id}/complete?require_return=false", headers=cust_h)
    assert r_bypass.status_code == 400

    # Customer cannot submit/approve their own non-zero damage charge -> 403 Forbidden
    r_self_dmg = api_client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=cust_h,
        json={
            "end_odometer": 10100,
            "end_fuel_percentage": 90,
            "return_condition": "DAMAGED",
            "new_damage_observations": "Self-assessed minor bumper mark",
            "new_damage_charge": 1.00,
        },
    )
    assert r_self_dmg.status_code == 403

    # Owner submits return with damage claim 1000.00 -> enters PENDING_REVIEW with new_damage_charge=0.00
    r_owner_ret = api_client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=owner_h,
        json={
            "end_odometer": 10100,
            "end_fuel_percentage": 90,
            "return_condition": "DAMAGED",
            "new_damage_observations": "Deep scratch on front bumper",
            "new_damage_charge": 1000.00,
        },
    )
    assert r_owner_ret.status_code == 201, r_owner_ret.text
    ret_body = r_owner_ret.json()
    assert ret_body["damage_review_status"] == "PENDING_REVIEW"
    assert Decimal(str(ret_body["claimed_damage_charge"])) == Decimal("1000.00")
    assert Decimal(str(ret_body["new_damage_charge"])) == Decimal("0.00")

    # Completion and deposit release are both blocked while PENDING_REVIEW
    assert api_client.post(f"/api/v1/trips/{booking_id}/complete", headers=cust_h).status_code == 409
    with pytest.raises(RefundError):
        RefundService(db_session).release_security_deposit(uuid.UUID(booking_id))

    # Customer/owner cannot review damage claims -> 403
    assert api_client.post(
        f"/api/v1/admin/trips/{booking_id}/damage-review",
        headers=owner_h,
        json={"decision": "APPROVED", "approved_damage_charge": 1000.00},
    ).status_code == 403

    # Admin reviews and approves 800.00 with notes
    r_rev = api_client.post(
        f"/api/v1/admin/trips/{booking_id}/damage-review",
        headers=admin_h,
        json={
            "decision": "APPROVED",
            "approved_damage_charge": 800.00,
            "review_notes": "Verified repair quote for front bumper scratch",
        },
    )
    assert r_rev.status_code == 200, r_rev.text
    rev_body = r_rev.json()
    assert rev_body["damage_review_status"] == "APPROVED"
    assert Decimal(str(rev_body["new_damage_charge"])) == Decimal("800.00")
    assert rev_body["reviewed_by_user_id"] == admin.id
    assert rev_body["reviewed_at"] is not None

    # Complete trip: captures 800.00 from 2500.00 deposit, auto-releases 1700.00, updates car odometer
    r_comp = api_client.post(f"/api/v1/trips/{booking_id}/complete", headers=cust_h)
    assert r_comp.status_code == 200, r_comp.text
    comp = r_comp.json()
    assert comp["status"] == "COMPLETED"
    assert comp["deposit_status"] == "PARTIALLY_CAPTURED"
    assert Decimal(str(comp["security_deposit_amount"])) == Decimal("2500.00")  # preserved!
    assert Decimal(str(comp["security_deposit_captured_amount"])) == Decimal("800.00")
    assert Decimal(str(comp["security_deposit_released_amount"])) == Decimal("1700.00")

    # Finalized return cannot be re-reviewed or modified
    r_re_rev = api_client.post(
        f"/api/v1/admin/trips/{booking_id}/damage-review",
        headers=admin_h,
        json={"decision": "REJECTED", "approved_damage_charge": 0.00},
    )
    assert r_re_rev.status_code == 409

    # Deposit liability is 0.00 (2500 held - 800 captured - 1700 released)
    assert _acct_balance_for_booking(db_session, uuid.UUID(booking_id), "LIABILITY_SECURITY_DEPOSIT") == Decimal("0.00")

    db_session.refresh(car)
    assert car.odometer_km == 10100


# ==============================================================================
# 2. Monotonic Odometer, Telemetry & Pricing-Snapshot Mileage Tests
# ==============================================================================


def test_task19_odometer_monotonicity_and_snapshot_mileage_rates(
    api_client: TestClient,
    db_session: Session,
):
    customer = _make_user(db_session, "CUSTOMER", "OdoCust")
    owner = _make_user(db_session, "CAR_OWNER", "OdoOwn")
    # Configured 280 km/day @ Rs.18/km (NOT hardcoded 250 / 12)
    car = _make_car_with_pricing(
        db_session,
        owner.id,
        category="SUV",
        included_km_per_day=280,
        included_km_per_hour=22,
        extra_km_rate=Decimal("18.00"),
        security_deposit=Decimal("2500.00"),
        odometer_km=15000,
    )
    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}

    start_dt = (datetime.now(timezone.utc) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=1)

    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(car.id),
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert bk_res.status_code == 201, bk_res.text
    booking_id = bk_res.json()["id"]
    _pay_booking_full_demo(api_client, cust_h, booking_id)

    # Handoff below vehicle odometer (15000) rejected
    assert api_client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers=cust_h,
        json={"start_odometer": 14900, "start_fuel_percentage": 100},
    ).status_code == 400

    assert api_client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers=cust_h,
        json={"start_odometer": 15000, "start_fuel_percentage": 100},
    ).status_code == 201
    assert api_client.post(f"/api/v1/trips/{booking_id}/start", headers=cust_h).status_code == 200

    # Telemetry ping 15250 succeeds; backwards ping 15200 fails
    assert api_client.post(
        f"/api/v1/trips/{booking_id}/telemetry",
        headers=cust_h,
        json={"current_odometer": 15250, "event_type": "LOCATION_PING"},
    ).status_code == 201
    assert api_client.post(
        f"/api/v1/trips/{booking_id}/telemetry",
        headers=cust_h,
        json={"current_odometer": 15200, "event_type": "LOCATION_PING"},
    ).status_code == 400

    # Return below telemetry max (15250) fails
    assert api_client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=cust_h,
        json={"end_odometer": 15240, "end_fuel_percentage": 80, "return_condition": "GOOD"},
    ).status_code == 400

    # Mutate live PricingConfiguration to verify booking uses its frozen pricing_snapshot (280km / 18/km)
    cfg = db_session.execute(
        select(PricingConfiguration).where(PricingConfiguration.car_id == car.id)
    ).scalar_one()
    cfg.extra_km_rate = Decimal("99.00")
    cfg.included_km_per_day = 100
    db_session.flush()

    # End odo = 15380 -> distance = 380 km; allowed = 280 km -> excess = 100 km * Rs.18 = 1800.00
    r_ret = api_client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=cust_h,
        json={"end_odometer": 15380, "end_fuel_percentage": 80, "return_condition": "GOOD"},
    )
    assert r_ret.status_code == 201, r_ret.text
    ret = r_ret.json()
    assert Decimal(str(ret["excess_distance_km"])) == Decimal("100.00")
    assert Decimal(str(ret["excess_mileage_charge"])) == Decimal("1800.00")
    assert api_client.post(f"/api/v1/trips/{booking_id}/complete", headers=cust_h).status_code == 200


# ==============================================================================
# 3. Option B: Excess Charges > Held Deposit -> Unpaid Balance + POST_TRIP Payment
# ==============================================================================


def test_task19_option_b_charges_exceeding_deposit_and_post_trip_payment(
    api_client: TestClient,
    db_session: Session,
):
    customer = _make_user(db_session, "CUSTOMER", "OptBCust")
    owner = _make_user(db_session, "CAR_OWNER", "OptBOwn")
    admin = _make_user(db_session, "ADMIN", "OptBAdm")
    car = _make_car_with_pricing(
        db_session,
        owner.id,
        category="HATCHBACK",
        daily_rate=Decimal("2000.00"),
        hourly_rate=Decimal("200.00"),
        included_km_per_day=200,
        included_km_per_hour=20,
        extra_km_rate=Decimal("10.00"),
        platform_fee_pct=Decimal("10.00"),
        tax_pct=Decimal("5.00"),
        security_deposit=Decimal("1000.00"),
        odometer_km=5000,
    )
    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}
    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id, 'OWNER')}"}
    admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    start_dt = (datetime.now(timezone.utc) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=1)

    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(car.id),
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert bk_res.status_code == 201, bk_res.text
    booking_id = bk_res.json()["id"]
    b_uuid = uuid.UUID(booking_id)
    # Initial obligation: rental 2000 + fee 200 + tax 100 + deposit 1000 = 3300.00
    assert Decimal(str(bk_res.json()["tax_amount"])) == Decimal("100.00")
    assert Decimal(str(bk_res.json()["customer_obligation_amount"])) == Decimal("3300.00")

    _pay_booking_full_demo(api_client, cust_h, booking_id)

    assert api_client.post(
        f"/api/v1/trips/{booking_id}/handoff",
        headers=cust_h,
        json={"start_odometer": 5000, "start_fuel_percentage": 100},
    ).status_code == 201
    assert api_client.post(f"/api/v1/trips/{booking_id}/start", headers=cust_h).status_code == 200

    # Owner submits return with 300 excess km (500 driven - 200 allowed -> 3000.00 mileage) + 1000.00 claimed damage = 4000.00 total (> 1000.00 deposit!)
    assert api_client.post(
        f"/api/v1/trips/{booking_id}/return",
        headers=owner_h,
        json={
            "end_odometer": 5500,
            "end_fuel_percentage": 75,
            "return_condition": "DAMAGED",
            "new_damage_observations": "Cracked windshield",
            "new_damage_charge": 1000.00,
        },
    ).status_code == 201
    assert api_client.post(
        f"/api/v1/admin/trips/{booking_id}/damage-review",
        headers=admin_h,
        json={"decision": "APPROVED", "approved_damage_charge": 1000.00, "review_notes": "Confirmed"},
    ).status_code == 200

    cash_before_complete = _acct_balance_for_booking(db_session, b_uuid, "ASSET_CASH_GATEWAY")
    # ASSET_CASH_GATEWAY is normal DEBIT so credit-debit helper gives -3300.00
    assert cash_before_complete == Decimal("-3300.00")

    r_comp = api_client.post(f"/api/v1/trips/{booking_id}/complete", headers=cust_h)
    assert r_comp.status_code == 200, r_comp.text
    comp = r_comp.json()
    assert comp["deposit_status"] == "CAPTURED"
    assert Decimal(str(comp["security_deposit_captured_amount"])) == Decimal("1000.00")
    assert Decimal(str(comp["security_deposit_released_amount"])) == Decimal("0.00")
    # Excess 4000 - 1000 deposit = 3000.00 unpaid customer balance
    assert Decimal(str(comp["amount_due"])) == Decimal("3000.00")
    assert comp["payment_stage"] == "PARTIALLY_PAID"

    # Cash was NOT debited for uncollected 3000.00!
    assert _acct_balance_for_booking(db_session, b_uuid, "ASSET_CASH_GATEWAY") == Decimal("-3300.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_SECURITY_DEPOSIT") == Decimal("0.00")

    # Attempting to refund captured deposit is strictly rejected (via deposit release AND general refund)
    with pytest.raises(RefundExceedsPaymentError):
        RefundService(db_session).process_refund(
            booking_id=b_uuid,
            amount=Decimal("500.00"),
            reason="Attempt to refund captured deposit",
            idempotency_key=f"t19_over_rfnd_{uuid.uuid4().hex[:8]}",
            actor_role="ADMIN",
            is_security_deposit_release=True,
        )
    with pytest.raises(RefundError):
        RefundService(db_session).process_refund(
            booking_id=b_uuid,
            amount=Decimal("500.00"),
            reason="Attempt general refund while post-trip balance due",
            idempotency_key=f"t19_due_rfnd_{uuid.uuid4().hex[:8]}",
            actor_role="ADMIN",
        )

    # Customer pays the 3000.00 unpaid excess via POST_TRIP stage
    _pay_booking_full_demo(api_client, cust_h, booking_id, stage="POST_TRIP")
    db_session.expire_all()
    bk_after = db_session.get(Booking, b_uuid)
    assert bk_after.amount_due == Decimal("0.00")
    assert bk_after.payment_stage == "FULLY_PAID"

    # Settle base booking obligations -> separates 5% tax into LIABILITY_TAX_PAYABLE & 10% commission into REVENUE_PLATFORM_COMMISSION
    r_settle = api_client.post(f"/api/v1/admin/settlements/bookings/{booking_id}/post", headers=admin_h)
    assert r_settle.status_code == 201, r_settle.text
    st_data = r_settle.json()
    assert Decimal(str(st_data["owner_payable_recorded"])) == Decimal("2000.00")
    assert Decimal(str(st_data["platform_revenue_recorded"])) == Decimal("200.00")
    assert Decimal(str(st_data["tax_payable_recorded"])) == Decimal("100.00")

    # Verify GL account totals for this booking:
    # Total collected = 3300 + 3000 = 6300 (0 refunded)
    # Tax payable = 100.00
    # Platform commission = 200.00 (base) + 300.00 (10% of 3000 mileage) = 500.00
    # Owner payable = 2000.00 (base) + 2700.00 (90% mileage) + 1000.00 (damage) = 5700.00
    # Check sum: 100 + 500 + 5700 = 6300.00! And CUSTOMER_HOLD + SECURITY_DEPOSIT both = 0.00!
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_TAX_PAYABLE") == Decimal("100.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "REVENUE_PLATFORM_COMMISSION") == Decimal("500.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_OWNER_PAYABLE") == Decimal("5700.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_CUSTOMER_HOLD") == Decimal("0.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_SECURITY_DEPOSIT") == Decimal("0.00")

    # OwnerService and SettlementService BOTH report consistent BASELINE + post-trip owner earnings (5700.00, 0 commission deduction from owner)
    own_summary = SettlementService(db_session).get_owner_earnings(owner.id)
    assert own_summary.net_owner_entitlement == Decimal("5700.00")
    assert own_summary.settled_amount == Decimal("5700.00")
    car_earn = OwnerService(db_session).get_car_earnings(car.id, owner.id)
    assert Decimal(car_earn["total_gross_earnings"]) == Decimal("2000.00")
    assert Decimal(car_earn["platform_commission"]) == Decimal("0.00")
    assert Decimal(car_earn["total_net_earnings"]) == Decimal("5700.00")


# ==============================================================================
# 4. Ledger Duplicate Reference Protection & Payout Run Materialization
# ==============================================================================


def test_task19_ledger_duplicate_reference_rejected(db_session: Session, customer_user: User):
    ledger = LedgerService(db_session)
    ref = f"DUP_REF_{uuid.uuid4().hex[:10]}"
    tx = FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=ref,
        description="First posting",
        currency="INR",
        lines=[
            LedgerLineCreate(account_code="ASSET_CASH_GATEWAY", party_type=PartyType.GATEWAY, debit=Decimal("100.00"), credit=Decimal("0.00")),
            LedgerLineCreate(account_code="LIABILITY_CUSTOMER_HOLD", party_type=PartyType.CUSTOMER, party_id=customer_user.id, debit=Decimal("0.00"), credit=Decimal("100.00")),
        ],
    )
    ledger.post_transaction(tx)
    with pytest.raises(IdempotencyConflictError):
        ledger.post_transaction(tx)


def test_task19_clean_trip_auto_releases_deposit_and_reconciles_payout(
    api_client: TestClient,
    db_session: Session,
):
    customer = _make_user(db_session, "CUSTOMER", "CleanCust")
    owner = _make_user(db_session, "CAR_OWNER", "CleanOwn")
    admin = _make_user(db_session, "ADMIN", "CleanAdm")
    car = _make_car_with_pricing(
        db_session,
        owner.id,
        daily_rate=Decimal("2400.00"),
        platform_fee_pct=Decimal("10.00"),
        tax_pct=Decimal("5.00"),
        security_deposit=Decimal("2000.00"),
    )
    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}
    admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    start_dt = (datetime.now(timezone.utc) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(car.id),
            "start_time": start_dt.isoformat(),
            "end_time": (start_dt + timedelta(days=1)).isoformat(),
            "payment_option": "FULL_100",
        },
    )
    assert bk_res.status_code == 201, bk_res.text
    booking_id = bk_res.json()["id"]
    b_uuid = uuid.UUID(booking_id)
    _pay_booking_full_demo(api_client, cust_h, booking_id)

    assert api_client.post(f"/api/v1/trips/{booking_id}/handoff", headers=cust_h, json={"start_odometer": 10000, "start_fuel_percentage": 100}).status_code == 201
    assert api_client.post(f"/api/v1/trips/{booking_id}/start", headers=cust_h).status_code == 200
    assert api_client.post(f"/api/v1/trips/{booking_id}/return", headers=cust_h, json={"end_odometer": 10050, "end_fuel_percentage": 95, "return_condition": "GOOD"}).status_code == 201

    r_comp = api_client.post(f"/api/v1/trips/{booking_id}/complete", headers=cust_h)
    assert r_comp.status_code == 200, r_comp.text
    comp = r_comp.json()
    assert comp["deposit_status"] == "RELEASED"
    assert Decimal(str(comp["security_deposit_released_amount"])) == Decimal("2000.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_SECURITY_DEPOSIT") == Decimal("0.00")

    # Idempotent call to release_security_deposit returns same refund without double refund
    rf1 = RefundService(db_session).release_security_deposit(b_uuid)
    assert rf1 is None  # no remaining deposit left to release

    # Settle & disburse via PayoutService -> owner payable drops to 0.00
    assert api_client.post(f"/api/v1/admin/settlements/bookings/{booking_id}/post", headers=admin_h).status_code == 201
    assert _acct_balance_for_booking(db_session, b_uuid, "LIABILITY_TAX_PAYABLE") == Decimal("120.00")
    assert _acct_balance_for_booking(db_session, b_uuid, "REVENUE_PLATFORM_COMMISSION") == Decimal("240.00")

    now = datetime.now(timezone.utc)
    run_res = api_client.post(
        "/api/v1/admin/payouts/runs",
        headers=admin_h,
        json={
            "period_start": (now - timedelta(hours=1)).isoformat(),
            "period_end": (now + timedelta(hours=1)).isoformat(),
            "currency": "INR",
        },
    )
    assert run_res.status_code == 201, run_res.text
    run_id = run_res.json()["id"]
    assert api_client.post(f"/api/v1/admin/payouts/runs/{run_id}/approve", headers=admin_h).status_code == 200
    proc_res = api_client.post(f"/api/v1/admin/payouts/runs/{run_id}/process", headers=admin_h)
    assert proc_res.status_code == 200, proc_res.text
    assert proc_res.json()["status"] == "SETTLED"

    # Owner's ledger payable balance is completely disbursed (0.00 remaining payable in GL, 2400.00 settled)
    bal = SettlementService(db_session).get_partner_balance(owner.id, RecipientType.OWNER)
    assert bal.ledger_partner_payable == Decimal("0.00")
    assert bal.settled_amount == Decimal("2400.00")
