from collections.abc import Generator
from typing import Any, Callable
import logging
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.services.idempotency_service import IdempotencyService

logger = logging.getLogger("gocars.transaction")


def get_db_transaction() -> Generator[Session, None, None]:
    """
    FastAPI dependency managing the request-level database transaction boundary.
    - Clean completion: commits the transaction.
    - Unhandled exception: rolls back all uncommitted mutations.
    - Always safely closes the session.
    """
    db: Session = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.debug("Request transaction rolled back due to: %s", exc)
        raise
    finally:
        db.close()


class IdempotentTransactionManager:
    """
    Coordinates idempotency execution within the request-level transaction boundary.
    Services and managers do NOT issue independent commits; the request boundary
    owns commit/rollback.
    
    In the single-session transaction architecture:
    1. On clean exit: request transaction commits both business mutations and
       COMMITTED idempotency status atomically. Zero crash window between business
       mutation and idempotency commit.
    2. On failure: SAVEPOINT rolls back business mutations; session rollback
       discards dirty state.
    """

    def __init__(
        self,
        db: Session,
        user_id: int,
        key: str,
        endpoint: str,
        payload: Any
    ):
        self.db = db
        self.user_id = user_id
        self.key = key
        self.endpoint = endpoint
        self.payload = payload
        self.service = IdempotencyService(db)

    def execute(
        self,
        operation: Callable[[], tuple[int, dict[str, Any]]]
    ) -> tuple[int, dict[str, Any], bool]:
        """Execute operation delegating to verified Stage 3.2 IdempotencyService."""
        return self.service.execute(
            user_id=self.user_id,
            key=self.key,
            endpoint=self.endpoint,
            request_data=self.payload,
            operation=operation
        )
