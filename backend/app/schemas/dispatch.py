from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.driver import DriverBookingCarSummary


class DispatchOfferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    driver_id: int
    status: str
    expires_at: datetime
    response_at: datetime | None = None
    created_at: datetime
    # Enriched booking context if joined/available
    booking_type: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    pickup_location: str | None = None
    dropoff_location: str | None = None
    driver_charge: Decimal | None = None
    car: DriverBookingCarSummary | None = None


class AdminDispatchCreateRequest(BaseModel):
    driver_ids: list[int] | None = Field(
        default=None,
        description="Optional list of specific driver user IDs to broadcast to. If omitted, all eligible available drivers will receive offers.",
    )
    timeout_minutes: int = Field(default=15, ge=1, le=1440, description="Offer timeout in minutes")


class AdminDriverAssignRequest(BaseModel):
    driver_id: int = Field(..., description="User ID of the driver to assign")


class AdminDriverReassignRequest(BaseModel):
    new_driver_id: int = Field(..., description="User ID of the replacement driver")
    reason: str = Field(..., min_length=3, max_length=255, description="Reason for driver reassignment")
