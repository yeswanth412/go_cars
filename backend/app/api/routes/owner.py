from typing import Any
import uuid
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import RequireRole
from app.dependencies.transaction import get_db_transaction
from app.models.payout import PayoutItem
from app.models.user import User
from app.schemas.booking import BookingDetailResponse
from app.schemas.car import (
    CarImageDeleteResponse,
    CarImageResponse,
    OwnerCarCreateRequest,
    OwnerCarDeleteResponse,
    OwnerCarListResponse,
    OwnerCarResponse,
    OwnerCarUpdateRequest,
)
from app.schemas.financial import OwnerEarningsSummaryResponse
from app.schemas.owner import (
    CarMaintenanceBlockCreateRequest,
    CarMaintenanceBlockResponse,
    OwnerCarDocumentCreateRequest,
    OwnerCarDocumentResponse,
    OwnerProfileCreateRequest,
    OwnerProfileResponse,
    OwnerProfileUpdateRequest,
    OwnerTripSummaryResponse,
    OwnerVehicleAvailabilityUpdateRequest,
    OwnerVehiclePricingResponse,
)
from app.schemas.payout import PartnerPendingPayableResponse, PayoutItemResponse
from app.services.booking_service import BookingService
from app.services.car_image_service import CarImageService
from app.services.owner_service import OwnerService
from app.services.payout_service import PayoutService
from app.services.settlement_service import SettlementService

router = APIRouter(prefix="/api/v1/owner", tags=["owner"])


@router.get(
    "/cars",
    response_model=OwnerCarListResponse,
    status_code=status.HTTP_200_OK,
    summary="List all vehicles owned by the authenticated owner",
)
def list_owner_cars(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    cars, total = service.list_owner_cars(owner_id=current_user.id)
    return OwnerCarListResponse(
        items=[OwnerCarResponse.model_validate(c) for c in cars],
        total=total,
    )


@router.post(
    "/cars",
    response_model=OwnerCarResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new vehicle under the authenticated owner",
)
def create_owner_car(
    req: OwnerCarCreateRequest,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    car = service.create_owner_car(owner_id=current_user.id, data=req)
    return OwnerCarResponse.model_validate(car)


@router.get(
    "/cars/{car_id}",
    response_model=OwnerCarResponse,
    status_code=status.HTTP_200_OK,
    summary="Get vehicle details for a car owned by the authenticated owner",
)
def get_owner_car(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    car = service.get_owner_car(car_id=car_id, owner_id=current_user.id)
    return OwnerCarResponse.model_validate(car)


@router.patch(
    "/cars/{car_id}",
    response_model=OwnerCarResponse,
    status_code=status.HTTP_200_OK,
    summary="Update vehicle listing under the authenticated owner",
)
def update_owner_car(
    car_id: uuid.UUID,
    req: OwnerCarUpdateRequest,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    car = service.update_owner_car(car_id=car_id, owner_id=current_user.id, data=req)
    return OwnerCarResponse.model_validate(car)


@router.delete(
    "/cars/{car_id}",
    response_model=OwnerCarDeleteResponse,
    status_code=status.HTTP_200_OK,
    summary="Delete or deactivate vehicle listing under the authenticated owner",
)
def delete_owner_car(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    return service.delete_owner_car(car_id=car_id, owner_id=current_user.id)


@router.get(
    "/earnings",
    response_model=OwnerEarningsSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get aggregated earnings and booking settlement breakdown for authenticated owner",
)
def get_owner_earnings(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = SettlementService(db)
    return service.get_owner_earnings(owner_id=current_user.id)


# ==============================================================================
# Vehicle Photos & Gallery Endpoints
# ==============================================================================

@router.post(
    "/cars/{car_id}/images",
    response_model=list[CarImageResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Upload one or more photos for a vehicle owned by the authenticated owner",
)
def upload_owner_car_images(
    car_id: uuid.UUID,
    files: list[UploadFile] = File(...),
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = CarImageService(db)
    images = service.upload_images(car_id=car_id, owner_id=current_user.id, files=files)
    return [CarImageResponse.model_validate(img) for img in images]


@router.get(
    "/cars/{car_id}/images",
    response_model=list[CarImageResponse],
    status_code=status.HTTP_200_OK,
    summary="Retrieve all photos for a vehicle owned by the authenticated owner",
)
def list_owner_car_images(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = CarImageService(db)
    service._get_car_with_ownership_check(car_id, current_user.id)
    images = service.list_car_images(car_id=car_id, is_public=False)
    return [CarImageResponse.model_validate(img) for img in images]


@router.put(
    "/cars/{car_id}/images/{image_id}/primary",
    response_model=CarImageResponse,
    status_code=status.HTTP_200_OK,
    summary="Set an image as the primary cover photo for the vehicle",
)
@router.patch(
    "/cars/{car_id}/images/{image_id}/primary",
    response_model=CarImageResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def set_primary_owner_car_image(
    car_id: uuid.UUID,
    image_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = CarImageService(db)
    target = service.set_primary_image(car_id=car_id, image_id=image_id, owner_id=current_user.id)
    return CarImageResponse.model_validate(target)


@router.delete(
    "/cars/{car_id}/images/{image_id}",
    response_model=CarImageDeleteResponse,
    status_code=status.HTTP_200_OK,
    summary="Delete a vehicle photo and clean up its stored file",
)
def delete_owner_car_image(
    car_id: uuid.UUID,
    image_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = CarImageService(db)
    return service.delete_image(car_id=car_id, image_id=image_id, owner_id=current_user.id)


@router.post(
    "/bookings/{booking_id}/approve",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve pending customer booking under vehicle owner of record",
)
def approve_owner_booking(
    booking_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Approve a pending booking for an owned vehicle.
    Strictly asserts that customer payment has been recorded prior to confirmation.
    Unpaid bookings cannot be approved.
    """
    svc = BookingService(db)
    booking = svc.approve_booking_by_owner(
        booking_id=booking_id,
        owner_user_id=current_user.id,
    )
    return BookingDetailResponse.model_validate(booking)


# --- Owner Payouts & Disbursement History ---

@router.get(
    "/payouts",
    response_model=list[PayoutItemResponse],
    status_code=status.HTTP_200_OK,
    summary="List banking payout disbursement history for authenticated owner",
)
def list_owner_payouts(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    items = service.get_partner_payout_history(
        partner_id=current_user.id,
        partner_type="OWNER",
        limit=limit,
        offset=offset,
    )
    return [PayoutItemResponse.model_validate(i) for i in items]


@router.get(
    "/payouts/pending",
    response_model=PartnerPendingPayableResponse,
    status_code=status.HTTP_200_OK,
    summary="Get pending payable balance and available settlement headroom for authenticated owner",
)
def get_owner_pending_payable(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = PayoutService(db)
    data = service.get_partner_pending_payable(
        partner_id=current_user.id,
        partner_type="OWNER",
    )
    return PartnerPendingPayableResponse(**data)


@router.get(
    "/payouts/{item_id}",
    response_model=PayoutItemResponse,
    status_code=status.HTTP_200_OK,
    summary="Get details of a specific payout disbursement item for authenticated owner",
)
def get_owner_payout_item(
    item_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    item = db.get(PayoutItem, item_id)
    if not item or item.partner_id != current_user.id or item.partner_type != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payout item '{item_id}' not found.",
        )
    return PayoutItemResponse.model_validate(item)


# ==============================================================================
# Owner Profile & Identity Management
# ==============================================================================

@router.get(
    "/profile",
    response_model=OwnerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get authenticated owner onboarding and business profile",
)
def get_owner_profile(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    profile = service.get_owner_profile(owner_id=current_user.id)
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Owner profile not found. Submit profile details to begin onboarding.",
        )
    return OwnerProfileResponse.model_validate(profile)


@router.post(
    "/profile",
    response_model=OwnerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Create or update owner onboarding and business profile",
)
@router.put(
    "/profile",
    response_model=OwnerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update owner onboarding and business profile",
)
def upsert_owner_profile(
    req: OwnerProfileCreateRequest,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    profile = service.create_or_update_profile(owner_id=current_user.id, data=req)
    return OwnerProfileResponse.model_validate(profile)


@router.post(
    "/profile/submit",
    response_model=OwnerProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit owner profile for administrative verification",
)
def submit_owner_profile(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    profile = service.submit_profile_for_verification(owner_id=current_user.id)
    return OwnerProfileResponse.model_validate(profile)


# ==============================================================================
# Vehicle Verification, Availability & Lifecycle
# ==============================================================================

@router.post(
    "/cars/{car_id}/submit",
    response_model=OwnerCarResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit vehicle listing for administrative verification",
)
def submit_car_for_verification(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    car = service.submit_car_for_verification(car_id=car_id, owner_id=current_user.id)
    return OwnerCarResponse.model_validate(car)


@router.patch(
    "/cars/{car_id}/availability",
    response_model=OwnerCarResponse,
    status_code=status.HTTP_200_OK,
    summary="Update vehicle public availability status",
)
def update_car_availability(
    car_id: uuid.UUID,
    req: OwnerVehicleAvailabilityUpdateRequest,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    car = service.set_car_availability(
        car_id=car_id,
        owner_id=current_user.id,
        is_available=req.is_available,
        reason=req.reason,
    )
    return OwnerCarResponse.model_validate(car)


# ==============================================================================
# Vehicle Compliance Documents
# ==============================================================================

@router.post(
    "/cars/{car_id}/documents",
    response_model=OwnerCarDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Attach a compliance document to an owned vehicle",
)
def add_car_document(
    car_id: uuid.UUID,
    req: OwnerCarDocumentCreateRequest,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    doc = service.add_car_document(car_id=car_id, owner_id=current_user.id, data=req)
    return OwnerCarDocumentResponse.model_validate(doc)


@router.get(
    "/cars/{car_id}/documents",
    response_model=list[OwnerCarDocumentResponse],
    status_code=status.HTTP_200_OK,
    summary="List all compliance documents for an owned vehicle",
)
def list_car_documents(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    docs = service.list_car_documents(car_id=car_id, owner_id=current_user.id)
    return [OwnerCarDocumentResponse.model_validate(d) for d in docs]


@router.delete(
    "/cars/{car_id}/documents/{doc_id}",
    status_code=status.HTTP_200_OK,
    summary="Remove a compliance document from an owned vehicle",
)
def delete_car_document(
    car_id: uuid.UUID,
    doc_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    service.delete_car_document(car_id=car_id, doc_id=doc_id, owner_id=current_user.id)
    return {"message": "Document deleted successfully."}


# ==============================================================================
# Maintenance & Downtime Schedule
# ==============================================================================

@router.post(
    "/cars/{car_id}/maintenance",
    response_model=CarMaintenanceBlockResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a maintenance or downtime block for an owned vehicle",
)
def create_maintenance_block(
    car_id: uuid.UUID,
    req: CarMaintenanceBlockCreateRequest,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    block = service.create_maintenance_block(car_id=car_id, owner_id=current_user.id, data=req)
    return CarMaintenanceBlockResponse.model_validate(block)


@router.get(
    "/cars/{car_id}/maintenance",
    response_model=list[CarMaintenanceBlockResponse],
    status_code=status.HTTP_200_OK,
    summary="List maintenance blocks for an owned vehicle",
)
def list_maintenance_blocks(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    blocks = service.list_maintenance_blocks(car_id=car_id, owner_id=current_user.id)
    return [CarMaintenanceBlockResponse.model_validate(b) for b in blocks]


@router.delete(
    "/cars/{car_id}/maintenance/{block_id}",
    response_model=CarMaintenanceBlockResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel a scheduled maintenance block for an owned vehicle",
)
def cancel_maintenance_block(
    car_id: uuid.UUID,
    block_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db_transaction),
) -> Any:
    service = OwnerService(db)
    block = service.cancel_maintenance_block(car_id=car_id, block_id=block_id, owner_id=current_user.id)
    return CarMaintenanceBlockResponse.model_validate(block)


# ==============================================================================
# Fleet Trips, Reservations & Authoritative Platform Pricing
# ==============================================================================

@router.get(
    "/cars/{car_id}/bookings",
    response_model=list[BookingDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="List bookings and reservations for an owned vehicle",
)
def list_owner_car_bookings(
    car_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    bookings = service.list_owner_bookings(
        car_id=car_id,
        owner_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return [BookingDetailResponse.model_validate(b) for b in bookings]


@router.get(
    "/trips/active",
    response_model=list[OwnerTripSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="List active fleet trips currently in progress across owned vehicles",
)
def list_owner_active_trips(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    return service.list_owner_trips(owner_id=current_user.id, active_only=True)


@router.get(
    "/trips/completed",
    response_model=list[OwnerTripSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="List completed fleet trips across owned vehicles",
)
def list_owner_completed_trips(
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    return service.list_owner_trips(owner_id=current_user.id, active_only=False)


@router.get(
    "/cars/{car_id}/earnings",
    status_code=status.HTTP_200_OK,
    summary="Get aggregated financial earnings for a specific owned vehicle",
)
def get_owner_car_earnings(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    return service.get_car_earnings(car_id=car_id, owner_id=current_user.id)


@router.get(
    "/cars/{car_id}/pricing",
    response_model=OwnerVehiclePricingResponse,
    status_code=status.HTTP_200_OK,
    summary="View authoritative platform-controlled pricing schedule for an owned vehicle",
)
def get_owner_car_pricing(
    car_id: uuid.UUID,
    current_user: User = Depends(RequireRole(["OWNER"])),
    db: Session = Depends(get_db),
) -> Any:
    service = OwnerService(db)
    return service.get_car_pricing(car_id=car_id, owner_id=current_user.id)




