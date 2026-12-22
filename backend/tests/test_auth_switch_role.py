from datetime import date
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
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


def test_customer_can_switch_to_customer(client: TestClient, db_session: Session):
    user = User(
        first_name="Alice",
        last_name="Customer",
        email=f"alice_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("password123"),
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    token = create_access_token(user_id=user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    res = client.post("/api/v1/auth/switch-role", json={"role": "CUSTOMER"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["user"]["role"] == "CUSTOMER"
    assert "CUSTOMER" in data["user"]["allowed_roles"]
    assert data["access_token"] is not None


def test_customer_cannot_switch_to_admin_or_driver(client: TestClient, db_session: Session):
    user = User(
        first_name="Bob",
        last_name="Plain",
        email=f"bob_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("password123"),
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    token = create_access_token(user_id=user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    # Attempt switch to ADMIN -> 403 Forbidden
    res_admin = client.post("/api/v1/auth/switch-role", json={"role": "ADMIN"}, headers=headers)
    assert res_admin.status_code == 403
    msg = res_admin.json().get("message") or res_admin.json().get("detail", "")
    assert "not authorized" in msg.lower()

    # Attempt switch to DRIVER without profile -> 403 Forbidden
    res_driver = client.post("/api/v1/auth/switch-role", json={"role": "DRIVER"}, headers=headers)
    assert res_driver.status_code == 403

    # Attempt switch to OWNER without car -> 403 Forbidden
    res_owner = client.post("/api/v1/auth/switch-role", json={"role": "OWNER"}, headers=headers)
    assert res_owner.status_code == 403


def test_driver_can_switch_to_customer_and_back_to_driver(client: TestClient, db_session: Session):
    user = User(
        first_name="Charlie",
        last_name="Driver",
        email=f"charlie_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("password123"),
        role="DRIVER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = DriverProfile(
        user_id=user.id,
        license_number=f"DL-CH-{uuid.uuid4().hex[:6].upper()}",
        license_expiry_date=date(2030, 1, 1),
        experience_years=5,
        is_available=True,
        is_verified=True,
    )
    db_session.add(profile)
    db_session.flush()

    token = create_access_token(user_id=user.id, role="DRIVER")
    headers = {"Authorization": f"Bearer {token}"}

    # Switch from DRIVER to CUSTOMER
    res_cust = client.post("/api/v1/auth/switch-role", json={"role": "CUSTOMER"}, headers=headers)
    assert res_cust.status_code == 200
    cust_token = res_cust.json()["access_token"]
    assert res_cust.json()["user"]["role"] == "CUSTOMER"
    assert "DRIVER" in res_cust.json()["user"]["allowed_roles"]
    assert "CUSTOMER" in res_cust.json()["user"]["allowed_roles"]

    # Switch back from CUSTOMER to DRIVER using newly issued token
    cust_headers = {"Authorization": f"Bearer {cust_token}"}
    res_driver = client.post("/api/v1/auth/switch-role", json={"role": "DRIVER"}, headers=cust_headers)
    assert res_driver.status_code == 200
    assert res_driver.json()["user"]["role"] == "DRIVER"


def test_admin_can_switch_to_any_role(client: TestClient, db_session: Session):
    admin = User(
        first_name="Root",
        last_name="Admin",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("password123"),
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()

    token = create_access_token(user_id=admin.id, role="ADMIN")
    headers = {"Authorization": f"Bearer {token}"}

    for target_role in ["CUSTOMER", "OWNER", "DRIVER", "ADMIN"]:
        res = client.post("/api/v1/auth/switch-role", json={"role": target_role}, headers=headers)
        assert res.status_code == 200, f"Admin should be able to switch to {target_role}"
        assert res.json()["user"]["role"] == target_role
