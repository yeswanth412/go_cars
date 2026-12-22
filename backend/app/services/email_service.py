from sqlalchemy.orm import Session

from app.core.config import settings
from app.gateways.notification_adapters import NotificationDeliveryResult, get_email_adapter
from app.models.auth_token import DevEmailOutbox
from app.services.email_templates import RenderedEmailTemplate


class EmailDeliveryService:
    """
    Dispatches formatted HTML + plain-text emails through the configured provider adapter
    (MockEmailAdapter in default local mode, SmtpEmailAdapter when SMTP is enabled),
    and mirrors rendered emails into dev_email_outbox in non-production environments.
    """

    def __init__(self, db: Session):
        self.db = db

    def send_templated_email(
        self,
        recipient_email: str,
        purpose: str,
        template: RenderedEmailTemplate,
    ) -> NotificationDeliveryResult:
        adapter = get_email_adapter()
        result = adapter.send_email(
            recipient=recipient_email,
            subject=template.subject,
            body=template.text_body,
            html_body=template.html_body,
        )

        # Persist to local inspection outbox strictly in explicit development/test environments
        if settings.is_dev_email_outbox_enabled():
            sender = (
                settings.smtp_sender_email
                or settings.notification_sender_email
                or "noreply@gocars.local"
            )
            mode = (settings.notification_provider_mode or "MOCK").upper()
            record = DevEmailOutbox(
                recipient_email=recipient_email,
                sender_email=sender,
                purpose=purpose,
                subject=template.subject,
                text_body=template.text_body,
                html_body=template.html_body,
                delivery_mode=mode if settings.notification_live_delivery_enabled else "MOCK",
                status="SENT" if result.success else "FAILED",
                provider_message_id=result.provider_message_id,
                error_message=result.error,
            )
            self.db.add(record)
            self.db.flush()

        return result
