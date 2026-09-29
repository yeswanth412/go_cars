from datetime import datetime, timezone
from typing import Any
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.idempotency import IdempotencyRecord


class IdempotencyRepository:
    """Repository for managing Idempotency records with database concurrency guards."""

    def __init__(self, db: Session):
        self.db = db

    def get_record(self, user_id: int, key: str, for_update: bool = False) -> IdempotencyRecord | None:
        """Fetch record by (user_id, key), optionally with row-level locking."""
        stmt = select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.key == key
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.execute(stmt).scalar_one_or_none()

    def create_record(self, record: IdempotencyRecord) -> IdempotencyRecord:
        self.db.add(record)
        self.db.flush()
        return record

    def mark_committed(
        self,
        record: IdempotencyRecord,
        response_code: int = 200,
        response_body: dict[str, Any] | None = None
    ) -> IdempotencyRecord:
        record.status = "COMMITTED"
        record.response_code = response_code
        record.response_body = response_body
        record.completed_at = datetime.now(timezone.utc)
        self.db.flush()
        return record

    def mark_failed(
        self,
        record: IdempotencyRecord,
        response_code: int = 500,
        response_body: dict[str, Any] | None = None
    ) -> IdempotencyRecord:
        record.status = "FAILED"
        record.response_code = response_code
        record.response_body = response_body
        record.completed_at = datetime.now(timezone.utc)
        self.db.flush()
        return record
