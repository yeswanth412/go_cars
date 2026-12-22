from datetime import datetime, timezone
import logging
from typing import Any, Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.gateways.notification_adapters import (
    EmailProviderAdapter,
    NotificationDeliveryResult,
    SMSProviderAdapter,
    get_email_adapter,
    get_sms_adapter,
)
from app.models.enums import NotificationChannel, NotificationEventType, NotificationStatus
from app.models.notification import Notification
from app.models.user import User

logger = logging.getLogger(__name__)


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "N/A"


NOTIFICATION_TEMPLATES: dict[str, dict[str, str]] = {
    NotificationEventType.BOOKING_CREATED.value: {
        "template_name": "booking_created_v1",
        "subject": "GoCars Booking #{booking_ref} Created",
        "email_body": "Hi {user_name}, your {booking_type} booking #{booking_ref} has been created. Total obligation: INR {amount}. Please complete payment to confirm.",
        "sms_body": "GoCars: Booking #{booking_ref} ({booking_type}) created. Amount: INR {amount}. Complete payment to confirm.",
    },
    NotificationEventType.BOOKING_CONFIRMED.value: {
        "template_name": "booking_confirmed_v1",
        "subject": "GoCars Booking #{booking_ref} Confirmed",
        "email_body": "Hi {user_name}, your {booking_type} booking #{booking_ref} is now CONFIRMED! Pickup: {pickup_location}.",
        "sms_body": "GoCars: Booking #{booking_ref} is CONFIRMED. Pickup: {pickup_location}.",
    },
    NotificationEventType.PAYMENT_SUCCESS.value: {
        "template_name": "payment_success_v1",
        "subject": "Payment Receipt — INR {amount} (Booking #{booking_ref})",
        "email_body": "Hi {user_name}, we received your payment of INR {amount} for booking #{booking_ref}. Reference: {payment_ref}.",
        "sms_body": "GoCars: Payment of INR {amount} received for booking #{booking_ref}. Ref: {payment_ref}.",
    },
    NotificationEventType.PAYMENT_FAILED.value: {
        "template_name": "payment_failed_v1",
        "subject": "Payment Failed for Booking #{booking_ref}",
        "email_body": "Hi {user_name}, your payment attempt of INR {amount} for booking #{booking_ref} failed ({reason}). Please retry checkout.",
        "sms_body": "GoCars: Payment of INR {amount} failed for booking #{booking_ref}. Reason: {reason}.",
    },
    NotificationEventType.DISPATCH_OFFER_SENT.value: {
        "template_name": "dispatch_offer_sent_v1",
        "subject": "New GoCars Chauffeur Dispatch Offer (#{booking_ref})",
        "email_body": "Hi {user_name}, you have a new dispatch offer for booking #{booking_ref} ({booking_type}). Pickup: {pickup_location}. Respond before expiry.",
        "sms_body": "GoCars Driver: New trip offer #{booking_ref} from {pickup_location}. Open app to accept.",
    },
    NotificationEventType.DISPATCH_OFFER_ACCEPTED.value: {
        "template_name": "dispatch_offer_accepted_v1",
        "subject": "Chauffeur Assigned for Booking #{booking_ref}",
        "email_body": "Hi {user_name}, chauffeur {driver_name} has accepted your booking #{booking_ref} and will arrive at {pickup_location}.",
        "sms_body": "GoCars: Chauffeur {driver_name} assigned to booking #{booking_ref}.",
    },
    NotificationEventType.TRIP_STARTED.value: {
        "template_name": "trip_started_v1",
        "subject": "Your GoCars Trip #{booking_ref} Has Started",
        "email_body": "Hi {user_name}, trip #{booking_ref} is now IN_PROGRESS. Have a safe journey!",
        "sms_body": "GoCars: Trip #{booking_ref} has started. Safe travels!",
    },
    NotificationEventType.TRIP_COMPLETED.value: {
        "template_name": "trip_completed_v1",
        "subject": "Your GoCars Trip #{booking_ref} Is Completed",
        "email_body": "Hi {user_name}, trip #{booking_ref} is now COMPLETED. Thank you for riding with GoCars!",
        "sms_body": "GoCars: Trip #{booking_ref} completed. Thank you for choosing GoCars!",
    },
    NotificationEventType.BOOKING_CANCELLED.value: {
        "template_name": "booking_cancelled_v1",
        "subject": "GoCars Booking #{booking_ref} Cancelled",
        "email_body": "Hi {user_name}, your booking #{booking_ref} has been cancelled. Reason: {reason}.",
        "sms_body": "GoCars: Booking #{booking_ref} cancelled. Reason: {reason}.",
    },
    NotificationEventType.REFUND_UPDATED.value: {
        "template_name": "refund_updated_v1",
        "subject": "Refund Update for Booking #{booking_ref} — {refund_status}",
        "email_body": "Hi {user_name}, your refund of INR {amount} for booking #{booking_ref} is now {refund_status}.",
        "sms_body": "GoCars: Refund of INR {amount} for booking #{booking_ref} is {refund_status}.",
    },
    NotificationEventType.OWNER_VERIFICATION_DECISION.value: {
        "template_name": "owner_verification_decision_v1",
        "subject": "GoCars Owner Account Verification — {decision}",
        "email_body": "Hi {user_name}, your owner onboarding profile verification decision is: {decision}. {notes}",
        "sms_body": "GoCars Owner: Account verification {decision}. {notes}",
    },
    NotificationEventType.VEHICLE_VERIFICATION_DECISION.value: {
        "template_name": "vehicle_verification_decision_v1",
        "subject": "GoCars Vehicle Verification ({vehicle_label}) — {decision}",
        "email_body": "Hi {user_name}, verification for your vehicle {vehicle_label} is {decision}. {notes}",
        "sms_body": "GoCars Fleet: Vehicle {vehicle_label} verification {decision}.",
    },
    NotificationEventType.PAYOUT_SUCCESS.value: {
        "template_name": "payout_success_v1",
        "subject": "GoCars Payout Disbursed — INR {amount}",
        "email_body": "Hi {user_name}, your payout of INR {amount} (Batch {batch_reference}) has been disbursed. Bank ref: {banking_reference}.",
        "sms_body": "GoCars Payout: INR {amount} disbursed (Ref: {banking_reference}).",
    },
    NotificationEventType.PAYOUT_FAILED.value: {
        "template_name": "payout_failed_v1",
        "subject": "GoCars Payout Failed — Action Required ({batch_reference})",
        "email_body": "Hi {user_name}, payout of INR {amount} (Batch {batch_reference}) failed: {reason}. Our finance team will retry.",
        "sms_body": "GoCars Payout Failed: INR {amount} ({batch_reference}). Reason: {reason}.",
    },
    NotificationEventType.SUPPORT_TICKET_REPLY.value: {
        "template_name": "support_ticket_reply_v1",
        "subject": "New Reply on Support Ticket: {ticket_subject}",
        "email_body": "Hi {user_name}, there is a new reply from {sender_name} on your support ticket '{ticket_subject}': {reply_preview}",
        "sms_body": "GoCars Support: New reply on '{ticket_subject}' from {sender_name}.",
    },
}


class NotificationService:
    """
    Reusable, idempotent, persistent notification dispatch service supporting
    Email and SMS adapters in local/mock mode without blocking core business flows.
    """

    def __init__(
        self,
        db: Session,
        email_adapter: EmailProviderAdapter | None = None,
        sms_adapter: SMSProviderAdapter | None = None,
    ):
        self.db = db
        self.email_adapter = email_adapter or get_email_adapter()
        self.sms_adapter = sms_adapter or get_sms_adapter()

    def _render_template(self, event_type: str, channel: str, context: dict[str, Any]) -> tuple[str, str | None, str]:
        tpl = NOTIFICATION_TEMPLATES.get(event_type)
        if not tpl:
            raise ValueError(f"Unsupported notification event_type: {event_type}")
        safe_ctx = _SafeDict({k: ("" if v is None else str(v)) for k, v in context.items()})
        template_name = tpl["template_name"]
        if channel == NotificationChannel.EMAIL.value:
            subject = tpl["subject"].format_map(safe_ctx)
            body = tpl["email_body"].format_map(safe_ctx)
            return template_name, subject, body
        body = tpl["sms_body"].format_map(safe_ctx)
        return template_name, None, body

    def _deliver_one(self, notif: Notification) -> Notification:
        notif.attempt_count += 1
        result: NotificationDeliveryResult
        try:
            if notif.channel == NotificationChannel.EMAIL.value:
                result = self.email_adapter.send_email(
                    recipient=notif.recipient,
                    subject=notif.subject or "GoCars Notification",
                    body=notif.body,
                )
            elif notif.channel == NotificationChannel.SMS.value:
                result = self.sms_adapter.send_sms(
                    recipient=notif.recipient,
                    body=notif.body,
                )
            else:
                result = NotificationDeliveryResult(
                    success=False,
                    provider_name="UNKNOWN",
                    error=f"Unsupported channel: {notif.channel}",
                )
        except Exception as exc:
            logger.exception("Unexpected notification adapter error for %s", notif.id)
            result = NotificationDeliveryResult(
                success=False,
                provider_name=notif.provider_name,
                error=str(exc),
            )

        notif.provider_name = result.provider_name
        if result.success:
            notif.status = NotificationStatus.SENT.value
            notif.provider_message_id = result.provider_message_id
            notif.sent_at = datetime.now(timezone.utc)
            notif.last_error = None
        else:
            notif.status = NotificationStatus.FAILED.value
            notif.last_error = result.error or "Delivery failed"

        self.db.flush()
        return notif

    def dispatch(
        self,
        *,
        user_id: int,
        event_type: NotificationEventType | str,
        context: dict[str, Any],
        channels: Sequence[NotificationChannel | str] = (NotificationChannel.EMAIL, NotificationChannel.SMS),
        idempotency_key: str | None = None,
    ) -> list[Notification]:
        """
        Persist and dispatch templated notifications for the specified channels.
        Idempotent by (idempotency_key, channel): duplicate calls return existing records
        without re-sending.
        """
        event_val = event_type.value if isinstance(event_type, NotificationEventType) else str(event_type)
        user = self.db.get(User, user_id)
        if not user:
            logger.warning("Notification dispatch skipped: user_id=%s not found", user_id)
            return []

        enriched_ctx = {
            "user_name": f"{user.first_name} {user.last_name}".strip() or user.email,
            **context,
        }
        base_key = idempotency_key or f"{event_val}:{user_id}:{uuid.uuid4().hex}"
        dispatched: list[Notification] = []

        for ch in channels:
            ch_val = ch.value if isinstance(ch, NotificationChannel) else str(ch).upper()
            channel_key = f"{base_key}:{ch_val}"

            existing = self.db.execute(
                select(Notification).where(Notification.idempotency_key == channel_key)
            ).scalar_one_or_none()
            if existing:
                dispatched.append(existing)
                continue

            recipient = user.email if ch_val == NotificationChannel.EMAIL.value else (user.phone or "")
            if not recipient:
                continue

            template_name, subject, body = self._render_template(event_val, ch_val, enriched_ctx)
            notif = Notification(
                user_id=user.id,
                channel=ch_val,
                event_type=event_val,
                recipient=recipient,
                subject=subject,
                body=body,
                template_name=template_name,
                template_context={k: str(v) for k, v in enriched_ctx.items() if v is not None},
                status=NotificationStatus.PENDING.value,
                provider_name=self.email_adapter.provider_name
                if ch_val == NotificationChannel.EMAIL.value
                else self.sms_adapter.provider_name,
                idempotency_key=channel_key,
                attempt_count=0,
                max_attempts=3,
            )
            self.db.add(notif)
            self.db.flush()
            self._deliver_one(notif)
            dispatched.append(notif)

        return dispatched

    def safe_dispatch(
        self,
        *,
        user_id: int,
        event_type: NotificationEventType | str,
        context: dict[str, Any],
        channels: Sequence[NotificationChannel | str] = (NotificationChannel.EMAIL, NotificationChannel.SMS),
        idempotency_key: str | None = None,
    ) -> list[Notification]:
        """
        Non-blocking wrapper around dispatch() using a DB savepoint so notification
        errors NEVER abort or roll back core booking, payment, trip, or payout transactions.
        """
        try:
            with self.db.begin_nested():
                return self.dispatch(
                    user_id=user_id,
                    event_type=event_type,
                    context=context,
                    channels=channels,
                    idempotency_key=idempotency_key,
                )
        except Exception:
            logger.exception(
                "Non-blocking notification dispatch failed for user_id=%s event=%s",
                user_id,
                event_type,
            )
            return []

    def retry_notification(self, notification_id: uuid.UUID) -> Notification:
        """Safely retry a FAILED notification without re-sending already SENT notifications."""
        notif = self.db.execute(
            select(Notification).where(Notification.id == notification_id).with_for_update()
        ).scalar_one_or_none()
        if not notif:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Notification '{notification_id}' not found.",
            )
        if notif.status == NotificationStatus.SENT.value:
            return notif
        if notif.attempt_count >= notif.max_attempts:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Notification '{notification_id}' has reached maximum retry attempts ({notif.max_attempts}).",
            )
        notif.status = NotificationStatus.RETRYING.value
        self.db.flush()
        return self._deliver_one(notif)

    def list_user_notifications(
        self,
        user_id: int,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Notification], int]:
        total = self.db.execute(
            select(func.count(Notification.id)).where(Notification.user_id == user_id)
        ).scalar_one()
        items = list(
            self.db.execute(
                select(Notification)
                .where(Notification.user_id == user_id)
                .order_by(desc(Notification.created_at))
                .limit(limit)
                .offset(offset)
            ).scalars().all()
        )
        return items, total

    def list_all_notifications(
        self,
        status_filter: str | None = None,
        event_type: str | None = None,
        channel: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Notification], int]:
        stmt = select(Notification)
        count_stmt = select(func.count(Notification.id))
        if status_filter:
            stmt = stmt.where(Notification.status == status_filter.upper())
            count_stmt = count_stmt.where(Notification.status == status_filter.upper())
        if event_type:
            stmt = stmt.where(Notification.event_type == event_type.upper())
            count_stmt = count_stmt.where(Notification.event_type == event_type.upper())
        if channel:
            stmt = stmt.where(Notification.channel == channel.upper())
            count_stmt = count_stmt.where(Notification.channel == channel.upper())

        total = self.db.execute(count_stmt).scalar_one()
        items = list(
            self.db.execute(
                stmt.order_by(desc(Notification.created_at)).limit(limit).offset(offset)
            ).scalars().all()
        )
        return items, total
