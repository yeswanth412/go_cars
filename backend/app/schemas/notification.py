from datetime import datetime
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: int
    channel: str
    event_type: str
    recipient: str
    subject: str | None = None
    body: str
    template_name: str
    template_context: dict[str, Any]
    status: str
    provider_name: str
    provider_message_id: str | None = None
    idempotency_key: str
    attempt_count: int
    max_attempts: int
    last_error: str | None = None
    sent_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class NotificationListResponse(BaseModel):
    items: list[NotificationResponse]
    total: int
    limit: int
    offset: int
