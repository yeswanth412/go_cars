from decimal import Decimal
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.db.database import get_db
from app.dependencies.auth import RequireRole
from app.dependencies.transaction import get_db_transaction
from app.models.booking import Booking
from app.models.user import User
from app.schemas.booking import (
    BookingDetailResponse,
    BookingListItemResponse,
    BookingListResponse,
)
from app.schemas.customer import (
    CustomerDriverItemResponse,
    CustomerDriverListResponse,
    CustomerProfileResponse,
    CustomerProfileUpdateRequest,
    CustomerTripDetailResponse,
    SupportMessageCreateRequest,
    SupportMessageResponse,
    SupportTicketCreateRequest,
    SupportTicketListResponse,
    SupportTicketResponse,
)
from app.schemas.trip import TripHandoffResponse, TripReturnResponse, TripTelemetryResponse
from app.schemas.verification import (
    CustomerVerificationResponse,
    CustomerVerificationSubmitRequest,
    OnboardingStatusResponse,
)
from app.services.booking_service import BookingService
from app.services.driver_service import DriverService
from app.services.support_service import SupportService
from app.services.trip_service import TripService
from app.services.verification_service import VerificationService

router = APIRouter(prefix="/api/v1/customer", tags=["customer"])


# --- Verification & Onboarding ---

@router.get(
    "/verification",
    response_model=CustomerVerificationResponse | None,
    status_code=status.HTTP_200_OK,
    summary="Get customer driving and identity verification status",
)
def get_customer_verification(
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = VerificationService(db=db)
    return service.get_customer_verification(current_user.id, db=db)


@router.post(
    "/verification",
    response_model=CustomerVerificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit driving license and identity details for SELF_DRIVE verification",
)
def submit_customer_verification(
    req: CustomerVerificationSubmitRequest,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = VerificationService(db=db)
    return service.submit_customer_verification(current_user, req, db=db)


@router.get(
    "/onboarding-status",
    response_model=OnboardingStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get authoritative onboarding and verification status for customer",
)
def get_customer_onboarding_status(
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    service = VerificationService(db=db)
    return service.get_onboarding_status(current_user, db)


# --- Customer Profile Management ---

@router.get(
    "/profile",
    response_model=CustomerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer profile details and account status",
)
def get_customer_profile(
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    user = db.execute(select(User).where(User.id == current_user.id)).scalar_one()
    verification_svc = VerificationService(db=db)
    is_verified, _ = verification_svc.is_customer_self_drive_eligible(user.id)
    onboarding_status = verification_svc.get_onboarding_status(user, db)

    return CustomerProfileResponse(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        phone=user.phone,
        emergency_contact_name=user.emergency_contact_name,
        emergency_contact_phone=user.emergency_contact_phone,
        role=getattr(user, "current_role", user.role),
        is_active=user.is_active,
        is_verified=is_verified,
        onboarding_status=onboarding_status,
    )


@router.patch(
    "/profile",
    response_model=CustomerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update customer profile information and emergency contacts",
)
def update_customer_profile(
    req: CustomerProfileUpdateRequest,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    user = db.execute(select(User).where(User.id == current_user.id).with_for_update()).scalar_one()

    if req.first_name is not None:
        user.first_name = req.first_name.strip()
    if req.last_name is not None:
        user.last_name = req.last_name.strip()
    if req.phone is not None:
        cleaned_phone = req.phone.strip()
        if cleaned_phone != user.phone:
            exists = db.execute(
                select(User.id).where(User.phone == cleaned_phone, User.id != user.id)
            ).scalar_one_or_none()
            if exists:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Phone number is already in use by another account.",
                )
            user.phone = cleaned_phone
    if req.emergency_contact_name is not None:
        user.emergency_contact_name = req.emergency_contact_name.strip()
    if req.emergency_contact_phone is not None:
        user.emergency_contact_phone = req.emergency_contact_phone.strip()

    db.add(user)
    db.flush()

    verification_svc = VerificationService(db=db)
    is_verified, _ = verification_svc.is_customer_self_drive_eligible(user.id)
    onboarding_status = verification_svc.get_onboarding_status(user, db)

    return CustomerProfileResponse(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        phone=user.phone,
        emergency_contact_name=user.emergency_contact_name,
        emergency_contact_phone=user.emergency_contact_phone,
        role=getattr(user, "current_role", user.role),
        is_active=user.is_active,
        is_verified=is_verified,
        onboarding_status=onboarding_status,
    )


# --- Driver Discovery for DRIVER_ONLY ---

@router.get(
    "/drivers",
    response_model=CustomerDriverListResponse,
    status_code=status.HTTP_200_OK,
    summary="Discover available verified drivers for DRIVER_ONLY hire",
)
def list_available_drivers(
    min_experience_years: int | None = Query(default=None, ge=0),
    min_rating: Decimal | None = Query(default=None, ge=Decimal("1.0"), le=Decimal("5.0")),
    start_time: str | None = Query(default=None, description="Optional interval start timestamp (ISO-8601)"),
    end_time: str | None = Query(default=None, description="Optional interval end timestamp (ISO-8601)"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Any:
    from app.api.routes.cars import parse_iso_datetime

    parsed_start = parse_iso_datetime(start_time, "start_time") if start_time else None
    parsed_end = parse_iso_datetime(end_time, "end_time") if end_time else None

    svc = DriverService(db)
    items, total = svc.list_available_drivers_for_hire(
        min_experience_years=min_experience_years,
        min_rating=min_rating,
        start_time=parsed_start,
        end_time=parsed_end,
        limit=limit,
        offset=offset,
    )
    return CustomerDriverListResponse(
        items=[
            CustomerDriverItemResponse(
                id=d.id,
                user_id=d.user_id,
                first_name=d.user.first_name if d.user else "",
                last_name=d.user.last_name if d.user else "",
                experience_years=d.experience_years,
                rating=d.rating,
                is_available=d.is_available,
            )
            for d in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


# --- Customer Booking & Trip History ---

@router.get(
    "/bookings",
    response_model=BookingListResponse,
    status_code=status.HTTP_200_OK,
    summary="List authenticated customer's booking history",
)
def list_customer_bookings(
    status_filter: str | None = Query(default=None, description="Filter by status category: UPCOMING, COMPLETED, CANCELLED"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    query = (
        select(Booking)
        .options(joinedload(Booking.car))
        .where(Booking.customer_id == current_user.id)
    )

    if status_filter:
        flt = status_filter.strip().upper()
        if flt == "UPCOMING":
            query = query.where(Booking.status.in_(["PENDING", "AWAITING_PAYMENT", "CONFIRMED", "IN_PROGRESS"]))
        elif flt == "COMPLETED":
            query = query.where(Booking.status == "COMPLETED")
        elif flt == "CANCELLED":
            query = query.where(Booking.status == "CANCELLED")
        else:
            query = query.where(func.upper(Booking.status) == flt)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    bookings = list(
        db.scalars(
            query.order_by(Booking.created_at.desc(), Booking.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )

    return BookingListResponse(
        items=[BookingListItemResponse.model_validate(b) for b in bookings],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/bookings/{booking_id}",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer booking detail",
)
def get_customer_booking_detail(
    booking_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = BookingService(db)
    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    booking = svc.get_booking_by_id(booking_id=booking_id, current_user_id=current_user.id, is_admin=is_admin)
    return BookingDetailResponse.model_validate(booking)


@router.get(
    "/bookings/{booking_id}/trip",
    response_model=CustomerTripDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer-safe trip progress, telemetry, and inspection details",
)
def get_customer_trip_progress(
    booking_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = BookingService(db)
    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    booking = svc.get_booking_by_id(booking_id=booking_id, current_user_id=current_user.id, is_admin=is_admin)

    trip_svc = TripService(db)
    handoff_dto = None
    try:
        handoff = trip_svc.get_vehicle_handoff(booking_id=booking.id, actor=current_user)
        if handoff:
            handoff_dto = TripHandoffResponse.model_validate(handoff)
    except HTTPException:
        pass

    telemetry_list = trip_svc.get_telemetry_history(booking_id=booking.id, actor=current_user)
    telemetry_dtos = [TripTelemetryResponse.model_validate(t) for t in telemetry_list]
    latest_telemetry = telemetry_dtos[-1] if telemetry_dtos else None

    trip_return_dto = None
    try:
        trip_ret = trip_svc.get_vehicle_return(booking_id=booking.id, actor=current_user)
        if trip_ret:
            trip_return_dto = TripReturnResponse.model_validate(trip_ret)
            trip_return_dto.total_additional_charges = (
                trip_ret.excess_mileage_charge
                + trip_ret.late_return_charge
                + trip_ret.new_damage_charge
            )
    except HTTPException:
        pass

    return CustomerTripDetailResponse(
        booking_id=booking.id,
        status=booking.status,
        booking_type=booking.booking_type,
        start_time=booking.start_time,
        end_time=booking.end_time,
        pickup_location=booking.pickup_location,
        dropoff_location=booking.dropoff_location,
        handoff=handoff_dto,
        latest_telemetry=latest_telemetry,
        telemetry_history=telemetry_dtos,
        trip_return=trip_return_dto,
    )


# --- Customer Support Requests ---

@router.post(
    "/support-tickets",
    response_model=SupportTicketResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new customer support request",
)
def create_support_ticket(
    req: SupportTicketCreateRequest,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    svc = SupportService(db)
    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    ticket = svc.create_ticket(user_id=current_user.id, data=req, is_admin=is_admin)
    return SupportService.format_ticket_response(ticket)


@router.get(
    "/support-tickets",
    response_model=SupportTicketListResponse,
    status_code=status.HTTP_200_OK,
    summary="List customer's support requests",
)
def list_support_tickets(
    status_filter: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = SupportService(db)
    items, total = svc.list_user_tickets(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
        status_filter=status_filter,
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
    summary="Get customer support request details and message thread",
)
def get_support_ticket(
    ticket_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db),
) -> Any:
    svc = SupportService(db)
    is_admin = getattr(current_user, "current_role", current_user.role) == "ADMIN"
    ticket = svc.get_ticket(ticket_id=ticket_id, user_id=current_user.id, is_admin=is_admin)
    return SupportService.format_ticket_response(ticket)


@router.post(
    "/support-tickets/{ticket_id}/messages",
    response_model=SupportMessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a message or reply to a support request",
)
def add_support_ticket_message(
    ticket_id: uuid.UUID,
    req: SupportMessageCreateRequest,
    current_user: User = Depends(RequireRole(["CUSTOMER", "ADMIN"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    svc = SupportService(db)
    msg = svc.add_message(ticket_id=ticket_id, sender=current_user, data=req)
    sender_name = f"{current_user.first_name} {current_user.last_name}"
    return SupportMessageResponse(
        id=msg.id,
        ticket_id=msg.ticket_id,
        sender_user_id=msg.sender_user_id,
        sender_name=sender_name,
        sender_role=getattr(current_user, "current_role", current_user.role),
        message=msg.message,
        created_at=msg.created_at,
    )
