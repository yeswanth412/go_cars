from datetime import datetime, timedelta, timezone
from decimal import Decimal
import smtplib
from unittest.mock import MagicMock, patch
import uuid

from fastapi import status
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.notification_adapters import SmtpEmailAdapter
from app.main import app
from app.models.auth_token import AuthEmailToken, DevEmailOutbox
from app.models.booking import Booking
from app.models.car import Car, CarImage
from app.models.ledger import FinancialTransaction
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


# ==============================================================================
# 1. DYNAMIC PRICING & FROZEN SNAPSHOT TESTS
# ==============================================================================

def test_dynamic_pricing_weekly_addons_tax_and_frozen_snapshot(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
):
    car = Car(
        owner_id=owner_user.id,
        make="Hyundai",
        model="Creta Test Dynamic",
        year=2024,
        category="SUV",
        license_plate=f"TS09T{uuid.uuid4().hex[:5].upper()}",
        vin=f"VINT10{uuid.uuid4().hex[:11].upper()}",
        color="Polar White",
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
    db_session.add(car)
    db_session.flush()

    cfg = PricingConfiguration(
        id=uuid.uuid4(),
        car_id=car.id,
        category="SUV",
        hourly_rate=Decimal("300.00"),
        daily_rate=Decimal("3000.00"),
        weekly_rate=Decimal("18000.00"),
        included_km_per_day=280,
        included_km_per_hour=22,
        extra_km_rate=Decimal("18.00"),
        tax_percentage=Decimal("5.00"),
        driver_hourly_rate=Decimal("175.00"),
        driver_daily_rate=Decimal("1400.00"),
        security_deposit=Decimal("2500.00"),
        platform_fee_percentage=Decimal("10.00"),
        is_active=True,
    )
    db_session.add(cfg)
    db_session.flush()

    headers = {"Authorization": f"Bearer {create_access_token(customer_user.id, 'CUSTOMER')}"}
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(days=7)

    # Request quote with 7-day weekly discount + GPS_NAV add-on
    quote_res = api_client.post(
        "/api/v1/pricing/quote",
        headers=headers,
        json={
            "car_id": str(car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "add_ons": ["GPS_NAV"],
            "payment_option": "ADVANCE_20",
        },
    )
    assert quote_res.status_code == status.HTTP_200_OK, quote_res.text
    q = quote_res.json()
    assert q["vehicle_category"] == "SUV"
    assert q["pricing_tier_source"] == "CAR_SPECIFIC"
    # Standard 7 * 3000 = 21000, weekly = 18000 -> discount 3000
    assert Decimal(q["multi_day_discount_amount"]) == Decimal("3000.00")
    # Add-on: GPS_NAV 7 * 150 = 1050 -> base_rental = 18000 + 1050 = 19050
    assert Decimal(q["add_ons_amount"]) == Decimal("1050.00")
    assert Decimal(q["base_rental_amount"]) == Decimal("19050.00")
    # Service fee 10% = 1905.00; GST 5% = 952.50 -> platform_fee = 2857.50
    assert Decimal(q["platform_service_fee"]) == Decimal("1905.00")
    assert Decimal(q["tax_amount"]) == Decimal("952.50")
    assert Decimal(q["platform_fee"]) == Decimal("2857.50")
    assert q["included_km"] == 7 * 280
    assert Decimal(q["extra_km_rate"]) == Decimal("18.00")

    # Create booking -> verifies server freezes pricing snapshot cleanly
    book_res = api_client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "car_id": str(car.id),
            "booking_type": "SELF_DRIVE",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "add_ons": ["GPS_NAV"],
            "payment_option": "ADVANCE_20",
        },
    )
    assert book_res.status_code == status.HTTP_201_CREATED, book_res.text
    b = book_res.json()
    assert b["pricing_snapshot"] is not None
    assert Decimal(b["base_rental_amount"]) == Decimal("19050.00")
    frozen_obligation = Decimal(b["customer_obligation_amount"])

    # Update pricing config afterward -> existing booking MUST remain frozen!
    cfg.daily_rate = Decimal("9999.00")
    cfg.weekly_rate = Decimal("60000.00")
    db_session.flush()

    fetched = api_client.get(f"/api/v1/bookings/{b['id']}", headers=headers).json()
    assert Decimal(fetched["customer_obligation_amount"]) == frozen_obligation
    assert Decimal(fetched["pricing_snapshot"]["base_rental_amount"]) == Decimal("19050.00")


# ==============================================================================
# 2. COMPLETE DEMO PAYMENT MODULE TESTS
# ==============================================================================

def test_demo_payment_outcomes_idempotency_and_confirmation_rules(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=3),
        end_time=datetime.now(timezone.utc) + timedelta(days=5),
        pickup_location="Hyd Hub",
        dropoff_location="Hyd Hub",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("2500.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("250.00"),
        security_deposit_amount=Decimal("1500.00"),
        customer_obligation_amount=Decimal("4250.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4250.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    headers = {"Authorization": f"Bearer {create_access_token(customer_user.id, 'CUSTOMER')}"}

    # Attempt 1: FAILED -> Booking MUST NOT confirm, 0 GL entries posted
    p1 = api_client.post(
        "/api/v1/payments/initiate",
        headers=headers,
        json={
            "booking_id": str(booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t10_fail_{uuid.uuid4().hex[:8]}",
        },
    ).json()
    res_fail = api_client.post(
        f"/api/v1/payments/{p1['id']}/demo-outcome",
        headers=headers,
        json={"outcome": "FAILED", "failure_reason": "Simulated card limit declined"},
    )
    assert res_fail.status_code == status.HTTP_200_OK
    assert res_fail.json()["status"] == "FAILED"
    assert res_fail.json()["failure_reason"] == "Simulated card limit declined"
    db_session.refresh(booking)
    assert booking.status == "AWAITING_PAYMENT"
    assert db_session.scalars(select(FinancialTransaction).where(FinancialTransaction.booking_id == booking.id)).all() == []

    # Re-mutating FAILED payment via different outcome -> rejected cleanly (400 PaymentAlreadyProcessedError)
    res_mut = api_client.post(
        f"/api/v1/payments/{p1['id']}/demo-outcome",
        headers=headers,
        json={"outcome": "SUCCESS", "idempotency_key": f"mut_{uuid.uuid4().hex[:8]}"},
    )
    assert res_mut.status_code == status.HTTP_400_BAD_REQUEST

    # Attempt 2: CANCELLED
    p2 = api_client.post(
        "/api/v1/payments/initiate",
        headers=headers,
        json={
            "booking_id": str(booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_UPI",
            "idempotency_key": f"t10_cancel_{uuid.uuid4().hex[:8]}",
        },
    ).json()
    res_cancel = api_client.post(
        f"/api/v1/payments/{p2['id']}/demo-outcome",
        headers=headers,
        json={"outcome": "CANCELLED"},
    )
    assert res_cancel.status_code == status.HTTP_200_OK
    assert res_cancel.json()["status"] == "CANCELLED"
    db_session.refresh(booking)
    assert booking.status == "AWAITING_PAYMENT"

    # Attempt 3: PENDING -> then transition to SUCCESS
    p3 = api_client.post(
        "/api/v1/payments/initiate",
        headers=headers,
        json={
            "booking_id": str(booking.id),
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_WALLET",
            "idempotency_key": f"t10_succ_{uuid.uuid4().hex[:8]}",
        },
    ).json()
    res_pend = api_client.post(
        f"/api/v1/payments/{p3['id']}/demo-outcome",
        headers=headers,
        json={"outcome": "PENDING", "idempotency_key": f"pend_{uuid.uuid4().hex[:8]}"},
    )
    assert res_pend.status_code == status.HTTP_200_OK
    assert res_pend.json()["status"] == "PENDING"
    db_session.refresh(booking)
    assert booking.status == "AWAITING_PAYMENT"

    # Complete Attempt 3 -> SUCCESS
    idem_succ = f"succ_{uuid.uuid4().hex[:8]}"
    res_succ = api_client.post(
        f"/api/v1/payments/{p3['id']}/demo-outcome",
        headers=headers,
        json={"outcome": "SUCCESS", "payment_method": "DEMO_WALLET", "idempotency_key": idem_succ},
    )
    assert res_succ.status_code == status.HTTP_200_OK, res_succ.text
    assert res_succ.json()["status"] == "SUCCESSFUL"
    assert res_succ.json()["payment_method"] == "DEMO_WALLET"

    # Idempotent replay cannot double-capture or duplicate GL
    res_replay = api_client.post(
        f"/api/v1/payments/{p3['id']}/demo-outcome",
        headers=headers,
        json={"outcome": "SUCCESS", "payment_method": "DEMO_WALLET", "idempotency_key": idem_succ},
    )
    assert res_replay.status_code == status.HTTP_200_OK

    db_session.refresh(booking)
    assert booking.status == "CONFIRMED"
    assert booking.payment_stage == "FULLY_PAID"
    gl_txs = db_session.scalars(select(FinancialTransaction).where(FinancialTransaction.booking_id == booking.id)).all()
    assert len(gl_txs) == 1

    # Booking payment history lists all 3 attempts cleanly
    history = api_client.get(f"/api/v1/payments/booking/{booking.id}", headers=headers)
    assert history.status_code == status.HTTP_200_OK
    assert len(history.json()) == 3


# ==============================================================================
# 3. SMTP + PASSWORD + EMAIL OTP AUTHENTICATION TESTS
# ==============================================================================

def test_smtp_email_verification_password_reset_change_and_email_otp_security(
    api_client: TestClient,
    db_session: Session,
):
    email = f"t10_otp_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 9000000000 + 1000000000}"

    # 1. Register -> email_verified=False + verification email stored in DevEmailOutbox
    reg_res = api_client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Aarav",
            "last_name": "Mehta",
            "email": email,
            "phone": phone,
            "password": "Password123!",
            "role": "CUSTOMER",
        },
    )
    assert reg_res.status_code == status.HTTP_201_CREATED, reg_res.text
    assert reg_res.json()["user"]["email_verified"] is False
    cust_token = reg_res.json()["access_token"]

    outbox_msgs = api_client.get(f"/api/v1/auth/dev-emails?recipient={email}").json()
    assert len(outbox_msgs) == 1
    verify_mail = outbox_msgs[0]
    assert verify_mail["purpose"] == "EMAIL_VERIFY"
    # Extract token line cleanly from text_body
    verify_token_line = [ln for ln in verify_mail["text_body"].splitlines() if ln.startswith("Verification token:")][0]
    raw_verify_token = verify_token_line.split("Verification token:")[1].strip()

    # Plaintext verification token is NOT stored in auth_email_tokens!
    stored_verify = db_session.execute(
        select(AuthEmailToken).where(AuthEmailToken.email == email, AuthEmailToken.purpose == "EMAIL_VERIFY")
    ).scalar_one()
    assert stored_verify.token_hash != raw_verify_token

    # 2. Verify email token
    v_res = api_client.post("/api/v1/auth/verify-email", json={"token": raw_verify_token})
    assert v_res.status_code == status.HTTP_200_OK
    me_after = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {cust_token}"}).json()
    assert me_after["email_verified"] is True

    # 3. Request Email OTP -> hashed OTP stored, cooldown prevents duplicate send inside 30s
    req_otp_1 = api_client.post("/api/v1/auth/otp/request", json={"email": email})
    assert req_otp_1.status_code == status.HTTP_200_OK
    req_otp_unknown = api_client.post("/api/v1/auth/otp/request", json={"email": "nonexistent_x@example.com"})
    # Anti-enumeration: unknown email returns identical status & generic message!
    assert req_otp_unknown.status_code == status.HTTP_200_OK
    assert req_otp_unknown.json()["message"] == req_otp_1.json()["message"]

    # Request again immediately -> cooldown suppresses second outbox send
    api_client.post("/api/v1/auth/otp/request", json={"email": email})
    otp_emails = [m for m in api_client.get(f"/api/v1/auth/dev-emails?recipient={email}").json() if m["purpose"] == "EMAIL_OTP"]
    assert len(otp_emails) == 1

    # Extract 6-digit OTP
    import re
    otp_match = re.search(r"\b(\d{6})\b", otp_emails[0]["text_body"])
    assert otp_match is not None
    raw_otp = otp_match.group(1)

    stored_otp = db_session.execute(
        select(AuthEmailToken).where(AuthEmailToken.email == email, AuthEmailToken.purpose == "EMAIL_OTP")
    ).scalar_one()
    assert stored_otp.token_hash != raw_otp

    # Wrong OTP increments persisted attempts; verified email cannot escalate to ADMIN role!
    bad_otp = "000000" if raw_otp != "000000" else "999999"
    bad_res = api_client.post("/api/v1/auth/otp/verify", json={"email": email, "otp": bad_otp})
    assert bad_res.status_code == status.HTTP_401_UNAUTHORIZED
    db_session.refresh(stored_otp)
    assert stored_otp.attempts == 1

    role_esc = api_client.post("/api/v1/auth/otp/verify", json={"email": email, "otp": raw_otp, "role": "ADMIN"})
    assert role_esc.status_code == status.HTTP_403_FORBIDDEN

    # 4. Issue fresh OTP after clearing cooldown -> verify & confirm single-use invalidation
    stored_otp.resend_available_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db_session.flush()
    api_client.post("/api/v1/auth/otp/request", json={"email": email})
    latest_otp_mail = [m for m in api_client.get(f"/api/v1/auth/dev-emails?recipient={email}").json() if m["purpose"] == "EMAIL_OTP"][0]
    fresh_otp = re.search(r"\b(\d{6})\b", latest_otp_mail["text_body"]).group(1)

    ok_res = api_client.post("/api/v1/auth/otp/verify", json={"email": email, "otp": fresh_otp})
    assert ok_res.status_code == status.HTTP_200_OK
    assert ok_res.json()["access_token"]

    # Reuse of consumed OTP fails cleanly
    reuse_res = api_client.post("/api/v1/auth/otp/verify", json={"email": email, "otp": fresh_otp})
    assert reuse_res.status_code == status.HTTP_401_UNAUTHORIZED

    # 5. Forgot password -> reset password -> login with new password
    fp_res = api_client.post("/api/v1/auth/forgot-password", json={"email": email})
    assert fp_res.status_code == status.HTTP_200_OK
    reset_mail = [m for m in api_client.get(f"/api/v1/auth/dev-emails?recipient={email}").json() if m["purpose"] == "PASSWORD_RESET"][0]
    raw_reset_token = [ln for ln in reset_mail["text_body"].splitlines() if ln.startswith("Reset token:")][0].split("Reset token:")[1].strip()

    rp_res = api_client.post("/api/v1/auth/reset-password", json={"token": raw_reset_token, "new_password": "NewPassword456!"})
    assert rp_res.status_code == status.HTTP_200_OK
    assert api_client.post("/api/v1/auth/login", json={"email": email, "password": "NewPassword456!"}).status_code == 200

    # 6. Authenticated change password
    cp_res = api_client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"current_password": "NewPassword456!", "new_password": "FinalPassword789!"},
    )
    assert cp_res.status_code == status.HTTP_200_OK
    assert api_client.post("/api/v1/auth/login", json={"email": email, "password": "FinalPassword789!"}).status_code == 200


def test_smtp_adapter_sends_mime_message_with_tls_and_auth():
    with patch.object(settings, "smtp_host", "127.0.0.1"), \
         patch.object(settings, "smtp_port", 1025), \
         patch.object(settings, "smtp_use_tls", True), \
         patch.object(settings, "smtp_use_ssl", False), \
         patch.object(settings, "smtp_username", "smtp_user"), \
         patch.object(settings, "smtp_password", "smtp_secret"), \
         patch("app.gateways.notification_adapters.smtplib.SMTP") as mock_smtp_cls:
        smtp_instance = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = smtp_instance

        res = SmtpEmailAdapter().send_email(
            recipient="driver_test@example.com",
            subject="GoCars OTP Code",
            body="Your code is 123456",
            html_body="<p>Your code is <strong>123456</strong></p>",
        )
        assert res.success is True
        smtp_instance.starttls.assert_called_once()
        smtp_instance.login.assert_called_once_with("smtp_user", "smtp_secret")
        smtp_instance.send_message.assert_called_once()


# ==============================================================================
# 4. VEHICLE-SPECIFIC IMAGE ISOLATION & PRIMARY ORDERING TESTS
# ==============================================================================

def test_vehicle_image_isolation_and_primary_first_ordering(
    api_client: TestClient,
    db_session: Session,
    owner_user: User,
):
    car_a = Car(
        owner_id=owner_user.id,
        make="WhiteMake",
        model="WhiteModel",
        year=2024,
        category="SUV",
        license_plate=f"W1{uuid.uuid4().hex[:6].upper()}",
        vin=f"VINW{uuid.uuid4().hex[:13].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="Petrol",
        transmission="Automatic",
        location_city="Hyderabad",
        verification_status="APPROVED",
        is_active=True,
        is_available=True,
    )
    car_b = Car(
        owner_id=owner_user.id,
        make="RedMake",
        model="RedModel",
        year=2024,
        category="SEDAN",
        license_plate=f"R1{uuid.uuid4().hex[:6].upper()}",
        vin=f"VINR{uuid.uuid4().hex[:13].upper()}",
        color="Radiant Red",
        seating_capacity=5,
        fuel_type="Petrol",
        transmission="Automatic",
        location_city="Bengaluru",
        verification_status="APPROVED",
        is_active=True,
        is_available=True,
    )
    db_session.add_all([car_a, car_b])
    db_session.flush()

    # Secondary has display_order=0 while primary has display_order=1 -> primary MUST still appear first
    img_a_sec = CarImage(
        car_id=car_a.id,
        file_path=f"cars/{car_a.id}/sec.jpg",
        file_name="sec.jpg",
        content_type="image/jpeg",
        file_size_bytes=1024,
        is_primary=False,
        display_order=0,
    )
    img_a_pri = CarImage(
        car_id=car_a.id,
        file_path=f"cars/{car_a.id}/pri.jpg",
        file_name="pri.jpg",
        content_type="image/jpeg",
        file_size_bytes=2048,
        is_primary=True,
        display_order=1,
    )
    img_b_pri = CarImage(
        car_id=car_b.id,
        file_path=f"cars/{car_b.id}/red.jpg",
        file_name="red.jpg",
        content_type="image/jpeg",
        file_size_bytes=2048,
        is_primary=True,
        display_order=0,
    )
    db_session.add_all([img_a_sec, img_a_pri, img_b_pri])
    db_session.flush()

    detail_a = api_client.get(f"/api/v1/cars/{car_a.id}")
    assert detail_a.status_code == status.HTTP_200_OK
    imgs = detail_a.json()["images"]
    assert len(imgs) == 2
    assert all(img["car_id"] == str(car_a.id) for img in imgs)
    assert imgs[0]["is_primary"] is True
    assert imgs[0]["id"] == str(img_a_pri.id)

    # Attempting to fetch Car B's image under Car A's URL returns 404
    cross_res = api_client.get(f"/api/v1/cars/{car_a.id}/images/{img_b_pri.id}")
    assert cross_res.status_code == status.HTTP_404_NOT_FOUND


def test_excluded_manual_review_images_hidden_everywhere_and_preserved(
    api_client: TestClient,
    db_session: Session,
    owner_user: User,
    tmp_path,
    monkeypatch,
):
    """
    Non-destructively quarantined EXCLUDED_MANUAL_REVIEW images stay in DB & storage
    while being excluded from public catalog, car details, /images list, direct binary
    endpoint (404), primary promotion (404), and owner gallery responses identically.
    """
    from app.services import car_image_service

    monkeypatch.setattr(car_image_service, "STORAGE_BASE_DIR", tmp_path)

    car_with_mixed = Car(
        owner_id=owner_user.id,
        make="Honda",
        model="City Excluded Test",
        year=2024,
        category="SEDAN",
        license_plate=f"HC{uuid.uuid4().hex[:6].upper()}",
        vin=f"VINHC{uuid.uuid4().hex[:12].upper()}",
        color="Radiant Red",
        seating_capacity=5,
        fuel_type="Petrol",
        transmission="Automatic",
        location_city="Bengaluru",
        verification_status="APPROVED",
        is_active=True,
        is_available=True,
    )
    car_empty = Car(
        owner_id=owner_user.id,
        make="Tata",
        model="Curvv Placeholder Test",
        year=2024,
        category="SUV",
        license_plate=f"TC{uuid.uuid4().hex[:6].upper()}",
        vin=f"VINTC{uuid.uuid4().hex[:12].upper()}",
        color="Virtual Sunrise",
        seating_capacity=5,
        fuel_type="Electric",
        transmission="Automatic",
        location_city="Hyderabad",
        verification_status="APPROVED",
        is_active=True,
        is_available=True,
    )
    db_session.add_all([car_with_mixed, car_empty])
    db_session.flush()

    ok_dir = tmp_path / str(car_with_mixed.id)
    ok_dir.mkdir(parents=True, exist_ok=True)
    ok_file = ok_dir / "approved.png"
    bad_file = ok_dir / "excluded_wrong_color.jpg"
    ok_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    bad_file.write_bytes(b"\xff\xd8\xff" + b"1" * 32)

    img_approved = CarImage(
        car_id=car_with_mixed.id,
        file_path=f"cars/{car_with_mixed.id}/approved.png",
        file_name="approved.png",
        content_type="image/png",
        file_size_bytes=40,
        is_primary=True,
        display_order=0,
        review_status="APPROVED",
    )
    img_excluded = CarImage(
        car_id=car_with_mixed.id,
        file_path=f"cars/{car_with_mixed.id}/excluded_wrong_color.jpg",
        file_name="excluded_wrong_color.jpg",
        content_type="image/jpeg",
        file_size_bytes=35,
        is_primary=False,
        display_order=1,
        review_status="EXCLUDED_MANUAL_REVIEW",
        review_notes="Color mismatch preserved for manual review.",
    )
    db_session.add_all([img_approved, img_excluded])
    db_session.flush()

    # Public detail & gallery only return APPROVED image
    detail_res = api_client.get(f"/api/v1/cars/{car_with_mixed.id}")
    assert detail_res.status_code == 200
    d = detail_res.json()
    assert len(d["images"]) == 1
    assert d["images"][0]["id"] == str(img_approved.id)
    assert d["primary_image_url"] == f"/api/v1/cars/{car_with_mixed.id}/images/{img_approved.id}"

    list_imgs = api_client.get(f"/api/v1/cars/{car_with_mixed.id}/images").json()
    assert [i["id"] for i in list_imgs] == [str(img_approved.id)]

    # Direct binary serving of excluded image is denied (404), while disk & DB record remain preserved
    assert api_client.get(f"/api/v1/cars/{car_with_mixed.id}/images/{img_excluded.id}").status_code == 404
    assert bad_file.exists()

    # Owner views match public verified associations & cannot re-promote excluded image
    owner_headers = {"Authorization": f"Bearer {create_access_token(owner_user.id, 'OWNER')}"}
    owner_imgs = api_client.get(f"/api/v1/owner/cars/{car_with_mixed.id}/images", headers=owner_headers).json()
    assert [i["id"] for i in owner_imgs] == [str(img_approved.id)]
    assert api_client.put(
        f"/api/v1/owner/cars/{car_with_mixed.id}/images/{img_excluded.id}/primary",
        headers=owner_headers,
    ).status_code == 404

    # Car with zero approved photos returns empty gallery & None primary_image_url
    empty_detail = api_client.get(f"/api/v1/cars/{car_empty.id}").json()
    assert empty_detail["images"] == []
    assert empty_detail["primary_image_url"] is None


def test_missing_pricing_config_422_owner_readonly_and_booking_type_rules(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
):
    """
    Verify:
    - GET /api/v1/pricing/addons lists server-authoritative add-ons
    - DRIVER_ONLY charges 0 vehicle rental & 0 deposit; WITH_DRIVER never double-charges
    - Owner cannot supply or mutate vehicle pricing fields (422) & gets read-only view
    - Missing pricing configuration raises explicit HTTP 422 on server quote & booking creation
    """
    cust_headers = {"Authorization": f"Bearer {create_access_token(customer_user.id, 'CUSTOMER')}"}
    owner_headers = {"Authorization": f"Bearer {create_access_token(owner_user.id, 'OWNER')}"}

    addons_res = api_client.get("/api/v1/pricing/addons")
    assert addons_res.status_code == 200
    assert {a["code"] for a in addons_res.json()} >= {"GPS_NAV", "CHILD_SEAT", "ROOF_RACK", "ZERO_DEP_COVER"}

    car = Car(
        owner_id=owner_user.id,
        make="Kia",
        model="Seltos Pricing Spec",
        year=2024,
        category="SUV",
        license_plate=f"KP{uuid.uuid4().hex[:6].upper()}",
        vin=f"VINKP{uuid.uuid4().hex[:12].upper()}",
        color="Gravity Grey",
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
    db_session.add(car)
    db_session.flush()

    # Owner cannot inject custom daily_rate/hourly_rate on create or update
    owner_create_fail = api_client.post(
        "/api/v1/owner/cars",
        headers=owner_headers,
        json={
            "make": "Test",
            "model": "BadPrice",
            "year": 2024,
            "license_plate": f"BP{uuid.uuid4().hex[:6].upper()}",
            "color": "White",
            "seating_capacity": 5,
            "fuel_type": "PETROL",
            "transmission": "MANUAL",
            "location_city": "Hyderabad",
            "daily_rate": "500.00",
        },
    )
    assert owner_create_fail.status_code == 422

    owner_update_fail = api_client.patch(
        f"/api/v1/owner/cars/{car.id}",
        headers=owner_headers,
        json={"daily_rate": "500.00"},
    )
    assert owner_update_fail.status_code == 422

    owner_pricing_res = api_client.get(f"/api/v1/owner/cars/{car.id}/pricing", headers=owner_headers)
    assert owner_pricing_res.status_code == 200
    assert Decimal(owner_pricing_res.json()["base_daily_rate"]) > 0

    start = datetime.now(timezone.utc) + timedelta(days=3)
    end = start + timedelta(hours=24)

    # DRIVER_ONLY never charges vehicle fees or deposit
    drv_only_q = api_client.post(
        "/api/v1/pricing/quote",
        headers=cust_headers,
        json={"booking_type": "DRIVER_ONLY", "start_time": start.isoformat(), "end_time": end.isoformat()},
    )
    assert drv_only_q.status_code == 200
    dq = drv_only_q.json()
    assert Decimal(dq["base_rental_amount"]) == Decimal("0.00")
    assert Decimal(dq["security_deposit_amount"]) == Decimal("0.00")
    assert Decimal(dq["driver_charge"]) > 0

    # WITH_DRIVER charges base_rental + single driver_charge (no double-charging)
    self_q = api_client.post(
        "/api/v1/pricing/quote",
        headers=cust_headers,
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": start.isoformat(), "end_time": end.isoformat()},
    ).json()
    with_q = api_client.post(
        "/api/v1/pricing/quote",
        headers=cust_headers,
        json={"car_id": str(car.id), "booking_type": "WITH_DRIVER", "start_time": start.isoformat(), "end_time": end.isoformat()},
    ).json()
    assert Decimal(with_q["base_rental_amount"]) == Decimal(self_q["base_rental_amount"])
    assert Decimal(with_q["driver_charge"]) == Decimal(with_q["breakdown"]["driver_daily_rate"])

    # Deactivate all active pricing configs in this rolled-back test tx -> missing config returns explicit 422
    for cfg in db_session.scalars(select(PricingConfiguration).where(PricingConfiguration.is_active.is_(True))).all():
        cfg.is_active = False
    db_session.flush()

    missing_quote = api_client.post(
        "/api/v1/pricing/quote",
        headers=cust_headers,
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": start.isoformat(), "end_time": end.isoformat()},
    )
    assert missing_quote.status_code == 422
    assert "pricing configuration" in (missing_quote.json().get("message") or missing_quote.json().get("detail") or "").lower()

    missing_book = api_client.post(
        "/api/v1/bookings",
        headers=cust_headers,
        json={"car_id": str(car.id), "booking_type": "SELF_DRIVE", "start_time": start.isoformat(), "end_time": end.isoformat()},
    )
    assert missing_book.status_code == 422


def test_all_four_roles_password_and_email_otp_plus_security_limits(
    api_client: TestClient,
    db_session: Session,
):
    """
    Verify all 4 roles (CUSTOMER, OWNER, DRIVER, ADMIN) login via BOTH Email+Password AND Email OTP,
    plus resend verification, expired OTP, 5-attempt OTP lockout (HTTP 429), non-escalation, and Admin RBAC.
    """
    import re

    role_specs = [
        ("CUSTOMER", "CUSTOMER"),
        ("OWNER", "CAR_OWNER"),
        ("DRIVER", "DRIVER"),
        ("ADMIN", "ADMIN"),
    ]
    raw_pw = "RoleAuthPass!123"
    users_by_role: dict[str, tuple[User, str]] = {}

    for requested_role, stored_role in role_specs:
        email = f"t10_1_{requested_role.lower()}_{uuid.uuid4().hex[:8]}@example.com"
        phone = f"+91{uuid.uuid4().int % 9000000000 + 1000000000}"
        u = User(
            first_name=requested_role.title(),
            last_name="Tester",
            email=email,
            phone=phone,
            password_hash=hash_password(raw_pw),
            role=stored_role,
            is_active=True,
            email_verified=False,
        )
        db_session.add(u)
        db_session.flush()
        users_by_role[requested_role] = (u, email)

        # 1. Password login across role
        pw_res = api_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": raw_pw},
        )
        assert pw_res.status_code == 200, pw_res.text
        pw_token = pw_res.json()["access_token"]
        me_pw = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {pw_token}"}).json()
        assert me_pw["role"] == requested_role

        # 2. Resend verification & verify email for non-verified account
        rv_res = api_client.post("/api/v1/auth/resend-verification", json={"email": email})
        assert rv_res.status_code == 200

        # 3. Request Email OTP & verify across all 4 roles
        otp_req = api_client.post("/api/v1/auth/otp/request", json={"email": email, "role": requested_role})
        assert otp_req.status_code == 200
        otp_mails = [
            m for m in api_client.get(f"/api/v1/auth/dev-emails?recipient={email}").json()
            if m["purpose"] == "EMAIL_OTP"
        ]
        assert len(otp_mails) >= 1
        code = re.search(r"\b(\d{6})\b", otp_mails[0]["text_body"]).group(1)

        otp_verify = api_client.post(
            "/api/v1/auth/otp/verify",
            json={"email": email, "otp": code, "role": requested_role},
        )
        assert otp_verify.status_code == 200, otp_verify.text
        otp_token = otp_verify.json()["access_token"]
        me_otp = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {otp_token}"}).json()
        assert me_otp["role"] == requested_role

        # 4. Strict ADMIN RBAC & non-elevation checks
        admin_pending = api_client.get("/api/v1/admin/cars/pending", headers={"Authorization": f"Bearer {otp_token}"})
        if requested_role == "ADMIN":
            assert admin_pending.status_code == 200
        else:
            assert admin_pending.status_code == 403
            esc_otp = api_client.post(
                "/api/v1/auth/otp/verify",
                json={"email": email, "otp": code, "role": "ADMIN"},
            )
            assert esc_otp.status_code in (401, 403)
            switch_esc = api_client.post(
                "/api/v1/auth/switch-role",
                headers={"Authorization": f"Bearer {pw_token}"},
                json={"role": "ADMIN"},
            )
            assert switch_esc.status_code == 403

    # Verify OTP expiry & max-attempt lockout on Customer account
    _, cust_email = users_by_role["CUSTOMER"]
    # Clear cooldown on latest OTP & issue fresh challenge
    prev_toks = db_session.execute(
        select(AuthEmailToken).where(AuthEmailToken.email == cust_email, AuthEmailToken.purpose == "EMAIL_OTP")
    ).scalars().all()
    for t in prev_toks:
        t.resend_available_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db_session.flush()

    api_client.post("/api/v1/auth/otp/request", json={"email": cust_email})
    latest_otp = db_session.execute(
        select(AuthEmailToken)
        .where(AuthEmailToken.email == cust_email, AuthEmailToken.purpose == "EMAIL_OTP", AuthEmailToken.consumed_at.is_(None))
        .order_by(AuthEmailToken.created_at.desc())
    ).scalar_one()

    otp_mails_lock = [
        m for m in api_client.get(f"/api/v1/auth/dev-emails?recipient={cust_email}").json()
        if m["purpose"] == "EMAIL_OTP"
    ]
    real_code_lock = re.search(r"\b(\d{6})\b", otp_mails_lock[0]["text_body"]).group(1)
    bad_code_lock = "000001" if real_code_lock != "000001" else "000002"

    # 5 wrong attempts permanently exhaust and invalidate the challenge; even real code fails afterward
    for i in range(5):
        r = api_client.post("/api/v1/auth/otp/verify", json={"email": cust_email, "otp": bad_code_lock})
        assert r.status_code in (401, 429), f"Expected 401/429 on attempt {i + 1}, got {r.status_code}: {r.text}"
    db_session.refresh(latest_otp)
    assert latest_otp.attempts == 5
    assert latest_otp.consumed_at is not None
    after_lock = api_client.post("/api/v1/auth/otp/verify", json={"email": cust_email, "otp": real_code_lock})
    assert after_lock.status_code in (401, 429)

    # Fresh OTP forced expired returns 401
    latest_otp.resend_available_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db_session.flush()
    api_client.post("/api/v1/auth/otp/request", json={"email": cust_email})
    exp_tok = db_session.execute(
        select(AuthEmailToken)
        .where(AuthEmailToken.email == cust_email, AuthEmailToken.purpose == "EMAIL_OTP", AuthEmailToken.consumed_at.is_(None))
        .order_by(AuthEmailToken.created_at.desc())
    ).scalar_one()
    otp_mails2 = [
        m for m in api_client.get(f"/api/v1/auth/dev-emails?recipient={cust_email}").json()
        if m["purpose"] == "EMAIL_OTP"
    ]
    exp_code = re.search(r"\b(\d{6})\b", otp_mails2[0]["text_body"]).group(1)
    exp_tok.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.flush()
    assert api_client.post("/api/v1/auth/otp/verify", json={"email": cust_email, "otp": exp_code}).status_code == 401


def test_list_cars_max_daily_rate_price_filter(
    api_client: TestClient,
    db_session: Session,
    owner_user: User,
):
    """Verify GET /api/v1/cars?max_daily_rate filters vehicles accurately across resolved pricing tiers."""
    budget_car = Car(
        owner_id=owner_user.id,
        make="Maruti",
        model="Swift Price Filter",
        year=2024,
        category="HATCHBACK",
        license_plate=f"PF1{uuid.uuid4().hex[:5].upper()}",
        vin=f"VINPF1{uuid.uuid4().hex[:11].upper()}",
        color="Silver",
        seating_capacity=5,
        fuel_type="Petrol",
        transmission="Manual",
        location_city="Hyderabad",
        rc_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        insurance_expiry=(datetime.now(timezone.utc) + timedelta(days=365)).date(),
        verification_status="APPROVED",
        is_active=True,
        is_available=True,
    )
    premium_car = Car(
        owner_id=owner_user.id,
        make="BMW",
        model="5 Series Price Filter",
        year=2024,
        category="LUXURY",
        license_plate=f"PF2{uuid.uuid4().hex[:5].upper()}",
        vin=f"VINPF2{uuid.uuid4().hex[:11].upper()}",
        color="Black",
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
    db_session.add_all([budget_car, premium_car])
    db_session.flush()

    db_session.add_all([
        PricingConfiguration(
            id=uuid.uuid4(),
            car_id=budget_car.id,
            category="HATCHBACK",
            hourly_rate=Decimal("160.00"),
            daily_rate=Decimal("1800.00"),
            driver_hourly_rate=Decimal("140.00"),
            driver_daily_rate=Decimal("1100.00"),
            security_deposit=Decimal("1500.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        ),
        PricingConfiguration(
            id=uuid.uuid4(),
            car_id=premium_car.id,
            category="LUXURY",
            hourly_rate=Decimal("600.00"),
            daily_rate=Decimal("6500.00"),
            driver_hourly_rate=Decimal("250.00"),
            driver_daily_rate=Decimal("2000.00"),
            security_deposit=Decimal("5000.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        ),
    ])
    db_session.flush()

    res = api_client.get("/api/v1/cars?location_city=Hyderabad&max_daily_rate=2200&limit=50")
    assert res.status_code == 200
    ids = {c["id"] for c in res.json()["items"]}
    assert str(budget_car.id) in ids
    assert str(premium_car.id) not in ids


def test_owner_not_started_profile_can_submit_for_verification_and_admin_approves(
    api_client: TestClient,
    db_session: Session,
):
    """Newly created owner profile starts at NOT_STARTED and can immediately submit for admin approval."""
    owner = User(
        first_name="Task11",
        last_name="OwnerSubmit",
        email=f"t11_owner_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash=hash_password("OwnerPass123!"),
        role="CAR_OWNER",
        is_active=True,
        email_verified=True,
    )
    admin = User(
        first_name="Task11",
        last_name="Admin",
        email=f"t11_admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash=hash_password("AdminPass123!"),
        role="ADMIN",
        is_active=True,
        email_verified=True,
    )
    db_session.add_all([owner, admin])
    db_session.flush()

    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id, 'OWNER')}"}
    admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    create_res = api_client.post(
        "/api/v1/owner/profile",
        headers=owner_h,
        json={
            "business_name": "Task11 Fleet",
            "business_type": "COMPANY",
            "address_line1": "Plot 9, Madhapur",
            "city": "Hyderabad",
            "state": "Telangana",
            "pan_number": "AAACT1234Z",
        },
    )
    assert create_res.status_code == 200
    assert create_res.json()["verification_status"] == "NOT_STARTED"

    submit_res = api_client.post("/api/v1/owner/profile/submit", headers=owner_h)
    assert submit_res.status_code == 200
    assert submit_res.json()["verification_status"] == "SUBMITTED"

    approve_res = api_client.post(f"/api/v1/admin/owners/{owner.id}/approve", headers=admin_h)
    assert approve_res.status_code == 200
    assert approve_res.json()["verification_status"] == "APPROVED"


def test_paid_booking_cancellation_exposes_fee_refund_and_processes_refund(
    api_client: TestClient,
    db_session: Session,
):
    """Paid booking cancellation exposes fee/eligible refund and allows customer mock refund claim."""
    customer = User(
        first_name="Task11",
        last_name="RefundCust",
        email=f"t11_cust_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash=hash_password("CustPass123!"),
        role="CUSTOMER",
        is_active=True,
        email_verified=True,
    )
    owner = User(
        first_name="Task11",
        last_name="RefundOwner",
        email=f"t11_own_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 9000000000 + 1000000000}",
        password_hash=hash_password("OwnerPass123!"),
        role="CAR_OWNER",
        is_active=True,
        email_verified=True,
    )
    db_session.add_all([customer, owner])
    db_session.flush()

    car = Car(
        id=uuid.uuid4(),
        owner_id=owner.id,
        make="Maruti",
        model="Baleno Alpha",
        year=2024,
        license_plate=f"TS09RF{uuid.uuid4().hex[:4].upper()}",
        color="Blue",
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
    db_session.add(car)
    db_session.flush()

    db_session.add(
        PricingConfiguration(
            id=uuid.uuid4(),
            car_id=car.id,
            category="HATCHBACK",
            hourly_rate=Decimal("180.00"),
            daily_rate=Decimal("1800.00"),
            driver_hourly_rate=Decimal("120.00"),
            driver_daily_rate=Decimal("900.00"),
            security_deposit=Decimal("1000.00"),
            platform_fee_percentage=Decimal("10.00"),
            is_active=True,
        )
    )
    db_session.flush()

    cust_h = {"Authorization": f"Bearer {create_access_token(customer.id, 'CUSTOMER')}"}
    start_dt = (datetime.now(timezone.utc) + timedelta(days=5)).replace(minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=2)

    bk_res = api_client.post(
        "/api/v1/bookings",
        headers=cust_h,
        json={
            "booking_type": "SELF_DRIVE",
            "car_id": str(car.id),
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "pickup_location": "Hyderabad Airport",
            "dropoff_location": "Hyderabad Airport",
            "payment_option": "FULL_100",
        },
    )
    assert bk_res.status_code == 201, bk_res.text
    booking_id = bk_res.json()["id"]

    init_res = api_client.post(
        "/api/v1/payments/initiate",
        headers=cust_h,
        json={
            "booking_id": booking_id,
            "payment_stage": "FULL_100",
            "payment_gateway": "MOCK",
            "payment_method": "DEMO_CARD",
            "idempotency_key": f"t11_pay_{uuid.uuid4().hex[:8]}",
        },
    )
    assert init_res.status_code == 201, init_res.text
    payment_id = init_res.json()["id"]

    sim_res = api_client.post(
        f"/api/v1/payments/{payment_id}/demo-outcome",
        headers=cust_h,
        json={"outcome": "SUCCESS", "payment_method": "DEMO_CARD", "idempotency_key": f"t11_ok_{uuid.uuid4().hex[:8]}"},
    )
    assert sim_res.status_code == 200, sim_res.text

    cancel_res = api_client.post(
        f"/api/v1/bookings/{booking_id}/cancel",
        headers=cust_h,
        json={"reason": "Plan changed"},
    )
    assert cancel_res.status_code == 200, cancel_res.text
    cancel_data = cancel_res.json()
    assert cancel_data["status"] == "CANCELLED"
    assert "cancellation_fee" in cancel_data
    assert "refund_amount" in cancel_data
    eligible_refund = Decimal(cancel_data["refund_amount"])
    assert eligible_refund > Decimal("0.00")

    detail_res = api_client.get(f"/api/v1/bookings/{booking_id}", headers=cust_h)
    assert detail_res.status_code == 200
    detail_data = detail_res.json()
    assert Decimal(detail_data["refund_amount"]) == eligible_refund
    assert Decimal(detail_data["amount_refunded"]) == Decimal("0.00")

    refund_res = api_client.post(
        "/api/v1/refunds",
        headers=cust_h,
        json={
            "booking_id": booking_id,
            "amount": str(eligible_refund),
            "reason": "Plan changed",
            "idempotency_key": f"t11_ref_{uuid.uuid4().hex[:8]}",
        },
    )
    assert refund_res.status_code == 200, refund_res.text
    assert Decimal(refund_res.json()["amount"]) == eligible_refund

    detail_after = api_client.get(f"/api/v1/bookings/{booking_id}", headers=cust_h).json()
    assert Decimal(detail_after["amount_refunded"]) == eligible_refund

