from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage
import logging
import smtplib
import uuid
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NotificationDeliveryResult:
    success: bool
    provider_name: str
    provider_message_id: str | None = None
    error: str | None = None


class EmailProviderAdapter(ABC):
    provider_name: str = "ABSTRACT_EMAIL"

    @abstractmethod
    def send_email(
        self,
        recipient: str,
        subject: str,
        body: str,
        html_body: str | None = None,
    ) -> NotificationDeliveryResult:
        """Deliver an email notification and return structured delivery status."""


class SMSProviderAdapter(ABC):
    provider_name: str = "ABSTRACT_SMS"

    @abstractmethod
    def send_sms(self, recipient: str, body: str) -> NotificationDeliveryResult:
        """Deliver an SMS notification and return structured delivery status."""


class MockEmailAdapter(EmailProviderAdapter):
    """
    Local development / test mock email adapter.
    Never performs external network calls.
    Deterministically simulates failure if recipient starts with 'fail_' or 'bounce_' (for retry testing).
    """

    provider_name: str = "MOCK_EMAIL"

    def send_email(
        self,
        recipient: str,
        subject: str,
        body: str,
        html_body: str | None = None,
    ) -> NotificationDeliveryResult:
        if not recipient or "@" not in recipient:
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error="Invalid email recipient address.",
            )
        if recipient.lower().startswith(("fail_", "bounce_")):
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=f"Simulated mock email delivery failure for recipient '{recipient}'.",
            )
        msg_id = f"mock_email_{uuid.uuid4().hex[:12]}"
        logger.info("[MOCK_EMAIL] to=%s subject=%r msg_id=%s", recipient, subject, msg_id)
        return NotificationDeliveryResult(
            success=True,
            provider_name=self.provider_name,
            provider_message_id=msg_id,
        )


class MockSMSAdapter(SMSProviderAdapter):
    """
    Local development / test mock SMS adapter.
    Never performs external network calls.
    Deterministically simulates failure if recipient ends with '0000000' (for retry testing).
    """

    provider_name: str = "MOCK_SMS"

    def send_sms(self, recipient: str, body: str) -> NotificationDeliveryResult:
        cleaned = (recipient or "").strip()
        if not cleaned or len(cleaned) < 8:
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error="Invalid SMS phone recipient.",
            )
        if cleaned.endswith("0000000"):
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=f"Simulated mock SMS carrier rejection for recipient '{cleaned}'.",
            )
        msg_id = f"mock_sms_{uuid.uuid4().hex[:12]}"
        logger.info("[MOCK_SMS] to=%s msg_id=%s len=%d", cleaned, msg_id, len(body))
        return NotificationDeliveryResult(
            success=True,
            provider_name=self.provider_name,
            provider_message_id=msg_id,
        )


class SmtpEmailAdapter(EmailProviderAdapter):
    """
    Configurable SMTP adapter (supports STARTTLS, TLS/SSL, and local Mailpit testing).
    Reads connection details strictly from environment-backed Settings and never logs secrets or body codes.
    """

    provider_name: str = "SMTP_EMAIL"

    def send_email(
        self,
        recipient: str,
        subject: str,
        body: str,
        html_body: str | None = None,
    ) -> NotificationDeliveryResult:
        host = (settings.smtp_host or settings.notification_smtp_host or "").strip()
        if not host:
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error="SMTP host is not configured (set SMTP_HOST or NOTIFICATION_SMTP_HOST).",
            )

        sender = (settings.smtp_sender_email or settings.notification_sender_email or "noreply@gocars.local").strip()
        msg_id = f"smtp_{uuid.uuid4().hex[:12]}"

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        msg["Message-ID"] = f"<{msg_id}@gocars.local>"
        msg.set_content(body)
        if html_body:
            msg.add_alternative(html_body, subtype="html")

        try:
            if settings.smtp_use_ssl:
                with smtplib.SMTP_SSL(host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as server:
                    if settings.smtp_username and settings.smtp_password:
                        server.login(settings.smtp_username, settings.smtp_password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as server:
                    server.ehlo()
                    if settings.smtp_use_tls:
                        server.starttls()
                        server.ehlo()
                    if settings.smtp_username and settings.smtp_password:
                        server.login(settings.smtp_username, settings.smtp_password)
                    server.send_message(msg)
            logger.info("[SMTP_EMAIL] to=%s subject=%r msg_id=%s", recipient, subject, msg_id)
            return NotificationDeliveryResult(
                success=True,
                provider_name=self.provider_name,
                provider_message_id=msg_id,
            )
        except OSError as exc:
            logger.warning("[SMTP_EMAIL_FAILED] to=%s err=%s", recipient, type(exc).__name__)
            if _has_https_email_config():
                logger.info("[SMTP_EMAIL_FALLBACK] Falling back to HTTPS email delivery over port 443.")
                return HttpsEmailAdapter().send_email(
                    recipient=recipient,
                    subject=subject,
                    body=body,
                    html_body=html_body,
                )
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=(
                    f"SMTP delivery error ({type(exc).__name__}). "
                    "Note: Render Free Tier blocks outbound SMTP ports 25/465/587; "
                    "use NOTIFICATION_PROVIDER_MODE=HTTPS with Resend, Brevo, or Google Apps Script webhook."
                ),
            )
        except Exception as exc:
            logger.warning("[SMTP_EMAIL_FAILED] to=%s err=%s", recipient, type(exc).__name__)
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=f"SMTP delivery error ({type(exc).__name__})",
            )


def _has_https_email_config() -> bool:
    return bool(
        (settings.email_webhook_url and settings.email_webhook_url.strip())
        or (settings.resend_api_key and settings.resend_api_key.strip())
        or (settings.brevo_api_key and settings.brevo_api_key.strip())
    )


def _safe_http_delivery_error(provider_tag: str, status_code: int) -> str:
    """Log upstream HTTP error without secrets and return a safe user-facing message."""
    if status_code in (401, 403):
        logger.warning("[%s_UNAUTHORIZED] status=%d", provider_tag, status_code)
        return "Email verification request rejected. Please try again later."
    if 500 <= status_code < 600:
        logger.warning("[%s_UPSTREAM_UNAVAILABLE] status=%d", provider_tag, status_code)
        return "Email service temporarily unavailable. Please try again later."
    logger.warning("[%s_HTTP_ERROR] status=%d", provider_tag, status_code)
    return "Unable to send verification email. Please try again later."


class HttpsEmailAdapter(EmailProviderAdapter):
    """
    HTTPS-based email delivery adapter over port 443 (Render Free Tier friendly).
    Supports Google Apps Script / custom HTTPS email webhook, Resend API, or Brevo API.
    """

    provider_name: str = "HTTPS_EMAIL"

    def send_email(
        self,
        recipient: str,
        subject: str,
        body: str,
        html_body: str | None = None,
    ) -> NotificationDeliveryResult:
        mode = (settings.notification_provider_mode or "HTTPS").upper()
        sender = (
            settings.smtp_sender_email
            or settings.notification_sender_email
            or "noreply@gocars.local"
        ).strip()
        timeout = max(5, int(settings.email_http_timeout_seconds))

        webhook_url = (settings.email_webhook_url or "").strip()
        webhook_secret = (settings.email_webhook_secret or "").strip()
        resend_key = (settings.resend_api_key or "").strip()
        brevo_key = (settings.brevo_api_key or "").strip()

        try:
            if (mode == "RESEND" and resend_key) or (mode == "HTTPS" and resend_key and not webhook_url):
                from_addr = sender if not sender.endswith(".local") else "GoCars <onboarding@resend.dev>"
                resp = httpx.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {resend_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": from_addr,
                        "to": [recipient],
                        "subject": subject,
                        "text": body,
                        **({"html": html_body} if html_body else {}),
                    },
                    timeout=timeout,
                )
                if 200 <= resp.status_code < 300:
                    data = resp.json() if resp.content else {}
                    msg_id = str(data.get("id") or f"resend_{uuid.uuid4().hex[:12]}")
                    logger.info("[RESEND_EMAIL] to=%s msg_id=%s", recipient, msg_id)
                    return NotificationDeliveryResult(
                        success=True,
                        provider_name="RESEND_EMAIL",
                        provider_message_id=msg_id,
                    )
                return NotificationDeliveryResult(
                    success=False,
                    provider_name="RESEND_EMAIL",
                    error=_safe_http_delivery_error("RESEND_EMAIL", resp.status_code),
                )

            if (mode == "BREVO" and brevo_key) or (mode == "HTTPS" and brevo_key and not webhook_url):
                resp = httpx.post(
                    "https://api.brevo.com/v3/smtp/email",
                    headers={
                        "api-key": brevo_key,
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    json={
                        "sender": {"name": "GoCars", "email": sender},
                        "to": [{"email": recipient}],
                        "subject": subject,
                        "textContent": body,
                        **({"htmlContent": html_body} if html_body else {}),
                    },
                    timeout=timeout,
                )
                if 200 <= resp.status_code < 300:
                    data = resp.json() if resp.content else {}
                    msg_id = str(data.get("messageId") or f"brevo_{uuid.uuid4().hex[:12]}")
                    logger.info("[BREVO_EMAIL] to=%s msg_id=%s", recipient, msg_id)
                    return NotificationDeliveryResult(
                        success=True,
                        provider_name="BREVO_EMAIL",
                        provider_message_id=msg_id,
                    )
                return NotificationDeliveryResult(
                    success=False,
                    provider_name="BREVO_EMAIL",
                    error=_safe_http_delivery_error("BREVO_EMAIL", resp.status_code),
                )

            if webhook_url:
                if not webhook_url.startswith("https://"):
                    logger.warning("[HTTPS_EMAIL_INVALID_URL] non_https_scheme=true")
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="Unable to send verification email. Invalid email service configuration.",
                    )
                payload: dict[str, str] = {
                    "to": recipient,
                    "sender": sender,
                    "subject": subject,
                    "text": body,
                    "html": html_body or "",
                }
                if webhook_secret:
                    payload["secret"] = webhook_secret

                resp = httpx.post(
                    webhook_url,
                    json=payload,
                    headers={
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    timeout=timeout,
                    follow_redirects=True,
                )

                final_url = str(getattr(resp, "url", "") or "")
                if final_url.startswith("http://") or "accounts.google.com" in final_url.lower():
                    logger.warning("[HTTPS_EMAIL_REDIRECT_REJECTED] blocked_redirect_target=true")
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="Email verification request rejected. Please check webhook access settings.",
                    )

                if not (200 <= resp.status_code < 300):
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error=_safe_http_delivery_error("HTTPS_EMAIL_WEBHOOK", resp.status_code),
                    )

                resp_headers = getattr(resp, "headers", None) or {}
                content_type = str(resp_headers.get("content-type", "")).lower()
                if "text/html" in content_type:
                    logger.warning("[HTTPS_EMAIL_HTML_RESPONSE] content_type=text/html")
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="Email verification request rejected. Webhook returned HTML instead of JSON.",
                    )

                try:
                    data = resp.json() if resp.content else {}
                except Exception:
                    logger.warning("[HTTPS_EMAIL_NON_JSON_RESPONSE]")
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="Unable to send verification email. Email provider returned an invalid response.",
                    )

                if not isinstance(data, dict):
                    logger.warning("[HTTPS_EMAIL_INVALID_JSON_TYPE]")
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="Unable to send verification email. Please try again later.",
                    )

                if data.get("ok") is False:
                    raw_reason = str(data.get("error") or "").lower()
                    if any(tok in raw_reason for tok in ("unauthor", "forbidden", "secret", "auth")):
                        logger.warning("[HTTPS_EMAIL_WEBHOOK_REJECTED] category=auth_rejected")
                        return NotificationDeliveryResult(
                            success=False,
                            provider_name=self.provider_name,
                            error="Email verification request rejected. Please try again later.",
                        )
                    logger.warning("[HTTPS_EMAIL_WEBHOOK_REJECTED] category=delivery_rejected")
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="Unable to send verification email. Please try again later.",
                    )

                msg_id = str(data.get("id") or f"https_{uuid.uuid4().hex[:12]}")
                logger.info("[HTTPS_EMAIL_WEBHOOK] to=%s msg_id=%s", recipient, msg_id)
                return NotificationDeliveryResult(
                    success=True,
                    provider_name=self.provider_name,
                    provider_message_id=msg_id,
                )

            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=(
                    "Email service is not configured. Please try again later."
                ),
            )
        except httpx.TimeoutException:
            logger.warning("[HTTPS_EMAIL_TIMEOUT] to=%s", recipient)
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error="Email service temporarily unavailable. Please try again later.",
            )
        except httpx.RequestError as exc:
            logger.warning("[HTTPS_EMAIL_CONNECTION_ERROR] to=%s err=%s", recipient, type(exc).__name__)
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error="Unable to send verification email. Please try again later.",
            )
        except Exception as exc:
            logger.warning("[HTTPS_EMAIL_FAILED] to=%s err=%s", recipient, type(exc).__name__)
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error="Unable to send verification email. Please try again later.",
            )


class LiveEmailAdapterGuard(EmailProviderAdapter):
    """Fail-closed placeholder for live email providers when live delivery is not authorized."""

    provider_name: str = "LIVE_EMAIL_GUARD"

    def send_email(
        self,
        recipient: str,
        subject: str,
        body: str,
        html_body: str | None = None,
    ) -> NotificationDeliveryResult:
        return NotificationDeliveryResult(
            success=False,
            provider_name=self.provider_name,
            error="Live email delivery is disabled. Set NOTIFICATION_LIVE_DELIVERY_ENABLED=true with configured credentials.",
        )


class LiveSMSAdapterGuard(SMSProviderAdapter):
    """Fail-closed placeholder for live SMS providers when live delivery is not authorized."""

    provider_name: str = "LIVE_SMS_GUARD"

    def send_sms(self, recipient: str, body: str) -> NotificationDeliveryResult:
        return NotificationDeliveryResult(
            success=False,
            provider_name=self.provider_name,
            error="Live SMS delivery is disabled. Set NOTIFICATION_LIVE_DELIVERY_ENABLED=true with configured credentials.",
        )


def get_email_adapter() -> EmailProviderAdapter:
    mode = (settings.notification_provider_mode or "MOCK").upper()
    if mode == "MOCK" or not settings.notification_live_delivery_enabled:
        return MockEmailAdapter()
    if mode == "SMTP":
        return SmtpEmailAdapter()
    if mode in {"HTTPS", "RESEND", "BREVO"}:
        return HttpsEmailAdapter()
    return LiveEmailAdapterGuard()


def get_sms_adapter() -> SMSProviderAdapter:
    mode = (settings.notification_provider_mode or "MOCK").upper()
    if mode == "MOCK" or not settings.notification_live_delivery_enabled:
        return MockSMSAdapter()
    return LiveSMSAdapterGuard()
