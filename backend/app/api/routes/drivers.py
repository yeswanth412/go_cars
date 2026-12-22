from typing import Any
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import RequireRole
from app.dependencies.transaction import get_db_transaction
from app.models.payout import PayoutItem
from app.models.user import User
from app.schemas.booking import BookingDetailResponse
from app.schemas.dispatch import DispatchOfferResponse
from app.schemas.driver import (
    DriverAvailabilityUpdateRequest,
    DriverAvailableBookingItem,
    DriverAvailableBookingsResponse,
    DriverBookingCarSummary,
    DriverProfileCreateRequest,
    DriverProfileResponse,
)
from app.schemas.financial import DriverEarningsSummaryResponse
from app.schemas.payout import PartnerPendingPayableResponse, PayoutItemResponse
from app.services.dispatch_service import DispatchService
from app.services.driver_service import DriverService
from app.services.payout_service import PayoutService
from app.services.settlement_service import SettlementService

router = APIRouter(prefix="/api/v1/drivers", tags=["drivers"])


@router.post(
    "/profile",
    response_model=DriverProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create or submit driver onboarding profile",
)
def create_driver_profile(
    req: DriverProfileCreateRequest,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DriverService(db)
    profile = service.create_profile(user_id=current_user.id, data=req)
    return DriverProfileResponse.model_validate(profile)


@router.get(
    "/me",
    response_model=DriverProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get authenticated driver profile",
)
def get_driver_profile_me(
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = DriverService(db)
    profile = service.get_profile(user_id=current_user.id)
    return DriverProfileResponse.model_validate(profile)


@router.patch(
    "/me/availability",
    response_model=DriverProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update authenticated driver availability status",
)
def update_driver_availability(
    req: DriverAvailabilityUpdateRequest,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DriverService(db)
    profile = service.update_availability(user_id=current_user.id, is_available=req.is_available)
    return DriverProfileResponse.model_validate(profile)


@router.get(
    "/me/bookings/available",
    response_model=DriverAvailableBookingsResponse,
    status_code=status.HTTP_200_OK,
    summary="Discover available bookings awaiting driver assignment",
)
def list_available_bookings_me(
    limit: int = Query(default=20, ge=1, le=100, description="Page limit"),
    offset: int = Query(default=0, ge=0, description="Page offset"),
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = DriverService(db)
    bookings, total = service.list_available_bookings(
        driver_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return DriverAvailableBookingsResponse(
        items=[
            DriverAvailableBookingItem(
                id=b.id,
                booking_type=b.booking_type,
                status=b.status,
                start_time=b.start_time,
                end_time=b.end_time,
                pickup_location=b.pickup_location,
                dropoff_location=b.dropoff_location,
                driver_charge=b.driver_charge,
                car=DriverBookingCarSummary.model_validate(b.car) if b.car else None,
            )
            for b in bookings
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/me/bookings/{booking_id}/claim",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Claim an available booking for the authenticated driver",
)
def claim_booking_me(
    booking_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DriverService(db)
    booking = service.claim_booking(driver_id=current_user.id, booking_id=booking_id)
    return BookingDetailResponse.model_validate(booking)


@router.get(
    "/me/bookings/assigned",
    response_model=list[BookingDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="List all bookings assigned to the authenticated driver",
)
def list_assigned_bookings_me(
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = DriverService(db)
    bookings = service.list_assigned_bookings(driver_id=current_user.id)
    return [BookingDetailResponse.model_validate(b) for b in bookings]


@router.get(
    "/me/earnings",
    response_model=DriverEarningsSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get aggregated earnings and booking settlement breakdown for authenticated driver",
)
def get_driver_earnings_me(
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = SettlementService(db)
    return service.get_driver_earnings(driver_id=current_user.id)


# --- Driver Dispatch Offers Workflow ---

@router.get(
    "/offers",
    response_model=list[DispatchOfferResponse],
    status_code=status.HTTP_200_OK,
    summary="List active dispatch offers for the authenticated driver",
)
@router.get(
    "/me/offers",
    response_model=list[DispatchOfferResponse],
    status_code=status.HTTP_200_OK,
    summary="List active dispatch offers for the authenticated driver",
)
def list_driver_offers(
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = DispatchService(db)
    offers = service.get_driver_offers(driver_id=current_user.id)
    return [
        DispatchOfferResponse(
            id=o["id"],
            booking_id=o["booking_id"],
            driver_id=o["driver_id"],
            status=o["status"],
            expires_at=o["expires_at"],
            response_at=o["response_at"],
            created_at=o["created_at"],
            booking_type=o["booking_type"],
            start_time=o["start_time"],
            end_time=o["end_time"],
            pickup_location=o["pickup_location"],
            dropoff_location=o["dropoff_location"],
            driver_charge=o["driver_charge"],
            car=DriverBookingCarSummary.model_validate(o["car"]) if o["car"] else None,
        )
        for o in offers
    ]


@router.post(
    "/offers/{offer_id}/accept",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Accept a pending dispatch offer",
)
def accept_driver_offer(
    offer_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DispatchService(db)
    booking = service.accept_offer(driver_id=current_user.id, offer_id=offer_id)
    return BookingDetailResponse.model_validate(booking)


@router.post(
    "/offers/{offer_id}/reject",
    response_model=DispatchOfferResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject a pending dispatch offer",
)
def reject_driver_offer(
    offer_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = DispatchService(db)
    offer = service.reject_offer(driver_id=current_user.id, offer_id=offer_id)
    return DispatchOfferResponse.model_validate(offer)


@router.get(
    "/trips",
    response_model=list[BookingDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="List all trips assigned to authenticated driver",
)
def list_driver_trips(
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = DriverService(db)
    bookings = service.list_assigned_bookings(driver_id=current_user.id)
    return [BookingDetailResponse.model_validate(b) for b in bookings]


@router.get(
    "/trips/{booking_id}",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get details of a trip assigned to authenticated driver",
)
def get_driver_trip_detail(
    booking_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = DriverService(db)
    bookings = service.list_assigned_bookings(driver_id=current_user.id)
    matching = next((b for b in bookings if b.id == booking_id), None)
    if not matching:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assigned trip '{booking_id}' not found.",
        )
    return BookingDetailResponse.model_validate(matching)


# --- Driver Payouts & Disbursement History ---

@router.get(
    "/payouts",
    response_model=list[PayoutItemResponse],
    status_code=status.HTTP_200_OK,
    summary="List banking payout disbursement history for authenticated driver",
)
def list_driver_payouts(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    items = service.get_partner_payout_history(
        partner_id=current_user.id,
        partner_type="DRIVER",
        limit=limit,
        offset=offset,
    )
    return [PayoutItemResponse.model_validate(i) for i in items]


@router.get(
    "/payouts/pending",
    response_model=PartnerPendingPayableResponse,
    status_code=status.HTTP_200_OK,
    summary="Get pending payable balance and available settlement headroom for authenticated driver",
)
def get_driver_pending_payable(
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    data = service.get_partner_pending_payable(
        partner_id=current_user.id,
        partner_type="DRIVER",
    )
    return PartnerPendingPayableResponse(**data)


@router.get(
    "/payouts/{item_id}",
    response_model=PayoutItemResponse,
    status_code=status.HTTP_200_OK,
    summary="Get details of a specific payout disbursement item for authenticated driver",
)
def get_driver_payout_item(
    item_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["DRIVER"])),
    db: Session = Depends(get_db),
) -> Any:
    item = db.get(PayoutItem, item_id)
    if not item or item.partner_id != current_user.id or item.partner_type != "DRIVER":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payout item '{item_id}' not found.",
        )
    return PayoutItemResponse.model_validate(item)



