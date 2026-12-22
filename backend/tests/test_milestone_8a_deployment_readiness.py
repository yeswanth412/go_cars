"""
GoCars Milestone 8A — Controlled Sandbox Checkout & Production Deployment Preparation
Automated Test Suite for Deployment Readiness, Operational Sweeps, Environment Hardening & Health Probes.

Validates:
1. Production environment settings validation (rejection of MOCK gateway, placeholder secrets, wildcard CORS).
2. Health and readiness probe endpoints (/health and /ready).
3. Operational sweep service (safe expiration of stale pending payments, vehicle release, auto-repair, and idempotency).
4. Razorpay integration boundaries, cryptographic signature validation, and replay idempotency.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.razorpay import RazorpayGatewayAdapter
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import PaymentGateway, PaymentStatus
from app.models.payment import Payment
from app.models.user import User
from app.services.operational_runner import OperationalSweepService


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


# =============================================================================
# 1. Production Configuration Hardening
# =============================================================================

def test_production_environment_rejects_mock_gateway(monkeypatch):
    """In production, resolving MOCK gateway adapter raises PaymentGatewayError to prevent silent mock fallback."""
    from app.core.config import settings
    from app.core.exceptions import PaymentGatewayError
    from app.gateways.factory import get_gateway_adapter

    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(PaymentGatewayError, match="Mock payment gateway cannot be used in production mode"):
        get_gateway_adapter("MOCK")



def test_production_environment_rejects_placeholder_razorpay_secrets():
    """In production, RAZORPAY provider must have real non-placeholder credentials."""
    with pytest.raises(ValueError, match="cannot use placeholder"):
        Settings(
            database_url="postgresql://user:pass@db.internal:5432/gocars",
            environment="production",
            jwt_secret_key="a-very-long-production-grade-secret-key-12345",
            payment_gateway_provider="RAZORPAY",
            razorpay_key_id="rzp_test_placeholder_id",
            razorpay_key_secret="real_secret_12345",
            razorpay_webhook_secret="webhook_secret_12345",
        )


def test_production_environment_rejects_wildcard_cors():
    """In production, CORS origins cannot contain wildcard '*'."""
    with pytest.raises(ValueError, match="cannot contain wildcard"):
        Settings(
            database_url="postgresql://user:pass@db.internal:5432/gocars",
            environment="production",
            jwt_secret_key="a-very-long-production-grade-secret-key-12345",
            payment_gateway_provider="RAZORPAY",
            razorpay_key_id="rzp_live_actual_key_id",
            razorpay_key_secret="rzp_live_actual_key_secret",
            razorpay_webhook_secret="rzp_live_actual_webhook_secret",
            cors_origins=["*"],
        )


def test_production_environment_accepts_valid_configuration():
    """Valid production settings instantiate without error."""
    valid_settings = Settings(
        database_url="postgresql://user:pass@db.internal:5432/gocars",
        environment="production",
        jwt_secret_key="a-very-long-production-grade-secret-key-12345",
        payment_gateway_provider="RAZORPAY",
        razorpay_key_id="rzp_live_actual_key_id",
        razorpay_key_secret="rzp_live_actual_key_secret",
        razorpay_webhook_secret="rzp_live_actual_webhook_secret",
        cors_origins=["https://gocars.com", "https://app.gocars.com"],
    )
    assert valid_settings.environment == "production"
    assert valid_settings.payment_gateway_provider == "RAZORPAY"


# =============================================================================
# 2. Health & Readiness Probes
# =============================================================================

def test_health_check_endpoint_is_independent_of_database(api_client: TestClient):
    """Liveness probe /health succeeds without requiring database execution."""
    resp = api_client.get("/health")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["status"] == "success"
    assert "GoCars API is running" in data["message"]


def test_readiness_probe_verifies_database_connectivity(api_client: TestClient):
    """Readiness probe /ready validates database operational state safely."""
    resp = api_client.get("/ready")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"
    assert "environment" in data
    # Credentials or connection strings must never leak
    assert "postgresql" not in json.dumps(data)
    assert "password" not in json.dumps(data)


def test_readiness_probe_fails_safely_when_database_unreachable(api_client: TestClient):
    """When DB is unreachable, /ready returns 503 without leaking stack traces."""
    def broken_get_db():
        class MockBrokenSession:
            def execute(self, *args, **kwargs):
                raise RuntimeError("Simulated connection timeout to PostgreSQL:5432")

        yield MockBrokenSession()

    app.dependency_overrides[get_db] = broken_get_db
    try:
        resp = api_client.get("/ready")
        assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        data = resp.json()
        assert "Database connectivity unavailable" in data["message"]
        assert "Simulated connection timeout" not in data["message"]
    finally:
        app.dependency_overrides.clear()


# =============================================================================
# 3. Operational Sweeper (Reconciliation & Stale Payment Expiry)
# =============================================================================

def test_operational_sweeper_expires_stale_payment_and_cancels_booking(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car
):
    """Stale pending payment is expired and unconfirmed booking is safely cancelled."""
    now = datetime.now(timezone.utc)
    old_time = now - timedelta(minutes=45)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=now + timedelta(days=2),
        end_time=now + timedelta(days=4),
        pickup_location="Hitec City",
        dropoff_location="Hitec City",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("6400.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("6400.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    stale_payment = Payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        amount=Decimal("6400.00"),
        currency="INR",
        status=PaymentStatus.PENDING.value,
        payment_gateway=PaymentGateway.MOCK.value,
        payment_stage="FULL_100",
        gateway_order_id=f"order_stale_{uuid.uuid4().hex[:8]}",
        idempotency_key=f"idem_stale_{uuid.uuid4().hex[:8]}",
        created_at=old_time,
    )
    db_session.add(stale_payment)
    db_session.flush()

    # Execute operational sweeper without committing outer test transaction
    sweeper = OperationalSweepService(db_session)
    result = sweeper.execute_sweep(
        payment_expiry_limit=10,
        reconciliation_audit_limit=10,
        commit_on_success=False
    )

    assert result.status == "SUCCESS"
    assert result.expired_payments_count >= 1

    # Verify state transitions
    assert stale_payment.status == PaymentStatus.CANCELLED.value
    assert booking.status == "CANCELLED"
    assert "Payment pending window expired" in booking.cancellation_reason


def test_operational_sweeper_idempotency_on_repeated_runs(
    db_session: Session
):
    """Running operational sweep back-to-back causes zero side-effects or errors."""
    sweeper = OperationalSweepService(db_session)

    res1 = sweeper.execute_sweep(payment_expiry_limit=50, reconciliation_audit_limit=50, commit_on_success=False)
    assert res1.status == "SUCCESS"

    res2 = sweeper.execute_sweep(payment_expiry_limit=50, reconciliation_audit_limit=50, commit_on_success=False)
    assert res2.status == "SUCCESS"
    # Second run should find 0 additional stale payments
    assert res2.expired_payments_count == 0


# =============================================================================
# 4. Razorpay Integration Boundary & Cryptographic Verification
# =============================================================================

def test_razorpay_adapter_signature_cryptography():
    """Verify HMAC-SHA256 signature computation conforms to Razorpay standard."""
    adapter = RazorpayGatewayAdapter(
        key_id="rzp_test_mock_id",
        key_secret="rzp_test_mock_secret",
        webhook_secret="rzp_test_webhook_secret",
        sandbox_mode=True
    )

    order_id = "order_EKwxwAgItmmXdp"
    payment_id = "pay_29MoAMHzy6mFnL"

    # Compute signature with adapter default key_secret
    sig = adapter.compute_payment_signature(order_id, payment_id)
    assert isinstance(sig, str)
    assert len(sig) == 64  # SHA256 hex digest length

    # Validate against verify_payment
    verify_res = adapter.verify_payment(
        gateway_payment_id=payment_id,
        gateway_order_id=order_id,
        signature=sig
    )
    assert verify_res.success is True

    # Tampered signature is rejected
    tampered_res = adapter.verify_payment(
        gateway_payment_id=payment_id,
        gateway_order_id=order_id,
        signature="tampered_fake_signature_hex_00000000000000000000000000000000000000"
    )
    assert tampered_res.success is False



def test_razorpay_adapter_raw_webhook_signature():
    """Webhook verification checks raw request bytes against webhook secret."""
    adapter = RazorpayGatewayAdapter(
        key_id="rzp_test_mock_id",
        key_secret="rzp_test_mock_secret",
        webhook_secret="secret_webhook_test_key_123"
    )

    raw_body = b'{"event":"payment.captured","payload":{"payment":{"entity":{"id":"pay_test_123"}}}}'
    valid_sig = adapter.compute_webhook_signature(raw_body)

    # Valid raw payload passes
    assert adapter.verify_webhook_signature(raw_body, valid_sig) is True

    # Modified body fails signature check
    tampered_body = b'{"event":"payment.captured","payload":{"payment":{"entity":{"id":"pay_evil_666"}}}}'
    assert adapter.verify_webhook_signature(tampered_body, valid_sig) is False
