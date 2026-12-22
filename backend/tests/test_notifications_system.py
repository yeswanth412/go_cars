from datetime import datetime, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient

from app.dependencies.auth import create_access_token
from app.db.database import get_db
from app.gateways.notification_adapters import (
    EmailProviderAdapter,
    LiveEmailAdapterGuard,
    LiveSMSAdapterGuard,
    MockEmailAdapter,
    MockSMSAdapter,
    NotificationDeliveryResult,
)
from app.main import app
from app.models.enums import NotificationChannel, NotificationEventType, NotificationStatus
from app.models.notification import Notification
from app.models.user import User
from app.services.notification_service import NOTIFICATION_TEMPLATES, NotificationService


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, role=user.role)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_all_required_notification_templates_render_and_deliver_via_mock(db_session, customer_user):
    svc = NotificationService(db_session, email_adapter=MockEmailAdapter(), sms_adapter=MockSMSAdapter())
    sample_ctx = {
        "booking_ref": "BK123456",
        "booking_type": "SELF_DRIVE",
        "amount": "2400.00",
        "pickup_location": "Hyderabad Hub",
        "payment_ref": "mock_pay_999",
        "reason": "Card declined",
        "driver_name": "Ramesh Driver",
        "refund_status": "PROCESSED",
        "decision": "APPROVED",
        "notes": "All checks passed",
        "vehicle_label": "2024 Honda City (TS09AB1234)",
        "batch_reference": "PR-20261118-001",
        "banking_reference": "MOCK_UTR_12345",
        "ticket_subject": "Deposit Refund",
        "sender_name": "Admin Support",
        "reply_preview": "Refund has been initiated.",
    }

    for event_type in NotificationEventType:
        assert event_type.value in NOTIFICATION_TEMPLATES, f"Missing template for {event_type.value}"
        records = svc.dispatch(
            user_id=customer_user.id,
            event_type=event_type,
            context=sample_ctx,
            channels=(NotificationChannel.EMAIL, NotificationChannel.SMS),
            idempotency_key=f"tpl_test:{event_type.value}:{uuid.uuid4().hex[:8]}",
        )
        assert len(records) == 2
        for rec in records:
            assert rec.status == NotificationStatus.SENT.value
            assert rec.provider_message_id is not None
            assert rec.sent_at is not None
            assert rec.attempt_count == 1
            assert "{" not in rec.body, f"Unrendered placeholder in {event_type.value}: {rec.body}"


def test_notification_idempotency_prevents_duplicate_sends(db_session, customer_user):
    svc = NotificationService(db_session)
    idem_key = f"booking_confirmed:idem:{uuid.uuid4().hex}"

    first = svc.dispatch(
        user_id=customer_user.id,
        event_type=NotificationEventType.BOOKING_CONFIRMED,
        context={"booking_ref": "BK999", "booking_type": "WITH_DRIVER", "pickup_location": "Airport"},
        idempotency_key=idem_key,
    )
    second = svc.dispatch(
        user_id=customer_user.id,
        event_type=NotificationEventType.BOOKING_CONFIRMED,
        context={"booking_ref": "BK999", "booking_type": "WITH_DRIVER", "pickup_location": "Airport"},
        idempotency_key=idem_key,
    )

    assert len(first) == 2
    assert len(second) == 2
    assert [n.id for n in first] == [n.id for n in second]
    assert all(n.attempt_count == 1 for n in second)


def test_notification_failure_and_safe_retry_handling(db_session):
    # User whose email triggers deterministic mock failure
    failing_user = User(
        first_name="Bounce",
        last_name="User",
        email=f"fail_{uuid.uuid4().hex[:8]}@example.com",
        phone="+919990000000",  # triggers deterministic mock SMS failure
        password_hash="hashed_pw",
        role="CUSTOMER",
        is_active=True,
    )
    db_session.add(failing_user)
    db_session.flush()

    svc = NotificationService(db_session)
    records = svc.dispatch(
        user_id=failing_user.id,
        event_type=NotificationEventType.PAYMENT_FAILED,
        context={"booking_ref": "BKFAIL", "amount": "1500.00", "reason": "Insufficient funds"},
        idempotency_key=f"fail_test:{uuid.uuid4().hex}",
    )
    assert len(records) == 2
    assert all(r.status == NotificationStatus.FAILED.value for r in records)
    assert all(r.attempt_count == 1 for r in records)
    assert all(r.last_error is not None for r in records)

    # Fix email recipient on the record and safely retry -> should now succeed
    email_rec = next(r for r in records if r.channel == NotificationChannel.EMAIL.value)
    email_rec.recipient = f"valid_{uuid.uuid4().hex[:8]}@example.com"
    db_session.flush()

    retried = svc.retry_notification(email_rec.id)
    assert retried.status == NotificationStatus.SENT.value
    assert retried.attempt_count == 2
    assert retried.sent_at is not None

    # Retrying an already SENT notification is a safe no-op
    retried_again = svc.retry_notification(email_rec.id)
    assert retried_again.status == NotificationStatus.SENT.value
    assert retried_again.attempt_count == 2

    # SMS record keeps failing until max_attempts (3), then returns 409
    sms_rec = next(r for r in records if r.channel == NotificationChannel.SMS.value)
    svc.retry_notification(sms_rec.id)  # attempt 2
    svc.retry_notification(sms_rec.id)  # attempt 3
    assert sms_rec.attempt_count == 3
    with pytest.raises(Exception) as exc_info:
        svc.retry_notification(sms_rec.id)
    assert "409" in str(exc_info.value) or "maximum retry" in str(exc_info.value).lower()


def test_live_provider_guards_fail_closed_by_default():
    email_res = LiveEmailAdapterGuard().send_email("user@example.com", "Test", "Body")
    sms_res = LiveSMSAdapterGuard().send_sms("+919876543210", "Body")
    assert email_res.success is False
    assert sms_res.success is False
    assert "disabled" in (email_res.error or "").lower()
    assert "disabled" in (sms_res.error or "").lower()


def test_safe_dispatch_never_blocks_core_transaction_on_adapter_crash(db_session, customer_user):
    class CrashingEmailAdapter(EmailProviderAdapter):
        provider_name = "CRASH_EMAIL"

        def send_email(self, recipient: str, subject: str, body: str) -> NotificationDeliveryResult:
            raise RuntimeError("Simulated provider outage")

    svc = NotificationService(db_session, email_adapter=CrashingEmailAdapter())
    # Must NOT raise and must persist FAILED record cleanly
    records = svc.safe_dispatch(
        user_id=customer_user.id,
        event_type=NotificationEventType.TRIP_STARTED,
        context={"booking_ref": "BKSAFE"},
        channels=(NotificationChannel.EMAIL,),
        idempotency_key=f"crash_safe:{uuid.uuid4().hex}",
    )
    assert len(records) == 1
    assert records[0].status == NotificationStatus.FAILED.value
    assert "Simulated provider outage" in (records[0].last_error or "")


def test_notification_api_endpoints_and_data_isolation(client, db_session, customer_user):
    other_customer = User(
        first_name="Other",
        last_name="Cust",
        email=f"other_notif_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw",
        role="CUSTOMER",
        is_active=True,
    )
    admin_user = User(
        first_name="Notif",
        last_name="Admin",
        email=f"admin_notif_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw",
        role="ADMIN",
        is_active=True,
    )
    db_session.add_all([other_customer, admin_user])
    db_session.flush()

    svc = NotificationService(db_session)
    svc.dispatch(
        user_id=customer_user.id,
        event_type=NotificationEventType.BOOKING_CREATED,
        context={"booking_ref": "BK_CUST1", "booking_type": "SELF_DRIVE", "amount": "1000"},
        idempotency_key=f"iso_c1:{uuid.uuid4().hex}",
    )
    svc.dispatch(
        user_id=other_customer.id,
        event_type=NotificationEventType.BOOKING_CREATED,
        context={"booking_ref": "BK_CUST2", "booking_type": "SELF_DRIVE", "amount": "2000"},
        idempotency_key=f"iso_c2:{uuid.uuid4().hex}",
    )

    # Customer 1 sees ONLY their own notifications
    res_c1 = client.get("/api/v1/notifications/me", headers=_auth_header(customer_user))
    assert res_c1.status_code == 200
    body_c1 = res_c1.json()
    assert body_c1["total"] == 2
    assert all(item["user_id"] == customer_user.id for item in body_c1["items"])

    # Customer cannot access admin notification endpoint
    res_forbidden = client.get("/api/v1/admin/notifications", headers=_auth_header(customer_user))
    assert res_forbidden.status_code == 403

    # Admin can view all notifications filtered by event_type
    res_admin = client.get(
        "/api/v1/admin/notifications?event_type=BOOKING_CREATED",
        headers=_auth_header(admin_user),
    )
    assert res_admin.status_code == 200
    assert res_admin.json()["total"] >= 4
