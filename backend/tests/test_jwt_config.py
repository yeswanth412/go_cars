import pytest
from pydantic import ValidationError

from app.core.config import Settings, FALLBACK_DEVELOPMENT_JWT_SECRETS


def test_development_starts_with_fallback_secret():
    """
    1. Development configuration can start with the development fallback secret.
    """
    cfg = Settings(
        database_url="postgresql://localhost:5432/gocars_test",
        environment="development",
        jwt_secret_key="gocars-secret-key-change-in-production",
    )
    assert cfg.environment == "development"
    assert cfg.jwt_secret_key == "gocars-secret-key-change-in-production"


def test_production_missing_secret_fails():
    """
    2. Production configuration + missing/empty secret must fail startup.
    """
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            database_url="postgresql://localhost:5432/gocars_prod",
            environment="production",
            jwt_secret_key="",
        )
    err_str = str(exc_info.value)
    assert "In production, JWT_SECRET_KEY must be set and cannot be empty." in err_str


def test_production_development_fallback_fails():
    """
    3. Production configuration + known development fallback secret must fail startup.
    Ensures secret value is not leaked into the error message.
    """
    for fallback in FALLBACK_DEVELOPMENT_JWT_SECRETS:
        with pytest.raises(ValidationError) as exc_info:
            Settings(
                database_url="postgresql://localhost:5432/gocars_prod",
                environment="production",
                jwt_secret_key=fallback,
            )
        err_str = str(exc_info.value)
        assert "In production, JWT_SECRET_KEY cannot use the default development fallback secret." in err_str
        if fallback != "secret":
            assert fallback not in err_str


def test_production_explicit_non_default_secret_succeeds():
    """
    4. Production configuration + explicitly configured non-default secret succeeds.
    """
    custom_secret = "c74f8829ab2e3498a9d0f114e9123847a98bcdef1234567890abcdef12345678"
    cfg = Settings(
        database_url="postgresql://localhost:5432/gocars_prod",
        environment="production",
        jwt_secret_key=custom_secret,
    )
    assert cfg.environment == "production"
    assert cfg.jwt_secret_key == custom_secret
