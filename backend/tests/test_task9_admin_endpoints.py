"""
Task 9 — Backend Admin Visibility & Operations Endpoints RBAC + Functional Tests.
Verifies strict ADMIN authorization (non-admin -> 403) and structured DB-backed responses for:
- GET /api/v1/admin/bookings
- GET /api/v1/admin/payments
- GET /api/v1/admin/refunds
- GET /api/v1/admin/customers/directory
- POST /api/v1/admin/operations/sweep
"""

import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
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
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def _make_admin(db_session: Session) -> User:
    uid = uuid.uuid4().hex[:8]
    admin = User(
        first_name="Ops",
        last_name="Admin",
        email=f"ops_admin_{uid}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def test_admin_visibility_endpoints_enforce_strict_rbac(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
    owner_user: User,
):
    """Non-admin users (CUSTOMER, OWNER) receive 403 Forbidden on all new admin endpoints."""
    cust_headers = {"Authorization": f"Bearer {create_access_token(customer_user.id, 'CUSTOMER')}"}
    owner_headers = {"Authorization": f"Bearer {create_access_token(owner_user.id, 'OWNER')}"}

    for headers in (cust_headers, owner_headers):
        assert api_client.get("/api/v1/admin/bookings", headers=headers).status_code == status.HTTP_403_FORBIDDEN
        assert api_client.get("/api/v1/admin/payments", headers=headers).status_code == status.HTTP_403_FORBIDDEN
        assert api_client.get("/api/v1/admin/refunds", headers=headers).status_code == status.HTTP_403_FORBIDDEN
        assert api_client.get("/api/v1/admin/customers/directory", headers=headers).status_code == status.HTTP_403_FORBIDDEN
        assert api_client.post("/api/v1/admin/operations/sweep", headers=headers).status_code == status.HTTP_403_FORBIDDEN


def test_admin_visibility_and_sweep_endpoints_return_structured_data(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
):
    """Authorized ADMIN can query bookings, payments, refunds, customer directory, and run operational sweep."""
    admin = _make_admin(db_session)
    headers = {"Authorization": f"Bearer {create_access_token(admin.id, 'ADMIN')}"}

    r_bookings = api_client.get("/api/v1/admin/bookings", headers=headers)
    assert r_bookings.status_code == status.HTTP_200_OK
    assert "items" in r_bookings.json() and "total" in r_bookings.json()

    r_payments = api_client.get("/api/v1/admin/payments", headers=headers)
    assert r_payments.status_code == status.HTTP_200_OK
    assert "items" in r_payments.json() and "total" in r_payments.json()

    r_refunds = api_client.get("/api/v1/admin/refunds", headers=headers)
    assert r_refunds.status_code == status.HTTP_200_OK
    assert "items" in r_refunds.json() and "total" in r_refunds.json()

    r_dir = api_client.get("/api/v1/admin/customers/directory", headers=headers)
    assert r_dir.status_code == status.HTTP_200_OK
    dir_data = r_dir.json()
    assert dir_data["total"] >= 1
    assert any(item["id"] == customer_user.id for item in dir_data["items"])

    r_sweep = api_client.post("/api/v1/admin/operations/sweep", headers=headers)
    assert r_sweep.status_code == status.HTTP_200_OK
    assert r_sweep.json()["status"] == "SUCCESS"
