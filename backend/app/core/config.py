from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

FALLBACK_DEVELOPMENT_JWT_SECRETS = frozenset({
    "gocars-secret-key-change-in-production",
    "dev-insecure-secret-key-change-in-production",
    "your-jwt-secret-key-change-in-production",
    "secret",
    "changeme",
})

PLACEHOLDER_PAYMENT_SECRETS = frozenset({
    "rzp_test_placeholder_id",
    "rzp_test_placeholder_secret",
    "rzp_test_placeholder_webhook_secret",
    "rzp_test_mock_id",
    "rzp_test_mock_secret",
    "rzp_test_webhook_secret",
})

VALID_PAYMENT_PROVIDERS = frozenset({"MOCK", "RAZORPAY"})
VALID_BANKING_MODES = frozenset({"MOCK", "RAZORPAYX", "BANK_API"})
VALID_NOTIFICATION_MODES = frozenset({"MOCK", "SMTP", "HTTPS", "RESEND", "BREVO", "SES", "TWILIO", "LIVE"})
VALID_STORAGE_PROVIDERS = frozenset({"LOCAL", "S3", "GCS"})
VALID_LOG_FORMATS = frozenset({"json", "text"})
DEV_EMAIL_OUTBOX_ALLOWED_ENVIRONMENTS = frozenset({"development", "testing", "test"})


class Settings(BaseSettings):
    database_url: str
    jwt_secret_key: str = "gocars-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60
    payment_pending_timeout_minutes: int = 15
    environment: str = "development"
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
    ]
    cors_origin_regex: str | None = None

    # Payment Gateway Configuration (MOCK by default; zero external credentials required locally)
    payment_gateway_provider: str = "MOCK"
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None
    razorpay_webhook_secret: str | None = None

    # Banking / Payout Disbursement Provider Configuration (MOCK by default)
    banking_provider_mode: str = "MOCK"
    banking_api_key: str | None = None
    banking_api_secret: str | None = None
    banking_webhook_secret: str | None = None

    # Notification Provider Configuration (strictly mock by default; no live SMS/email calls unless authorized)
    notification_provider_mode: str = "MOCK"
    notification_live_delivery_enabled: bool = False
    notification_sender_email: str = "noreply@gocars.local"
    notification_sender_sms_id: str = "GOCARS"
    notification_smtp_host: str | None = None
    notification_sms_api_key: str | None = None

    # Configurable SMTP & Auth Email/OTP Settings (secrets injected via environment variables only)
    smtp_host: str | None = None
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_sender_email: str | None = None
    smtp_use_tls: bool = False
    smtp_use_ssl: bool = False
    smtp_timeout_seconds: int = 10
    resend_api_key: str | None = None
    brevo_api_key: str | None = None
    email_webhook_url: str | None = None
    email_webhook_secret: str | None = None
    email_http_timeout_seconds: int = 15
    frontend_base_url: str = "http://localhost:5173"
    otp_expiry_minutes: int = 10
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 30
    email_verification_expiry_hours: int = 24
    password_reset_expiry_minutes: int = 30

    # Document & Media Storage Configuration (LOCAL by default)
    document_storage_provider: str = "LOCAL"
    document_storage_dir: str = "storage/documents"
    document_storage_bucket: str | None = None

    # Security, Rate Limiting & Policy Configuration
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_max_requests: int = 20
    auth_rate_limit_window_seconds: int = 60
    auth_rate_limit_trust_proxy: bool = False
    auth_rate_limit_trusted_proxies: list[str] = ["127.0.0.1", "::1"]
    auth_rate_limit_max_buckets: int = 10000
    enforce_customer_verification: bool = False

    # Logging Configuration
    log_level: str = "INFO"
    log_format: str = "json"

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        extra="ignore",
    )

    @model_validator(mode="after")
    def validate_production_configuration(self) -> "Settings":
        # Normalize Render/Heroku-style postgres:// URLs to SQLAlchemy 2.0 postgresql://
        if self.database_url.startswith("postgres://"):
            self.database_url = "postgresql://" + self.database_url[len("postgres://"):]

        # Universal enum sanity checks
        provider = self.payment_gateway_provider.upper()
        if provider not in VALID_PAYMENT_PROVIDERS:
            raise ValueError(
                f"Invalid PAYMENT_GATEWAY_PROVIDER '{self.payment_gateway_provider}'. "
                f"Must be one of: {sorted(VALID_PAYMENT_PROVIDERS)}."
            )

        banking_mode = self.banking_provider_mode.upper()
        if banking_mode not in VALID_BANKING_MODES:
            raise ValueError(
                f"Invalid BANKING_PROVIDER_MODE '{self.banking_provider_mode}'. "
                f"Must be one of: {sorted(VALID_BANKING_MODES)}."
            )

        notif_mode = self.notification_provider_mode.upper()
        if notif_mode not in VALID_NOTIFICATION_MODES:
            raise ValueError(
                f"Invalid NOTIFICATION_PROVIDER_MODE '{self.notification_provider_mode}'. "
                f"Must be one of: {sorted(VALID_NOTIFICATION_MODES)}."
            )

        if self.notification_live_delivery_enabled and notif_mode == "MOCK":
            raise ValueError(
                "NOTIFICATION_LIVE_DELIVERY_ENABLED cannot be true while NOTIFICATION_PROVIDER_MODE is MOCK."
            )

        storage_provider = self.document_storage_provider.upper()
        if storage_provider not in VALID_STORAGE_PROVIDERS:
            raise ValueError(
                f"Invalid DOCUMENT_STORAGE_PROVIDER '{self.document_storage_provider}'. "
                f"Must be one of: {sorted(VALID_STORAGE_PROVIDERS)}."
            )
        if storage_provider in {"S3", "GCS"} and (
            not self.document_storage_bucket or not self.document_storage_bucket.strip()
        ):
            raise ValueError(
                f"DOCUMENT_STORAGE_BUCKET must be set when DOCUMENT_STORAGE_PROVIDER is {storage_provider}."
            )

        if self.log_format.lower() not in VALID_LOG_FORMATS:
            raise ValueError(
                f"Invalid LOG_FORMAT '{self.log_format}'. Must be one of: {sorted(VALID_LOG_FORMATS)}."
            )

        env = self.environment.lower()
        if env == "production":
            # 1. JWT secret validation
            if not self.jwt_secret_key or not self.jwt_secret_key.strip():
                raise ValueError("In production, JWT_SECRET_KEY must be set and cannot be empty.")
            if self.jwt_secret_key.strip() in FALLBACK_DEVELOPMENT_JWT_SECRETS:
                raise ValueError("In production, JWT_SECRET_KEY cannot use the default development fallback secret.")
            if len(self.jwt_secret_key.strip()) < 32:
                raise ValueError("In production, JWT_SECRET_KEY must be at least 32 characters long.")

            # 2. Payment gateway validation (Razorpay requires real credentials in production)
            if provider == "RAZORPAY":
                if not self.razorpay_key_id or not self.razorpay_key_id.strip():
                    raise ValueError("In production with RAZORPAY provider, RAZORPAY_KEY_ID must be set.")
                if self.razorpay_key_id.strip() in PLACEHOLDER_PAYMENT_SECRETS:
                    raise ValueError("In production, RAZORPAY_KEY_ID cannot use placeholder credentials.")
                if not self.razorpay_key_secret or not self.razorpay_key_secret.strip():
                    raise ValueError("In production with RAZORPAY provider, RAZORPAY_KEY_SECRET must be set.")
                if self.razorpay_key_secret.strip() in PLACEHOLDER_PAYMENT_SECRETS:
                    raise ValueError("In production, RAZORPAY_KEY_SECRET cannot use placeholder credentials.")
                if not self.razorpay_webhook_secret or not self.razorpay_webhook_secret.strip():
                    raise ValueError("In production with RAZORPAY provider, RAZORPAY_WEBHOOK_SECRET must be set.")
                if self.razorpay_webhook_secret.strip() in PLACEHOLDER_PAYMENT_SECRETS:
                    raise ValueError("In production, RAZORPAY_WEBHOOK_SECRET cannot use placeholder credentials.")

            # 3. Banking disbursement provider validation
            if banking_mode != "MOCK":
                if not self.banking_api_key or not self.banking_api_key.strip():
                    raise ValueError(f"In production with {banking_mode}, BANKING_API_KEY must be set.")
                if not self.banking_api_secret or not self.banking_api_secret.strip():
                    raise ValueError(f"In production with {banking_mode}, BANKING_API_SECRET must be set.")
                if not self.banking_webhook_secret or not self.banking_webhook_secret.strip():
                    raise ValueError(f"In production with {banking_mode}, BANKING_WEBHOOK_SECRET must be set.")

            # 4. CORS validation
            if not self.cors_origins:
                raise ValueError("In production, CORS_ORIGINS cannot be empty. Explicit trusted domains are required.")
            if "*" in self.cors_origins:
                raise ValueError("In production, CORS origins cannot contain wildcard '*'. Explicit trusted domains are required.")

        return self

    def is_dev_email_outbox_enabled(self) -> bool:
        """Allow development email outbox only in explicit local/testing environments."""
        return (self.environment or "").strip().lower() in DEV_EMAIL_OUTBOX_ALLOWED_ENVIRONMENTS

    def get_production_readiness_warnings(self) -> list[str]:
        """Return non-production configuration warnings for operator visibility without leaking secrets."""
        warnings: list[str] = []
        if self.payment_gateway_provider.upper() == "MOCK":
            warnings.append("PAYMENT_GATEWAY_PROVIDER is set to MOCK (non-production demonstration mode).")
        if self.banking_provider_mode.upper() == "MOCK":
            warnings.append("BANKING_PROVIDER_MODE is set to MOCK (simulated payout disbursements).")
        if self.notification_provider_mode.upper() == "MOCK" or not self.notification_live_delivery_enabled:
            warnings.append("Notification delivery is running in MOCK/non-live mode.")
        if self.document_storage_provider.upper() == "LOCAL":
            warnings.append("DOCUMENT_STORAGE_PROVIDER is set to LOCAL filesystem (use S3/GCS for multi-node production).")
        if any("localhost" in origin or "127.0.0.1" in origin for origin in self.cors_origins):
            warnings.append("CORS_ORIGINS includes localhost/loopback addresses.")
        return warnings


settings = Settings()
