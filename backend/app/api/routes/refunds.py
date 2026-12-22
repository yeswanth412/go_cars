from typing import Any
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user, require_booking_customer
from app.dependencies.transaction import IdempotentTransactionManager, get_db_transaction
from app.db.database import get_db
from app.models.user import User
from app.repositories.booking_repo import BookingRepository
from app.repositories.payment_repo import PaymentRepository
from app.schemas.financial import (
    AdminRefundResponse,
    CustomerRefundResponse,
    RefundAllocationCreate,
    RefundRequest,
)
from app.services.refund_service import RefundService

router = APIRouter(prefix="/api/v1/refunds", tags=["refunds"])


@router.get(
    "/booking/{booking_id}",
    response_model=list[CustomerRefundResponse],
    status_code=status.HTTP_200_OK,
    summary="List refunds for a booking",
)
def get_booking_refunds(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve refund records associated with a booking.
    Customers may view refunds on their own bookings; Admins may view any booking's refunds.
    """
    booking = BookingRepository(db).get_by_id(booking_id)
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Booking '{booking_id}' not found.",
        )

    require_booking_customer(booking, current_user)
    refunds = PaymentRepository(db).get_refunds_for_booking(booking_id)
    return [CustomerRefundResponse.model_validate(r) for r in refunds]


@router.post(
    "",
    response_model=CustomerRefundResponse,
    status_code=status.HTTP_200_OK,
    summary="Process customer refund",
)
def process_refund(
    req: RefundRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Process refund for an authorized booking allocating across previous payments.
    Customers may only refund their own bookings; Admins may refund any booking.
    """
    booking = BookingRepository(db).get_by_id(req.booking_id)
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Booking '{req.booking_id}' not found.",
        )

    # Customer authorization (Customer ownership or Admin)
    require_booking_customer(booking, current_user)
    actor_role = getattr(current_user, "current_role", current_user.role)
    if actor_role == "CAR_OWNER":
        actor_role = "OWNER"

    manager = IdempotentTransactionManager(
        db=db,
        user_id=current_user.id,
        key=req.idempotency_key,
        endpoint="/api/v1/refunds",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        service = RefundService(db)
        allocations = (
            [
                RefundAllocationCreate(
                    payment_id=a.payment_id,
                    allocated_amount=a.allocated_amount,
                )
                for a in req.allocations
            ]
            if req.allocations is not None
            else None
        )

        refund = service.process_refund(
            booking_id=req.booking_id,
            amount=req.amount,
            reason=req.reason,
            idempotency_key=req.idempotency_key,
            allocations=allocations,
            actor_role=actor_role,
        )

        if actor_role == "ADMIN":
            dto = AdminRefundResponse.model_validate(refund)
        else:
            dto = CustomerRefundResponse.model_validate(refund)

        return status.HTTP_200_OK, dto.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)
