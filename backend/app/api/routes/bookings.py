from typing import Any
import uuid
from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import get_current_user
from app.dependencies.transaction import get_db_transaction
from app.models.user import User
from app.schemas.booking import (
    BookingCancelRequest,
    BookingCancelResponse,
    BookingCreateRequest,
    BookingDetailResponse,
    BookingListItemResponse,
    BookingListResponse,
)
from app.services.booking_service import BookingService

router = APIRouter(prefix="/api/v1/bookings", tags=["bookings"])


@router.post(
    "",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create customer booking",
)
def create_booking(
    request: BookingCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Authoritative customer booking creation endpoint.
    Enforces row-level car locking, interval validation, overlap prevention,
    and immutable server-derived pricing snapshot without ledger side effects.
    """
    svc = BookingService(db)
    booking = svc.create_booking(
        customer_id=current_user.id,
        request=request,
    )
    return BookingDetailResponse.model_validate(booking)


@router.get(
    "/me",
    response_model=BookingListResponse,
    status_code=status.HTTP_200_OK,
    summary="List authenticated customer's bookings",
)
def list_my_bookings(
    limit: int = Query(default=20, ge=1, le=100, description="Page size limit"),
    offset: int = Query(default=0, ge=0, description="Pagination offset"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve paginated booking history for the authenticated customer.
    Customer identity is derived authoritatively from the JWT access token.
    Excludes sensitive owner/partner records, passwords, and internal accounting rows.
    """
    svc = BookingService(db)
    items, total = svc.list_customer_bookings(
        customer_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return BookingListResponse(
        items=[BookingListItemResponse.model_validate(b) for b in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{booking_id}",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer booking details",
)
def get_booking_detail(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve customer-safe details for a specific booking.
    Authorization: Customer must own the booking, or user must have ADMIN role.
    """
    svc = BookingService(db)
    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    booking = svc.get_booking_by_id(
        booking_id=booking_id,
        current_user_id=current_user.id,
        is_admin=is_admin,
    )
    return BookingDetailResponse.model_validate(booking)


@router.post(
    "/{booking_id}/cancel",
    response_model=BookingCancelResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel a booking prior to trip start",
)
def cancel_booking(
    booking_id: uuid.UUID,
    payload: BookingCancelRequest = Body(default_factory=BookingCancelRequest),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Cancel an existing booking prior to trip start.
    Technical cancellation transition under row-level lock.
    Allowed only for bookings in PENDING, AWAITING_PAYMENT, or CONFIRMED state.
    Mid-trip and terminal cancellations are strictly blocked.
    """
    svc = BookingService(db)
    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    booking = svc.cancel_booking(
        booking_id=booking_id,
        current_user_id=current_user.id,
        is_admin=is_admin,
        reason=payload.reason,
    )
    return BookingCancelResponse(
        booking_id=booking.id,
        status=booking.status,
        cancelled_at=booking.cancelled_at,
        cancellation_reason=booking.cancellation_reason,
        cancellation_fee=booking.cancellation_fee,
        refund_amount=booking.refund_amount,
        message="Booking successfully cancelled.",
    )
