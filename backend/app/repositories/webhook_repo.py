from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.webhook import ProcessedWebhookEvent


class WebhookRepository:
    """Repository for recording processed external webhook events idempotently."""

    def __init__(self, db: Session):
        self.db = db

    def get_event(self, gateway: str, event_id: str) -> ProcessedWebhookEvent | None:
        """Fetch an event by unique compound key (gateway, event_id)."""
        stmt = select(ProcessedWebhookEvent).where(
            ProcessedWebhookEvent.gateway == gateway,
            ProcessedWebhookEvent.event_id == event_id
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def create_event(self, event: ProcessedWebhookEvent) -> ProcessedWebhookEvent:
        self.db.add(event)
        self.db.flush()
        return event
