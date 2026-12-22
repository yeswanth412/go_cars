from typing import Any
import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import RequireRole, get_current_user
from app.dependencies.transaction import get_db_transaction
from app.models.user import User
from app.schemas.notification import NotificationListResponse, NotificationResponse
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/api/v1", tags=["notifications"])


@router.get(
    "/notifications/me",
    response_model=NotificationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List notifications for the authenticated user",
)
def list_my_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    svc = NotificationService(db)
    items, total = svc.list_user_notifications(user_id=current_user.id, limit=limit, offset=offset)
    return NotificationListResponse(
        items=[NotificationResponse.model_validate(n) for n in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/admin/notifications",
    response_model=NotificationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin: list all platform notifications with delivery status",
)
def admin_list_notifications(
    status_filter: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = NotificationService(db)
    items, total = svc.list_all_notifications(
        status_filter=status_filter,
        event_type=event_type,
        channel=channel,
        limit=limit,
        offset=offset,
    )
    return NotificationListResponse(
        items=[NotificationResponse.model_validate(n) for n in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/admin/notifications/{notification_id}/retry",
    response_model=NotificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin: safely retry a failed notification",
)
def admin_retry_notification(
    notification_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    svc = NotificationService(db)
    notif = svc.retry_notification(notification_id=notification_id)
    return NotificationResponse.model_validate(notif)
