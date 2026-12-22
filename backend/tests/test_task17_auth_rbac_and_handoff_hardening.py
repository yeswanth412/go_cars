from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

import jwt
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import SlidingWindowRateLimiter, auth_rate_limiter
from app.core.security import hash_password, verify_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.auth_token import DevEmailOutbox
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingPaymentStage, BookingStatus, BookingType
from app.models.user import User
from app.services.auth_email_service import AuthEmailService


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
# 1. Development Email / OTP Outbox Environment Allowlist Tests
# ==============================================================================


@pytest.mark.parametrize("allowed_env", ["development", "testing", "test"])
def test_dev_emails_allowed_in_explicit_dev_and_testing_envs(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    monkeypatch: pytest.MonkeyPatch,
    allowed_env: str,
):
    monkeypatch.setattr(settings, "environment", allowed_env)
    AuthEmailService(db_session).request_email_otp(email=customer_user.email)
    db_session.flush()

    res = api_client.get(f"/api/v1/auth/dev-emails?recipient={customer_user.email}")
    assert res.status_code == status.HTTP_200_OK
    items = res.json()
    assert len(items) >= 1
    assert any(item["purpose"] == "EMAIL_OTP" for item in items)


@pytest.mark.parametrize("blocked_env", ["staging", "production", "uat", "", "   ", "unknown_env"])
def test_dev_emails_disabled_and_not_persisted_outside_dev_allowlist(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    monkeypatch: pytest.MonkeyPatch,
    blocked_env: str,
):
    monkeypatch.setattr(settings, "environment", blocked_env)
    before_count = db_session.scalar(
        select(func.count(DevEmailOutbox.id)).where(DevEmailOutbox.recipient_email == customer_user.email)
    )

    # Generating an OTP or reset token outside dev/testing must NOT persist to dev_email_outbox
    AuthEmailService(db_session).request_email_otp(email=customer_user.email)
    db_session.flush()
    after_count = db_session.scalar(
        select(func.count(DevEmailOutbox.id)).where(DevEmailOutbox.recipient_email == customer_user.email)
    )
    assert after_count == before_count

    res = api_client.get(f"/api/v1/auth/dev-emails?recipient={customer_user.email}")
    assert res.status_code == status.HTTP_404_NOT_FOUND


# ==============================================================================
# 2. Rate Limiter Hardening: X-Forwarded-For, Proxy Config, Bounding, Endpoints
# ==============================================================================


def test_spoofed_x_forwarded_for_cannot_bypass_rate_limit(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    auth_rate_limiter.reset()
    monkeypatch.setattr(settings, "auth_rate_limit_enabled", True)
    monkeypatch.setattr(settings, "auth_rate_limit_max_requests", 2)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60)
    monkeypatch.setattr(settings, "auth_rate_limit_trust_proxy", False)

    payload = {"email": "spoof_test@example.com", "password": "wrongpassword"}
    for idx in range(2):
        res = api_client.post(
            "/api/v1/auth/login",
            json=payload,
            headers={
                "X-Test-Enforce-Rate-Limit": "1",
                "X-Forwarded-For": f"198.51.100.{idx + 1}",
            },
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    # Changing X-Forwarded-For on the 3rd request must still hit the 429 limit
    blocked = api_client.post(
        "/api/v1/auth/login",
        json=payload,
        headers={
            "X-Test-Enforce-Rate-Limit": "1",
            "X-Forwarded-For": "198.51.100.99",
        },
    )
    assert blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    auth_rate_limiter.reset()


def test_trusted_proxy_forwarding_honored_only_when_configured(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    auth_rate_limiter.reset()
    monkeypatch.setattr(settings, "auth_rate_limit_enabled", True)
    monkeypatch.setattr(settings, "auth_rate_limit_max_requests", 2)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60)
    monkeypatch.setattr(settings, "auth_rate_limit_trust_proxy", True)
    # TestClient sets request.client.host to "testclient"
    monkeypatch.setattr(settings, "auth_rate_limit_trusted_proxies", ["testclient", "10.0.0.1"])

    payload = {"email": "proxy_test@example.com", "password": "wrongpassword"}

    # Client A behind trusted proxy (even with spoofed left-side hop, rightmost untrusted hop is 203.0.113.10)
    for _ in range(2):
        res_a = api_client.post(
            "/api/v1/auth/login",
            json=payload,
            headers={
                "X-Test-Enforce-Rate-Limit": "1",
                "X-Forwarded-For": "1.1.1.1, 203.0.113.10, 10.0.0.1",
            },
        )
        assert res_a.status_code == status.HTTP_401_UNAUTHORIZED

    # Same real client IP with different left spoofed value is blocked
    blocked_a = api_client.post(
        "/api/v1/auth/login",
        json=payload,
        headers={
            "X-Test-Enforce-Rate-Limit": "1",
            "X-Forwarded-For": "8.8.8.8, 203.0.113.10, 10.0.0.1",
        },
    )
    assert blocked_a.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    # Different real client IP through trusted proxy is allowed independently
    res_b = api_client.post(
        "/api/v1/auth/login",
        json=payload,
        headers={
            "X-Test-Enforce-Rate-Limit": "1",
            "X-Forwarded-For": "203.0.113.20, 10.0.0.1",
        },
    )
    assert res_b.status_code == status.HTTP_401_UNAUTHORIZED

    # If direct peer is NOT in trusted proxies, X-Forwarded-For is ignored again
    monkeypatch.setattr(settings, "auth_rate_limit_trusted_proxies", ["127.0.0.1"])
    for idx in range(2):
        r = api_client.post(
            "/api/v1/auth/login",
            json=payload,
            headers={
                "X-Test-Enforce-Rate-Limit": "1",
                "X-Forwarded-For": f"203.0.113.{30 + idx}",
            },
        )
        assert r.status_code == status.HTTP_401_UNAUTHORIZED
    r_blocked = api_client.post(
        "/api/v1/auth/login",
        json=payload,
        headers={
            "X-Test-Enforce-Rate-Limit": "1",
            "X-Forwarded-For": "203.0.113.99",
        },
    )
    assert r_blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    auth_rate_limiter.reset()


def test_rate_limiter_bounds_buckets_and_prunes_expired_entries():
    limiter = SlidingWindowRateLimiter()
    # Add 5 entries across different clients at t=0..4 with max_buckets=3
    for i in range(5):
        allowed, _ = limiter.check_and_record(
            bucket="auth_login",
            client_key=f"10.0.0.{i}",
            max_requests=5,
            window_seconds=60,
            now=float(i),
            max_buckets=3,
        )
        assert allowed is True
        assert limiter.bucket_count() <= 3

    # Advance past window and prune expired entries
    removed = limiter.prune_expired(window_seconds=60, now=100.0)
    assert removed == 3
    assert limiter.bucket_count() == 0


def test_email_verify_and_password_change_are_rate_limited(
    api_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
):
    auth_rate_limiter.reset()
    monkeypatch.setattr(settings, "auth_rate_limit_enabled", True)
    monkeypatch.setattr(settings, "auth_rate_limit_max_requests", 2)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60)

    # 1. /verify-email rate limit
    for _ in range(2):
        r = api_client.post(
            "/api/v1/auth/verify-email",
            json={"token": "invalid_token_value"},
            headers={"X-Test-Enforce-Rate-Limit": "1"},
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST
    r_verify_429 = api_client.post(
        "/api/v1/auth/verify-email",
        json={"token": "invalid_token_value"},
        headers={"X-Test-Enforce-Rate-Limit": "1"},
    )
    assert r_verify_429.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert int(r_verify_429.headers["Retry-After"]) >= 1

    # 2. /change-password rate limit
    user = User(
        first_name="Rate",
        last_name="Limit",
        email=f"rl_chg_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9195{uuid.uuid4().int % 100000000:08d}",
        password_hash=hash_password("ValidPass123!"),
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    token = create_access_token(user_id=user.id, role="CUSTOMER")

    for _ in range(2):
        r = api_client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "WrongPassword1!", "new_password": "NewStrongPassword1!"},
            headers={
                "Authorization": f"Bearer {token}",
                "X-Test-Enforce-Rate-Limit": "1",
            },
        )
        assert r.status_code == status.HTTP_401_UNAUTHORIZED

    r_chg_429 = api_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "WrongPassword1!", "new_password": "NewStrongPassword1!"},
        headers={
            "Authorization": f"Bearer {token}",
            "X-Test-Enforce-Rate-Limit": "1",
        },
    )
    assert r_chg_429.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    auth_rate_limiter.reset()


# ==============================================================================
# 3. Password Verification Fail-Closed Tests
# ==============================================================================


def test_verify_password_rejects_plaintext_and_accepts_argon2(
    api_client: TestClient,
    db_session: Session,
):
    secret = "StrongSecret123!"
    argon_hash = hash_password(secret)
    assert verify_password(secret, argon_hash) is True
    assert verify_password("WrongSecret123!", argon_hash) is False

    # Legacy plaintext stored in password_hash must NEVER be accepted
    assert verify_password(secret, secret) is False
    assert verify_password("", "") is False

    legacy_user = User(
        first_name="Legacy",
        last_name="Plain",
        email=f"legacy_plain_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9194{uuid.uuid4().int % 100000000:08d}",
        password_hash="LegacyPlaintextPass123!",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(legacy_user)
    db_session.flush()

    login_res = api_client.post(
        "/api/v1/auth/login",
        json={"email": legacy_user.email, "password": "LegacyPlaintextPass123!"},
    )
    assert login_res.status_code == status.HTTP_401_UNAUTHORIZED


# ==============================================================================
# 4. JWT Role Claim Validation, Revocation & Scoped current_role Tests
# ==============================================================================


def _mint_raw_token(sub: str, role_claim) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=30)).timestamp()),
    }
    if role_claim is not None:
        payload["role"] = role_claim
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def test_jwt_missing_malformed_unknown_and_unauthorized_roles_rejected(
    api_client: TestClient,
    customer_user: User,
):
    # Missing role claim -> 401
    tok_missing = _mint_raw_token(str(customer_user.id), None)
    assert api_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_missing}"}).status_code == 401

    # Malformed non-string role claim -> 401
    tok_int = _mint_raw_token(str(customer_user.id), 12345)
    assert api_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_int}"}).status_code == 401

    # Blank role claim -> 401
    tok_blank = _mint_raw_token(str(customer_user.id), "   ")
    assert api_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_blank}"}).status_code == 401

    # Unknown role claim -> 401
    tok_unknown = _mint_raw_token(str(customer_user.id), "SUPERUSER")
    assert api_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_unknown}"}).status_code == 401

    # Valid platform role NOT held by customer_user -> 403
    tok_admin = create_access_token(user_id=customer_user.id, role="ADMIN")
    assert api_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tok_admin}"}).status_code == 403
    assert api_client.get("/api/v1/admin/settlements", headers={"Authorization": f"Bearer {tok_admin}"}).status_code == 403


def test_revoked_db_role_blocks_old_jwt_immediately(
    api_client: TestClient,
    db_session: Session,
):
    # 1. Admin demoted to CUSTOMER cannot continue using old ADMIN token
    admin_user = User(
        first_name="Demoted",
        last_name="Admin",
        email=f"demote_adm_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9193{uuid.uuid4().int % 100000000:08d}",
        password_hash=hash_password("AdminPass123!"),
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()

    old_admin_token = create_access_token(user_id=admin_user.id, role="ADMIN")
    assert api_client.get("/api/v1/admin/settlements", headers={"Authorization": f"Bearer {old_admin_token}"}).status_code == 200

    # Revoke ADMIN role in DB
    admin_user.role = "CUSTOMER"
    db_session.flush()

    revoked_res = api_client.get("/api/v1/admin/settlements", headers={"Authorization": f"Bearer {old_admin_token}"})
    assert revoked_res.status_code == status.HTTP_403_FORBIDDEN

    # 2. Driver whose role is revoked & profile removed cannot use old DRIVER token
    drv_user = User(
        first_name="Demoted",
        last_name="Driver",
        email=f"demote_drv_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9192{uuid.uuid4().int % 100000000:08d}",
        password_hash=hash_password("DriverPass123!"),
        role="DRIVER",
        is_active=True,
    )
    db_session.add(drv_user)
    db_session.flush()
    old_drv_token = create_access_token(user_id=drv_user.id, role="DRIVER")
    assert api_client.get("/api/v1/drivers/me/bookings/assigned", headers={"Authorization": f"Bearer {old_drv_token}"}).status_code == 200

    drv_user.role = "CUSTOMER"
    db_session.flush()
    assert api_client.get("/api/v1/drivers/me/bookings/assigned", headers={"Authorization": f"Bearer {old_drv_token}"}).status_code == 403


def test_trip_service_respects_switched_current_role_for_admin(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type=BookingType.SELF_DRIVE.value,
        status=BookingStatus.CONFIRMED.value,
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage=BookingPaymentStage.FULLY_PAID.value,
        payment_option="FULL_100",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("200.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("3200.00"),
        amount_collected_by_gocars=Decimal("3200.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("3200.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("3200.00"),
    )
    db_session.add(booking)
    db_session.flush()

    admin_user = User(
        first_name="Scoped",
        last_name="Admin",
        email=f"scoped_adm_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+9191{uuid.uuid4().int % 100000000:08d}",
        password_hash=hash_password("ScopedAdmin123!"),
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()

    # Admin switched to CUSTOMER role must NOT have admin bypass on another customer's trip handoff
    scoped_customer_token = create_access_token(user_id=admin_user.id, role="CUSTOMER")
    res = api_client.post(
        f"/api/v1/trips/{booking.id}/handoff",
        headers={"Authorization": f"Bearer {scoped_customer_token}"},
        json={
            "start_odometer": 1000,
            "start_fuel_percentage": 80,
            "customer_acknowledged": True,
        },
    )
    assert res.status_code == status.HTTP_403_FORBIDDEN


# ==============================================================================
# 5. Mandatory Vehicle Handoff Inspection Cannot Be Bypassed
# ==============================================================================


@pytest.mark.parametrize("b_type", [BookingType.SELF_DRIVE.value, BookingType.WITH_DRIVER.value])
def test_require_handoff_false_cannot_bypass_mandatory_inspection(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
    b_type: str,
):
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=driver_user.id if b_type == BookingType.WITH_DRIVER.value else None,
        owner_of_record_id=owner_user.id,
        booking_type=b_type,
        status=BookingStatus.CONFIRMED.value,
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Hub",
        dropoff_location="Hub",
        payment_stage=BookingPaymentStage.FULLY_PAID.value,
        payment_option="FULL_100",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("500.00") if b_type == BookingType.WITH_DRIVER.value else Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("200.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("3200.00"),
        amount_collected_by_gocars=Decimal("3200.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("3200.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("3200.00"),
    )
    db_session.add(booking)
    db_session.flush()

    actor_token = (
        create_access_token(user_id=driver_user.id, role="DRIVER")
        if b_type == BookingType.WITH_DRIVER.value
        else create_access_token(user_id=customer_user.id, role="CUSTOMER")
    )

    # Attempt to skip handoff inspection via ?require_handoff=false
    res = api_client.post(
        f"/api/v1/trips/{booking.id}/start?require_handoff=false",
        headers={"Authorization": f"Bearer {actor_token}"},
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "handoff" in (res.json().get("message") or res.json().get("detail") or "").lower()
    db_session.refresh(booking)
    assert booking.status == BookingStatus.CONFIRMED.value


def test_driver_only_trip_still_starts_without_vehicle_handoff(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    driver_user: User,
):
    booking = Booking(
        customer_id=customer_user.id,
        car_id=None,
        driver_id=driver_user.id,
        owner_of_record_id=None,
        booking_type=BookingType.DRIVER_ONLY.value,
        status=BookingStatus.CONFIRMED.value,
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Customer Home",
        dropoff_location="Airport",
        payment_stage=BookingPaymentStage.FULLY_PAID.value,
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

    drv_token = create_access_token(user_id=driver_user.id, role="DRIVER")
    res = api_client.post(
        f"/api/v1/trips/{booking.id}/start",
        headers={"Authorization": f"Bearer {drv_token}"},
    )
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["status"] == BookingStatus.IN_PROGRESS.value
