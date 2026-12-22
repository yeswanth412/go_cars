from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import threading
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import (
    AdjustmentType,
    FinancialTransactionType,
    PartyType,
    PayoutEffect,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.models.idempotency import IdempotencyRecord
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem
from app.models.user import User
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementItemCreate,
)
from app.services.ledger_service import LedgerService
from app.services.settlement_service import SettlementService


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
def admin_user(db_session: Session) -> User:
    user = User(
        first_name="Admin",
        last_name="Superuser",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_admin",
        role="ADMIN",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def admin_token(admin_user: User) -> str:
    return create_access_token(user_id=admin_user.id, role="ADMIN")


@pytest.fixture
def owner_token(owner_user: User) -> str:
    return create_access_token(user_id=owner_user.id, role="CAR_OWNER")


@pytest.fixture
def driver_token(driver_user: User) -> str:
    return create_access_token(user_id=driver_user.id, role="DRIVER")


@pytest.fixture
def customer_token(customer_user: User) -> str:
    return create_access_token(user_id=customer_user.id, role="CUSTOMER")


# ==============================================================================
# 1. Authorization Tests (Items 1 - 5)
# ==============================================================================


def test_customer_cannot_access_admin_endpoints(client, customer_token: str, owner_user: User):
    """Verify customer role is strictly forbidden from all admin settlement endpoints."""
    headers = {"Authorization": f"Bearer {customer_token}"}
    fake_id = uuid.uuid4()

    assert client.get(f"/api/v1/admin/partners/{owner_user.id}/balance", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/settlements", headers=headers).status_code == 403
    assert client.get(f"/api/v1/admin/settlements/{fake_id}", headers=headers).status_code == 403
    assert client.post("/api/v1/admin/settlements", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/items", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/adjustments", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/transition", headers=headers, json={}).status_code == 403


def test_driver_cannot_access_admin_endpoints(client, driver_token: str, owner_user: User):
    """Verify driver role is strictly forbidden from all admin settlement endpoints."""
    headers = {"Authorization": f"Bearer {driver_token}"}
    fake_id = uuid.uuid4()

    assert client.get(f"/api/v1/admin/partners/{owner_user.id}/balance", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/settlements", headers=headers).status_code == 403
    assert client.get(f"/api/v1/admin/settlements/{fake_id}", headers=headers).status_code == 403
    assert client.post("/api/v1/admin/settlements", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/items", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/adjustments", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/transition", headers=headers, json={}).status_code == 403


def test_owner_cannot_access_admin_endpoints(client, owner_token: str, owner_user: User):
    """Verify owner role is strictly forbidden from all admin settlement endpoints."""
    headers = {"Authorization": f"Bearer {owner_token}"}
    fake_id = uuid.uuid4()

    assert client.get(f"/api/v1/admin/partners/{owner_user.id}/balance", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/settlements", headers=headers).status_code == 403
    assert client.get(f"/api/v1/admin/settlements/{fake_id}", headers=headers).status_code == 403
    assert client.post("/api/v1/admin/settlements", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/items", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/adjustments", headers=headers, json={}).status_code == 403
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/transition", headers=headers, json={}).status_code == 403


def test_admin_can_access_admin_endpoints(client, admin_token: str, db_session: Session, test_car: Car):
    """Verify authenticated ADMIN role is allowed access to admin settlement endpoints."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.get("/api/v1/admin/settlements", headers=headers)
    assert res.status_code == 200
    assert isinstance(res.json(), list)


def test_unauthenticated_request_is_rejected(client, owner_user: User):
    """Verify unauthenticated requests return 401 Unauthorized across admin endpoints."""
    fake_id = uuid.uuid4()
    assert client.get(f"/api/v1/admin/partners/{owner_user.id}/balance").status_code == 401
    assert client.get("/api/v1/admin/settlements").status_code == 401
    assert client.get(f"/api/v1/admin/settlements/{fake_id}").status_code == 401
    assert client.post("/api/v1/admin/settlements", json={}).status_code == 401
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/items", json={}).status_code == 401
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/adjustments", json={}).status_code == 401
    assert client.post(f"/api/v1/admin/settlements/{fake_id}/transition", json={}).status_code == 401


# ==============================================================================
# 2. Admin Partner Balance Tests (Items 6 - 9)
# ==============================================================================


def test_admin_can_retrieve_owner_balance(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    test_car: Car,
    test_booking
):
    """Verify admin can inspect owner balance with correct accounts and headroom."""
    ledger = LedgerService(db_session)
    ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWN_PAY_{uuid.uuid4().hex[:8]}",
        description="Owner rental recognition",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("4000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("4000.00")
            )
        ]
    ))

    res = client.get(
        f"/api/v1/admin/partners/{owner_user.id}/balance",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert res.status_code == 200
    data = res.json()
    assert data["recipient_id"] == owner_user.id
    assert data["recipient_type"] == "OWNER"
    assert Decimal(str(data["ledger_partner_payable"])) == Decimal("4000.00")
    assert Decimal(str(data["available_settlement_headroom"])) == Decimal("4000.00")
    assert "owner_receivable" in data


def test_admin_can_retrieve_driver_balance(
    client,
    admin_token: str,
    db_session: Session,
    driver_user: User,
    test_booking
):
    """Verify admin can inspect driver balance with correct accounts and headroom."""
    ledger = LedgerService(db_session)
    ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_PAY_{uuid.uuid4().hex[:8]}",
        description="Driver earnings recognition",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("2500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("2500.00")
            )
        ]
    ))

    res = client.get(
        f"/api/v1/admin/partners/{driver_user.id}/balance",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert res.status_code == 200
    data = res.json()
    assert data["recipient_id"] == driver_user.id
    assert data["recipient_type"] == "DRIVER"
    assert Decimal(str(data["ledger_partner_payable"])) == Decimal("2500.00")
    assert Decimal(str(data["available_settlement_headroom"])) == Decimal("2500.00")
    assert "driver_receivable" in data


def test_invalid_partner_returns_not_found(client, admin_token: str, customer_user: User):
    """Verify non-existent partner or non-partner user returns 404 Not Found."""
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Non-existent user id
    res_unknown = client.get("/api/v1/admin/partners/9999999/balance", headers=headers)
    assert res_unknown.status_code == 404

    # Customer user without partner role/relationship
    res_customer = client.get(f"/api/v1/admin/partners/{customer_user.id}/balance", headers=headers)
    assert res_customer.status_code == 404
    assert "not an active or recognized partner" in res_customer.json()["message"].lower()


def test_partner_type_cannot_be_spoofed(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    test_car: Car
):
    """Verify server resolves partner type authoritatively; client cannot spoof recipient_type."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    # Even if client passes ?recipient_type=DRIVER in query, server derives OWNER
    res = client.get(f"/api/v1/admin/partners/{owner_user.id}/balance?recipient_type=DRIVER", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["recipient_type"] == "OWNER"
    assert data["recipient_id"] == owner_user.id


# ==============================================================================
# 3. Settlement Creation Tests (Items 10 - 17)
# ==============================================================================


def test_admin_can_create_draft_settlement(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """Verify admin can create a draft settlement run with server-authoritative defaults."""
    start = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    end = datetime.now(timezone.utc).isoformat()
    key = f"idem_create_{uuid.uuid4().hex[:8]}"

    payload = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": start,
        "period_end": end,
        "idempotency_key": key
    }
    res = client.post(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {admin_token}"},
        json=payload
    )
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "DRAFT"
    assert data["currency"] == "INR"
    assert Decimal(str(data["gross_amount"])) == Decimal("0.00")
    assert Decimal(str(data["deductions_amount"])) == Decimal("0.00")
    assert Decimal(str(data["net_amount"])) == Decimal("0.00")
    assert data["recipient_id"] == owner_user.id
    assert data["recipient_type"] == "OWNER"
    assert data["items"] == []
    assert data["adjustments"] == []


def test_currency_is_server_derived_as_inr(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """Verify currency cannot be supplied by client and is strictly server-derived."""
    payload = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "period_end": datetime.now(timezone.utc).isoformat(),
        "idempotency_key": f"idem_curr_{uuid.uuid4().hex[:8]}",
        "currency": "USD"  # Forbidden client-supplied field
    }
    res = client.post(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {admin_token}"},
        json=payload
    )
    assert res.status_code == 422


def test_client_cannot_supply_financial_totals(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """Verify client cannot supply gross, deductions, net, or status on creation."""
    base_payload = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "period_end": datetime.now(timezone.utc).isoformat(),
        "idempotency_key": f"idem_totals_{uuid.uuid4().hex[:8]}",
    }
    for forbidden_field in ["gross_amount", "deductions_amount", "net_amount", "status", "payout_reference"]:
        bad_payload = {**base_payload, forbidden_field: "1000.00" if "amount" in forbidden_field else "SETTLED"}
        res = client.post(
            "/api/v1/admin/settlements",
            headers={"Authorization": f"Bearer {admin_token}"},
            json=bad_payload
        )
        assert res.status_code == 422


def test_invalid_period_is_rejected(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """Verify period_start >= period_end is rejected with 422."""
    now = datetime.now(timezone.utc)
    payload = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": now.isoformat(),
        "period_end": (now - timedelta(days=1)).isoformat(),
        "idempotency_key": f"idem_period_{uuid.uuid4().hex[:8]}",
    }
    res = client.post(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {admin_token}"},
        json=payload
    )
    assert res.status_code == 422
    assert "period_start must be strictly before period_end" in res.text


def test_invalid_recipient_or_type_is_rejected(
    client,
    admin_token: str,
    customer_user: User,
    driver_user: User,
    owner_user: User
):
    """Verify unknown user or ineligible partner role is rejected."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    now = datetime.now(timezone.utc)
    base_payload = {
        "period_start": (now - timedelta(days=7)).isoformat(),
        "period_end": now.isoformat(),
    }

    # 1. Non-existent user
    res1 = client.post(
        "/api/v1/admin/settlements",
        headers=headers,
        json={**base_payload, "recipient_id": 9999999, "recipient_type": "OWNER", "idempotency_key": "k1"}
    )
    assert res1.status_code == 404

    # 2. Driver user attempted as OWNER without car/ownership
    res2 = client.post(
        "/api/v1/admin/settlements",
        headers=headers,
        json={**base_payload, "recipient_id": driver_user.id, "recipient_type": "OWNER", "idempotency_key": "k2"}
    )
    assert res2.status_code == 400
    assert "not eligible for recipient type owner" in res2.json()["message"].lower()

    # 3. Customer user attempted as DRIVER
    res3 = client.post(
        "/api/v1/admin/settlements",
        headers=headers,
        json={**base_payload, "recipient_id": customer_user.id, "recipient_type": "DRIVER", "idempotency_key": "k3"}
    )
    assert res3.status_code == 400
    assert "not eligible for recipient type driver" in res3.json()["message"].lower()


def test_same_idempotency_key_same_payload_replays_result(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """Verify identical idempotency key and payload safely replays the original result."""
    key = f"idem_replay_{uuid.uuid4().hex[:8]}"
    payload = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "period_end": datetime.now(timezone.utc).isoformat(),
        "idempotency_key": key
    }
    headers = {"Authorization": f"Bearer {admin_token}"}

    res1 = client.post("/api/v1/admin/settlements", headers=headers, json=payload)
    assert res1.status_code == 201
    settlement_id_1 = res1.json()["id"]

    res2 = client.post("/api/v1/admin/settlements", headers=headers, json=payload)
    assert res2.status_code == 201
    settlement_id_2 = res2.json()["id"]

    assert settlement_id_1 == settlement_id_2


def test_same_idempotency_key_different_payload_returns_conflict(
    client,
    admin_token: str,
    owner_user: User,
    test_car: Car
):
    """Verify same key with a different payload returns 409 IDEMPOTENCY_CONFLICT."""
    key = f"idem_conflict_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)
    payload1 = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (now - timedelta(days=7)).isoformat(),
        "period_end": now.isoformat(),
        "idempotency_key": key
    }
    payload2 = {
        "recipient_id": owner_user.id,
        "recipient_type": "OWNER",
        "period_start": (now - timedelta(days=14)).isoformat(),
        "period_end": (now - timedelta(days=7)).isoformat(),
        "idempotency_key": key
    }
    headers = {"Authorization": f"Bearer {admin_token}"}

    res1 = client.post("/api/v1/admin/settlements", headers=headers, json=payload1)
    assert res1.status_code == 201

    res2 = client.post("/api/v1/admin/settlements", headers=headers, json=payload2)
    assert res2.status_code == 409
    assert res2.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


def test_concurrent_creation_does_not_create_duplicates():
    """Verify concurrent requests with same key safely replay or serialize without duplicates on separate sessions."""
    setup_sess = SessionLocal()
    key = f"idem_conc_{uuid.uuid4().hex[:8]}"
    admin = User(
        first_name="AdminConc",
        last_name="Test",
        email=f"admin_conc_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        role="ADMIN",
        is_active=True
    )
    owner = User(
        first_name="OwnerConc",
        last_name="Test",
        email=f"owner_conc_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True
    )
    setup_sess.add_all([admin, owner])
    setup_sess.flush()

    car = Car(
        owner_id=owner.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS{key[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True
    )
    setup_sess.add(car)
    setup_sess.commit()
    admin_id = admin.id
    owner_id = owner.id
    car_id = car.id
    setup_sess.close()

    admin_token = create_access_token(user_id=admin_id, role="ADMIN")
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "recipient_id": owner_id,
        "recipient_type": "OWNER",
        "period_start": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
        "period_end": datetime.now(timezone.utc).isoformat(),
        "idempotency_key": key
    }

    # Use fresh unoverridden clients for independent connections
    def do_call():
        fresh_client = TestClient(app, raise_server_exceptions=False)
        return fresh_client.post("/api/v1/admin/settlements", headers=headers, json=payload)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_call)
            f2 = executor.submit(do_call)
            responses = [f1.result(), f2.result()]

        statuses = [r.status_code for r in responses]
        # At least one 201 must occur, the other can be 201 (replayed) or 409 (in progress)
        assert 201 in statuses

        cleanup_sess = SessionLocal()
        created_settlements = cleanup_sess.query(Settlement).filter(
            Settlement.recipient_id == owner_id
        ).all()
        # Exactly 1 settlement was created in the database
        assert len(created_settlements) == 1
        cleanup_sess.close()

    finally:
        cleanup_sess = SessionLocal()
        try:
            cleanup_sess.query(IdempotencyRecord).filter(IdempotencyRecord.user_id == admin_id).delete()
            cleanup_sess.query(Settlement).filter(Settlement.recipient_id == owner_id).delete()
            cleanup_sess.query(Car).filter(Car.id == car_id).delete()
            cleanup_sess.query(User).filter(User.id.in_([admin_id, owner_id])).delete()
            cleanup_sess.commit()
        finally:
            cleanup_sess.close()


# ==============================================================================
# 4. Allocation Tests (Items 18 - 24)
# ==============================================================================


@pytest.fixture
def owner_payable_line(db_session: Session, owner_user: User, test_booking) -> FinancialTransactionLine:
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWN_REV_{uuid.uuid4().hex[:8]}",
        description="Owner rental revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("4000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("4000.00")
            )
        ]
    ))
    return tx.lines[1]


@pytest.fixture
def draft_owner_settlement(db_session: Session, owner_user: User) -> Settlement:
    svc = SettlementService(db_session)
    return svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )


def test_admin_can_allocate_valid_obligation_line(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement,
    owner_payable_line: FinancialTransactionLine,
    test_booking
):
    """Verify admin can allocate an obligation line to a draft settlement."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "obligation_line_id": str(owner_payable_line.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 1500.00,
        "idempotency_key": f"idem_alloc_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/items",
        headers=headers,
        json=payload
    )
    assert res.status_code == 201
    data = res.json()
    assert Decimal(str(data["gross_amount"])) == Decimal("1500.00")
    assert Decimal(str(data["net_amount"])) == Decimal("1500.00")
    assert len(data["items"]) == 1
    assert Decimal(str(data["items"][0]["allocated_amount"])) == Decimal("1500.00")


def test_non_draft_settlement_rejects_allocation(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement,
    owner_payable_line: FinancialTransactionLine,
    test_booking
):
    """Verify allocating to a PROCESSING or SETTLED settlement returns 422 INVALID_SETTLEMENT_STATE."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)

    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "obligation_line_id": str(owner_payable_line.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 1000.00,
        "idempotency_key": f"idem_nondraft_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/items",
        headers=headers,
        json=payload
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "INVALID_SETTLEMENT_STATE"


def test_cross_partner_allocation_is_rejected(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement,
    driver_user: User,
    test_booking
):
    """Verify obligation line belonging to driver cannot be allocated to owner settlement."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_REV_{uuid.uuid4().hex[:8]}",
        description="Driver revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))
    driver_line = tx.lines[1]

    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "obligation_line_id": str(driver_line.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 500.00,
        "idempotency_key": f"idem_cross_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/items",
        headers=headers,
        json=payload
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "SETTLEMENT_ALLOCATION_ERROR"
    assert "not settlement recipient" in res.json()["message"].lower()


def test_mismatched_booking_is_rejected(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement,
    owner_payable_line: FinancialTransactionLine
):
    """Verify mismatched booking ID is rejected with 422."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "obligation_line_id": str(owner_payable_line.id),
        "booking_id": str(uuid.uuid4()),  # Random mismatch
        "item_type": "TRIP_EARNING",
        "allocated_amount": 500.00,
        "idempotency_key": f"idem_misbook_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/items",
        headers=headers,
        json=payload
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "SETTLEMENT_ALLOCATION_ERROR"
    assert "does not match obligation parent transaction booking_id" in res.json()["message"]


def test_allocation_beyond_headroom_is_rejected(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement,
    owner_payable_line: FinancialTransactionLine,
    test_booking
):
    """Verify allocating more than obligation line credit cap (4000.00) is rejected."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "obligation_line_id": str(owner_payable_line.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 4500.00,  # Cap is 4000.00
        "idempotency_key": f"idem_over_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/items",
        headers=headers,
        json=payload
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "SETTLEMENT_ALLOCATION_ERROR"
    assert "exceeds available obligation headroom" in res.json()["message"]


def test_obligation_line_locking_prevents_concurrent_over_allocation():
    """Verify concurrent allocation attempts against a single obligation line are locked and do not over-allocate."""
    setup_sess = SessionLocal()
    key = f"alloc_lock_{uuid.uuid4().hex[:8]}"
    owner = User(
        first_name="OwnerLock",
        last_name="Test",
        email=f"owner_lock_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True
    )
    admin = User(
        first_name="AdminLock",
        last_name="Test",
        email=f"admin_lock_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        role="ADMIN",
        is_active=True
    )
    setup_sess.add_all([owner, admin])
    setup_sess.flush()

    car = Car(
        owner_id=owner.id,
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
        is_active=True,
        is_available=True
    )
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=owner.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="WITHOUT_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc),
        end_time=datetime.now(timezone.utc) + timedelta(days=1),
        pickup_location="Loc A",
        dropoff_location="Loc B",
        payment_stage="UNPAID",
        payment_option="FULL",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("2000.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("2000.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00")
    )
    setup_sess.add(booking)
    setup_sess.flush()

    ledger = LedgerService(setup_sess)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"LOCK_TX_{key}",
        description="Concurrent test line",
        booking_id=booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=owner.id,
                debit=Decimal("2000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner.id,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00")
            )
        ]
    ))
    obligation_line_id = tx.lines[1].id

    settle_svc = SettlementService(setup_sess)
    s1 = settle_svc.create_settlement_run(
        recipient_id=owner.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    s2 = settle_svc.create_settlement_run(
        recipient_id=owner.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    s1_id = s1.id
    s2_id = s2.id
    admin_id = admin.id
    owner_id = owner.id
    tx_id = tx.id
    booking_id = booking.id
    car_id = car.id

    setup_sess.commit()
    setup_sess.close()

    admin_token = create_access_token(user_id=admin_id, role="ADMIN")
    headers = {"Authorization": f"Bearer {admin_token}"}

    def allocate_call(settlement_id, key_suffix):
        fresh_client = TestClient(app, raise_server_exceptions=False)
        return fresh_client.post(
            f"/api/v1/admin/settlements/{settlement_id}/items",
            headers=headers,
            json={
                "obligation_line_id": str(obligation_line_id),
                "booking_id": str(booking_id),
                "item_type": "TRIP_EARNING",
                "allocated_amount": 1500.00,
                "idempotency_key": f"key_conc_{key_suffix}"
            }
        )

    try:
        # Both try to allocate 1500.00 from a line with cap 2000.00. 1500 + 1500 = 3000 > 2000.
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(allocate_call, s1_id, "s1")
            f2 = executor.submit(allocate_call, s2_id, "s2")
            responses = [f1.result(), f2.result()]

        statuses = [r.status_code for r in responses]
        assert 201 in statuses
        assert 422 in statuses  # The over-allocating request failed with 422

    finally:
        cleanup_sess = SessionLocal()
        cleanup_sess.info["allow_test_cleanup"] = True
        try:
            cleanup_sess.query(IdempotencyRecord).filter(IdempotencyRecord.user_id == admin_id).delete()
            cleanup_sess.query(SettlementItem).filter(SettlementItem.settlement_id.in_([s1_id, s2_id])).delete()
            cleanup_sess.query(Settlement).filter(Settlement.id.in_([s1_id, s2_id])).delete()
            cleanup_sess.query(FinancialTransactionLine).filter(FinancialTransactionLine.transaction_id == tx_id).delete()
            cleanup_sess.query(FinancialTransaction).filter(FinancialTransaction.id == tx_id).delete()
            cleanup_sess.query(Booking).filter(Booking.id == booking_id).delete()
            cleanup_sess.query(Car).filter(Car.id == car_id).delete()
            cleanup_sess.query(User).filter(User.id.in_([admin_id, owner_id])).delete()
            cleanup_sess.commit()
        finally:
            cleanup_sess.close()


def test_failed_settlement_allocations_do_not_consume_headroom(
    client,
    admin_token: str,
    db_session: Session,
    owner_user: User,
    owner_payable_line: FinancialTransactionLine,
    test_booking
):
    """Verify obligation headroom is released when a previous settlement transitions to FAILED."""
    svc = SettlementService(db_session)
    s1 = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    svc.allocate_obligation_item(
        settlement_id=s1.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_payable_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("4000.00")
        )
    )
    # Transition s1 to PROCESSING then FAILED
    svc.transition_status(s1.id, SettlementStatus.PROCESSING)
    svc.transition_status(s1.id, SettlementStatus.FAILED)

    # Now create s2 and allocate the full 4000.00 again via the admin endpoint
    s2 = svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "obligation_line_id": str(owner_payable_line.id),
        "booking_id": str(test_booking.id),
        "item_type": "TRIP_EARNING",
        "allocated_amount": 4000.00,
        "idempotency_key": f"idem_failed_recover_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{s2.id}/items",
        headers=headers,
        json=payload
    )
    assert res.status_code == 201
    assert Decimal(str(res.json()["gross_amount"])) == Decimal("4000.00")


# ==============================================================================
# 5. Settlement Adjustment Tests (Items 25 - 28)
# ==============================================================================


def test_admin_can_add_valid_adjustment(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement
):
    """Verify admin can add manual adjustment to a draft settlement."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "adjustment_type": "CHALLAN_PENALTY",
        "amount": 350.00,
        "payout_effect": "REDUCE",
        "reason": "Traffic challan offset",
        "reference_id": "CHALLAN_001",
        "idempotency_key": f"idem_adj_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/adjustments",
        headers=headers,
        json=payload
    )
    assert res.status_code == 201
    data = res.json()
    assert len(data["adjustments"]) == 1
    adj = data["adjustments"][0]
    assert Decimal(str(adj["amount"])) == Decimal("350.00")
    assert adj["payout_effect"] == "REDUCE"
    assert adj["reason"] == "Traffic challan offset"


def test_non_draft_adjustment_is_rejected(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement
):
    """Verify adding adjustment to a non-DRAFT settlement returns 422 INVALID_SETTLEMENT_STATE."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)

    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "adjustment_type": "CHALLAN_PENALTY",
        "amount": 100.00,
        "payout_effect": "REDUCE",
        "reason": "Test",
        "idempotency_key": f"idem_nondraft_adj_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/adjustments",
        headers=headers,
        json=payload
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "INVALID_SETTLEMENT_STATE"


def test_invalid_financial_transaction_reference_rejected(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement
):
    """Verify non-existent financial transaction ID is rejected with 400 Bad Request."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "adjustment_type": "DISPUTE_DAMAGE_DEDUCTION",
        "amount": 200.00,
        "payout_effect": "REDUCE",
        "reason": "Dispute adjustment",
        "financial_transaction_id": str(uuid.uuid4()),
        "idempotency_key": f"idem_bad_tx_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/adjustments",
        headers=headers,
        json=payload
    )
    assert res.status_code == 400
    assert "not found" in res.json()["message"].lower()


def test_adjustment_recipient_mismatch_rejected(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement,
    driver_user: User,
    test_booking
):
    """Verify financial transaction belonging to another partner is rejected on adjustment."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_MISMATCH_{uuid.uuid4().hex[:8]}",
        description="Driver revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    ))

    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "adjustment_type": "DISPUTE_DAMAGE_DEDUCTION",
        "amount": 100.00,
        "payout_effect": "REDUCE",
        "reason": "Mismatch dispute",
        "financial_transaction_id": str(tx.id),
        "idempotency_key": f"idem_mismatch_tx_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/adjustments",
        headers=headers,
        json=payload
    )
    assert res.status_code == 400
    assert "has no lines associated with recipient" in res.json()["message"].lower()


# ==============================================================================
# 6. Settlement Lifecycle Tests (Items 29 - 35)
# ==============================================================================


def test_valid_draft_to_processing_transition_succeeds(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement
):
    """Verify DRAFT → PROCESSING transition succeeds."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "new_status": "PROCESSING",
        "idempotency_key": f"idem_trans_proc_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json=payload
    )
    assert res.status_code == 200
    assert res.json()["status"] == "PROCESSING"


def test_invalid_lifecycle_transition_is_rejected(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement
):
    """Verify invalid transition DRAFT → SETTLED is rejected with 422 INVALID_SETTLEMENT_STATE."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "new_status": "SETTLED",
        "payout_reference": "PAY_REF_TEST",
        "idempotency_key": f"idem_bad_trans_{uuid.uuid4().hex[:8]}"
    }
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json=payload
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "INVALID_SETTLEMENT_STATE"
    assert "cannot transition settlement from 'draft' to 'settled'" in res.json()["message"].lower()


def test_processing_to_settled_requires_payout_reference(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement
):
    """Verify PROCESSING → SETTLED transition strictly requires non-empty payout_reference."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)

    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Missing payout_reference
    res1 = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "idempotency_key": "k_ref_missing"}
    )
    assert res1.status_code == 422
    assert "payout_reference is mandatory" in res1.json()["message"].lower()

    # 2. Empty string payout_reference
    res2 = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "payout_reference": "   ", "idempotency_key": "k_ref_empty"}
    )
    assert res2.status_code == 422
    assert "payout_reference is mandatory" in res2.json()["message"].lower()

    # 3. Valid payout_reference
    res3 = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "payout_reference": "PAY_REF_PROD_12345", "idempotency_key": "k_ref_valid"}
    )
    assert res3.status_code == 200
    assert res3.json()["status"] == "SETTLED"
    assert res3.json()["payout_reference"] == "PAY_REF_PROD_12345"


def test_processing_to_failed_succeeds(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement
):
    """Verify PROCESSING → FAILED transition succeeds."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)

    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "FAILED", "idempotency_key": f"idem_failed_{uuid.uuid4().hex[:8]}"}
    )
    assert res.status_code == 200
    assert res.json()["status"] == "FAILED"


def test_processing_to_pending_recovery_succeeds(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement
):
    """Verify PROCESSING → PENDING_RECOVERY transition succeeds."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)

    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "PENDING_RECOVERY", "idempotency_key": f"idem_pendrec_{uuid.uuid4().hex[:8]}"}
    )
    assert res.status_code == 200
    assert res.json()["status"] == "PENDING_RECOVERY"


def test_pending_recovery_to_settled_requires_payout_reference(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement
):
    """Verify PENDING_RECOVERY → SETTLED transition strictly requires payout_reference."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PENDING_RECOVERY)

    headers = {"Authorization": f"Bearer {admin_token}"}

    # Missing reference
    res1 = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "idempotency_key": "k_rec_missing"}
    )
    assert res1.status_code == 422
    assert "payout_reference is mandatory" in res1.json()["message"].lower()

    # Valid reference
    res2 = client.post(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
        headers=headers,
        json={"new_status": "SETTLED", "payout_reference": "RECOVERY_PAY_999", "idempotency_key": "k_rec_valid"}
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "SETTLED"
    assert res2.json()["payout_reference"] == "RECOVERY_PAY_999"


def test_terminal_status_transitions_are_rejected(
    client,
    admin_token: str,
    db_session: Session,
    draft_owner_settlement: Settlement
):
    """Verify transitions out of terminal states (SETTLED or FAILED) are rejected."""
    svc = SettlementService(db_session)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.PROCESSING)
    svc.transition_status(draft_owner_settlement.id, SettlementStatus.SETTLED, payout_reference="FINAL_PAY_123")

    headers = {"Authorization": f"Bearer {admin_token}"}
    for target in ["DRAFT", "PROCESSING", "FAILED", "PENDING_RECOVERY"]:
        res = client.post(
            f"/api/v1/admin/settlements/{draft_owner_settlement.id}/transition",
            headers=headers,
            json={"new_status": target, "idempotency_key": f"k_term_{target}"}
        )
        assert res.status_code == 422
        assert res.json()["error_code"] == "INVALID_SETTLEMENT_STATE"


# ==============================================================================
# 7. Privacy, Response & Regression Invariant Tests (Items 36 - 38)
# ==============================================================================


def test_partner_safe_response_fields_remain_protected(
    client,
    owner_token: str,
    draft_owner_settlement: Settlement
):
    """Verify partner self-service detail endpoint does NOT leak recipient_id."""
    headers = {"Authorization": f"Bearer {owner_token}"}
    res = client.get(
        f"/api/v1/partners/me/settlements/{draft_owner_settlement.id}",
        headers=headers
    )
    assert res.status_code == 200
    data = res.json()
    assert "recipient_id" not in data
    assert "recipient_type" not in data


def test_admin_response_contains_recipient_info(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement,
    owner_user: User
):
    """Verify admin endpoints include recipient_id and recipient_type."""
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Detail
    res_detail = client.get(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}",
        headers=headers
    )
    assert res_detail.status_code == 200
    data_detail = res_detail.json()
    assert data_detail["recipient_id"] == owner_user.id
    assert data_detail["recipient_type"] == "OWNER"

    # List
    res_list = client.get("/api/v1/admin/settlements", headers=headers)
    assert res_list.status_code == 200
    data_list = res_list.json()
    assert len(data_list) >= 1
    match = next(s for s in data_list if s["id"] == str(draft_owner_settlement.id))
    assert match["recipient_id"] == owner_user.id
    assert match["recipient_type"] == "OWNER"


def test_secrets_and_payment_credentials_absent_from_responses(
    client,
    admin_token: str,
    draft_owner_settlement: Settlement
):
    """Verify admin responses contain no secrets, passwords, tokens, or card numbers."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.get(
        f"/api/v1/admin/settlements/{draft_owner_settlement.id}",
        headers=headers
    )
    assert res.status_code == 200
    text = res.text.lower()
    for sensitive_keyword in ["password", "secret", "hash", "jwt", "card_number", "cvv", "key_id"]:
        assert sensitive_keyword not in text
