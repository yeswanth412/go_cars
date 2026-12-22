from typing import Any
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import RequireRole
from app.dependencies.transaction import IdempotentTransactionManager, get_db_transaction
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import PartyType, RecipientType, SettlementStatus
from app.models.ledger import FinancialTransactionLine
from app.models.settlement import Settlement
from app.models.user import User
from app.core.exceptions import IdempotencyConflictError, SettlementError
from app.repositories.settlement_repo import SettlementRepository
from app.schemas.financial import (
    AdminPostSettlementResponse,
    AdminSettlementAdjustmentRequest,
    AdminSettlementCreateRequest,
    AdminSettlementDetailResponse,
    AdminSettlementItemAllocateRequest,
    AdminSettlementSummaryResponse,
    AdminSettlementTransitionRequest,
    BookingSettlementBreakdown,
    PartnerDriverBalanceResponse,
    PartnerOwnerBalanceResponse,
    SettlementAdjustmentCreate,
    SettlementItemCreate,
    UnsettledBookingItem,
)
from app.services.settlement_service import SettlementService

router = APIRouter(prefix="/api/v1/admin", tags=["admin-settlements"])


def resolve_partner_type(db: Session, partner_id: int) -> RecipientType:
    """
    Authoritatively determine whether a partner user is an OWNER or DRIVER from domain records.
    Client cannot spoof or supply the partner type.
    """
    user = db.get(User, partner_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Partner user '{partner_id}' not found.",
        )

    # Check for active driver profile
    driver = db.query(DriverProfile).filter(DriverProfile.user_id == partner_id).first()
    if driver:
        return RecipientType.DRIVER

    # Check for car ownership
    car = db.query(Car).filter(Car.owner_id == partner_id).first()
    if car:
        return RecipientType.OWNER

    # Check for vehicle owner of record on bookings
    has_booking = db.query(Booking).filter(Booking.owner_of_record_id == partner_id).first()
    if has_booking:
        return RecipientType.OWNER

    # Check prior settlement records
    has_settlement = db.query(Settlement).filter(Settlement.recipient_id == partner_id).first()
    if has_settlement:
        return RecipientType(has_settlement.recipient_type)

    # Check ledger obligation lines
    has_line = db.query(FinancialTransactionLine).filter(
        FinancialTransactionLine.party_id == partner_id,
        FinancialTransactionLine.party_type.in_([PartyType.OWNER.value, PartyType.DRIVER.value])
    ).first()
    if has_line:
        return RecipientType.OWNER if has_line.party_type == PartyType.OWNER.value else RecipientType.DRIVER

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"User '{partner_id}' is not an active or recognized partner.",
    )


def validate_partner_eligibility(db: Session, recipient_id: int, recipient_type: RecipientType) -> None:
    """Validate that recipient user exists, is active, and is eligible for the requested partner role."""
    user = db.get(User, recipient_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recipient user '{recipient_id}' not found.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Recipient user '{recipient_id}' is inactive.",
        )

    if recipient_type == RecipientType.DRIVER:
        driver = db.query(DriverProfile).filter(DriverProfile.user_id == recipient_id).first()
        if not driver:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"User '{recipient_id}' is not eligible for recipient type DRIVER (no driver profile found).",
            )
    elif recipient_type == RecipientType.OWNER:
        car = db.query(Car).filter(Car.owner_id == recipient_id).first()
        has_booking = db.query(Booking).filter(Booking.owner_of_record_id == recipient_id).first()
        has_settlement = db.query(Settlement).filter(
            Settlement.recipient_id == recipient_id,
            Settlement.recipient_type == RecipientType.OWNER.value
        ).first()
        has_line = db.query(FinancialTransactionLine).filter(
            FinancialTransactionLine.party_id == recipient_id,
            FinancialTransactionLine.party_type == PartyType.OWNER.value
        ).first()
        if not (car or has_booking or has_settlement or has_line):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"User '{recipient_id}' is not eligible for recipient type OWNER (no registered vehicle or ownership records).",
            )


@router.get(
    "/partners/{partner_id}/balance",
    response_model=PartnerOwnerBalanceResponse | PartnerDriverBalanceResponse,
    summary="Get partner balance (Admin)",
)
def get_admin_partner_balance(
    partner_id: int,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve financial balance, payables, receivables, and headroom for a specific partner.
    Partner type is determined authoritatively by the server.
    """
    recipient_type = resolve_partner_type(db, partner_id)
    svc = SettlementService(db)
    return svc.get_partner_balance(
        recipient_id=partner_id,
        recipient_type=recipient_type,
    )


@router.get(
    "/settlements",
    response_model=list[AdminSettlementSummaryResponse],
    summary="List all partner settlements (Admin)",
)
def list_settlements(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    """Retrieve paginated settlement runs for administrative inspection."""
    svc = SettlementService(db)
    return svc.list_admin_settlements(limit=limit, offset=offset)


@router.get(
    "/settlements/unsettled",
    response_model=list[UnsettledBookingItem],
    status_code=status.HTTP_200_OK,
    summary="List completed bookings eligible or pending settlement",
)
def list_unsettled_bookings(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = SettlementService(db)
    return svc.list_unsettled_bookings(limit=limit, offset=offset)


@router.get(
    "/settlements/preview/{booking_id}",
    response_model=BookingSettlementBreakdown,
    status_code=status.HTTP_200_OK,
    summary="Preview settlement calculations for a booking without database writes",
)
def preview_booking_settlement(
    booking_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = SettlementService(db)
    try:
        return svc.preview_booking_settlement(booking_id=booking_id)
    except SettlementError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )


@router.post(
    "/settlements/bookings/{booking_id}/post",
    response_model=AdminPostSettlementResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Post internal settlement obligation for a completed booking to the General Ledger",
)
def post_booking_settlement(
    booking_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    svc = SettlementService(db)
    try:
        tx, breakdown = svc.post_booking_settlement_obligation(
            booking_id=booking_id,
            admin_user_id=admin_user.id,
        )
    except IdempotencyConflictError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except SettlementError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    return AdminPostSettlementResponse(
        booking_id=booking_id,
        financial_transaction_id=tx.id,
        reference_id=tx.reference_id,
        status="SETTLED",
        customer_hold_debited=breakdown.customer_hold_released,
        owner_payable_recorded=breakdown.net_owner_payable,
        driver_payable_recorded=breakdown.net_driver_payable,
        platform_revenue_recorded=breakdown.platform_commission_to_recognize,
        tax_payable_recorded=breakdown.tax_liability_to_recognize,
        promotional_subsidy_debited=breakdown.promotional_discount,
        created_at=tx.created_at,
    )


@router.get(
    "/settlements/{settlement_id}",
    response_model=AdminSettlementDetailResponse,
    summary="Get settlement detail (Admin)",
)
def get_settlement_detail(
    settlement_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    """Retrieve full detail view of a specific settlement run including items and adjustments."""
    svc = SettlementService(db)
    detail = svc.get_admin_settlement_detail(settlement_id)
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Settlement '{settlement_id}' not found.",
        )
    return detail


@router.post(
    "/settlements",
    response_model=AdminSettlementDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft partner settlement run",
)
def create_settlement(
    req: AdminSettlementCreateRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Create a new DRAFT partner settlement run.
    Currency is server-derived as INR. Financial totals and status cannot be client-supplied.
    """
    validate_partner_eligibility(db, req.recipient_id, req.recipient_type)

    manager = IdempotentTransactionManager(
        db=db,
        user_id=admin_user.id,
        key=req.idempotency_key,
        endpoint="/api/v1/admin/settlements",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        svc = SettlementService(db)
        settlement = svc.create_settlement_run(
            recipient_id=req.recipient_id,
            recipient_type=req.recipient_type,
            period_start=req.period_start,
            period_end=req.period_end,
            currency="INR",
        )
        detail = svc.get_admin_settlement_detail(settlement.id)
        if not detail:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to load created settlement detail.",
            )
        return status.HTTP_201_CREATED, detail.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.post(
    "/settlements/{settlement_id}/items",
    response_model=AdminSettlementDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Allocate an obligation ledger line to a draft settlement",
)
def allocate_settlement_item(
    settlement_id: uuid.UUID,
    req: AdminSettlementItemAllocateRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Allocate an obligation line to a draft settlement.
    Reuses existing Phase 4 Step 1 hardening and direction-neutral headroom checks.
    """
    existing = SettlementRepository(db).get_settlement_by_id(settlement_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Settlement '{settlement_id}' not found.",
        )

    manager = IdempotentTransactionManager(
        db=db,
        user_id=admin_user.id,
        key=req.idempotency_key,
        endpoint=f"/api/v1/admin/settlements/{settlement_id}/items",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        svc = SettlementService(db)
        svc.allocate_obligation_item(
            settlement_id=settlement_id,
            item_data=SettlementItemCreate(
                obligation_line_id=req.obligation_line_id,
                booking_id=req.booking_id,
                item_type=req.item_type,
                allocated_amount=req.allocated_amount,
            ),
        )
        detail = svc.get_admin_settlement_detail(settlement_id)
        if not detail:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to load settlement detail after allocation.",
            )
        return status.HTTP_201_CREATED, detail.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.post(
    "/settlements/{settlement_id}/adjustments",
    response_model=AdminSettlementDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an adjustment to a draft settlement",
)
def add_settlement_adjustment(
    settlement_id: uuid.UUID,
    req: AdminSettlementAdjustmentRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Add a manual or dispute adjustment to a draft settlement.
    Preserves recipient context and transaction linkage checks.
    """
    settlement = SettlementRepository(db).get_settlement_by_id(settlement_id)
    if not settlement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Settlement '{settlement_id}' not found.",
        )

    manager = IdempotentTransactionManager(
        db=db,
        user_id=admin_user.id,
        key=req.idempotency_key,
        endpoint=f"/api/v1/admin/settlements/{settlement_id}/adjustments",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        svc = SettlementService(db)
        svc.add_adjustment(
            adjustment_data=SettlementAdjustmentCreate(
                recipient_id=settlement.recipient_id,
                recipient_type=RecipientType(settlement.recipient_type),
                adjustment_type=req.adjustment_type,
                amount=req.amount,
                payout_effect=req.payout_effect,
                reason=req.reason,
                reference_id=req.reference_id,
                settlement_id=settlement_id,
                financial_transaction_id=req.financial_transaction_id,
            ),
        )
        detail = svc.get_admin_settlement_detail(settlement_id)
        if not detail:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to load settlement detail after adjustment.",
            )
        return status.HTTP_201_CREATED, detail.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)


@router.post(
    "/settlements/{settlement_id}/transition",
    response_model=AdminSettlementDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Transition settlement lifecycle state",
)
def transition_settlement(
    settlement_id: uuid.UUID,
    req: AdminSettlementTransitionRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Transition settlement status along allowed lifecycle paths.
    payout_reference is mandatory when transitioning to SETTLED.
    """
    settlement = SettlementRepository(db).get_settlement_by_id(settlement_id)
    if not settlement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Settlement '{settlement_id}' not found.",
        )

    manager = IdempotentTransactionManager(
        db=db,
        user_id=admin_user.id,
        key=req.idempotency_key,
        endpoint=f"/api/v1/admin/settlements/{settlement_id}/transition",
        payload=req.model_dump(mode="json"),
    )

    def op() -> tuple[int, dict[str, Any]]:
        svc = SettlementService(db)
        svc.transition_status(
            settlement_id=settlement_id,
            new_status=req.new_status,
            payout_reference=req.payout_reference,
        )
        detail = svc.get_admin_settlement_detail(settlement_id)
        if not detail:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to load settlement detail after transition.",
            )
        return status.HTTP_200_OK, detail.model_dump(mode="json")

    code, body, _ = manager.execute(op)
    return JSONResponse(status_code=code, content=body)



