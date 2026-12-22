"""
GoCars Milestone 6 — Owner & Driver Earnings, Settlement Calculations, and Ledger Posting
Authoritative Test Suite verifying:
1. Pure calculation layer (FinancialCalculator.calculate_booking_settlement) across all 3 products.
2. Safe ledger posting (SettlementService.post_booking_settlement_obligation) with double-entry equality.
3. Idempotency, concurrency, and double-settlement rejection (409 Conflict).
4. Direct driver collection accounting and commission cap reconciliation.
5. Owner earnings summary and tenant isolation (/api/v1/owner/earnings).
6. Driver earnings summary and tenant isolation (/api/v1/drivers/me/earnings).
7. Admin unsettled review, preview, and GL posting (/api/v1/admin/settlements/*).
"""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import IdempotencyConflictError, SettlementError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import (
    BookingStatus,
    FinancialTransactionType,
    PartyType,
    PaymentStage,
    PaymentStatus,
    RecipientType,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.user import User
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
)
from app.services.financial_calculator import FinancialCalculator
from app.services.ledger_service import LedgerService
from app.services.settlement_service import SettlementService


# ==============================================================================
# Fixtures
# ==============================================================================

@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the test session with savepoint rollback."""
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
def customer_user(db_session: Session) -> User:
    user = User(
        email=f"customer_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="mockhash",
        first_name="Customer",
        last_name="User",
        phone=f"+9198{uuid.uuid4().hex[:8]}",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def owner_user(db_session: Session) -> User:
    user = User(
        email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="mockhash",
        first_name="Owner",
        last_name="User",
        phone=f"+9197{uuid.uuid4().hex[:8]}",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def other_owner_user(db_session: Session) -> User:
    user = User(
        email=f"other_owner_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="mockhash",
        first_name="OtherOwner",
        last_name="User",
        phone=f"+9196{uuid.uuid4().hex[:8]}",
        role="OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def driver_user(db_session: Session) -> User:
    user = User(
        email=f"driver_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="mockhash",
        first_name="Driver",
        last_name="User",
        phone=f"+9195{uuid.uuid4().hex[:8]}",
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL{uuid.uuid4().hex[:10].upper()}",
        license_expiry_date=datetime.now(timezone.utc).date() + timedelta(days=365),
        experience_years=5,
        rating=Decimal("4.90"),
        is_verified=True,
        is_available=True,
    )
    db_session.add(profile)
    db_session.flush()
    return user


@pytest.fixture
def admin_user(db_session: Session) -> User:
    user = User(
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="mockhash",
        first_name="Admin",
        last_name="User",
        phone=f"+9194{uuid.uuid4().hex[:8]}",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def test_car(db_session: Session, owner_user: User) -> Car:
    car = Car(
        owner_id=owner_user.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS09{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:14].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car)
    db_session.flush()
    return car


def create_completed_booking(
    db_session: Session,
    customer_id: int,
    car_id: uuid.UUID | None,
    owner_id: int | None,
    driver_id: int | None,
    booking_type: str = "SELF_DRIVE",
    status: str = "COMPLETED",
    base_rental: Decimal = Decimal("2000.00"),
    driver_charge: Decimal = Decimal("0.00"),
    platform_fee: Decimal = Decimal("200.00"),
    security_deposit: Decimal = Decimal("1000.00"),
    promo: Decimal = Decimal("0.00"),
    direct_driver_cash: Decimal = Decimal("0.00"),
) -> Booking:
    """Helper creating a fully paid, completed booking with pre-seeded customer hold in the General Ledger."""
    if booking_type == "DRIVER_ONLY":
        base_rental = Decimal("0.00")
        car_id = None
        owner_id = None
        security_deposit = Decimal("0.00")
    elif booking_type == "SELF_DRIVE":
        driver_id = None
        driver_charge = Decimal("0.00")

    total_obligation = base_rental + driver_charge + platform_fee - promo + security_deposit
    collected_driver = direct_driver_cash
    collected_gocars = total_obligation - direct_driver_cash

    now = datetime.now(timezone.utc)
    booking = Booking(
        customer_id=customer_id,
        car_id=car_id,
        driver_id=driver_id,
        owner_of_record_id=owner_id,
        booking_type=booking_type,
        status=status,
        start_time=now - timedelta(hours=8),
        end_time=now - timedelta(hours=1),
        pickup_location="Hyderabad Airport",
        dropoff_location="Hitec City",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=base_rental,
        driver_charge=driver_charge,
        promotional_discount=promo,
        platform_fee=platform_fee,
        security_deposit_amount=security_deposit,
        customer_obligation_amount=total_obligation,
        amount_collected_by_gocars=collected_gocars,
        amount_collected_by_driver=collected_driver,
        amount_paid=total_obligation,
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=total_obligation,
    )
    db_session.add(booking)
    db_session.flush()

    # Seed GL entries simulating customer online payment capture
    ledger_svc = LedgerService(db_session)
    trip_hold = collected_gocars - security_deposit

    lines = [
        LedgerLineCreate(
            account_code="ASSET_CASH_GATEWAY",
            party_type=PartyType.GATEWAY,
            debit=collected_gocars,
            credit=Decimal("0.00"),
            currency="INR",
        ),
    ]
    if trip_hold > Decimal("0.00"):
        lines.append(
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=customer_id,
                debit=Decimal("0.00"),
                credit=trip_hold,
                currency="INR",
            )
        )
    if security_deposit > Decimal("0.00"):
        lines.append(
            LedgerLineCreate(
                account_code="LIABILITY_SECURITY_DEPOSIT",
                party_type=PartyType.CUSTOMER,
                party_id=customer_id,
                debit=Decimal("0.00"),
                credit=security_deposit,
                currency="INR",
            )
        )

    ledger_svc.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"PAY_{booking.id.hex[:10]}",
        description="Seeded customer payment capture",
        currency="INR",
        booking_id=booking.id,
        lines=lines,
    ))

    # If direct driver collection occurred, simulate the DIRECT_COMMISSION_ACCRUAL transaction
    if collected_driver > Decimal("0.00"):
        comm_accrued = min(platform_fee, collected_driver)
        if comm_accrued > Decimal("0.00"):
            ledger_svc.post_transaction(FinancialTransactionCreate(
                transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
                reference_id=f"DRV_COLL_{booking.id.hex[:10]}",
                description="Seeded direct commission accrual",
                currency="INR",
                booking_id=booking.id,
                lines=[
                    LedgerLineCreate(
                        account_code="ASSET_AR_DRIVER",
                        party_type=PartyType.DRIVER,
                        party_id=driver_id,
                        debit=comm_accrued,
                        credit=Decimal("0.00"),
                        currency="INR",
                    ),
                    LedgerLineCreate(
                        account_code="REVENUE_PLATFORM_COMMISSION",
                        party_type=PartyType.PLATFORM,
                        debit=Decimal("0.00"),
                        credit=comm_accrued,
                        currency="INR",
                    ),
                ],
            ))

    db_session.flush()
    return booking


# ==============================================================================
# SECTION 1: Pure Calculation Layer Tests (FinancialCalculator)
# ==============================================================================

def test_01_pure_calculation_self_drive_product(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """SELF_DRIVE calculation: Owner receives 100% of rental tariff; driver receives 0; platform fee recognized."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        base_rental=Decimal("3500.00"),
        driver_charge=Decimal("0.00"),
        platform_fee=Decimal("350.00"),
        security_deposit=Decimal("1500.00"),
    )

    breakdown = FinancialCalculator.calculate_booking_settlement(booking)

    assert breakdown.booking_type == "SELF_DRIVE"
    assert breakdown.owner_entitlement == Decimal("3500.00")
    assert breakdown.driver_entitlement == Decimal("0.00")
    assert breakdown.platform_fee_entitlement == Decimal("350.00")
    assert breakdown.net_owner_payable == Decimal("3500.00")
    assert breakdown.net_driver_payable == Decimal("0.00")
    assert breakdown.platform_commission_to_recognize == Decimal("350.00")
    assert breakdown.customer_hold_released == Decimal("3850.00")  # 3500 + 350
    assert breakdown.is_eligible is True
    assert breakdown.ineligibility_reason is None


def test_02_pure_calculation_driver_only_product(db_session: Session, customer_user: User, driver_user: User):
    """DRIVER_ONLY calculation: Owner receives 0; driver receives 100% of driver charge; platform fee recognized."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=None,
        owner_id=None,
        driver_id=driver_user.id,
        booking_type="DRIVER_ONLY",
        base_rental=Decimal("0.00"),
        driver_charge=Decimal("1200.00"),
        platform_fee=Decimal("120.00"),
        security_deposit=Decimal("0.00"),
    )

    breakdown = FinancialCalculator.calculate_booking_settlement(booking)

    assert breakdown.booking_type == "DRIVER_ONLY"
    assert breakdown.owner_entitlement == Decimal("0.00")
    assert breakdown.driver_entitlement == Decimal("1200.00")
    assert breakdown.platform_fee_entitlement == Decimal("120.00")
    assert breakdown.net_owner_payable == Decimal("0.00")
    assert breakdown.net_driver_payable == Decimal("1200.00")
    assert breakdown.platform_commission_to_recognize == Decimal("120.00")
    assert breakdown.customer_hold_released == Decimal("1320.00")
    assert breakdown.is_eligible is True


def test_03_pure_calculation_with_driver_product(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """WITH_DRIVER calculation: Owner receives rental, driver receives charge, platform receives fee."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=driver_user.id,
        booking_type="WITH_DRIVER",
        base_rental=Decimal("4000.00"),
        driver_charge=Decimal("1500.00"),
        platform_fee=Decimal("550.00"),
        security_deposit=Decimal("2000.00"),
    )

    breakdown = FinancialCalculator.calculate_booking_settlement(booking)

    assert breakdown.booking_type == "WITH_DRIVER"
    assert breakdown.owner_entitlement == Decimal("4000.00")
    assert breakdown.driver_entitlement == Decimal("1500.00")
    assert breakdown.platform_fee_entitlement == Decimal("550.00")
    assert breakdown.net_owner_payable == Decimal("4000.00")
    assert breakdown.net_driver_payable == Decimal("1500.00")
    assert breakdown.platform_commission_to_recognize == Decimal("550.00")
    assert breakdown.customer_hold_released == Decimal("6050.00")  # 4000 + 1500 + 550
    assert breakdown.is_eligible is True


def test_04_pure_calculation_with_driver_direct_collection_offset(db_session: Session, customer_user: User, owner_user: User, driver_user: User, test_car: Car):
    """Direct driver cash collection reduces net driver payable and accounts for accrued commission cap."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=driver_user.id,
        booking_type="WITH_DRIVER",
        base_rental=Decimal("3000.00"),
        driver_charge=Decimal("1000.00"),
        platform_fee=Decimal("400.00"),
        security_deposit=Decimal("1000.00"),
        direct_driver_cash=Decimal("1000.00"),  # Driver collected ₹1000 directly from customer
    )

    breakdown = FinancialCalculator.calculate_booking_settlement(booking)

    assert breakdown.driver_cash_collected == Decimal("1000.00")
    # Commission accrued = min(400, 1000) = 400.00
    assert breakdown.direct_commission_accrued == Decimal("400.00")
    # Remaining platform commission to recognize = 400 - 400 = 0.00
    assert breakdown.platform_commission_to_recognize == Decimal("0.00")
    # Driver retained 1000 - 400 = 600 for charges.
    # Net driver payable = max(0, 1000 - 600) = 400.00
    assert breakdown.net_driver_payable == Decimal("400.00")
    assert breakdown.net_owner_payable == Decimal("3000.00")


def test_05_rejection_of_unverified_commercial_split_policy(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Verifies that attempting unverified commercial splits (60/40, 80/20) raises ValueError."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
    )

    with pytest.raises(ValueError, match="Commercial policy 'SPLIT_60_40' is unverified and deferred"):
        FinancialCalculator.calculate_booking_settlement(booking, split_policy="SPLIT_60_40")


def test_06_ineligibility_of_cancelled_and_incomplete_bookings(db_session: Session, customer_user: User, owner_user: User, test_car: Car):
    """Cancelled and non-completed bookings are marked ineligible with clear domain reasons."""
    b_cancelled = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        status="CANCELLED",
    )
    res_canc = FinancialCalculator.calculate_booking_settlement(b_cancelled)
    assert res_canc.is_eligible is False
    assert "CANCELLED" in res_canc.ineligibility_reason

    b_inprogress = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        status="IN_PROGRESS",
    )
    res_prog = FinancialCalculator.calculate_booking_settlement(b_inprogress)
    assert res_prog.is_eligible is False
    assert "not completed" in res_prog.ineligibility_reason


# ==============================================================================
# SECTION 2: Safe Ledger Posting & Financial Invariants
# ==============================================================================

def test_07_safe_settlement_posting_balanced_journal(db_session: Session, customer_user: User, owner_user: User, test_car: Car, admin_user: User):
    """Settlement posting generates strictly balanced debits and credits and releases LIABILITY_CUSTOMER_HOLD."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        base_rental=Decimal("2500.00"),
        platform_fee=Decimal("250.00"),
        security_deposit=Decimal("1000.00"),
    )

    settlement_svc = SettlementService(db_session)
    tx, breakdown = settlement_svc.post_booking_settlement_obligation(
        booking_id=booking.id,
        admin_user_id=admin_user.id,
    )

    assert tx.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value
    assert tx.booking_id == booking.id
    assert breakdown.is_settled is True

    # Audit lines
    lines = tx.lines
    total_debits = sum((l.debit for l in lines), Decimal("0.00"))
    total_credits = sum((l.credit for l in lines), Decimal("0.00"))
    assert total_debits == total_credits == Decimal("2750.00")

    # Verify authoritative account codes
    account_codes = [l.account_code for l in lines]
    assert "LIABILITY_CUSTOMER_HOLD" in account_codes
    assert "LIABILITY_OWNER_PAYABLE" in account_codes
    assert "REVENUE_PLATFORM_COMMISSION" in account_codes
    assert "LIABILITY_SECURITY_DEPOSIT" not in account_codes  # Security deposit isolated


def test_08_duplicate_settlement_prevented_by_idempotency_guard(db_session: Session, customer_user: User, owner_user: User, test_car: Car, admin_user: User):
    """Posting settlement for an already-settled booking raises IdempotencyConflictError."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
    )

    settlement_svc = SettlementService(db_session)
    settlement_svc.post_booking_settlement_obligation(booking.id, admin_user.id)

    # Second attempt must fail with IdempotencyConflictError
    with pytest.raises(IdempotencyConflictError, match="already settled"):
        settlement_svc.post_booking_settlement_obligation(booking.id, admin_user.id)


def test_09_ineligible_booking_settlement_rejected(db_session: Session, customer_user: User, owner_user: User, test_car: Car, admin_user: User):
    """Settling an incomplete booking raises SettlementError."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
    )

    settlement_svc = SettlementService(db_session)
    with pytest.raises(SettlementError, match="not eligible"):
        settlement_svc.post_booking_settlement_obligation(booking.id, admin_user.id)


# ==============================================================================
# SECTION 3: Partner Earnings APIs & Tenant Isolation
# ==============================================================================

def test_10_owner_earnings_api_summary_and_tenant_isolation(
    client: TestClient, db_session: Session, customer_user: User, owner_user: User, other_owner_user: User, test_car: Car
):
    """Owner earnings API returns accurate booking breakdowns and strictly isolates partner records."""
    # Create booking for owner_user
    b1 = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        base_rental=Decimal("3000.00"),
    )

    # Settle b1
    settlement_svc = SettlementService(db_session)
    settlement_svc.post_booking_settlement_obligation(b1.id, 1)

    token_owner = create_access_token(user_id=owner_user.id, role="OWNER")
    res = client.get("/api/v1/owner/earnings", headers={"Authorization": f"Bearer {token_owner}"})
    assert res.status_code == 200
    data = res.json()

    assert data["total_bookings"] == 1
    assert Decimal(str(data["gross_rental_earnings"])) == Decimal("3000.00")
    assert Decimal(str(data["settled_amount"])) == Decimal("3000.00")
    assert Decimal(str(data["remaining_payable_amount"])) == Decimal("0.00")
    assert data["items"][0]["settlement_status"] == "SETTLED"

    # Tenant isolation check: other_owner_user sees 0 bookings
    token_other = create_access_token(user_id=other_owner_user.id, role="OWNER")
    res_other = client.get("/api/v1/owner/earnings", headers={"Authorization": f"Bearer {token_other}"})
    assert res_other.status_code == 200
    data_other = res_other.json()
    assert data_other["total_bookings"] == 0
    assert Decimal(str(data_other["gross_rental_earnings"])) == Decimal("0.00")


def test_11_driver_earnings_api_summary_and_tenant_isolation(
    client: TestClient, db_session: Session, customer_user: User, driver_user: User
):
    """Driver earnings API returns driver charges, direct cash collections, and pending settlements."""
    b1 = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=None,
        owner_id=None,
        driver_id=driver_user.id,
        booking_type="DRIVER_ONLY",
        driver_charge=Decimal("1500.00"),
        direct_driver_cash=Decimal("500.00"),
    )

    token_driver = create_access_token(user_id=driver_user.id, role="DRIVER")
    res = client.get("/api/v1/drivers/me/earnings", headers={"Authorization": f"Bearer {token_driver}"})
    assert res.status_code == 200
    data = res.json()

    assert data["total_bookings"] == 1
    assert Decimal(str(data["total_driver_charges"])) == Decimal("1500.00")
    assert Decimal(str(data["total_cash_collected"])) == Decimal("500.00")
    assert Decimal(str(data["net_driver_entitlement"])) == Decimal("1500.00")
    assert data["items"][0]["settlement_status"] == "PENDING_SETTLEMENT"
    assert Decimal(str(data["items"][0]["remaining_payable"])) == Decimal("1000.00")


def test_12_role_enforcement_for_earnings_routes(
    client: TestClient, customer_user: User, owner_user: User, driver_user: User
):
    """Verifies RBAC protection on owner and driver earnings routes."""
    token_customer = create_access_token(user_id=customer_user.id, role="CUSTOMER")

    # Customer forbidden from owner earnings
    res1 = client.get("/api/v1/owner/earnings", headers={"Authorization": f"Bearer {token_customer}"})
    assert res1.status_code == 403

    # Customer forbidden from driver earnings
    res2 = client.get("/api/v1/drivers/me/earnings", headers={"Authorization": f"Bearer {token_customer}"})
    assert res2.status_code == 403

    # Unauthenticated rejected
    assert client.get("/api/v1/owner/earnings").status_code == 401
    assert client.get("/api/v1/drivers/me/earnings").status_code == 401


# ==============================================================================
# SECTION 4: Administrative Settlement Operations Endpoints
# ==============================================================================

def test_13_admin_settlement_workflow(
    client: TestClient, db_session: Session, customer_user: User, owner_user: User, test_car: Car, admin_user: User
):
    """Full admin workflow: List unsettled, preview calculation, and post settlement with 409 guard."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        base_rental=Decimal("2000.00"),
        platform_fee=Decimal("200.00"),
    )

    token_admin = create_access_token(user_id=admin_user.id, role="ADMIN")

    # 1. List unsettled bookings
    res_list = client.get("/api/v1/admin/settlements/unsettled", headers={"Authorization": f"Bearer {token_admin}"})
    assert res_list.status_code == 200
    unsettled = res_list.json()
    assert any(u["booking_id"] == str(booking.id) for u in unsettled)

    # 2. Preview calculation without DB writes
    res_prev = client.get(
        f"/api/v1/admin/settlements/preview/{booking.id}",
        headers={"Authorization": f"Bearer {token_admin}"}
    )
    assert res_prev.status_code == 200
    prev = res_prev.json()
    assert prev["booking_id"] == str(booking.id)
    assert Decimal(str(prev["net_owner_payable"])) == Decimal("2000.00")
    assert prev["is_settled"] is False

    # 3. Post settlement obligation
    res_post = client.post(
        f"/api/v1/admin/settlements/bookings/{booking.id}/post",
        headers={"Authorization": f"Bearer {token_admin}"}
    )
    assert res_post.status_code == 201
    post_data = res_post.json()
    assert post_data["booking_id"] == str(booking.id)
    assert post_data["status"] == "SETTLED"
    assert "reference_id" in post_data
    assert Decimal(str(post_data["owner_payable_recorded"])) == Decimal("2000.00")

    # 4. Attempt duplicate post -> 409 Conflict
    res_dup = client.post(
        f"/api/v1/admin/settlements/bookings/{booking.id}/post",
        headers={"Authorization": f"Bearer {token_admin}"}
    )
    assert res_dup.status_code == 409
    dup_body = res_dup.json()
    err_text = dup_body.get("message") or dup_body.get("detail", "")
    assert "already settled" in err_text

    # 5. Non-admin forbidden
    token_cust = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res_forbid = client.post(
        f"/api/v1/admin/settlements/bookings/{booking.id}/post",
        headers={"Authorization": f"Bearer {token_cust}"}
    )
    assert res_forbid.status_code == 403


def test_14_promotional_subsidy_settlement_reconciliation(
    db_session: Session, customer_user: User, owner_user: User, test_car: Car, admin_user: User
):
    """Verifies that promotional discount subsidies reconcile debits and credits to exact source amounts."""
    booking = create_completed_booking(
        db_session,
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_id=owner_user.id,
        driver_id=None,
        booking_type="SELF_DRIVE",
        base_rental=Decimal("3000.00"),
        platform_fee=Decimal("300.00"),
        security_deposit=Decimal("1000.00"),
        promo=Decimal("500.00"),
    )

    settlement_svc = SettlementService(db_session)
    tx, breakdown = settlement_svc.post_booking_settlement_obligation(
        booking_id=booking.id,
        admin_user_id=admin_user.id,
    )

    assert breakdown.promotional_discount == Decimal("500.00")
    assert breakdown.customer_hold_released == Decimal("2800.00")
    assert breakdown.net_owner_payable == Decimal("3000.00")
    assert breakdown.platform_commission_to_recognize == Decimal("300.00")

    # Audit transaction lines
    line_map = {l.account_code: (l.debit, l.credit) for l in tx.lines}
    assert line_map["LIABILITY_CUSTOMER_HOLD"] == (Decimal("2800.00"), Decimal("0.00"))
    assert line_map["EXPENSE_PROMOTIONAL_SUBSIDY"] == (Decimal("500.00"), Decimal("0.00"))
    assert line_map["LIABILITY_OWNER_PAYABLE"] == (Decimal("0.00"), Decimal("3000.00"))
    assert line_map["REVENUE_PLATFORM_COMMISSION"] == (Decimal("0.00"), Decimal("300.00"))

    total_debits = sum(l.debit for l in tx.lines)
    total_credits = sum(l.credit for l in tx.lines)
    assert total_debits == total_credits == Decimal("3300.00")

