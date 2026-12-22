from datetime import datetime, timedelta, timezone
import uuid
import jwt
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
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
# 1. Authoritative Role Persistence & Consistency Tests
# ==============================================================================

def test_register_and_login_customer_consistency(client: TestClient, db_session: Session):
    """Register CUSTOMER -> DB CUSTOMER -> JWT CUSTOMER -> /users/me CUSTOMER -> Login CUSTOMER."""
    email = f"cust_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 10000000000:010d}"
    pwd = "CustomerSecure123!"

    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Cust",
            "last_name": "User",
            "email": email,
            "phone": phone,
            "password": pwd,
            "role": "CUSTOMER",
        },
    )
    assert reg_resp.status_code == status.HTTP_201_CREATED
    reg_data = reg_resp.json()
    assert reg_data["user"]["role"] == "CUSTOMER"

    # Authoritative DB record
    db_user = db_session.query(User).filter(User.email == email).first()
    assert db_user is not None
    assert db_user.role == "CUSTOMER"

    # /users/me with registration token
    me_resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {reg_data['access_token']}"},
    )
    assert me_resp.status_code == status.HTTP_200_OK
    assert me_resp.json()["role"] == "CUSTOMER"

    # Login
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": pwd},
    )
    assert login_resp.status_code == status.HTTP_200_OK
    login_data = login_resp.json()
    assert login_data["user"]["role"] == "CUSTOMER"

    # /users/me with login token
    me_resp2 = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {login_data['access_token']}"},
    )
    assert me_resp2.status_code == status.HTTP_200_OK
    assert me_resp2.json()["role"] == "CUSTOMER"


def test_register_and_login_owner_zero_cars(client: TestClient, db_session: Session):
    """Register CAR_OWNER (or OWNER) with 0 cars -> DB OWNER -> Login OWNER -> /users/me OWNER."""
    email = f"owner_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 10000000000:010d}"
    pwd = "OwnerSecure123!"

    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Fleet",
            "last_name": "Owner",
            "email": email,
            "phone": phone,
            "password": pwd,
            "role": "CAR_OWNER",
        },
    )
    assert reg_resp.status_code == status.HTTP_201_CREATED
    reg_data = reg_resp.json()
    assert reg_data["user"]["role"] == "OWNER"

    # Authoritative DB record must persist canonical OWNER despite 0 registered cars
    db_user = db_session.query(User).filter(User.email == email).first()
    assert db_user is not None
    assert db_user.role == "OWNER"

    # Login with 0 cars must resolve to OWNER
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": pwd},
    )
    assert login_resp.status_code == status.HTTP_200_OK
    login_data = login_resp.json()
    assert login_data["user"]["role"] == "OWNER"

    # /users/me must return OWNER
    me_resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {login_data['access_token']}"},
    )
    assert me_resp.status_code == status.HTTP_200_OK
    assert me_resp.json()["role"] == "OWNER"


def test_register_and_login_driver_zero_profiles(client: TestClient, db_session: Session):
    """Register DRIVER with 0 driver profiles -> DB DRIVER -> Login DRIVER -> /users/me DRIVER."""
    email = f"driver_{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+91{uuid.uuid4().int % 10000000000:010d}"
    pwd = "DriverSecure123!"

    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Pro",
            "last_name": "Driver",
            "email": email,
            "phone": phone,
            "password": pwd,
            "role": "DRIVER",
        },
    )
    assert reg_resp.status_code == status.HTTP_201_CREATED
    reg_data = reg_resp.json()
    assert reg_data["user"]["role"] == "DRIVER"

    # Authoritative DB record must persist DRIVER despite 0 profiles
    db_user = db_session.query(User).filter(User.email == email).first()
    assert db_user is not None
    assert db_user.role == "DRIVER"

    # Login with 0 profiles must resolve to DRIVER
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": pwd},
    )
    assert login_resp.status_code == status.HTTP_200_OK
    login_data = login_resp.json()
    assert login_data["user"]["role"] == "DRIVER"

    # /users/me must return DRIVER
    me_resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {login_data['access_token']}"},
    )
    assert me_resp.status_code == status.HTTP_200_OK
    assert me_resp.json()["role"] == "DRIVER"


def test_register_admin_rejected(client: TestClient):
    """Register with ADMIN role must be rejected by public registration endpoint."""
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Evil",
            "last_name": "Admin",
            "email": f"hacker_{uuid.uuid4().hex[:8]}@example.com",
            "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
            "password": "Password123!",
            "role": "ADMIN",
        },
    )
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_admin_email_pattern_does_not_grant_admin(client: TestClient, db_session: Session):
    """User with admin@... email must NOT automatically receive ADMIN privileges."""
    admin_email = f"admin_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "AdminPatternPass123!"

    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Fake",
            "last_name": "Admin",
            "email": admin_email,
            "phone": f"+91{uuid.uuid4().int % 10000000000:010d}",
            "password": pwd,
            "role": "CUSTOMER",
        },
    )
    assert reg_resp.status_code == status.HTTP_201_CREATED

    # Login must NOT infer ADMIN from email prefix
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": admin_email, "password": pwd},
    )
    assert login_resp.status_code == status.HTTP_200_OK
    assert login_resp.json()["user"]["role"] == "CUSTOMER"

    # Attempting to call an admin-only endpoint must be strictly forbidden (403)
    admin_call = client.get(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {login_resp.json()['access_token']}"},
    )
    assert admin_call.status_code == status.HTTP_403_FORBIDDEN


# ==============================================================================
# 2. JWT Security Verification Tests
# ==============================================================================

def test_jwt_invalid_signature_rejected(client: TestClient, customer_user: User):
    """Token signed with forged/unauthorized secret key must be rejected (401)."""
    now = datetime.now(timezone.utc)
    forged_payload = {
        "sub": str(customer_user.id),
        "role": "ADMIN",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
    }
    forged_token = jwt.encode(
        forged_payload,
        "completely-wrong-secret-key-minimum-32-chars-long!!",
        algorithm="HS256",
    )

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {forged_token}"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Invalid authentication token" in resp.json()["message"]


def test_jwt_tampered_payload_rejected(client: TestClient, customer_user: User):
    """Tampering with token payload parts must cause signature verification failure (401)."""
    valid_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    parts = valid_token.split(".")
    # Tamper with the middle part (payload)
    tampered_token = f"{parts[0]}.eyJzdWIiOiIxIiwicm9sZSI6IkFETUlOIn0.{parts[2]}"

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {tampered_token}"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


def test_jwt_expired_token_rejected(client: TestClient, customer_user: User):
    """Expired token must return 401 with explicit expiration detail."""
    expired_token = create_access_token(
        user_id=customer_user.id,
        role="CUSTOMER",
        expires_delta=timedelta(seconds=-10),
    )
    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Token has expired" in resp.json()["message"]


def test_jwt_missing_sub_rejected(client: TestClient):
    """Token missing 'sub' claim must be rejected with 401."""
    now = datetime.now(timezone.utc)
    payload = {
        "role": "CUSTOMER",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "missing subject" in resp.json()["message"]


def test_jwt_malformed_sub_rejected(client: TestClient):
    """Token with non-integer 'sub' claim must be rejected with 401."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "not-an-integer-id",
        "role": "CUSTOMER",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "must be integer user ID" in resp.json()["message"]


def test_jwt_nonexistent_user_rejected(client: TestClient):
    """Token for a nonexistent user ID must be rejected with 401."""
    token = create_access_token(user_id=9999999, role="CUSTOMER")

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert "User not found" in resp.json()["message"]


def test_jwt_inactive_user_rejected(client: TestClient, db_session: Session):
    """Inactive user account must be denied access with 403."""
    inactive_user = User(
        first_name="Inactive",
        last_name="Account",
        email=f"inactive_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("Inactive123!"),
        role="CUSTOMER",
        is_active=False,
    )
    db_session.add(inactive_user)
    db_session.flush()

    token = create_access_token(user_id=inactive_user.id, role="CUSTOMER")

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "Inactive user account" in resp.json()["message"]


# ==============================================================================
# 3. Role Escalation & RBAC Boundary Tests
# ==============================================================================

def test_customer_cannot_access_owner_only_endpoint(client: TestClient, customer_user: User):
    """CUSTOMER token accessing partner balance must receive 403."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    resp = client.get(
        "/api/v1/partners/me/balance",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "registered partner role required" in resp.json()["message"]


def test_customer_cannot_access_admin_endpoint(client: TestClient, customer_user: User):
    """CUSTOMER token accessing admin settlement runs must receive 403."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    resp = client.get(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "Access forbidden" in resp.json()["message"]


def test_owner_cannot_access_admin_endpoint(client: TestClient, owner_user: User):
    """CAR_OWNER token accessing admin settlement runs must receive 403."""
    token = create_access_token(user_id=owner_user.id, role="CAR_OWNER")
    resp = client.get(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "Access forbidden" in resp.json()["message"]


def test_driver_cannot_access_admin_endpoint(client: TestClient, driver_user: User):
    """DRIVER token accessing admin settlement runs must receive 403."""
    token = create_access_token(user_id=driver_user.id, role="DRIVER")
    resp = client.get(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    assert "Access forbidden" in resp.json()["message"]


def test_legitimate_admin_access(client: TestClient, db_session: Session):
    """Legitimate ADMIN in database can authenticate and access admin endpoints."""
    admin_user = User(
        first_name="Authorized",
        last_name="Administrator",
        email=f"real_admin_{uuid.uuid4().hex[:8]}@gocars.internal",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("AdminStrongPass123!"),
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": admin_user.email, "password": "AdminStrongPass123!"},
    )
    assert login_resp.status_code == status.HTTP_200_OK
    assert login_resp.json()["user"]["role"] == "ADMIN"
    token = login_resp.json()["access_token"]

    # Access admin endpoint
    admin_call = client.get(
        "/api/v1/admin/settlements",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert admin_call.status_code == status.HTTP_200_OK
