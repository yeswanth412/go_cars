from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Callable
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.webhook import ProcessedWebhookEvent
from app.repositories.webhook_repo import WebhookRepository


class WebhookService:
    """
    Service managing incoming gateway webhooks with strict idempotency and SHA-256 payload hashing.
    Never stores raw JSON payload in processed_webhook_events table.
    """

    def __init__(self, db: Session):
        self.db = db
        self.repo = WebhookRepository(db)

    @staticmethod
    def compute_payload_hash(payload: Any) -> str:
        """Compute SHA-256 hex digest of webhook payload."""
        if isinstance(payload, (dict, list)):
            serialized = json.dumps(payload, sort_keys=True, default=str)
        elif isinstance(payload, bytes):
            return hashlib.sha256(payload).hexdigest()
        else:
            serialized = str(payload)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def process_webhook_event(
        self,
        gateway: str,
        event_id: str,
        event_type: str,
        payload: Any,
        handler: Callable[[dict[str, Any]], None] | None = None
    ) -> tuple[bool, str]:
        """
        Idempotently process an incoming webhook.
        
        Transaction Semantics:
        - Deduplication check (gateway, event_id).
        - Executes domain handler first within a savepoint (db.begin_nested()).
        - Only upon handler success is the ProcessedWebhookEvent persisted.
        - If handler fails, savepoint rolls back all handler mutations, the event
          is NOT marked processed, and the exception is re-raised so the gateway can retry.
        
        Returns:
            tuple (is_new_event, message)
        """
        payload_hash = self.compute_payload_hash(payload)

        # 1. Check if event was previously processed
        existing = self.repo.get_event(gateway=gateway, event_id=event_id)
        if existing:
            return False, f"Webhook event '{event_id}' from '{gateway}' was already processed at {existing.processed_at}."

        # 2. Atomically execute domain handler and persist event within a SAVEPOINT
        try:
            with self.db.begin_nested():
                if handler:
                    payload_dict = payload if isinstance(payload, dict) else {}
                    handler(payload_dict)
                    self.db.flush()

                event = ProcessedWebhookEvent(
                    gateway=gateway,
                    event_id=event_id,
                    event_type=event_type,
                    payload_hash=payload_hash,
                    processed_at=datetime.now(timezone.utc)
                )
                self.repo.create_event(event)
                self.db.flush()
        except IntegrityError:
            # Concurrent race condition caught by DB unique constraint on (gateway, event_id)
            return False, f"Concurrent duplicate webhook event '{event_id}' detected."
        except Exception as exc:
            # If handler fails, savepoint rolls back completely.
            # Neither handler side effects nor the event record persist, keeping the event retryable!
            raise exc

        return True, f"Webhook event '{event_id}' successfully processed."
