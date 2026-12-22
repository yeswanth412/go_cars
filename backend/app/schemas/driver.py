from datetime import date, datetime
from decimal import Decimal
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator


class DriverProfileCreateRequest(BaseModel):
    """Authoritative input schema for driver onboarding profile."""
    license_number: str = Field(..., min_length=3, max_length=50)
    license_expiry_date: date = Field(...)
    experience_years: int = Field(default=0, ge=0)

    model_config = ConfigDict(extra="forbid")

    @field_validator("license_number", mode="after")
    @classmethod
    def clean_license_number(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("License number cannot be empty or whitespace only.")
        return cleaned


class DriverAvailabilityUpdateRequest(BaseModel):
    """Authoritative input schema to toggle operational driver availability."""
    is_available: bool = Field(...)

    model_config = ConfigDict(extra="forbid")


class DriverProfileResponse(BaseModel):
    """Authoritative response schema for driver profile."""
    id: uuid.UUID
    user_id: int
    license_number: str
    license_expiry_date: date
    experience_years: int
    rating: Decimal
    is_available: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class DriverBookingCarSummary(BaseModel):
    """Driver-safe summary of assigned/attached vehicle."""
    id: uuid.UUID
    make: str
    model: str
    year: int
    license_plate: str | None = None
    color: str | None = None
    transmission: str
    fuel_type: str

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class DriverAvailableBookingItem(BaseModel):
    """Driver-safe projection of an available booking awaiting claim."""
    id: uuid.UUID
    booking_type: str
    status: str
    start_time: datetime
    end_time: datetime
    pickup_location: str
    dropoff_location: str
    driver_charge: Decimal
    car: DriverBookingCarSummary | None = None

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class DriverAvailableBookingsResponse(BaseModel):
    """Response envelope for driver available bookings discovery."""
    items: list[DriverAvailableBookingItem]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(extra="forbid")

