from typing import Any
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import PaymentValidationError
from app.db.database import get_db
from app.dependencies.auth import (
    RequireRole,
    get_current_user,
    require_booking_customer,
    require_booking_driver,
)
from app.dependencies.transaction import IdempotentTransactionManager, get_db_transaction
from app.models.user import User
from app.repositories.booking_repo import BookingRepository
from app.repositories.payment_repo import PaymentRepository
from app.schemas.financial import (
    CustomerPaymentResponse,
    DemoPaymentOutcomeRequest,
    DirectDriverCollectionRequest,
    DriverCollectionResponse,
    PaymentConfirmRequest,
    PaymentGatewayConfigResponse,
    PaymentInitiateRequest,
)
from app.services.payment_reconciliation_service import PaymentReconciliationService
from app.services.payment_service import PaymentService

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])


@router.get(
    "/config",
    response_model=PaymentGatewayConfigResponse,
    status_code=status.HTTP_200_OK,
    summary="Get public payment gateway configuration",
)
def get_payment_config() -> Any:
    """
    Return public gateway configuration for client-side checkout.
    Never returns secrets, webhook credentials, or private keys.
    """
    provider = settings.payment_gateway_provider.upper()
    key_id = settings.razorpay_key_id if provider == "RAZORPAY" else None
    return PaymentGatewayConfigResponse(
        provider=provider,
        key_id=key_id,
        currency="INR",
        sandbox_mode=(settings.environment.lower() != "production"),
    )


@router.post(
    "/initiate",
    response_model=CustomerPaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Initiate online payment intent",
)
def initiate_payment(
    req: PaymentInitiateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Initiate an online payment order against an authorized booking.
    The authoritative amount is strictly derived server-side from booking state.
    """
    booking = BookingRepository(db).get_by_id(req.booking_id)
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Booking '{req.booking_id}' not found.",
        )

    # Enforce customer ownership (Customer A cannot pay for Customer B's booking)
    require_booking_customer(booking, current_user)

    manager = IdempotentTransactionManager(
        db=db,
        user_id=current_user.id,
        key=req.idempotency_key,
        endpoint="/api/v1/payments/initiate",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        service = PaymentService(db)
        payment = service.initiate_online_payment(
            booking_id=req.booking_id,
            user_id=booking.customer_id,
            stage=req.stage,
            gateway=req.gateway,
            idempotency_key=req.idempotency_key,
            payment_method=req.payment_method,
        )
        dto = CustomerPaymentResponse.model_validate(payment)
        return status.HTTP_201_CREATED, dto.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.post(
    "/confirm",
    response_model=CustomerPaymentResponse,
    status_code=status.HTTP_200_OK,
    summary="Confirm captured gateway payment",
)
def confirm_payment(
    req: PaymentConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Confirm and verify captured payment from external gateway, posting to General Ledger.
    """
    payment = PaymentRepository(db).get_payment_by_id(req.payment_id)
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment '{req.payment_id}' not found.",
        )

    # Enforce payment ownership (payer or admin)
    if getattr(current_user, "current_role", "CUSTOMER") != "ADMIN" and payment.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you are not authorized to confirm this payment.",
        )

    idempotency_key = f"confirm_{req.payment_id}_{req.gateway_payment_id}"
    manager = IdempotentTransactionManager(
        db=db,
        user_id=current_user.id,
        key=idempotency_key,
        endpoint="/api/v1/payments/confirm",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        service = PaymentService(db)
        payment_rec = service.confirm_online_payment(
            payment_id=req.payment_id,
            gateway_payment_id=req.gateway_payment_id,
            gateway_order_id=req.gateway_order_id,
            gateway_signature=req.gateway_signature,
        )
        dto = CustomerPaymentResponse.model_validate(payment_rec)
        return status.HTTP_200_OK, dto.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.post(
    "/{payment_id}/demo-outcome",
    response_model=CustomerPaymentResponse,
    status_code=status.HTTP_200_OK,
    summary="Simulate explicit Demo Payment outcome (SUCCESS, FAILED, CANCELLED, PENDING)",
)
def simulate_demo_payment_outcome(
    payment_id: uuid.UUID,
    req: DemoPaymentOutcomeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Process an explicit simulated demo checkout outcome for local/demo MOCK payments.
    Booking confirmation and GL ledger capture occur strictly on SUCCESS only.
    """
    payment = PaymentRepository(db).get_payment_by_id(payment_id)
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment '{payment_id}' not found.",
        )

    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    if not is_admin and payment.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you are not authorized to process this demo payment.",
        )

    idem_key = req.idempotency_key or f"demo_outcome_{payment_id}_{req.outcome}"
    manager = IdempotentTransactionManager(
        db=db,
        user_id=current_user.id,
        key=idem_key,
        endpoint=f"/api/v1/payments/{payment_id}/demo-outcome",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        service = PaymentService(db)
        updated = service.process_demo_payment_outcome(
            payment_id=payment_id,
            outcome=req.outcome,
            payment_method=req.payment_method,
            failure_reason=req.failure_reason,
        )
        dto = CustomerPaymentResponse.model_validate(updated)
        return status.HTTP_200_OK, dto.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.post(
    "/driver-collect",
    response_model=DriverCollectionResponse,
    status_code=status.HTTP_200_OK,
    summary="Record direct driver cash collection",
)
def driver_collect(
    req: DirectDriverCollectionRequest,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Record offline cash collection by the assigned driver partner for a WITH_DRIVER booking.
    """
    booking = BookingRepository(db).get_by_id(req.booking_id)
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Booking '{req.booking_id}' not found.",
        )

    if booking.booking_type != "WITH_DRIVER":
        raise PaymentValidationError("Direct driver collection is only permitted for WITH_DRIVER bookings.")

    # Enforce assigned driver authorization
    require_booking_driver(booking, current_user)

    manager = IdempotentTransactionManager(
        db=db,
        user_id=current_user.id,
        key=req.idempotency_key,
        endpoint="/api/v1/payments/driver-collect",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        service = PaymentService(db)
        payment = service.record_direct_driver_collection(
            booking_id=req.booking_id,
            driver_user_id=current_user.id,
            idempotency_key=req.idempotency_key,
            collected_amount=req.collected_amount,
        )
        dto = DriverCollectionResponse.model_validate(payment)
        return status.HTTP_200_OK, dto.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.get(
    "/reconciliation",
    status_code=status.HTTP_200_OK,
    summary="Audit payment discrepancies across gateway records (Admin only)",
)
def audit_payment_discrepancies(
    limit: int = 50,
    current_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Scan bounded batch of payments for discrepancies between internal records and gateway.
    """
    service = PaymentReconciliationService(db)
    discrepancies = service.audit_discrepancies(limit=limit)
    return {"discrepancies": discrepancies, "count": len(discrepancies)}


@router.post(
    "/reconcile/{payment_id}",
    status_code=status.HTTP_200_OK,
    summary="Reconcile individual payment with gateway (Admin only)",
)
def reconcile_single_payment(
    payment_id: str,
    auto_repair: bool = True,
    current_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Audit and optionally auto-repair a single payment record against gateway state.
    """
    service = PaymentReconciliationService(db)
    result = service.reconcile_payment(payment_id=payment_id, auto_repair=auto_repair)
    return result


@router.get(
    "/booking/{booking_id}",
    response_model=list[CustomerPaymentResponse],
    status_code=status.HTTP_200_OK,
    summary="Get payment history for a booking",
)
def get_booking_payments(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve payment transactions for a specific booking.
    Enforces participant authorization (customer, driver, owner, or admin).
    """
    booking = BookingRepository(db).get_by_id(booking_id)
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Booking '{booking_id}' not found.",
        )

    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    is_participant = (
        booking.customer_id == current_user.id
        or booking.driver_id == current_user.id
        or booking.owner_of_record_id == current_user.id
    )
    if not is_participant and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you do not have permission to view payments for this booking.",
        )

    payments = PaymentRepository(db).get_payments_for_booking(booking_id)
    return [CustomerPaymentResponse.model_validate(p) for p in payments]


@router.get(
    "/{payment_id}",
    response_model=CustomerPaymentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer payment status and transaction details",
)
def get_payment_detail(
    payment_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve customer-safe details and current status for a specific payment intent.
    Enforces authorization: payer, booking participants, or admin.
    """
    payment = PaymentRepository(db).get_payment_by_id(payment_id)
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment '{payment_id}' not found.",
        )

    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    if not is_admin and payment.user_id != current_user.id:
        booking = BookingRepository(db).get_by_id(payment.booking_id)
        if not booking or (booking.driver_id != current_user.id and booking.owner_of_record_id != current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you do not have permission to view this payment.",
            )

    return CustomerPaymentResponse.model_validate(payment)

