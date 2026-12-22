from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.ledger import FinancialTransaction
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


@pytest.fixture
def auth_headers_customer(customer_user: User):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_headers_other_customer(db_session: Session):
    other_user = User(
        first_name="Other",
        last_name="Customer",
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9198{uuid.uuid4().int % 100000000:08d}",
        password_hash="argon2_fake_hash",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(other_user)
    db_session.flush()
    token = create_access_token(user_id=other_user.id, role="CUSTOMER")
    return {"Authorization": f"Bearer {token}"}, other_user


@pytest.fixture
def auth_headers_admin(db_session: Session):
    admin = User(
        first_name="Super",
        last_name="Admin",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9199{uuid.uuid4().int % 100000000:08d}",
        password_hash="argon2_fake_hash",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    token = create_access_token(user_id=admin.id, role="ADMIN")
    return {"Authorization": f"Bearer {token}"}


def create_sample_booking(
    db: Session,
    customer_id: int,
    car_id: uuid.UUID,
    owner_id: int,
    status: str = "CONFIRMED",
    start_offset_days: int = 2,
    end_offset_days: int = 5,
    amount_paid: Decimal = Decimal("0.00"),
    amount_due: Decimal = Decimal("4000.00"),
) -> Booking:
    now = datetime.now(timezone.utc)
    booking = Booking(
        id=uuid.uuid4(),
        customer_id=customer_id,
        car_id=car_id,
        driver_id=None,
        owner_of_record_id=owner_id,
        booking_type="SELF_DRIVE",
        status=status,
        start_time=now + timedelta(days=start_offset_days),
        end_time=now + timedelta(days=end_offset_days),
        pickup_location="Hitec City Metro Station",
        dropoff_location="Gachibowli Stadium",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3500.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("5000.00"),
        amount_collected_by_gocars=amount_paid,
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=amount_paid,
        amount_due=amount_due,
        amount_refunded=Decimal("0.00"),
        net_paid=amount_paid,
        created_at=now,
        updated_at=now,
    )
    db.add(booking)
    db.flush()
    return booking


def get_err_msg(resp) -> str:
    data = resp.json()
    return str(data.get("message") or data.get("detail") or "").lower()


# ==============================================================================
# SECTION 1: Authentication Requirements
# ==============================================================================

def test_unauthenticated_my_bookings_rejected(api_client: TestClient):
    """GET /api/v1/bookings/me requires Bearer token."""
    resp = api_client.get("/api/v1/bookings/me")
    assert resp.status_code == 401


def test_unauthenticated_booking_detail_rejected(api_client: TestClient):
    """GET /api/v1/bookings/{id} requires Bearer token."""
    resp = api_client.get(f"/api/v1/bookings/{uuid.uuid4()}")
    assert resp.status_code == 401


def test_unauthenticated_cancellation_rejected(api_client: TestClient):
    """POST /api/v1/bookings/{id}/cancel requires Bearer token."""
    resp = api_client.post(f"/api/v1/bookings/{uuid.uuid4()}/cancel")
    assert resp.status_code == 401


# ==============================================================================
# SECTION 2: List My Bookings (GET /api/v1/bookings/me)
# ==============================================================================

def test_list_my_bookings_empty(api_client: TestClient, auth_headers_customer: dict):
    """Returns empty list for user with no bookings."""
    resp = api_client.get("/api/v1/bookings/me", headers=auth_headers_customer)
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["limit"] == 20
    assert data["offset"] == 0


def test_list_my_bookings_returns_only_authenticated_customer_records(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    auth_headers_other_customer: tuple,
    test_car: Car,
    owner_user: User,
):
    """Customer A only sees Customer A's bookings; Customer B only sees Customer B's."""
    headers_b, user_b = auth_headers_other_customer

    # Create 2 bookings for Customer A
    b_a1 = create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)
    b_a2 = create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)

    # Create 1 booking for Customer B
    b_b1 = create_sample_booking(db_session, user_b.id, test_car.id, owner_user.id)

    # Fetch for Customer A
    resp_a = api_client.get("/api/v1/bookings/me", headers=auth_headers_customer)
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert data_a["total"] == 2
    ids_a = {item["id"] for item in data_a["items"]}
    assert ids_a == {str(b_a1.id), str(b_a2.id)}
    assert str(b_b1.id) not in ids_a

    # Fetch for Customer B
    resp_b = api_client.get("/api/v1/bookings/me", headers=headers_b)
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert data_b["total"] == 1
    assert data_b["items"][0]["id"] == str(b_b1.id)


def test_list_my_bookings_pagination(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Verifies limit and offset pagination controls."""
    for _ in range(5):
        create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)

    resp = api_client.get("/api/v1/bookings/me?limit=2&offset=1", headers=auth_headers_customer)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["items"]) == 2
    assert data["total"] == 5
    assert data["limit"] == 2
    assert data["offset"] == 1


def test_list_my_bookings_customer_privacy(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Ensures sensitive owner/driver information is never exposed."""
    create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)

    resp = api_client.get("/api/v1/bookings/me", headers=auth_headers_customer)
    assert resp.status_code == 200
    item = resp.json()["items"][0]

    # Verify customer-safe car fields exist
    assert "car" in item
    assert item["car"]["make"] == test_car.make
    assert item["car"]["model"] == test_car.model

    # Verify sensitive data strictly excluded
    assert "owner_of_record_id" not in item
    assert "owner" not in item
    assert "driver_id" not in item
    assert "cancellation_policy_id" not in item
    assert "password_hash" not in str(resp.json())
    assert "license_plate" not in item["car"]
    assert "vin" not in item["car"]


# ==============================================================================
# SECTION 3: Booking Detail (GET /api/v1/bookings/{id})
# ==============================================================================

def test_get_booking_detail_success(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Customer can view own booking details."""
    booking = create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)

    resp = api_client.get(f"/api/v1/bookings/{booking.id}", headers=auth_headers_customer)
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(booking.id)
    assert data["status"] == "CONFIRMED"
    assert data["car_id"] == str(test_car.id)
    assert data["car"]["make"] == test_car.make
    assert data["pickup_location"] == "Hitec City Metro Station"
    assert data["customer_obligation_amount"] == "5000.00"


def test_get_booking_detail_forbidden_for_other_customer(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_other_customer: tuple,
    test_car: Car,
    owner_user: User,
):
    """Customer B cannot view Customer A's booking (403 Forbidden)."""
    booking = create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)
    headers_b, _ = auth_headers_other_customer

    resp = api_client.get(f"/api/v1/bookings/{booking.id}", headers=headers_b)
    assert resp.status_code == 403
    assert "forbidden" in get_err_msg(resp)


def test_get_booking_detail_admin_allowed(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_admin: dict,
    test_car: Car,
    owner_user: User,
):
    """Admin can view any customer's booking."""
    booking = create_sample_booking(db_session, customer_user.id, test_car.id, owner_user.id)

    resp = api_client.get(f"/api/v1/bookings/{booking.id}", headers=auth_headers_admin)
    assert resp.status_code == 200
    assert resp.json()["id"] == str(booking.id)


def test_get_booking_detail_not_found(api_client: TestClient, auth_headers_customer: dict):
    """Returns 404 for unknown booking UUID."""
    unknown_id = uuid.uuid4()
    resp = api_client.get(f"/api/v1/bookings/{unknown_id}", headers=auth_headers_customer)
    assert resp.status_code == 404


def test_get_booking_detail_malformed_uuid(api_client: TestClient, auth_headers_customer: dict):
    """Returns 422 for non-UUID parameter."""
    resp = api_client.get("/api/v1/bookings/not-a-uuid", headers=auth_headers_customer)
    assert resp.status_code == 422


# ==============================================================================
# SECTION 4: Booking Cancellation (POST /api/v1/bookings/{id}/cancel)
# ==============================================================================

def test_cancel_booking_success(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Customer can cancel their own CONFIRMED booking before trip start."""
    booking = create_sample_booking(
        db_session,
        customer_user.id,
        test_car.id,
        owner_user.id,
        status="CONFIRMED"
    )

    resp = api_client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "Schedule changed"},
        headers=auth_headers_customer,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["booking_id"] == str(booking.id)
    assert data["status"] == "CANCELLED"
    assert data["cancellation_reason"] == "Schedule changed"
    assert data["cancelled_at"] is not None

    # Verify persistence in DB
    refreshed = db_session.get(Booking, booking.id)
    assert refreshed.status == "CANCELLED"
    assert refreshed.cancellation_reason == "Schedule changed"
    assert refreshed.cancelled_at is not None


def test_cancel_booking_produces_zero_ledger_transactions(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Technical cancellation produces 0 ledger rows (no fabricated penalties or revenue)."""
    booking = create_sample_booking(
        db_session,
        customer_user.id,
        test_car.id,
        owner_user.id,
        status="CONFIRMED"
    )

    resp = api_client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "No fee cancellation"},
        headers=auth_headers_customer,
    )
    assert resp.status_code == 200

    txs = db_session.execute(
        select(FinancialTransaction).where(FinancialTransaction.booking_id == booking.id)
    ).scalars().all()
    assert len(txs) == 0


def test_cancel_booking_already_cancelled_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Attempting to cancel an already CANCELLED booking returns 400 Bad Request."""
    booking = create_sample_booking(
        db_session,
        customer_user.id,
        test_car.id,
        owner_user.id,
        status="CANCELLED"
    )

    resp = api_client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "Second cancel"},
        headers=auth_headers_customer,
    )
    assert resp.status_code == 400
    assert "already cancelled" in get_err_msg(resp)


def test_cancel_booking_completed_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Attempting to cancel a COMPLETED booking returns 400 Bad Request."""
    booking = create_sample_booking(
        db_session,
        customer_user.id,
        test_car.id,
        owner_user.id,
        status="COMPLETED"
    )

    resp = api_client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "Cannot cancel completed"},
        headers=auth_headers_customer,
    )
    assert resp.status_code == 400
    assert "completed" in get_err_msg(resp)


def test_cancel_booking_in_progress_rejected(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_customer: dict,
    test_car: Car,
    owner_user: User,
):
    """Mid-trip cancellation on IN_PROGRESS booking returns 400 Bad Request."""
    # Note: IN_PROGRESS requires amount_due == 0.00 to pass DB constraint
    booking = create_sample_booking(
        db_session,
        customer_user.id,
        test_car.id,
        owner_user.id,
        status="IN_PROGRESS",
        amount_paid=Decimal("5000.00"),
        amount_due=Decimal("0.00")
    )

    resp = api_client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "Mid-trip cancel attempt"},
        headers=auth_headers_customer,
    )
    assert resp.status_code == 400
    err = get_err_msg(resp)
    assert "in-progress" in err or "mid-trip" in err


def test_cancel_other_customer_booking_forbidden(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    auth_headers_other_customer: tuple,
    test_car: Car,
    owner_user: User,
):
    """Customer B cannot cancel Customer A's booking (403 Forbidden)."""
    booking = create_sample_booking(
        db_session,
        customer_user.id,
        test_car.id,
        owner_user.id,
        status="CONFIRMED"
    )
    headers_b, _ = auth_headers_other_customer

    resp = api_client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"reason": "Unauthorized attempt"},
        headers=headers_b,
    )
    assert resp.status_code == 403
    assert "forbidden" in get_err_msg(resp)
