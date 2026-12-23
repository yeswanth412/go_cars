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
                    error=f"Resend API error (HTTP {resp.status_code}).",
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
                    error=f"Brevo API error (HTTP {resp.status_code}).",
                )

            if webhook_url:
                if not webhook_url.startswith("https://"):
                    return NotificationDeliveryResult(
                        success=False,
                        provider_name=self.provider_name,
                        error="EMAIL_WEBHOOK_URL must use https://.",
                    )
                payload = {
                    "to": recipient,
                    "sender": sender,
                    "subject": subject,
                    "text": body,
                    "html": html_body or "",
                }
                if settings.email_webhook_secret:
                    payload["secret"] = settings.email_webhook_secret
                resp = httpx.post(
                    webhook_url,
                    json=payload,
                    timeout=timeout,
                    follow_redirects=True,
                )
                if 200 <= resp.status_code < 300:
                    try:
                        data = resp.json() if resp.content else {}
                    except Exception:
                        data = {}
                    if isinstance(data, dict) and data.get("ok") is False:
                        return NotificationDeliveryResult(
                            success=False,
                            provider_name=self.provider_name,
                            error=str(data.get("error") or "Webhook rejected email delivery."),
                        )
                    msg_id = str(
                        (data.get("id") if isinstance(data, dict) else None)
                        or f"https_{uuid.uuid4().hex[:12]}"
                    )
                    logger.info("[HTTPS_EMAIL_WEBHOOK] to=%s msg_id=%s", recipient, msg_id)
                    return NotificationDeliveryResult(
                        success=True,
                        provider_name=self.provider_name,
                        provider_message_id=msg_id,
                    )
                return NotificationDeliveryResult(
                    success=False,
                    provider_name=self.provider_name,
                    error=f"HTTPS email webhook error (HTTP {resp.status_code}).",
                )

            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=(
                    "HTTPS email delivery is enabled but no provider credential is set. "
                    "Configure EMAIL_WEBHOOK_URL, BREVO_API_KEY, or RESEND_API_KEY."
                ),
            )
        except Exception as exc:
            logger.warning("[HTTPS_EMAIL_FAILED] to=%s err=%s", recipient, type(exc).__name__)
            return NotificationDeliveryResult(
                success=False,
                provider_name=self.provider_name,
                error=f"HTTPS email delivery error ({type(exc).__name__}).",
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
