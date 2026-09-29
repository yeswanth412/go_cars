import uuid
import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import IdempotencyConflictError
from app.services.idempotency_service import IdempotencyService


def test_idempotency_success_and_cached_replay(db_session: Session, customer_user):
    service = IdempotencyService(db_session)

    key = f"idemp_{uuid.uuid4().hex}"
    endpoint = "/api/v1/payments/initiate"
    payload = {"booking_id": "test_b1", "amount": 1200}

    execution_count = 0

    def business_operation():
        nonlocal execution_count
        execution_count += 1
        return 201, {"status": "created", "payment_id": "pay_abc123"}

    # 1. First execution
    code, body, is_cached = service.execute(
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        request_data=payload,
        operation=business_operation
    )
    assert code == 201
    assert body["status"] == "created"
    assert is_cached is False
    assert execution_count == 1

    # 2. Replay with identical key and payload: must return cached response without executing operation
    code_rep, body_rep, is_cached_rep = service.execute(
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        request_data=payload,
        operation=business_operation
    )
    assert code_rep == 201
    assert body_rep == body
    assert is_cached_rep is True
    assert execution_count == 1  # Not re-executed!


def test_idempotency_payload_conflict(db_session: Session, customer_user):
    service = IdempotencyService(db_session)

    key = f"idemp_{uuid.uuid4().hex}"
    endpoint = "/api/v1/payments/initiate"
    payload1 = {"booking_id": "b1", "amount": 1000}
    payload2 = {"booking_id": "b1", "amount": 2000}  # Different!

    def op():
        return 200, {"ok": True}

    service.execute(
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        request_data=payload1,
        operation=op
    )

    # Reusing same key with different payload must fail with conflict
    with pytest.raises(IdempotencyConflictError):
        service.execute(
            user_id=customer_user.id,
            key=key,
            endpoint=endpoint,
            request_data=payload2,
            operation=op
        )


def test_idempotency_database_integrity_error_and_session_usability(db_session: Session, customer_user):
    """
    Verify that when operation() triggers a database-level IntegrityError:
    1. The savepoint rolls back partial mutations.
    2. The session remains usable (no PendingRollbackError).
    3. The idempotency record is persisted as FAILED.
    """
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    from app.models.idempotency import IdempotencyRecord
    from app.models.user import User

    service = IdempotencyService(db_session)
    key = f"idemp_err_{uuid.uuid4().hex}"
    endpoint = "/api/v1/payments/initiate"
    payload = {"booking_id": "test_err", "amount": 500}

    probe_email = f"partial_user_{uuid.uuid4().hex[:8]}@example.com"

    def failing_db_operation():
        # 1. Mutate DB state
        probe_user = User(
            first_name="Partial",
            last_name="Mutation",
            email=probe_email,
            phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
            password_hash="pwd",
            is_active=True
        )
        db_session.add(probe_user)
        db_session.flush()

        # 2. Execute SQL statement that triggers DB-level constraint failure (IntegrityError)
        db_session.execute(text("INSERT INTO users (id, email) VALUES (NULL, NULL)"))
        db_session.flush()
        return 200, {"success": True}

    # Execute should catch IntegrityError, rollback savepoint, mark FAILED, and re-raise
    with pytest.raises(IntegrityError):
        service.execute(
            user_id=customer_user.id,
            key=key,
            endpoint=endpoint,
            request_data=payload,
            operation=failing_db_operation
        )

    # 1. Verify partial mutation was rolled back by SAVEPOINT
    persisted_user = db_session.query(User).filter_by(email=probe_email).first()
    assert persisted_user is None, "Partial business mutation should have been rolled back by SAVEPOINT!"

    # 2. Verify session remains usable by running a normal query without PendingRollbackError
    record = db_session.query(IdempotencyRecord).filter_by(user_id=customer_user.id, key=key).one()
    assert record.status == "FAILED"
    assert record.response_code == 500


def test_idempotency_retry_after_failed(db_session: Session, customer_user):
    """Verify that a FAILED idempotency record permits clean retry and succeeds."""
    from app.models.idempotency import IdempotencyRecord

    service = IdempotencyService(db_session)
    key = f"idemp_retry_{uuid.uuid4().hex}"
    endpoint = "/api/v1/payments/initiate"
    payload = {"action": "retry_test"}

    should_fail = True

    def operation():
        if should_fail:
            raise ValueError("Transient external service failure")
        return 200, {"result": "success_on_retry"}

    # 1. First execution fails with business exception
    with pytest.raises(ValueError):
        service.execute(
            user_id=customer_user.id,
            key=key,
            endpoint=endpoint,
            request_data=payload,
            operation=operation
        )

    record = db_session.query(IdempotencyRecord).filter_by(user_id=customer_user.id, key=key).one()
    assert record.status == "FAILED"

    # 2. Retry the same request - now operation succeeds
    should_fail = False
    code, body, is_cached = service.execute(
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        request_data=payload,
        operation=operation
    )

    assert code == 200
    assert body["result"] == "success_on_retry"
    assert is_cached is False

    # Status must now be COMMITTED
    db_session.refresh(record)
    assert record.status == "COMMITTED"
    assert record.response_code == 200

    # 3. Third execution - must replay from cache without re-executing
    code_c, body_c, is_cached_c = service.execute(
        user_id=customer_user.id,
        key=key,
        endpoint=endpoint,
        request_data=payload,
        operation=operation
    )
    assert code_c == 200
    assert body_c == body
    assert is_cached_c is True

