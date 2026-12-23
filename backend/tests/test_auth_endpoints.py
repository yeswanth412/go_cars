from decimal import Decimal
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.user import User


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the transactional test session."""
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


# ==============================================================================
# 1. Registration Tests
# ==============================================================================

def test_01_successful_registration(client: TestClient, db_session: Session):
    """Test successful user registration with Argon2 hashing and JWT issue."""
    email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 10000000000:010d}"
    payload = {
        "first_name": "Aarav",
        "last_name": "Sharma",
        "email": email,
        "phone": phone,
        "password": "SecurePassword123!",
        "role": "CUSTOMER",
    }
    resp = client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()

    assert "access_token" in data
    assert data["token_type"] == "bearer"
    user_data = data["user"]
    assert user_data["email"] == email
    assert user_data["first_name"] == "Aarav"
    assert user_data["last_name"] == "Sharma"
    assert user_data["role"] == "CUSTOMER"
    assert user_data["is_active"] is True
    assert "password" not in user_data
    assert "password_hash" not in user_data

    # Verify database persistence & Argon2 hashing
    created_user = db_session.query(User).filter(User.email == email).first()
    assert created_user is not None
    assert created_user.password_hash.startswith("$argon2id$")
    assert verify_password("SecurePassword123!", created_user.password_hash) is True


def test_02_duplicate_email_rejection(client: TestClient, db_session: Session):
    """Test duplicate email registration returns 409 conflict."""
    email = f"dup_{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        first_name="Existing",
        last_name="User",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("pw12345"),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "New",
            "last_name": "Person",
            "email": email,
            "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
            "password": "Password123",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == status.HTTP_409_CONFLICT
    assert "already exists" in resp.json()["message"]


def test_03_admin_cannot_be_self_created(client: TestClient):
    """Test that clients cannot register with role ADMIN."""
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Malicious",
            "last_name": "Actor",
            "email": f"hacker_{uuid.uuid4().hex[:8]}@example.com",
            "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
            "password": "Password123",
            "role": "ADMIN",
        },
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_04_invalid_registration_input(client: TestClient):
    """Test validation errors on short password and bad email."""
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "",
            "last_name": "Test",
            "email": "not-an-email",
            "phone": "123",
            "password": "short",
            "role": "INVALID_ROLE",
        },
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ==============================================================================
# 2. Login Tests
# ==============================================================================

def test_05_successful_login(client: TestClient, db_session: Session):
    """Test successful login returns valid JWT token and user info."""
    email = f"login_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "ValidLoginPass123"
    user = User(
        first_name="Rohan",
        last_name="Verma",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password(pwd),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": pwd},
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "CUSTOMER"


def test_06_login_wrong_password(client: TestClient, db_session: Session):
    """Test login with wrong password returns 401."""
    email = f"wrongpw_{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        first_name="User",
        last_name="Test",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("correct_pass"),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "wrong_password"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Invalid email or password" in resp.json()["message"]


def test_07_login_unknown_email(client: TestClient):
    """Test login with non-existent email returns 401."""
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "nonexistent@example.com", "password": "AnyPassword"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Invalid email or password" in resp.json()["message"]


def test_08_login_inactive_user(client: TestClient, db_session: Session):
    """Test login with inactive account returns 403."""
    email = f"inactive_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "SomePassword123"
    user = User(
        first_name="Inactive",
        last_name="User",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password(pwd),
        is_active=False,
    )
    db_session.add(user)
    db_session.flush()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": pwd},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "Inactive user account" in resp.json()["message"]


def test_09_login_role_resolution(client: TestClient, db_session: Session, driver_user: User):
    """Test that login automatically derives DRIVER role for a registered driver."""
    # Set password on driver_user
    driver_user.password_hash = hash_password("DriverPass123!")
    db_session.flush()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": driver_user.email, "password": "DriverPass123!"},
    )
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["user"]["role"] == "DRIVER"


# ==============================================================================
# 3. Current User (/users/me) Tests
# ==============================================================================

def test_10_get_current_user_success(client: TestClient, customer_user: User):
    """Test /users/me returns authenticated profile."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["id"] == customer_user.id
    assert data["email"] == customer_user.email
    assert data["role"] == "CUSTOMER"
    assert "password_hash" not in data


def test_11_get_current_user_missing_token(client: TestClient):
    """Test /users/me rejected without token."""
    resp = client.get("/api/v1/users/me")
    assert resp.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


def test_12_get_current_user_invalid_token(client: TestClient):
    """Test /users/me rejected with corrupted token."""
    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": "Bearer invalid.token.value"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


def test_13_login_multi_car_owner(client: TestClient, db_session: Session):
    """Test login succeeds and resolves OWNER role for a user with multiple cars (regression test for MultipleResultsFound)."""
    email = f"multicar_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "OwnerPass123!"
    user = User(
        first_name="Multi",
        last_name="Owner",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password(pwd),
        role="CAR_OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    for i in range(2):
        car = Car(
            owner_id=user.id,
            make="Toyota",
            model=f"Innova_{i}",
            year=2022,
            license_plate=f"KA01MC{uuid.uuid4().int % 1000000:06d}",
            vin=f"VIN{uuid.uuid4().hex[:14].upper()}",
            seating_capacity=7,
            transmission="AUTOMATIC",
            fuel_type="DIESEL",
            location_city="Bangalore",
            is_active=True,
            is_available=True,
        )
        db_session.add(car)
    db_session.flush()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": pwd},
    )
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["user"]["role"] == "OWNER"
    assert "OWNER" in data["user"]["allowed_roles"]
    assert "access_token" in data


def test_14_email_link_request_and_verify_new_user(client: TestClient, db_session: Session):
    """Valid unregistered email receives verification link and provisions a verified CUSTOMER on click."""
    from urllib.parse import parse_qs, urlparse
    import re

    email = f"magicnew_{uuid.uuid4().hex[:8]}@example.com"
    req_resp = client.post("/api/v1/auth/email-link/request", json={"email": email})
    assert req_resp.status_code == status.HTTP_200_OK
    assert req_resp.json()["status"] == "sent"

    outbox = client.get(f"/api/v1/auth/dev-emails?recipient={email}").json()
    link_emails = [m for m in outbox if m["purpose"] == "EMAIL_ACCESS_LINK"]
    assert len(link_emails) == 1

    url_match = re.search(r"https?://\S+/auth/verify-access\?token=([^\s<\"']+)", link_emails[0]["text_body"])
    assert url_match is not None
    token = parse_qs(urlparse(url_match.group(0)).query)["token"][0]

    verify_resp = client.post("/api/v1/auth/email-link/verify", json={"token": token})
    assert verify_resp.status_code == status.HTTP_200_OK
    data = verify_resp.json()
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "CUSTOMER"
    assert data["user"]["email_verified"] is True
    assert "access_token" in data


def test_15_email_link_request_and_verify_existing_user(client: TestClient, db_session: Session):
    """Existing user receives verification link, marks email_verified=True, and preserves DB role."""
    from urllib.parse import parse_qs, urlparse
    import re

    email = f"magicexist_{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        first_name="Existing",
        last_name="Driver",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("DriverPass123!"),
        role="DRIVER",
        is_active=True,
        email_verified=False,
    )
    db_session.add(user)
    db_session.flush()

    req_resp = client.post("/api/v1/auth/email-link/request", json={"email": email})
    assert req_resp.status_code == status.HTTP_200_OK

    outbox = client.get(f"/api/v1/auth/dev-emails?recipient={email}").json()
    link_emails = [m for m in outbox if m["purpose"] == "EMAIL_ACCESS_LINK"]
    assert len(link_emails) == 1

    url_match = re.search(r"https?://\S+/auth/verify-access\?token=([^\s<\"']+)", link_emails[0]["text_body"])
    assert url_match is not None
    token = parse_qs(urlparse(url_match.group(0)).query)["token"][0]

    verify_resp = client.post("/api/v1/auth/email-link/verify", json={"token": token})
    assert verify_resp.status_code == status.HTTP_200_OK
    data = verify_resp.json()
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "DRIVER"
    assert data["user"]["email_verified"] is True


def test_16_email_link_rejects_invalid_email_and_bad_token(client: TestClient):
    """Invalid email syntax fails 422 and tampered verification link token fails 401."""
    bad_req = client.post("/api/v1/auth/email-link/request", json={"email": "not-an-email"})
    assert bad_req.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    bad_verify = client.post("/api/v1/auth/email-link/verify", json={"token": "invalid.tampered.token.value"})
    assert bad_verify.status_code == status.HTTP_401_UNAUTHORIZED


def test_17_email_link_rejects_inactive_user(client: TestClient, db_session: Session):
    """Inactive users do not receive a sign-in link and cannot verify an access token."""
    from datetime import datetime, timedelta, timezone
    import jwt
    from app.core.config import settings

    email = f"magicinactive_{uuid.uuid4().hex[:8]}@example.com"
    user = User(
        first_name="Suspended",
        last_name="User",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("InactivePass123!"),
        role="CUSTOMER",
        is_active=False,
    )
    db_session.add(user)
    db_session.flush()

    req_resp = client.post("/api/v1/auth/email-link/request", json={"email": email})
    assert req_resp.status_code == status.HTTP_200_OK
    outbox = client.get(f"/api/v1/auth/dev-emails?recipient={email}").json()
    assert [m for m in outbox if m["purpose"] == "EMAIL_ACCESS_LINK"] == []

    now = datetime.now(timezone.utc)
    forged_active_window = jwt.encode(
        {
            "sub": email,
            "email": email,
            "purpose": "EMAIL_ACCESS_LINK",
            "jti": "inactive-check",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    verify_resp = client.post("/api/v1/auth/email-link/verify", json={"token": forged_active_window})
    assert verify_resp.status_code == status.HTTP_403_FORBIDDEN


def test_18_https_email_webhook_and_smtp_fallback(monkeypatch):
    """HTTPS email adapter sends over port 443 and SmtpEmailAdapter falls back on OSError."""
    import smtplib
    import httpx
    from app.core.config import settings
    from app.gateways.notification_adapters import (
        HttpsEmailAdapter,
        SmtpEmailAdapter,
        get_email_adapter,
    )

    captured: list[dict] = []

    class FakeResponse:
        status_code = 200
        content = b'{"ok": true, "id": "https_test_123"}'

        @staticmethod
        def json():
            return {"ok": True, "id": "https_test_123"}

    def fake_post(url, json=None, headers=None, timeout=None, follow_redirects=False):
        captured.append({"url": url, "json": json, "follow_redirects": follow_redirects})
        return FakeResponse()

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(settings, "notification_provider_mode", "HTTPS")
    monkeypatch.setattr(settings, "notification_live_delivery_enabled", True)
    monkeypatch.setattr(settings, "email_webhook_url", "https://script.google.com/macros/s/demo/exec")
    monkeypatch.setattr(settings, "email_webhook_secret", "hook_sec")

    adapter = get_email_adapter()
    assert isinstance(adapter, HttpsEmailAdapter)
    res = adapter.send_email("user@example.com", "Verify", "Body text", "<p>Body</p>")
    assert res.success is True
    assert res.provider_message_id == "https_test_123"
    assert captured[-1]["url"].startswith("https://script.google.com/")
    assert captured[-1]["follow_redirects"] is True
    assert captured[-1]["json"]["secret"] == "hook_sec"

    # Also confirm SmtpEmailAdapter falls back to HTTPS when SMTP raises OSError (e.g. blocked port 587)
    def broken_smtp(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(settings, "notification_provider_mode", "SMTP")
    monkeypatch.setattr(settings, "smtp_host", "smtp.gmail.com")
    monkeypatch.setattr(smtplib, "SMTP", broken_smtp)
    fallback_res = SmtpEmailAdapter().send_email("user@example.com", "Verify", "Body text")
    assert fallback_res.success is True
    assert fallback_res.provider_name == "HTTPS_EMAIL"


