"""
Structured logging configuration with automatic sensitive-data masking.

Masks secrets, credentials, JWT tokens, database URLs, bank account numbers,
and PAN identifiers before log records are formatted or emitted.
"""

from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any

from app.core.config import settings

# Compiled redaction rules applied to all log text
_REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Bearer tokens & raw JWTs (header.payload.signature)
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+", re.IGNORECASE), r"\1[REDACTED_JWT]"),
    (re.compile(r"\beyJ[A-Za-z0-9\-_]+\.eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\b"), "[REDACTED_JWT]"),
    # Database connection URLs containing credentials
    (re.compile(r"(postgresql(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)"), r"\1[REDACTED_DB_PASS]\3"),
    # Key=value or JSON-style secrets (password, secret, api_key, webhook_secret, token, bank_account, account_number)
    (
        re.compile(
            r"""(["']?(?:password|passwd|pwd|jwt_secret_key|secret|api_key|api_secret|webhook_secret|razorpay_key_secret|bank_account_number|account_number|access_token|refresh_token)["']?\s*[:=]\s*["']?)([^"',\s}\]]+)""",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # Indian PAN format (5 uppercase letters + 4 digits + 1 uppercase letter)
    (re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"), "[REDACTED_PAN]"),
]


def mask_sensitive_text(text: str) -> str:
    """Redact credentials, tokens, bank accounts, and PAN numbers from arbitrary log text."""
    masked = text
    for pattern, replacement in _REDACTION_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


class SensitiveDataMaskingFilter(logging.Filter):
    """Logging filter that scrubs sensitive data from record messages and arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = mask_sensitive_text(rendered)
            record.args = ()
        except Exception:
            if isinstance(record.msg, str):
                record.msg = mask_sensitive_text(record.msg)
        return True


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter with ISO-8601 UTC timestamps and masked messages."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": mask_sensitive_text(record.getMessage()),
            "environment": settings.environment,
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        for extra_key in ("method", "path", "status_code", "latency_ms", "client_ip"):
            val = getattr(record, extra_key, None)
            if val is not None:
                payload[extra_key] = val
        if record.exc_info:
            payload["exception"] = mask_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


_CONFIGURED = False


def configure_logging() -> None:
    """Configure GoCars application loggers idempotently with masking and structured output."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    app_logger = logging.getLogger("gocars")
    app_logger.setLevel(level)

    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(level)
        handler.addFilter(SensitiveDataMaskingFilter())
        if settings.log_format.lower() == "json":
            handler.setFormatter(JsonLogFormatter())
        else:
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
            )
        app_logger.addHandler(handler)

    _CONFIGURED = True
