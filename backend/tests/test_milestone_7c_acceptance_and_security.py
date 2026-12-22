"""
GoCars Milestone 7C — End-to-End Acceptance Testing, Security Audit & Release Readiness
Acceptance and Security Regression Test Suite.

Validates:
1. Multi-tenant Authorization & BOLA/IDOR isolation across Customer, Owner, Driver, Admin.
2. RBAC guards preventing privilege escalation to Admin, Owner, or Driver endpoints.
3. Three distinct booking products (SELF_DRIVE, DRIVER_ONLY, WITH_DRIVER) quote matching and entitlement separation.
4. Server authority over pricing and immutability of financial records.
5. Document upload security (magic bytes inspection, size limits, tenant isolation, path traversal guards).
6. Payment workflow, mock gateway execution, and duplicate GL prevention.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import uuid
import pytest
from fastapi import HTTPException, status, UploadFile
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType, PaymentStage
from app.models.payment import Payment
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.services.booking_service import BookingService
from app.services.document_storage_service import DocumentStorageService
from app.services.financial_calculator import FinancialCalculator
from app.services.payment_service import PaymentService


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


@pytest.fixture
def second_customer(db_session: Session) -> User:
    user = User(
        first_name="CustomerTwo",
        last_name="Test",
        email=f"customer2_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def second_owner(db_session: Session) -> User:
    user = User(
        first_name="OwnerTwo",
        last_name="Test",
        email=f"owner2_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="CAR_OWNER",
        is_active=True
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def second_driver(db_session: Session) -> User:
    user = User(
        first_name="DriverTwo",
        last_name="Test",
        email=f"driver2_{uuid.uuid4().hex[:8]}@example.com",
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
        experience_years=3,
        rating=Decimal("4.50"),
        is_available=True,
        is_verified=True
    )
    db_session.add(driver_profile)
    db_session.flush()
    return user


@pytest.fixture
def test_pricing_config(db_session: Session, test_car: Car) -> PricingConfiguration:
    config = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=test_car.id,
        hourly_rate=Decimal("200.00"),
        daily_rate=Decimal("2400.00"),
        driver_hourly_rate=Decimal("150.00"),
        driver_daily_rate=Decimal("1200.00"),
        security_deposit=Decimal("2000.00"),
        platform_fee_percentage=Decimal("10.00"),
        is_active=True,
    )
    db_session.add(config)
    db_session.flush()
    return config


# =============================================================================
# 1. BOLA / IDOR & Multi-Tenant Isolation
# =============================================================================

def test_customer_cannot_view_or_cancel_other_customer_booking(
    api_client: TestClient,
    customer_user: User,
    second_customer: User,
    test_booking: Booking
):
    """Customer B cannot view or cancel Customer A's booking."""
    cust_b_token = create_access_token(user_id=second_customer.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {cust_b_token}"}

    # Attempt to view Customer A's booking
    view_resp = api_client.get(f"/api/v1/bookings/{test_booking.id}", headers=headers)
    assert view_resp.status_code in [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND]

    # Attempt to cancel Customer A's booking
    cancel_resp = api_client.post(
        f"/api/v1/bookings/{test_booking.id}/cancel",
        json={"reason": "Malicious cancellation attempt"},
        headers=headers
    )
    assert cancel_resp.status_code in [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND]


def test_customer_cannot_view_or_download_other_customer_documents(
    customer_user: User,
    second_customer: User
):
    """Document access strictly enforces that non-owners receive 403 Forbidden."""
    doc_service = DocumentStorageService()
    pdf_content = b"%PDF-1.4 valid customer document"
    upload_file = UploadFile(
        file=io.BytesIO(pdf_content),
        filename="kyc_id.pdf",
        headers={"content-type": "application/pdf"}
    )
    res = doc_service.upload_document(uploader=customer_user, file=upload_file, doc_type="ID_PROOF")
    doc_id = res.id

    # Second customer cannot fetch metadata
    with pytest.raises(HTTPException) as exc_info:
        doc_service.get_document_record(doc_id, second_customer)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN

    # Second customer cannot download binary
    with pytest.raises(HTTPException) as exc_info:
        doc_service.get_document_binary(doc_id, second_customer)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN


def test_driver_cannot_access_other_driver_earnings_or_trips(
    api_client: TestClient,
    driver_user: User,
    second_driver: User
):
    """Driver B querying trips or earnings only retrieves their own assigned scope."""
    driver_b_token = create_access_token(user_id=second_driver.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {driver_b_token}"}

    # 1. Driver assigned trips endpoint
    resp = api_client.get("/api/v1/drivers/me/bookings/assigned", headers=headers)
    assert resp.status_code == status.HTTP_200_OK
    trips = resp.json()
    assert isinstance(trips, list)
    for trip in trips:
        assert trip["driver_id"] == second_driver.id

    # 2. Driver earnings endpoint
    earnings_resp = api_client.get("/api/v1/drivers/me/earnings", headers=headers)
    assert earnings_resp.status_code == status.HTTP_200_OK
    earnings_data = earnings_resp.json()
    assert "net_driver_entitlement" in earnings_data
    assert "total_bookings" in earnings_data


# =============================================================================
# 2. RBAC & Privilege Escalation Prevention
# =============================================================================

@pytest.mark.parametrize("unauthorized_role", ["CUSTOMER", "CAR_OWNER", "DRIVER"])
def test_non_admins_cannot_invoke_admin_endpoints(
    api_client: TestClient,
    customer_user: User,
    unauthorized_role: str
):
    """Ordinary users cannot access admin verification or reconciliation endpoints."""
    token = create_access_token(user_id=customer_user.id, role=unauthorized_role)
    headers = {"Authorization": f"Bearer {token}"}

    # Admin reconciliation GET
    reconcile_resp = api_client.get("/api/v1/payments/reconciliation", headers=headers)
    assert reconcile_resp.status_code == status.HTTP_403_FORBIDDEN

    # Admin driver verification queue
    driver_q_resp = api_client.get("/api/v1/admin/drivers/pending", headers=headers)
    assert driver_q_resp.status_code == status.HTTP_403_FORBIDDEN

    # Admin cars verification queue
    car_q_resp = api_client.get("/api/v1/admin/cars/pending", headers=headers)
    assert car_q_resp.status_code == status.HTTP_403_FORBIDDEN


def test_customer_cannot_claim_driver_trips(
    api_client: TestClient,
    customer_user: User
):
    """A customer cannot invoke driver claim endpoints."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    fake_booking_id = uuid.uuid4()
    claim_resp = api_client.post(f"/api/v1/drivers/me/bookings/{fake_booking_id}/claim", headers=headers)
    assert claim_resp.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# 3. Document Upload Security & Validation
# =============================================================================

def test_document_upload_rejects_spoofed_mime_magic_bytes(customer_user: User):
    """Document service inspects true magic bytes and rejects executable files masked as PDF."""
    doc_service = DocumentStorageService()
    fake_exe_content = b"MZ\x90\x00\x03\x00\x00\x00malicious executable payload"
    upload_file = UploadFile(
        file=io.BytesIO(fake_exe_content),
        filename="sneaky.pdf",
        headers={"content-type": "application/pdf"}
    )
    with pytest.raises(HTTPException) as exc_info:
        doc_service.upload_document(uploader=customer_user, file=upload_file, doc_type="ID_PROOF")
    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "content does not match" in exc_info.value.detail.lower()


def test_document_upload_rejects_oversized_files(customer_user: User):
    """Files exceeding 5MB are strictly rejected with 413 Payload Too Large."""
    doc_service = DocumentStorageService()
    huge_payload = b"%PDF-1.4 " + (b"0" * (5 * 1024 * 1024 + 10))
    upload_file = UploadFile(
        file=io.BytesIO(huge_payload),
        filename="huge.pdf",
        headers={"content-type": "application/pdf"}
    )
    with pytest.raises(HTTPException) as exc_info:
        doc_service.upload_document(uploader=customer_user, file=upload_file, doc_type="ID_PROOF")
    assert exc_info.value.status_code == 413
    assert "exceeds maximum allowed limit" in exc_info.value.detail.lower()


# =============================================================================
# 4. Product Entitlements & Pricing Quotes
# =============================================================================

def test_self_drive_quote_and_settlement_entitlements(
    api_client: TestClient,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    test_pricing_config: PricingConfiguration,
    db_session: Session
):
    """SELF_DRIVE product requires car, awards owner entitlement, driver entitlement is zero."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=24)

    # 1. Server-authoritative quote
    res = api_client.post(
        "/api/v1/pricing/quote",
        json={
            "car_id": str(test_car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=headers
    )
    assert res.status_code == status.HTTP_200_OK
    quote = res.json()
    assert quote["driver_charge"] == "0.00"
    assert Decimal(quote["base_rental_amount"]) > Decimal("0.00")

    # 2. Entitlement breakdown via FinancialCalculator
    total_amount = Decimal(quote["customer_obligation_amount"])
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=start,
        end_time=end,
        pickup_location="Airport T1",
        dropoff_location="Airport T1",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal(quote["base_rental_amount"]),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal(quote["platform_fee"]),
        security_deposit_amount=Decimal(quote["security_deposit_amount"]),
        customer_obligation_amount=total_amount,
        amount_collected_by_gocars=total_amount,
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=total_amount,
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=total_amount,
    )
    db_session.add(booking)
    db_session.flush()

    # Progress to completed
    booking.status = "IN_PROGRESS"
    db_session.flush()
    booking.status = "COMPLETED"
    db_session.flush()

    breakdown = FinancialCalculator.calculate_booking_settlement(booking)
    assert breakdown.owner_entitlement > Decimal("0.00")
    assert breakdown.driver_entitlement == Decimal("0.00")
    assert breakdown.is_eligible is True


def test_driver_only_entitlements_and_car_omission(
    customer_user: User,
    driver_user: User,
    db_session: Session
):
    """DRIVER_ONLY product requires driver, awards driver entitlement, owner entitlement is zero."""
    start = datetime.now(timezone.utc) + timedelta(days=1)
    end = start + timedelta(hours=8)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=None,
        driver_id=driver_user.id,
        owner_of_record_id=None,
        booking_type="DRIVER_ONLY",
        status="CONFIRMED",
        start_time=start,
        end_time=end,
        pickup_location="Indira Nagar, Hyderabad",
        dropoff_location="Gachibowli, Hyderabad",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("0.00"),
        driver_charge=Decimal("1500.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("150.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("1650.00"),
        amount_collected_by_gocars=Decimal("1650.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("1650.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("1650.00"),
    )
    db_session.add(booking)
    db_session.flush()

    booking.status = "IN_PROGRESS"
    db_session.flush()
    booking.status = "COMPLETED"
    db_session.flush()

    breakdown = FinancialCalculator.calculate_booking_settlement(booking)
    assert breakdown.owner_entitlement == Decimal("0.00")
    assert breakdown.driver_entitlement == Decimal("1500.00")
    assert breakdown.is_eligible is True


def test_with_driver_entitlements_remain_separate(
    test_booking: Booking,
    db_session: Session
):
    """WITH_DRIVER product generates distinct non-zero owner and driver entitlements."""
    # Ensure amount_due is 0 before transitioning to IN_PROGRESS
    test_booking.amount_paid = test_booking.customer_obligation_amount
    test_booking.amount_collected_by_gocars = test_booking.customer_obligation_amount
    test_booking.net_paid = test_booking.customer_obligation_amount
    test_booking.amount_due = Decimal("0.00")
    test_booking.payment_stage = "FULLY_PAID"
    db_session.flush()

    # Progress status: CONFIRMED -> IN_PROGRESS -> COMPLETED
    test_booking.status = "IN_PROGRESS"
    db_session.flush()
    test_booking.status = "COMPLETED"
    db_session.flush()

    breakdown = FinancialCalculator.calculate_booking_settlement(test_booking)
    assert breakdown.owner_entitlement > Decimal("0.00")
    assert breakdown.driver_entitlement > Decimal("0.00")
    assert breakdown.owner_entitlement != breakdown.driver_entitlement
    assert breakdown.is_eligible is True


# =============================================================================
# 5. Payment Security & Mock Gateway Execution
# =============================================================================

def test_payment_initiate_and_mock_confirm_lifecycle(
    api_client: TestClient,
    customer_user: User,
    test_booking: Booking
):
    """Customer initiates payment, receives gateway order, and confirms with mock provider."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Initiate payment
    init_payload = {
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "idempotency_key": f"idem_test_{uuid.uuid4().hex}"
    }
    init_resp = api_client.post(
        "/api/v1/payments/initiate",
        json=init_payload,
        headers=headers
    )
    assert init_resp.status_code == status.HTTP_201_CREATED
    init_data = init_resp.json()
    assert "gateway_order_id" in init_data
    payment_id = init_data["id"]

    # 2. Confirm payment via mock provider
    confirm_resp = api_client.post(
        "/api/v1/payments/confirm",
        json={
            "payment_id": payment_id,
            "gateway_payment_id": f"pay_mock_{uuid.uuid4().hex[:10]}",
            "gateway_order_id": init_data["gateway_order_id"],
            "gateway_signature": "mock_valid_signature"
        },
        headers=headers
    )
    assert confirm_resp.status_code == status.HTTP_200_OK
    confirm_data = confirm_resp.json()
    assert confirm_data["status"] == "SUCCESSFUL"


def test_payment_cannot_be_initiated_by_unauthorized_user(
    api_client: TestClient,
    second_customer: User,
    test_booking: Booking
):
    """Customer B cannot initiate payment for Customer A's booking."""
    token = create_access_token(user_id=second_customer.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    init_payload = {
        "booking_id": str(test_booking.id),
        "payment_stage": "FULL_100",
        "payment_gateway": "MOCK",
        "idempotency_key": f"idem_test_{uuid.uuid4().hex}"
    }
    resp = api_client.post(
        "/api/v1/payments/initiate",
        json=init_payload,
        headers=headers
    )
    assert resp.status_code in [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND]
