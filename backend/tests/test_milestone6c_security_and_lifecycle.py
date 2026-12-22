from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import uuid
import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType, PaymentStage
from app.models.payment import Payment
from app.models.trip import TripHandoff, TripReturn
from app.models.user import User
from app.services.booking_service import BookingService
from app.services.document_storage_service import DocumentStorageService
from app.services.payment_service import PaymentService
from app.services.trip_service import TripService


# =============================================================================
# 1. Document Storage Security & Authorization
# =============================================================================

def test_document_tenant_isolation_and_admin_override(
    customer_user: User,
    owner_user: User
):
    """Document metadata and binary access is strictly restricted to owner or admin."""
    doc_service = DocumentStorageService()
    
    # Upload test document for customer_user
    pdf_content = b"%PDF-1.4 test document content"
    from fastapi import UploadFile
    upload_file = UploadFile(
        file=io.BytesIO(pdf_content),
        filename="license.pdf",
        headers={"content-type": "application/pdf"}
    )
    res = doc_service.upload_document(uploader=customer_user, file=upload_file, doc_type="DRIVING_LICENSE")
    doc_id = res.id

    # Owner of record can access
    rec_owner = doc_service.get_document_record(doc_id, customer_user)
    assert rec_owner["id"] == str(doc_id)

    # Unrelated user (owner_user) is forbidden
    with pytest.raises(HTTPException) as exc_info:
        doc_service.get_document_record(doc_id, owner_user)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN

    # Admin user can access
    admin_user = User(id=9999, email="admin@gocars.test", role="ADMIN", is_active=True)
    admin_user.current_role = "ADMIN"
    rec_admin = doc_service.get_document_record(doc_id, admin_user)
    assert rec_admin["id"] == str(doc_id)


def test_document_path_traversal_guard(customer_user: User):
    """Path traversal attempts are strictly blocked with 403 Forbidden."""
    doc_service = DocumentStorageService()
    
    # Forge a record with directory traversal in storage_filename
    malicious_id = uuid.uuid4()
    records = doc_service._load_records()
    records[str(malicious_id)] = {
        "id": str(malicious_id),
        "user_id": customer_user.id,
        "doc_type": "GENERAL",
        "original_filename": "evil.pdf",
        "storage_filename": "../../../../../etc/passwd",
        "content_type": "application/pdf",
        "file_size_bytes": 100,
        "status": "UPLOADED",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    doc_service._save_records(records)

    with pytest.raises(HTTPException) as exc_info:
        doc_service.get_document_binary(malicious_id, customer_user)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "path traversal" in exc_info.value.detail.lower()


# =============================================================================
# 2. Booking Participant Access Authorization
# =============================================================================

def test_booking_participant_access_authorization(
    db_session: Session,
    customer_user: User,
    driver_user: User,
    owner_user: User,
    test_car: Car
):
    """Booking details are viewable by customer, assigned driver, vehicle owner, and admin, but forbidden to third parties."""
    booking_svc = BookingService(db_session)

    b = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        driver_id=driver_user.id,
        booking_type="WITH_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("1000.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("5400.00"),
        amount_collected_by_gocars=Decimal("5400.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("5400.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("5400.00"),
    )
    db_session.add(b)
    db_session.flush()

    # 1. Customer can view
    b_cust = booking_svc.get_booking_by_id(b.id, current_user_id=customer_user.id)
    assert b_cust.id == b.id

    # 2. Assigned driver can view
    b_driver = booking_svc.get_booking_by_id(b.id, current_user_id=driver_user.id)
    assert b_driver.id == b.id

    # 3. Vehicle owner can view
    b_owner = booking_svc.get_booking_by_id(b.id, current_user_id=owner_user.id)
    assert b_owner.id == b.id

    # 4. Admin can view
    b_admin = booking_svc.get_booking_by_id(b.id, current_user_id=8888, is_admin=True)
    assert b_admin.id == b.id

    # 5. Unrelated third party is forbidden
    unrelated_user_id = 7777
    with pytest.raises(HTTPException) as exc_info:
        booking_svc.get_booking_by_id(b.id, current_user_id=unrelated_user_id, is_admin=False)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# 3. Trip Lifecycle & Actor Authorization
# =============================================================================

def test_trip_start_and_complete_lifecycle(
    db_session: Session,
    customer_user: User,
    driver_user: User,
    owner_user: User,
    test_car: Car
):
    """Test full trip lifecycle across state transitions and actor rules."""
    trip_svc = TripService(db_session)

    b = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        driver_id=driver_user.id,
        booking_type="WITH_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="FULLY_PAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("1000.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("5400.00"),
        amount_collected_by_gocars=Decimal("5400.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("5400.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("5400.00"),
    )
    db_session.add(b)
    db_session.flush()

    # 1. Customer cannot start a WITH_DRIVER trip (assigned driver required)
    with pytest.raises(HTTPException) as exc_start_cust:
        trip_svc.start_trip(b.id, actor=customer_user)
    assert exc_start_cust.value.status_code == status.HTTP_403_FORBIDDEN

    # Submit vehicle handoff
    handoff = TripHandoff(
        booking_id=b.id,
        car_id=test_car.id,
        start_odometer=Decimal("15000.00"),
        start_fuel_percentage=Decimal("90.00"),
        inspection_checklist={"lights": True, "brakes": True},
        photos=[],
        customer_acknowledged=True,
        responsible_user_id=driver_user.id,
    )
    db_session.add(handoff)
    db_session.flush()

    # 2. Assigned driver starts trip successfully -> IN_PROGRESS
    b_started = trip_svc.start_trip(b.id, actor=driver_user)
    assert b_started.status == BookingStatus.IN_PROGRESS.value

    # 3. Cannot start an already IN_PROGRESS trip
    with pytest.raises(HTTPException) as exc_restart:
        trip_svc.start_trip(b.id, actor=driver_user)
    assert exc_restart.value.status_code == status.HTTP_400_BAD_REQUEST

    # 4. Submit post-trip return inspection and complete trip -> COMPLETED
    trip_return = TripReturn(
        booking_id=b.id,
        car_id=test_car.id,
        end_odometer=Decimal("15100.00"),
        end_fuel_percentage=Decimal("85.00"),
        return_condition="GOOD",
        new_damage_charge=Decimal("0.00"),
        claimed_damage_charge=Decimal("0.00"),
        damage_review_status="NONE",
        total_distance_km=Decimal("100.00"),
        excess_distance_km=Decimal("0.00"),
        excess_mileage_charge=Decimal("0.00"),
        late_return_hours=Decimal("0.00"),
        late_return_charge=Decimal("0.00"),
        photos=[],
        customer_acknowledged=True,
        responsible_user_id=driver_user.id,
        returned_at=datetime.now(timezone.utc),
    )
    db_session.add(trip_return)
    db_session.flush()

    b_completed = trip_svc.complete_trip(b.id, actor=driver_user)
    assert b_completed.status == BookingStatus.COMPLETED.value

    # 5. Cannot complete an already COMPLETED trip
    with pytest.raises(HTTPException) as exc_recomplete:
        trip_svc.complete_trip(b.id, actor=driver_user)
    assert exc_recomplete.value.status_code == status.HTTP_400_BAD_REQUEST


def test_trip_start_blocked_if_balance_due(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car
):
    """Trip cannot start if an unpaid balance remains due (amount_due > 0)."""
    trip_svc = TripService(db_session)

    b = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage="PARTIALLY_PAID",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("300.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4300.00"),
        amount_collected_by_gocars=Decimal("660.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("660.00"),
        amount_due=Decimal("3640.00"),  # Balance remaining!
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("660.00"),
    )
    db_session.add(b)
    db_session.flush()

    with pytest.raises(HTTPException) as exc_info:
        trip_svc.start_trip(b.id, actor=customer_user)
    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "Outstanding balance" in exc_info.value.detail


# =============================================================================
# 4. Bounded Sweep Queries for Stale Expiry
# =============================================================================

def test_bounded_sweep_for_stale_payments_and_bookings(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car
):
    """Verify that stale expiry sweeps respect the bounded limit parameter."""
    booking_svc = BookingService(db_session)
    pay_svc = PaymentService(db_session)

    # Create two stale bookings
    stale_time = datetime.now(timezone.utc) - timedelta(minutes=settings.payment_pending_timeout_minutes + 10)
    for i in range(3):
        b = Booking(
            customer_id=customer_user.id,
            car_id=test_car.id,
            owner_of_record_id=owner_user.id,
            booking_type="SELF_DRIVE",
            status="PENDING",
            start_time=datetime.now(timezone.utc) + timedelta(days=10 + i),
            end_time=datetime.now(timezone.utc) + timedelta(days=11 + i),
            pickup_location="Hub",
            dropoff_location="Hub",
            payment_stage="UNPAID",
            payment_option="FULL_100",
            base_rental_amount=Decimal("1000.00"),
            driver_charge=Decimal("0.00"),
            promotional_discount=Decimal("0.00"),
            platform_fee=Decimal("100.00"),
            security_deposit_amount=Decimal("500.00"),
            customer_obligation_amount=Decimal("1600.00"),
            amount_collected_by_gocars=Decimal("0.00"),
            amount_collected_by_driver=Decimal("0.00"),
            amount_paid=Decimal("0.00"),
            amount_due=Decimal("1600.00"),
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("0.00"),
        )
        b.created_at = stale_time
        db_session.add(b)
    db_session.flush()

    # Run sweep with limit=2
    expired = booking_svc.expire_stale_pending_bookings(limit=2)
    assert len(expired) <= 2
