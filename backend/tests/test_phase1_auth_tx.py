from datetime import timedelta
from decimal import Decimal
import uuid
from fastapi import APIRouter, Depends, status
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.exceptions import PaymentValidationError
from app.db.database import get_db
from app.dependencies.auth import (
    RequireRole,
    create_access_token,
    get_current_user,
    require_booking_customer,
    require_booking_driver,
    require_booking_owner,
)
from app.dependencies.transaction import IdempotentTransactionManager, get_db_transaction
from app.main import app
from app.models.idempotency import IdempotencyRecord
from app.models.user import User

# Temporary test router to exercise authentication, RBAC, and transaction dependencies
test_router = APIRouter(prefix="/test-api", tags=["test"])


@test_router.get("/me")
def endpoint_me(user: User = Depends(get_current_user)):
    return {
        "user_id": user.id,
        "email": user.email,
        "role": getattr(user, "current_role", "CUSTOMER")
    }


@test_router.get("/admin-only")
def endpoint_admin(user: User = Depends(RequireRole(["ADMIN"]))):
    return {"message": "admin_granted"}


@test_router.get("/driver-only")
def endpoint_driver(user: User = Depends(RequireRole(["DRIVER"]))):
    return {"message": "driver_granted"}


@test_router.post("/tx-success")
def endpoint_tx_success(
    email: str,
    db: Session = Depends(get_db_transaction)
):
    u = User(
        first_name="Tx",
        last_name="Success",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pwd",
        is_active=True
    )
    db.add(u)
    return {"status": "ok"}


@test_router.post("/tx-failure")
def endpoint_tx_failure(
    email: str,
    db: Session = Depends(get_db_transaction)
):
    u = User(
        first_name="Tx",
        last_name="Fail",
        email=email,
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pwd",
        is_active=True
    )
    db.add(u)
    db.flush()
    raise PaymentValidationError("Simulated business validation failure during request")


@test_router.post("/tx-integrity-error")
def endpoint_tx_integrity(db: Session = Depends(get_db_transaction)):
    db.execute(text("INSERT INTO users (id, email) VALUES (NULL, NULL)"))
    return {"status": "unreachable"}


@test_router.post("/tx-unexpected-error")
def endpoint_tx_unexpected():
    raise RuntimeError("Simulated unexpected crash")


app.include_router(test_router)


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the test session with clean override teardown."""
    def override_get_db():
        yield db_session

    def override_get_db_transaction():
        # Inside test transaction fixture:
        # yield the session, commit/flush within savepoint, rollback on error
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


# -----------------------------------------------------------------------------
# Authentication & RBAC Tests
# -----------------------------------------------------------------------------
def test_auth_valid_jwt(client, customer_user):
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.get("/test-api/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert data["user_id"] == customer_user.id
    assert data["email"] == customer_user.email
    assert data["role"] == "CUSTOMER"


def test_auth_missing_token(client):
    res = client.get("/test-api/me")
    assert res.status_code == 401
    data = res.json()
    assert data["success"] is False
    assert data["error_code"] == "UNAUTHORIZED"


def test_auth_invalid_token(client):
    res = client.get("/test-api/me", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert res.status_code == 401
    data = res.json()
    assert data["success"] is False
    assert "Invalid authentication token" in data["message"]


def test_auth_expired_token(client, customer_user):
    token = create_access_token(
        user_id=customer_user.id,
        role="CUSTOMER",
        expires_delta=timedelta(seconds=-10)  # Already expired
    )
    res = client.get("/test-api/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401
    data = res.json()
    assert "Token has expired" in data["message"]


def test_auth_inactive_user(client, db_session: Session):
    inactive = User(
        first_name="Inactive",
        last_name="User",
        email=f"inactive_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pwd",
        is_active=False
    )
    db_session.add(inactive)
    db_session.flush()

    token = create_access_token(user_id=inactive.id, role="CUSTOMER")
    res = client.get("/test-api/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 403
    data = res.json()
    assert data["error_code"] == "FORBIDDEN"
    assert "Inactive user account" in data["message"]


def test_auth_role_authorized(client, db_session: Session):
    admin_user = User(
        first_name="Admin",
        last_name="Tester",
        email=f"admin_tx_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pwd",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()
    admin_token = create_access_token(user_id=admin_user.id, role="ADMIN")
    res = client.get("/test-api/admin-only", headers={"Authorization": f"Bearer {admin_token}"})
    assert res.status_code == 200
    assert res.json()["message"] == "admin_granted"


def test_auth_role_forbidden(client, customer_user):
    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    res = client.get("/test-api/admin-only", headers={"Authorization": f"Bearer {cust_token}"})
    assert res.status_code == 403
    data = res.json()
    assert data["error_code"] == "FORBIDDEN"
    assert "Access forbidden" in data["message"]


def test_auth_no_insecure_backdoor_headers(client, customer_user):
    """Verify that no X-User-Id or mock header can bypass Bearer JWT validation in production code."""
    res = client.get("/test-api/me", headers={"X-User-Id": str(customer_user.id)})
    assert res.status_code == 401  # Must reject without Bearer token!


# -----------------------------------------------------------------------------
# Transaction Infrastructure Tests
# -----------------------------------------------------------------------------
def test_transaction_commits_on_success(client, db_session: Session):
    probe_email = f"commit_test_{uuid.uuid4().hex[:8]}@example.com"
    res = client.post("/test-api/tx-success", params={"email": probe_email})
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    # Verify committed in DB
    u = db_session.query(User).filter_by(email=probe_email).first()
    assert u is not None


def test_transaction_rolls_back_on_business_exception(client, db_session: Session):
    probe_email = f"rollback_test_{uuid.uuid4().hex[:8]}@example.com"
    res = client.post("/test-api/tx-failure", params={"email": probe_email})
    assert res.status_code == 400
    data = res.json()
    assert data["success"] is False
    assert data["error_code"] == "PAYMENT_VALIDATION_ERROR"
    assert "Simulated business validation failure" in data["message"]

    # Verify mutation was rolled back
    u = db_session.query(User).filter_by(email=probe_email).first()
    assert u is None, "Mutation must be rolled back on exception!"


def test_transaction_rolls_back_on_integrity_error(client, db_session: Session):
    res = client.post("/test-api/tx-integrity-error")
    assert res.status_code == 409
    data = res.json()
    assert data["success"] is False
    assert data["error_code"] == "DATA_INTEGRITY_CONFLICT"
    # Ensure no internal SQL leaks in response
    assert "INSERT INTO" not in data["message"]
    assert "users" not in data["message"]


def test_transaction_unexpected_exception_sanitized(client):
    res = client.post("/test-api/tx-unexpected-error")
    assert res.status_code == 500
    data = res.json()
    assert data["success"] is False
    assert data["error_code"] == "INTERNAL_SERVER_ERROR"
    assert "RuntimeError" not in data["message"]
    assert "Simulated unexpected crash" not in data["message"]
    assert "request_id" in data


# -----------------------------------------------------------------------------
# Idempotency Transaction Manager & Crash-Window Tests
# -----------------------------------------------------------------------------
def test_idempotent_transaction_manager_durable_failed(db_session: Session, customer_user):
    """
    Verify that when an operation fails:
    1. Business mutations are discarded (rolled back by savepoint).
    2. The FAILED idempotency status is durably committed so subsequent retries are tracked.
    """
    key = f"mgr_fail_{uuid.uuid4().hex}"
    endpoint = "/api/v1/payments/test"
    payload = {"test": "data"}

    manager = IdempotentTransactionManager(
        db=db_session,
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        payload=payload
    )

    probe_email = f"mgr_partial_{uuid.uuid4().hex[:8]}@example.com"

    def failing_op():
        # Mutate business state
        u = User(
            first_name="Partial",
            last_name="Mut",
            email=probe_email,
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pwd",
            is_active=True
        )
        db_session.add(u)
        db_session.flush()
        raise PaymentValidationError("Business rule failure inside operation")

    with pytest.raises(PaymentValidationError):
        manager.execute(failing_op)

    # 1. Assert business mutation was rolled back
    user_in_db = db_session.query(User).filter_by(email=probe_email).first()
    assert user_in_db is None, "Business mutation should have been rolled back!"

    # 2. Assert idempotency record is durably FAILED
    record = db_session.query(IdempotencyRecord).filter_by(user_id=customer_user.id, key=key).one()
    assert record.status == "FAILED"
    assert record.response_code == 500


def test_idempotency_started_crash_window_safety(db_session: Session, customer_user):
    """
    Verify crash-window behavior:
    If a record remains in STARTED (e.g. from an in-flight request or unrecovered crash),
    the system safely raises IdempotencyInProgressError (409) rather than blindly
    re-executing or inventing an arbitrary timeout.
    """
    from app.core.exceptions import IdempotencyInProgressError
    from app.services.idempotency_service import IdempotencyService

    service = IdempotencyService(db_session)
    key = f"crash_started_{uuid.uuid4().hex}"
    endpoint = "/api/v1/payments/test"
    payload = {"booking_id": "b1"}

    # Simulate a record stranded in STARTED state
    req_hash = service.compute_request_hash(payload)
    stranded = IdempotencyRecord(
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        request_hash=req_hash,
        status="STARTED"
    )
    db_session.add(stranded)
    db_session.flush()

    execution_count = 0

    def op():
        nonlocal execution_count
        execution_count += 1
        return 200, {"success": True}

    # Second incoming request must NOT execute operation; must raise IdempotencyInProgressError
    with pytest.raises(IdempotencyInProgressError):
        service.execute(
            user_id=customer_user.id,
            key=key,
            endpoint=endpoint,
            request_data=payload,
            operation=op
        )

    assert execution_count == 0, "Operation must NOT be re-executed when record is in STARTED state!"
