import hashlib
import json
from typing import Any, Callable
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import IdempotencyConflictError, IdempotencyInProgressError
from app.models.idempotency import IdempotencyRecord
from app.repositories.idempotency_repo import IdempotencyRepository


class IdempotencyService:
    """
    Service for guaranteeing exact-once processing of financial operations.
    Enforces the (user_id, key) invariant using PostgreSQL row-level locks and states.

    Transaction Ownership:
    - The outer database transaction is owned by the request / caller session boundary.
    - IdempotencyService manages savepoints (nested transactions via db.begin_nested())
      around record creation and business operations.
    - On operation failure, the SAVEPOINT rolls back all partial business mutations
      and resets PostgreSQL transaction state to active, allowing the idempotency
      record to be cleanly marked as FAILED without session corruption.
    - The caller session commits on completion or handles final session teardown.
    """

    def __init__(self, db: Session):
        self.db = db
        self.repo = IdempotencyRepository(db)

    @staticmethod
    def compute_request_hash(data: Any) -> str:
        """Deterministically hash request payload using SHA-256."""
        if data is None:
            serialized = "{}"
        elif isinstance(data, (dict, list)):
            serialized = json.dumps(data, sort_keys=True, default=str)
        else:
            serialized = str(data)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def execute(
        self,
        user_id: int,
        key: str,
        endpoint: str,
        request_data: Any,
        operation: Callable[[], tuple[int, dict[str, Any]]]
    ) -> tuple[int, dict[str, Any], bool]:
        """
        Execute operation within an idempotency boundary.
        
        Returns:
            tuple of (response_code, response_body, is_cached_replay)
        
        Raises:
            IdempotencyInProgressError: If an identical operation is actively in-flight.
            IdempotencyConflictError: If the same key is reused with a different request payload.
        """
        req_hash = self.compute_request_hash(request_data)

        # 1. Check for existing record
        existing = self.repo.get_record(user_id=user_id, key=key, for_update=True)

        if existing:
            # Verify payload hash consistency
            if existing.request_hash != req_hash:
                raise IdempotencyConflictError(
                    f"Idempotency key '{key}' was previously used with a different request payload."
                )

            if existing.status == "COMMITTED":
                return existing.response_code or 200, existing.response_body or {}, True

            if existing.status == "STARTED":
                raise IdempotencyInProgressError(
                    f"A request with idempotency key '{key}' is currently being processed."
                )

            # If FAILED, we permit retry by transitioning back to STARTED
            existing.status = "STARTED"
            record = existing
            self.db.flush()
        else:
            # 2. Create new STARTED record inside a SAVEPOINT to protect outer session if a concurrent insert occurs
            record = IdempotencyRecord(
                user_id=user_id,
                key=key,
                endpoint=endpoint,
                request_hash=req_hash,
                status="STARTED"
            )
            try:
                with self.db.begin_nested():
                    self.repo.create_record(record)
                    self.db.flush()
            except IntegrityError:
                # Concurrent race condition caught by DB unique constraint on (user_id, key).
                # The savepoint automatically rolled back the failed INSERT, keeping session usable!
                existing = self.repo.get_record(user_id=user_id, key=key, for_update=True)
                if existing and existing.status == "COMMITTED":
                    return existing.response_code or 200, existing.response_body or {}, True
                raise IdempotencyInProgressError(
                    f"Concurrent operation detected for key '{key}'."
                )

        # 3. Execute the underlying financial operation inside a SAVEPOINT
        try:
            with self.db.begin_nested():
                code, body = operation()
                self.db.flush()
            # On success, mark COMMITTED in the outer transaction
            self.repo.mark_committed(record, response_code=code, response_body=body)
            self.db.flush()
            return code, body, False
        except Exception as exc:
            # SAVEPOINT rollback has discarded any partial mutations made by operation()
            # and restored the PostgreSQL transaction to a clean, usable state.
            self.repo.mark_failed(record, response_code=500, response_body={"error": str(exc)})
            self.db.flush()
            raise exc
