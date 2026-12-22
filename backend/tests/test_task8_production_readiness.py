"""
Task 8 — Production Readiness, Configuration Hardening, Security Headers,
Auth Rate Limiting, Sensitive Log Masking & Readiness Diagnostics Tests.
"""

import json
import logging
from pathlib import Path
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.core.logging_config import JsonLogFormatter, SensitiveDataMaskingFilter, mask_sensitive_text
from app.core.rate_limit import auth_rate_limiter
from app.db.database import get_db
from app.dependencies.transaction import get_db_transaction
from app.main import app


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
# 1. Production Configuration Validation
# =============================================================================

def test_production_rejects_short_jwt_secret():
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(
            database_url="postgresql://user:pass@db.internal:5432/gocars",
            environment="production",
            jwt_secret_key="too-short-secret-1234",
            cors_origins=["https://gocars.example.com"],
        )


def test_production_rejects_empty_cors_origins():
    with pytest.raises(ValidationError, match="CORS_ORIGINS cannot be empty"):
        Settings(
            database_url="postgresql://user:pass@db.internal:5432/gocars",
            environment="production",
            jwt_secret_key="a" * 48,
            cors_origins=[],
        )


def test_production_rejects_live_banking_without_credentials():
    with pytest.raises(ValidationError, match="BANKING_API_KEY must be set"):
        Settings(
            database_url="postgresql://user:pass@db.internal:5432/gocars",
            environment="production",
            jwt_secret_key="a" * 48,
            cors_origins=["https://gocars.example.com"],
            banking_provider_mode="RAZORPAYX",
        )


def test_rejects_live_notification_flag_while_mode_is_mock():
    with pytest.raises(ValidationError, match="NOTIFICATION_LIVE_DELIVERY_ENABLED cannot be true"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/gocars",
            environment="development",
            notification_provider_mode="MOCK",
            notification_live_delivery_enabled=True,
        )


def test_rejects_cloud_storage_without_bucket():
    with pytest.raises(ValidationError, match="DOCUMENT_STORAGE_BUCKET must be set"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/gocars",
            environment="development",
            document_storage_provider="S3",
            document_storage_bucket="",
        )


def test_production_readiness_warnings_flag_mock_and_local_defaults():
    cfg = Settings(
        database_url="postgresql://user:pass@localhost:5432/gocars",
        environment="development",
    )
    warnings = cfg.get_production_readiness_warnings()
    assert any("PAYMENT_GATEWAY_PROVIDER" in w for w in warnings)
    assert any("BANKING_PROVIDER_MODE" in w for w in warnings)
    assert any("DOCUMENT_STORAGE_PROVIDER" in w for w in warnings)


# =============================================================================
# 2. Structured Logging & Sensitive Data Masking
# =============================================================================

def test_mask_sensitive_text_redacts_secrets_tokens_dsn_and_pan():
    sample = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123 "
        "password=SuperSecret99 bank_account_number=987654321012 "
        "pan=ABCDE1234F dsn=postgresql://postgres:MySecretPass@localhost:5432/gocars"
    )
    masked = mask_sensitive_text(sample)
    assert "SuperSecret99" not in masked
    assert "signature123" not in masked
    assert "987654321012" not in masked
    assert "ABCDE1234F" not in masked
    assert "MySecretPass" not in masked
    assert "[REDACTED_JWT]" in masked
    assert "[REDACTED_DB_PASS]" in masked
    assert "[REDACTED_PAN]" in masked


def test_json_log_formatter_and_filter_produce_valid_masked_json():
    record = logging.LogRecord(
        name="gocars.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="Failed login with password=%s and token=Bearer eyJhbGciOiJIUzI1NiJ9.eyJ1IjoxfQ.sigxyz",
        args=("TopSecretPass!",),
        exc_info=None,
    )
    record.request_id = "req_test1234"
    flt = SensitiveDataMaskingFilter()
    assert flt.filter(record) is True

    formatted = JsonLogFormatter().format(record)
    parsed = json.loads(formatted)
    assert parsed["level"] == "WARNING"
    assert parsed["request_id"] == "req_test1234"
    assert "TopSecretPass!" not in parsed["message"]
    assert "sigxyz" not in parsed["message"]


# =============================================================================
# 3. Security Headers & Enhanced /ready Diagnostics
# =============================================================================

def test_security_headers_present_on_api_responses(api_client: TestClient):
    resp = api_client.get("/health")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "X-Request-ID" in resp.headers


def test_ready_endpoint_reports_safe_diagnostics_without_leaking_secrets(api_client: TestClient):
    resp = api_client.get("/ready")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"
    assert isinstance(data["db_latency_ms"], (int, float))
    assert data["alembic_revision"] == "g7b8c9d0e1f2"
    assert data["providers"]["payment"] in ("MOCK", "RAZORPAY")
    assert data["providers"]["banking"] == "MOCK"
    assert data["providers"]["notifications"] == "MOCK"
    assert data["providers"]["storage"] == "LOCAL"
    serialized = json.dumps(data)
    assert "postgresql://" not in serialized
    assert "password" not in serialized.lower()


# =============================================================================
# 4. Auth Endpoint Rate Limiting
# =============================================================================

def test_auth_login_rate_limiting_enforces_429_and_retry_after(
    api_client: TestClient,
    monkeypatch,
):
    auth_rate_limiter.reset()
    monkeypatch.setattr(settings, "auth_rate_limit_enabled", True)
    monkeypatch.setattr(settings, "auth_rate_limit_max_requests", 3)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60)

    headers = {
        "X-Test-Enforce-Rate-Limit": "1",
        "X-Forwarded-For": "203.0.113.55",
    }
    payload = {"email": "nonexistent_ratelimit@example.com", "password": "wrongpassword"}

    for _ in range(3):
        resp = api_client.post("/api/v1/auth/login", json=payload, headers=headers)
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp.headers.get("Cache-Control") == "no-store"

    # 4th request within window must be rejected with 429 and Retry-After
    blocked = api_client.post("/api/v1/auth/login", json=payload, headers=headers)
    assert blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert blocked.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert int(blocked.headers["Retry-After"]) >= 1
    auth_rate_limiter.reset()


# =============================================================================
# 5. Environment Examples & Docker Compose Integrity
# =============================================================================

def test_env_examples_and_docker_compose_contain_required_configuration():
    repo_root = Path(__file__).resolve().parents[2]
    backend_env_example = (repo_root / "backend" / ".env.example").read_text(encoding="utf-8")
    frontend_env_example = (repo_root / "frontend" / ".env.example").read_text(encoding="utf-8")
    compose_text = (repo_root / "docker-compose.yml").read_text(encoding="utf-8")

    # Backend env example includes all core and provider config keys
    for key in (
        "DATABASE_URL=",
        "JWT_SECRET_KEY=",
        "CORS_ORIGINS=",
        "PAYMENT_GATEWAY_PROVIDER=MOCK",
        "BANKING_PROVIDER_MODE=MOCK",
        "NOTIFICATION_PROVIDER_MODE=MOCK",
        "DOCUMENT_STORAGE_PROVIDER=LOCAL",
        "AUTH_RATE_LIMIT_ENABLED=",
        "LOG_FORMAT=",
    ):
        assert key in backend_env_example

    # Frontend env example contains only public VITE_* variables and zero secrets
    assert "VITE_API_BASE_URL=" in frontend_env_example
    for forbidden in ("JWT_SECRET_KEY=", "DATABASE_URL=", "RAZORPAY_KEY_SECRET=", "BANKING_API_SECRET="):
        assert forbidden not in frontend_env_example

    # Docker compose defines postgres, backend, frontend with healthchecks and persistent volumes
    assert "postgres:" in compose_text
    assert "pg_isready" in compose_text
    assert "postgres_data:" in compose_text
    assert "condition: service_healthy" in compose_text
