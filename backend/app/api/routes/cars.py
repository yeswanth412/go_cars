from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid
from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.car import (
    CarAvailabilityResponse,
    CarDetailResponse,
    CarImageResponse,
    CarListItemResponse,
    CarListResponse,
    CarPricingPreview,
)
from app.services.car_image_service import CarImageService
from app.services.car_service import CarService, evaluate_vehicle_eligibility
from app.services.pricing_service import PricingService

router = APIRouter(prefix="/api/v1/cars", tags=["cars"])


@router.get(
    "",
    response_model=CarListResponse,
    status_code=status.HTTP_200_OK,
    summary="List and filter cars for customer discovery",
)
def list_cars(
    location_city: str | None = Query(default=None, description="Filter by city name"),
    service_area: str | None = Query(default=None, description="Filter by service area"),
    category: str | None = Query(default=None, description="Filter by vehicle category (e.g. SEDAN, SUV, HATCHBACK)"),
    fuel_type: str | None = Query(default=None, description="Filter by fuel type (e.g. Petrol, Diesel, Electric)"),
    transmission: str | None = Query(default=None, description="Filter by transmission (e.g. Manual, Automatic)"),
    seating_capacity: int | None = Query(default=None, ge=1, description="Minimum seating capacity"),
    make: str | None = Query(default=None, description="Filter by car make (e.g. Hyundai, Toyota)"),
    max_daily_rate: Decimal | None = Query(default=None, ge=0, description="Filter by maximum platform daily rental rate (INR)"),
    start_time: str | None = Query(default=None, description="Interval start timestamp (ISO-8601)"),
    end_time: str | None = Query(default=None, description="Interval end timestamp (ISO-8601)"),
    limit: int = Query(default=20, ge=1, le=100, description="Page size limit"),
    offset: int = Query(default=0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db),
) -> Any:
    """
    Public customer discovery catalog endpoint.
    Returns only active, customer-safe vehicle listings.
    Internal database attributes, owner private identifiers, VIN, and financial data are strictly excluded.
    """
    parsed_start = parse_iso_datetime(start_time, "start_time") if start_time else None
    parsed_end = parse_iso_datetime(end_time, "end_time") if end_time else None

    svc = CarService(db)
    items, total = svc.list_cars(
        location_city=location_city,
        service_area=service_area,
        category=category,
        fuel_type=fuel_type,
        transmission=transmission,
        seating_capacity=seating_capacity,
        make=make,
        max_daily_rate=max_daily_rate,
        start_time=parsed_start,
        end_time=parsed_end,
        limit=limit,
        offset=offset,
    )
    pricing_svc = PricingService(db)
    serialized_items: list[CarListItemResponse] = []
    for car in items:
        dto = CarListItemResponse.model_validate(car)
        preview = pricing_svc.get_pricing_preview_for_car(car)
        if preview is not None:
            dto.pricing_preview = CarPricingPreview(**preview)
        serialized_items.append(dto)

    return CarListResponse(
        items=serialized_items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{car_id}",
    response_model=CarDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer-safe car details",
)
def get_car_detail(
    car_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve customer-safe details for a specific car.
    Returns HTTP 404 if the vehicle does not exist or has been deactivated.
    """
    svc = CarService(db)
    car = svc.get_car(car_id)
    dto = CarDetailResponse.model_validate(car)
    is_eligible, _ = evaluate_vehicle_eligibility(db, car)
    if not is_eligible:
        dto.is_available = False
    preview = PricingService(db).get_pricing_preview_for_car(car)
    if preview is not None:
        dto.pricing_preview = CarPricingPreview(**preview)
    return dto


@router.get(
    "/{car_id}/images",
    response_model=list[CarImageResponse],
    status_code=status.HTTP_200_OK,
    summary="Get public customer-safe image gallery for an active car",
)
def list_car_images(
    car_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Any:
    service = CarImageService(db)
    images = service.list_car_images(car_id=car_id, is_public=True)
    return [CarImageResponse.model_validate(img) for img in images]


@router.get(
    "/{car_id}/images/{image_id}",
    status_code=status.HTTP_200_OK,
    summary="Download or stream vehicle image binary",
)
def get_car_image_file(
    car_id: uuid.UUID,
    image_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> FileResponse:
    service = CarImageService(db)
    disk_path, content_type, filename = service.get_image_file(car_id=car_id, image_id=image_id)
    return FileResponse(
        path=disk_path,
        media_type=content_type,
        filename=filename,
        headers={"Cache-Control": "public, max-age=86400"},
    )



def parse_iso_datetime(value: str, field_name: str) -> datetime:
    """Robust ISO-8601 parser handling unencoded query string plus signs and UTC Z."""
    try:
        normalized = value.strip().replace(" ", "+")
        if normalized.endswith("Z") or normalized.endswith("z"):
            normalized = normalized[:-1] + "+00:00"
        return datetime.fromisoformat(normalized)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid ISO-8601 datetime format for '{field_name}': '{value}'. Expected format like 'YYYY-MM-DDTHH:MM:SSZ'.",
        )


@router.get(
    "/{car_id}/availability",
    response_model=CarAvailabilityResponse,
    status_code=status.HTTP_200_OK,
    summary="Check vehicle availability for requested interval [start_time, end_time)",
)
def check_car_availability(
    car_id: uuid.UUID,
    start_time: str = Query(..., description="Requested interval start timestamp (ISO-8601)"),
    end_time: str = Query(..., description="Requested interval end timestamp (ISO-8601)"),
    db: Session = Depends(get_db),
) -> Any:
    """
    Check whether a vehicle is available for a requested half-open interval [start_time, end_time).
    Verifies that start_time < end_time and checks against existing non-terminal bookings
    (PENDING, AWAITING_PAYMENT, CONFIRMED, IN_PROGRESS).
    Cancelled and completed bookings do not block availability.
    """
    parsed_start = parse_iso_datetime(start_time, "start_time")
    parsed_end = parse_iso_datetime(end_time, "end_time")

    svc = CarService(db)
    return svc.check_availability(
        car_id=car_id,
        start_time=parsed_start,
        end_time=parsed_end,
    )

