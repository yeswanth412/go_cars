import uuid
from sqlalchemy.orm import Session

from app.models.webhook import ProcessedWebhookEvent
from app.services.webhook_service import WebhookService


def test_webhook_idempotent_processing(db_session: Session):
    service = WebhookService(db_session)

    gateway = "RAZORPAY"
    event_id = f"evt_{uuid.uuid4().hex[:12]}"
    event_type = "payment.captured"
    payload = {
        "event": event_type,
        "id": event_id,
        "data": {"payment_id": "pay_12345", "amount": 120000}
    }

    executed_count = 0

    def mock_handler(data):
        nonlocal executed_count
        executed_count += 1

    # 1. First processing: should succeed and trigger handler
    is_new, msg = service.process_webhook_event(
        gateway=gateway,
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        handler=mock_handler
    )
    assert is_new is True
    assert executed_count == 1

    # Verify event record in DB
    record = db_session.query(ProcessedWebhookEvent).filter_by(
        gateway=gateway,
        event_id=event_id
    ).one()
    assert record.payload_hash == WebhookService.compute_payload_hash(payload)
    assert not hasattr(record, "payload") or getattr(record, "payload", None) is None

    # 2. Duplicate delivery with same event_id: must be ignored safely without invoking handler
    is_new_dup, msg_dup = service.process_webhook_event(
        gateway=gateway,
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        handler=mock_handler
    )
    assert is_new_dup is False
    assert "already processed" in msg_dup
    assert executed_count == 1  # handler not called again

    # 3. Different event ID: must process independently
    other_event_id = f"evt_{uuid.uuid4().hex[:12]}"
    is_new_other, _ = service.process_webhook_event(
        gateway=gateway,
        event_id=other_event_id,
        event_type=event_type,
        payload=payload,
        handler=mock_handler
    )
    assert is_new_other is True
    assert executed_count == 2


def test_webhook_handler_failure_leaves_event_retryable(db_session: Session):
    """
    Verify that if a domain handler raises an exception during webhook processing:
    1. The exception is propagated.
    2. The ProcessedWebhookEvent is NOT persisted.
    3. The event remains retryable and can succeed on next delivery.
    """
    import pytest
    from app.models.user import User

    service = WebhookService(db_session)
    gateway = "STRIPE"
    event_id = f"evt_fail_{uuid.uuid4().hex[:12]}"
    event_type = "payment_intent.succeeded"
    payload = {"id": event_id, "amount": 5000}

    test_email = f"webhook_fail_{uuid.uuid4().hex[:8]}@example.com"
    should_fail = True

    def faulty_handler(data):
        # Mutate DB
        u = User(
            first_name="Webhook",
            last_name="Test",
            email=test_email,
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pwd",
            is_active=True
        )
        db_session.add(u)
        db_session.flush()

        if should_fail:
            raise RuntimeError("Downstream service unreachable during webhook handling")

    # 1. Processing fails due to handler exception
    with pytest.raises(RuntimeError):
        service.process_webhook_event(
            gateway=gateway,
            event_id=event_id,
            event_type=event_type,
            payload=payload,
            handler=faulty_handler
        )

    # 2. Assert neither the handler mutation nor the ProcessedWebhookEvent record exist
    user_in_db = db_session.query(User).filter_by(email=test_email).first()
    assert user_in_db is None, "Handler mutations must have been rolled back!"

    record = db_session.query(ProcessedWebhookEvent).filter_by(gateway=gateway, event_id=event_id).first()
    assert record is None, "ProcessedWebhookEvent must NOT be persisted when handler fails!"

    # 3. Gateway retries: now handler succeeds
    should_fail = False
    is_new, msg = service.process_webhook_event(
        gateway=gateway,
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        handler=faulty_handler
    )

    assert is_new is True
    assert "successfully processed" in msg

    # Handler mutation and event record now both exist
    assert db_session.query(User).filter_by(email=test_email).first() is not None
    assert db_session.query(ProcessedWebhookEvent).filter_by(gateway=gateway, event_id=event_id).first() is not None

