from typing import Any
import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.transaction import get_db_transaction
from app.models.user import User
from app.schemas.booking import BookingDetailResponse
from app.schemas.trip import (
    TripHandoffCreateRequest,
    TripHandoffResponse,
    TripReturnCreateRequest,
    TripReturnResponse,
    TripTelemetryCreateRequest,
    TripTelemetryResponse,
)
from app.services.trip_service import TripService

router = APIRouter(prefix="/api/v1/trips", tags=["trips"])


@router.post(
    "/{booking_id}/handoff",
    response_model=TripHandoffResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit pre-trip vehicle handoff inspection",
)
def submit_vehicle_handoff(
    booking_id: uuid.UUID,
    req: TripHandoffCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Record pre-trip vehicle handoff inspection (odometer >= 0, fuel %, checklist, damages).
    Required before trip start for SELF_DRIVE and WITH_DRIVER bookings (skipped for DRIVER_ONLY).
    """
    service = TripService(db)
    handoff = service.submit_vehicle_handoff(
        booking_id=booking_id,
        actor=current_user,
        data=req,
    )
    return TripHandoffResponse.model_validate(handoff)


@router.get(
    "/{booking_id}/handoff",
    response_model=TripHandoffResponse,
    status_code=status.HTTP_200_OK,
    summary="Get pre-trip vehicle handoff inspection details",
)
def get_vehicle_handoff(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Retrieve vehicle handoff inspection record for an authorized participant.
    """
    service = TripService(db)
    handoff = service.get_vehicle_handoff(booking_id=booking_id, actor=current_user)
    return TripHandoffResponse.model_validate(handoff)


@router.post(
    "/{booking_id}/start",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Start an active trip",
)
def start_trip(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Transition a CONFIRMED, fully paid booking into IN_PROGRESS.
    Enforces row-level vehicle and booking locking, financial payment clearance (amount_due == 0),
    actor authorization, and mandatory vehicle handoff inspection (for vehicle bookings).
    """
    service = TripService(db)
    booking = service.start_trip(
        booking_id=booking_id,
        actor=current_user,
    )
    return BookingDetailResponse.model_validate(booking)


@router.post(
    "/{booking_id}/telemetry",
    response_model=TripTelemetryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record trip operational telemetry ping",
)
def submit_trip_telemetry(
    booking_id: uuid.UUID,
    req: TripTelemetryCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Record periodic or event-driven operational telemetry ping during an IN_PROGRESS trip.
    Validates odometer monotonic progression and participant authorization.
    """
    service = TripService(db)
    telemetry = service.submit_telemetry(
        booking_id=booking_id,
        actor=current_user,
        data=req,
    )
    return TripTelemetryResponse.model_validate(telemetry)


@router.get(
    "/{booking_id}/telemetry",
    response_model=list[TripTelemetryResponse],
    status_code=status.HTTP_200_OK,
    summary="List telemetry history for an active or completed trip",
)
def get_trip_telemetry(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Retrieve telemetry history for an authorized booking participant (customer, driver, owner, admin).
    """
    service = TripService(db)
    pings = service.get_telemetry_history(booking_id=booking_id, actor=current_user)
    return [TripTelemetryResponse.model_validate(p) for p in pings]


@router.post(
    "/{booking_id}/return",
    response_model=TripReturnResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit vehicle return inspection and calculate charges",
)
def submit_vehicle_return(
    booking_id: uuid.UUID,
    req: TripReturnCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Record vehicle return inspection upon trip conclusion.
    Computes total distance, excess mileage charge, late return duration, and late return charge.
    """
    service = TripService(db)
    trip_return = service.submit_vehicle_return(
        booking_id=booking_id,
        actor=current_user,
        data=req,
    )
    resp = TripReturnResponse.model_validate(trip_return)
    resp.total_additional_charges = (
        trip_return.excess_mileage_charge
        + trip_return.late_return_charge
        + trip_return.new_damage_charge
    )
    return resp


@router.get(
    "/{booking_id}/return",
    response_model=TripReturnResponse,
    status_code=status.HTTP_200_OK,
    summary="Get vehicle return inspection and charge breakdown",
)
def get_vehicle_return(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Retrieve vehicle return inspection and fee breakdown for an authorized participant.
    """
    service = TripService(db)
    trip_return = service.get_vehicle_return(booking_id=booking_id, actor=current_user)
    resp = TripReturnResponse.model_validate(trip_return)
    resp.total_additional_charges = (
        trip_return.excess_mileage_charge
        + trip_return.late_return_charge
        + trip_return.new_damage_charge
    )
    return resp


@router.post(
    "/{booking_id}/complete",
    response_model=BookingDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Complete an active trip",
)
def complete_trip(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Transition an IN_PROGRESS booking into COMPLETED.
    Always enforces mandatory vehicle return inspection and damage-review clearance on SELF_DRIVE/WITH_DRIVER bookings.
    """
    service = TripService(db)
    booking = service.complete_trip(
        booking_id=booking_id,
        actor=current_user,
        require_return=True,
    )
    return BookingDetailResponse.model_validate(booking)
