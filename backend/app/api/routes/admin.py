from typing import Any
import uuid
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import RequireRole
from app.dependencies.transaction import get_db_transaction
from app.models.user import User
from app.schemas.admin import (
    AdminDriverDecisionResponse,
    AdminDriverRejectRequest,
    AdminDriverReviewItem,
    AdminPendingDriversResponse,
)
from app.schemas.booking import BookingDetailResponse
from app.schemas.dispatch import (
    AdminDispatchCreateRequest,
    AdminDriverAssignRequest,
    AdminDriverReassignRequest,
    DispatchOfferResponse,
)
from app.schemas.payout import (
    PayoutItemResponse,
    PayoutReconciliationRequest,
    PayoutReconciliationResponse,
    PayoutRunCreateRequest,
    PayoutRunResponse,
)
from app.schemas.trip import TripDamageReviewRequest, TripReturnResponse
from app.services.trip_service import TripService
from app.schemas.verification import (
    AdminCarReviewItem,
    AdminDecisionRequest,
    CustomerVerificationResponse,
)
from app.schemas.owner import (
    AdminCarDocumentVerifyRequest,
    AdminOwnerReviewItem,
    OwnerCarDocumentResponse,
    OwnerProfileResponse,
)
from app.schemas.customer import (
    AdminSupportTicketUpdateRequest,
    SupportMessageCreateRequest,
    SupportMessageResponse,
    SupportTicketListResponse,
    SupportTicketResponse,
)
from app.services.admin_driver_service import AdminDriverService
from app.services.dispatch_service import DispatchService
from app.services.payout_service import PayoutService
from app.services.support_service import SupportService
from app.services.verification_service import VerificationService

router = APIRouter(prefix="/api/v1/admin", tags=["admin-verification"])


# --- Driver Verification ---

@router.get(
    "/drivers/pending",
    response_model=AdminPendingDriversResponse,
    status_code=status.HTTP_200_OK,
    summary="List pending driver verification applications",
)
def list_pending_drivers(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = AdminDriverService(db)
    return service.list_pending_drivers(limit=limit, offset=offset)


@router.get(
    "/drivers/{driver_id}",
    response_model=AdminDriverReviewItem,
    status_code=status.HTTP_200_OK,
    summary="Get review details for a driver verification application",
)
def get_driver_review(
    driver_id: str,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = AdminDriverService(db)
    return service.get_driver_review(driver_identifier=driver_id)


@router.post(
    "/drivers/{driver_id}/verify",
    response_model=AdminDriverDecisionResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve driver verification application",
)
def verify_driver(
    driver_id: str,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = AdminDriverService(db)
    return service.verify_driver(driver_identifier=driver_id, admin_user_id=admin_user.id)


@router.post(
    "/drivers/{driver_id}/reject",
    response_model=AdminDriverDecisionResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject driver verification application",
)
def reject_driver(
    driver_id: str,
    req: AdminDriverRejectRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    reason = req.reason if req else None
    service = AdminDriverService(db)
    return service.reject_driver(
        driver_identifier=driver_id,
        reason=reason,
        admin_user_id=admin_user.id,
    )


# --- Vehicle Attachment Verification ---

@router.get(
    "/cars/pending",
    response_model=list[AdminCarReviewItem],
    status_code=status.HTTP_200_OK,
    summary="List pending vehicle attachment verification applications",
)
def list_pending_cars(
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = VerificationService()
    return service.list_pending_cars(db)


@router.post(
    "/cars/{car_id}/approve",
    response_model=AdminCarReviewItem,
    status_code=status.HTTP_200_OK,
    summary="Approve vehicle listing and activate public availability",
)
def approve_car(
    car_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService()
    return service.approve_car(car_id=car_id, admin_user_id=admin_user.id, db=db)


@router.post(
    "/cars/{car_id}/reject",
    response_model=AdminCarReviewItem,
    status_code=status.HTTP_200_OK,
    summary="Reject vehicle listing application",
)
def reject_car(
    car_id: uuid.UUID,
    req: AdminDecisionRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    reason = req.reason if req else None
    service = VerificationService()
    return service.reject_car(car_id=car_id, reason=reason, admin_user_id=admin_user.id, db=db)


@router.post(
    "/cars/{car_id}/suspend",
    response_model=AdminCarReviewItem,
    status_code=status.HTTP_200_OK,
    summary="Suspend vehicle from public availability",
)
def suspend_car(
    car_id: uuid.UUID,
    req: AdminDecisionRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    reason = req.reason if req else None
    service = VerificationService()
    return service.suspend_car(car_id=car_id, reason=reason, admin_user_id=admin_user.id, db=db)


@router.post(
    "/cars/{car_id}/reactivate",
    response_model=AdminCarReviewItem,
    status_code=status.HTTP_200_OK,
    summary="Reactivate suspended vehicle for public availability",
)
def reactivate_car(
    car_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService()
    return service.reactivate_car(car_id=car_id, admin_user_id=admin_user.id, db=db)


@router.post(
    "/cars/{car_id}/documents/{doc_id}/verify",
    response_model=OwnerCarDocumentResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify or reject a car compliance document",
)
def verify_car_document(
    car_id: uuid.UUID,
    doc_id: uuid.UUID,
    req: AdminCarDocumentVerifyRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService()
    doc = service.verify_car_document(
        car_id=car_id,
        doc_id=doc_id,
        is_approved=req.is_approved,
        reason=req.reason,
        admin_user_id=admin_user.id,
        db=db,
    )
    return OwnerCarDocumentResponse.model_validate(doc)


# --- Owner Profile Verification & Account Lifecycle ---

@router.get(
    "/owners/pending",
    response_model=list[AdminOwnerReviewItem],
    status_code=status.HTTP_200_OK,
    summary="List pending owner onboarding profiles",
)
def list_pending_owners(
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = VerificationService()
    return service.list_pending_owners(db)


@router.post(
    "/owners/{owner_id}/approve",
    response_model=OwnerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve owner onboarding profile",
)
def approve_owner(
    owner_id: int,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService()
    profile = service.approve_owner(owner_id=owner_id, admin_user_id=admin_user.id, db=db)
    return OwnerProfileResponse.model_validate(profile)


@router.post(
    "/owners/{owner_id}/reject",
    response_model=OwnerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject owner onboarding profile",
)
def reject_owner(
    owner_id: int,
    req: AdminDecisionRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    reason = req.reason if req else None
    service = VerificationService()
    profile = service.reject_owner(owner_id=owner_id, reason=reason, admin_user_id=admin_user.id, db=db)
    return OwnerProfileResponse.model_validate(profile)


@router.post(
    "/owners/{owner_id}/suspend",
    status_code=status.HTTP_200_OK,
    summary="Suspend vehicle owner and all fleet vehicles",
)
def suspend_owner(
    owner_id: int,
    req: AdminDecisionRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    reason = req.reason if req else None
    service = VerificationService()
    user = service.suspend_owner(owner_id=owner_id, reason=reason, admin_user_id=admin_user.id, db=db)
    return {
        "message": f"Owner '{owner_id}' and all associated vehicles have been suspended.",
        "user_id": user.id,
        "is_active": user.is_active,
    }


@router.post(
    "/owners/{owner_id}/reactivate",
    status_code=status.HTTP_200_OK,
    summary="Reactivate suspended vehicle owner account",
)
def reactivate_owner(
    owner_id: int,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService()
    user = service.reactivate_owner(owner_id=owner_id, admin_user_id=admin_user.id, db=db)
    return {
        "message": f"Owner '{owner_id}' has been reactivated.",
        "user_id": user.id,
        "is_active": user.is_active,
    }


# --- Customer Driving Verification ---

@router.get(
    "/customers/pending",
    response_model=list[CustomerVerificationResponse],
    status_code=status.HTTP_200_OK,
    summary="List pending customer driving verification applications",
)
def list_pending_customers(
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = VerificationService(db=db)
    return service.list_pending_customers(db=db)


@router.post(
    "/customers/{customer_id}/approve",
    response_model=CustomerVerificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve customer driving verification for SELF_DRIVE bookings",
)
def approve_customer_verification(
    customer_id: int,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService(db=db)
    return service.approve_customer_verification(
        customer_user_id=customer_id,
        admin_user_id=admin_user.id,
        db=db,
    )


@router.post(
    "/customers/{customer_id}/reject",
    response_model=CustomerVerificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject customer driving verification application",
)
def reject_customer_verification(
    customer_id: int,
    req: AdminDecisionRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    reason = req.reason if req else None
    service = VerificationService(db=db)
    return service.reject_customer_verification(
        customer_user_id=customer_id,
        reason=reason,
        admin_user_id=admin_user.id,
        db=db,
    )


# --- Driver Dispatch & Allocation Management ---

@router.post(
    "/bookings/{booking_id}/dispatch",
    response_model=list[DispatchOfferResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create and broadcast dispatch offers to eligible drivers for a booking",
)
def admin_dispatch_booking(
    booking_id: uuid.UUID,
    req: AdminDispatchCreateRequest | None = None,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DispatchService(db)
    driver_ids = req.driver_ids if req else None
    timeout_minutes = req.timeout_minutes if req else 15
    offers = service.create_dispatch_offers(
        booking_id=booking_id,
        driver_ids=driver_ids,
        timeout_minutes=timeout_minutes,
    )
    return [DispatchOfferResponse.model_validate(o) for o in offers]


@router.post(
    "/bookings/{booking_id}/assign-driver",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin directly assigns a driver to a confirmed booking",
)
def admin_assign_driver(
    booking_id: uuid.UUID,
    req: AdminDriverAssignRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DispatchService(db)
    booking = service.admin_assign_driver(
        booking_id=booking_id,
        driver_id=req.driver_id,
        admin_user_id=admin_user.id,
    )
    return BookingDetailResponse.model_validate(booking)


@router.post(
    "/bookings/{booking_id}/reassign-driver",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin reassigns an existing booking to a new driver with justification",
)
def admin_reassign_driver(
    booking_id: uuid.UUID,
    req: AdminDriverReassignRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DispatchService(db)
    booking = service.admin_reassign_driver(
        booking_id=booking_id,
        new_driver_id=req.new_driver_id,
        admin_user_id=admin_user.id,
        reason=req.reason,
    )
    return BookingDetailResponse.model_validate(booking)


# --- Partner Payout Runs & Banking Disbursement Management ---

@router.post(
    "/payouts/runs",
    response_model=PayoutRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new partner payout run aggregating eligible settlements",
)
def admin_create_payout_run(
    req: PayoutRunCreateRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = PayoutService(db)
    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=req.period_start,
        period_end=req.period_end,
        currency=req.currency,
        partner_type=req.partner_type,
        settlement_ids=req.settlement_ids,
    )
    resp = PayoutRunResponse.model_validate(run)
    resp.items_count = len(run.items)
    return resp


@router.get(
    "/payouts/runs",
    response_model=list[PayoutRunResponse],
    status_code=status.HTTP_200_OK,
    summary="List all partner payout runs",
)
def admin_list_payout_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    runs = service.list_payout_runs(status=status_filter, limit=limit, offset=offset)
    resps = []
    for r in runs:
        item = PayoutRunResponse.model_validate(r)
        item.items_count = len(r.items)
        resps.append(item)
    return resps


@router.get(
    "/payouts/runs/{payout_run_id}",
    response_model=PayoutRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Get details of a payout run with all child partner items",
)
def admin_get_payout_run(
    payout_run_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    run = service.get_payout_run(payout_run_id)
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payout run '{payout_run_id}' not found.",
        )
    resp = PayoutRunResponse.model_validate(run)
    resp.items = [PayoutItemResponse.model_validate(i) for i in run.items]
    resp.items_count = len(run.items)
    return resp


@router.post(
    "/payouts/runs/{payout_run_id}/approve",
    response_model=PayoutRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve a draft payout run for disbursement processing",
)
def admin_approve_payout_run(
    payout_run_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = PayoutService(db)
    run = service.approve_payout_run(
        payout_run_id=payout_run_id,
        admin_user_id=admin_user.id,
    )
    resp = PayoutRunResponse.model_validate(run)
    resp.items_count = len(run.items)
    return resp


@router.post(
    "/payouts/runs/{payout_run_id}/process",
    response_model=PayoutRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Process banking disbursement and post General Ledger entries for an approved run",
)
def admin_process_payout_run(
    payout_run_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = PayoutService(db)
    run = service.process_payout_run(
        payout_run_id=payout_run_id,
        admin_user_id=admin_user.id,
    )
    resp = PayoutRunResponse.model_validate(run)
    resp.items = [PayoutItemResponse.model_validate(i) for i in run.items]
    resp.items_count = len(run.items)
    return resp


@router.post(
    "/payouts/runs/{payout_run_id}/retry",
    response_model=PayoutRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Retry failed disbursement items in a partially settled or failed run",
)
def admin_retry_payout_run(
    payout_run_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = PayoutService(db)
    run = service.retry_failed_items(
        payout_run_id=payout_run_id,
        admin_user_id=admin_user.id,
    )
    resp = PayoutRunResponse.model_validate(run)
    resp.items = [PayoutItemResponse.model_validate(i) for i in run.items]
    resp.items_count = len(run.items)
    return resp


@router.get(
    "/payouts/runs/{payout_run_id}/export",
    status_code=status.HTTP_200_OK,
    summary="Export masked banking batch file for audit or partner handoff",
)
def admin_export_banking_batch(
    payout_run_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    return service.export_banking_batch(payout_run_id=payout_run_id)


@router.post(
    "/payouts/runs/{payout_run_id}/reconcile",
    response_model=PayoutReconciliationResponse,
    status_code=status.HTTP_200_OK,
    summary="Reconcile bank confirmation records against payout items",
)
def admin_reconcile_payout_run(
    payout_run_id: uuid.UUID,
    req: PayoutReconciliationRequest | None = Body(default=None),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = PayoutService(db)
    if req and req.confirmations:
        confirmations = [c.model_dump() for c in req.confirmations]
    else:
        run = service.get_payout_run(payout_run_id)
        if not run:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Payout run '{payout_run_id}' not found.",
            )
        confirmations = [
            {
                "banking_reference": item.banking_reference,
                "status": "SUCCESS" if item.status == "SETTLED" else "FAILED",
                "amount": item.net_amount,
            }
            for item in (run.items or [])
            if item.banking_reference
        ]
    return service.reconcile_banking_results(
        payout_run_id=payout_run_id,
        confirmations=confirmations,
        admin_user_id=admin_user.id,
    )


# --- Customer Support Administration ---

@router.get(
    "/support-tickets",
    response_model=SupportTicketListResponse,
    status_code=status.HTTP_200_OK,
    summary="List all customer support requests for administrative triage",
)
def admin_list_support_tickets(
    status_filter: str | None = Query(default=None, description="Filter by status (e.g. OPEN, IN_PROGRESS, RESOLVED, CLOSED)"),
    category_filter: str | None = Query(default=None, description="Filter by category (e.g. GENERAL, BOOKING, TRIP, PAYMENT)"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = SupportService(db)
    items, total = service.admin_list_tickets(
        limit=limit,
        offset=offset,
        status_filter=status_filter,
        category_filter=category_filter,
    )
    return SupportTicketListResponse(
        items=[SupportService.format_ticket_response(t) for t in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/support-tickets/{ticket_id}",
    response_model=SupportTicketResponse,
    status_code=status.HTTP_200_OK,
    summary="Get full details and conversation thread of a support request",
)
def admin_get_support_ticket(
    ticket_id: uuid.UUID,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = SupportService(db)
    ticket = service.get_ticket(ticket_id=ticket_id, user_id=admin_user.id, is_admin=True)
    return SupportService.format_ticket_response(ticket)


@router.patch(
    "/support-tickets/{ticket_id}",
    response_model=SupportTicketResponse,
    status_code=status.HTTP_200_OK,
    summary="Update support ticket status, priority, or administrative notes",
)
def admin_update_support_ticket(
    ticket_id: uuid.UUID,
    req: AdminSupportTicketUpdateRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = SupportService(db)
    ticket = service.admin_update_ticket(
        ticket_id=ticket_id,
        admin_user_id=admin_user.id,
        data=req,
    )
    return SupportService.format_ticket_response(ticket)


@router.post(
    "/support-tickets/{ticket_id}/messages",
    response_model=SupportMessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Reply as administrator to a customer support ticket",
)
def admin_add_support_ticket_message(
    ticket_id: uuid.UUID,
    req: SupportMessageCreateRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = SupportService(db)
    msg = service.add_message(ticket_id=ticket_id, sender=admin_user, data=req)
    sender_name = f"{admin_user.first_name} {admin_user.last_name} (Admin)"
    return SupportMessageResponse(
        id=msg.id,
        ticket_id=msg.ticket_id,
        sender_user_id=msg.sender_user_id,
        sender_name=sender_name,
        sender_role="ADMIN",
        message=msg.message,
        created_at=msg.created_at,
    )


# --- Admin Platform Visibility: Bookings, Payments, Refunds, Customer Directory & Operational Sweep ---

@router.get(
    "/bookings",
    status_code=status.HTTP_200_OK,
    summary="Admin: list platform bookings with payment, refund, and driver assignment visibility",
)
def admin_list_bookings(
    status_filter: str | None = Query(default=None),
    booking_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    from sqlalchemy import func, select
    from sqlalchemy.orm import selectinload
    from app.models.booking import Booking

    stmt = (
        select(Booking)
        .options(selectinload(Booking.car), selectinload(Booking.customer))
        .order_by(Booking.created_at.desc())
    )
    count_stmt = select(func.count(Booking.id))
    if status_filter:
        sf = status_filter.strip().upper()
        stmt = stmt.where(Booking.status == sf)
        count_stmt = count_stmt.where(Booking.status == sf)
    if booking_type:
        bt = booking_type.strip().upper()
        stmt = stmt.where(Booking.booking_type == bt)
        count_stmt = count_stmt.where(Booking.booking_type == bt)

    total = db.scalar(count_stmt) or 0
    rows = db.scalars(stmt.limit(limit).offset(offset)).all()
    items = []
    for b in rows:
        items.append({
            "id": str(b.id),
            "booking_type": b.booking_type,
            "status": b.status,
            "customer_id": b.customer_id,
            "customer_name": f"{b.customer.first_name} {b.customer.last_name}".strip() if b.customer else f"User #{b.customer_id}",
            "customer_email": b.customer.email if b.customer else "",
            "car_id": str(b.car_id) if b.car_id else None,
            "car_label": f"{b.car.year} {b.car.make} {b.car.model} ({b.car.license_plate})" if b.car else None,
            "driver_id": b.driver_id,
            "pickup_location": b.pickup_location,
            "dropoff_location": b.dropoff_location,
            "start_time": b.start_time.isoformat() if b.start_time else None,
            "end_time": b.end_time.isoformat() if b.end_time else None,
            "payment_stage": b.payment_stage,
            "customer_obligation_amount": str(b.customer_obligation_amount),
            "amount_paid": str(b.amount_paid),
            "amount_due": str(b.amount_due),
            "amount_refunded": str(b.amount_refunded),
            "created_at": b.created_at.isoformat() if b.created_at else None,
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get(
    "/payments",
    status_code=status.HTTP_200_OK,
    summary="Admin: list platform payment transactions",
)
def admin_list_payments(
    status_filter: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    from sqlalchemy import func, select
    from app.models.payment import Payment

    stmt = select(Payment).order_by(Payment.created_at.desc())
    count_stmt = select(func.count(Payment.id))
    if status_filter:
        sf = status_filter.strip().upper()
        stmt = stmt.where(Payment.status == sf)
        count_stmt = count_stmt.where(Payment.status == sf)

    total = db.scalar(count_stmt) or 0
    rows = db.scalars(stmt.limit(limit).offset(offset)).all()
    items = [
        {
            "id": str(p.id),
            "booking_id": str(p.booking_id),
            "user_id": p.user_id,
            "amount": str(p.amount),
            "currency": p.currency,
            "payment_stage": p.payment_stage,
            "payment_gateway": p.payment_gateway,
            "status": p.status,
            "gateway_order_id": p.gateway_order_id,
            "gateway_payment_id": p.gateway_payment_id,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in rows
    ]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get(
    "/refunds",
    status_code=status.HTTP_200_OK,
    summary="Admin: list platform refund transactions",
)
def admin_list_refunds(
    status_filter: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    from sqlalchemy import func, select
    from app.models.payment import Refund

    stmt = select(Refund).order_by(Refund.created_at.desc())
    count_stmt = select(func.count(Refund.id))
    if status_filter:
        sf = status_filter.strip().upper()
        stmt = stmt.where(Refund.status == sf)
        count_stmt = count_stmt.where(Refund.status == sf)

    total = db.scalar(count_stmt) or 0
    rows = db.scalars(stmt.limit(limit).offset(offset)).all()
    items = [
        {
            "id": str(r.id),
            "booking_id": str(r.booking_id),
            "amount": str(r.amount),
            "currency": r.currency,
            "reason": r.reason,
            "status": r.status,
            "gateway_refund_id": r.gateway_refund_id,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get(
    "/customers/directory",
    status_code=status.HTTP_200_OK,
    summary="Admin: list registered customers with KYC status and booking count",
)
def admin_list_customers_directory(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    from sqlalchemy import func, select
    from app.models.booking import Booking
    from app.models.verification import CustomerVerification

    total = db.scalar(select(func.count(User.id)).where(User.role == "CUSTOMER")) or 0
    users = db.scalars(
        select(User)
        .where(User.role == "CUSTOMER")
        .order_by(User.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    user_ids = [u.id for u in users]
    kyc_map: dict[int, CustomerVerification] = {}
    booking_counts: dict[int, int] = {}
    if user_ids:
        for kyc in db.scalars(
            select(CustomerVerification).where(CustomerVerification.user_id.in_(user_ids))
        ).all():
            kyc_map[kyc.user_id] = kyc
        for cid, cnt in db.execute(
            select(Booking.customer_id, func.count(Booking.id))
            .where(Booking.customer_id.in_(user_ids))
            .group_by(Booking.customer_id)
        ).all():
            booking_counts[cid] = int(cnt)

    items = []
    for u in users:
        kyc = kyc_map.get(u.id)
        items.append({
            "id": u.id,
            "first_name": u.first_name,
            "last_name": u.last_name,
            "email": u.email,
            "phone": u.phone,
            "is_active": u.is_active,
            "kyc_status": kyc.status if kyc else "NOT_STARTED",
            "license_number": kyc.license_number if kyc else None,
            "bookings_count": booking_counts.get(u.id, 0),
            "created_at": getattr(u, "created_at", None).isoformat() if getattr(u, "created_at", None) else None,
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.post(
    "/operations/sweep",
    status_code=status.HTTP_200_OK,
    summary="Admin: run operational sweep for stale pending payments and reconciliation audit",
)
def admin_run_operational_sweep(
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    from app.services.operational_runner import OperationalSweepService

    runner = OperationalSweepService(db)
    res = runner.execute_sweep(
        payment_expiry_limit=50,
        reconciliation_audit_limit=50,
        commit_on_success=False,
    )
    return {
        "status": res.status,
        "expired_payments_count": res.expired_payments_count,
        "discrepancies_audited_count": res.discrepancies_audited_count,
        "auto_repaired_count": res.auto_repaired_count,
        "manual_review_count": res.manual_review_count,
        "error_message": getattr(res, "error_message", None) or getattr(res, "error", None),
    }


@router.get(
    "/trips/damage-reviews",
    response_model=list[TripReturnResponse],
    status_code=status.HTTP_200_OK,
    summary="Admin: list vehicle return inspections with pending or reviewed damage claims",
)
def admin_list_damage_reviews(
    review_status: str | None = Query(default="PENDING_REVIEW", description="Filter by damage_review_status (e.g. PENDING_REVIEW, APPROVED, REJECTED)"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    from sqlalchemy import select
    from app.models.trip import TripReturn

    stmt = select(TripReturn).order_by(TripReturn.returned_at.desc())
    if review_status:
        stmt = stmt.where(TripReturn.damage_review_status == review_status.strip().upper())
    rows = db.execute(stmt.limit(limit).offset(offset)).scalars().all()
    return [TripReturnResponse.model_validate(r) for r in rows]


@router.post(
    "/trips/{booking_id}/damage-review",
    response_model=TripReturnResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin: approve or reject post-trip vehicle damage claim before completion",
)
def admin_review_trip_damage(
    booking_id: uuid.UUID,
    req: TripDamageReviewRequest,
    admin_user: User = Depends(RequireRole(["ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    svc = TripService(db)
    trip_return = svc.review_damage_inspection(
        booking_id=booking_id,
        admin_user=admin_user,
        req=req,
    )
    return TripReturnResponse.model_validate(trip_return)




