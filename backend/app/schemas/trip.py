from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field


class TripHandoffCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_odometer: Decimal = Field(..., ge=0, description="Vehicle starting odometer reading in km")
    start_fuel_percentage: Decimal = Field(..., ge=0, le=100, description="Fuel or charge percentage (0-100)")
    existing_damage: str | None = Field(default=None, max_length=1000, description="Notes on any pre-existing scratches, dents or defects")
    inspection_checklist: dict[str, Any] = Field(
        default_factory=lambda: {
            "lights": True,
            "brakes": True,
            "clean_interior": True,
            "spare_tire": True,
            "documents": True,
        },
        description="Key-value mapping of pre-trip safety checklist items",
    )
    photos: list[str] = Field(default_factory=list, description="URLs or storage paths of vehicle condition photos")
    customer_acknowledged: bool = Field(default=True, description="Whether the condition has been acknowledged")


class TripHandoffResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    car_id: uuid.UUID
    start_odometer: Decimal
    start_fuel_percentage: Decimal
    existing_damage: str | None = None
    inspection_checklist: dict[str, Any]
    photos: list[Any]
    customer_acknowledged: bool
    responsible_user_id: int
    created_at: datetime


class TripTelemetryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_odometer: Decimal | None = Field(default=None, ge=0, description="Current odometer reading in km")
    latitude: Decimal | None = Field(default=None, ge=-90, le=90, description="GPS Latitude")
    longitude: Decimal | None = Field(default=None, ge=-180, le=180, description="GPS Longitude")
    event_type: str = Field(default="LOCATION_PING", max_length=30, description="Telemetry event type")
    notes: str | None = Field(default=None, max_length=255, description="Operational notes or delay observations")


class TripTelemetryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    recorded_by_user_id: int
    current_odometer: Decimal | None = None
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    event_type: str
    notes: str | None = None
    recorded_at: datetime


class TripReturnCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    end_odometer: Decimal = Field(..., ge=0, description="Vehicle ending odometer reading in km")
    end_fuel_percentage: Decimal = Field(..., ge=0, le=100, description="Fuel or charge percentage upon return")
    return_condition: str = Field(default="GOOD", max_length=50, description="Overall return condition (GOOD, DAMAGED, DIRTY)")
    new_damage_observations: str | None = Field(default=None, max_length=1000, description="Description of any newly observed damages")
    new_damage_charge: Decimal = Field(default=Decimal("0.00"), ge=0, description="Assessed damage repair charge")
    photos: list[str] = Field(default_factory=list, description="URLs or storage paths of vehicle return condition photos")
    customer_acknowledged: bool = Field(default=True, description="Whether customer acknowledged the return condition")


class TripDamageReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(..., pattern="^(APPROVED|REJECTED)$", description="Admin decision: APPROVED or REJECTED")
    approved_damage_charge: Decimal = Field(
        default=Decimal("0.00"),
        ge=0,
        description="Final admin-approved damage charge (ignored / forced to 0.00 when REJECTED)",
    )
    review_notes: str | None = Field(default=None, max_length=500, description="Administrator inspection review notes")


class TripReturnResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    car_id: uuid.UUID
    end_odometer: Decimal
    end_fuel_percentage: Decimal
    return_condition: str
    new_damage_observations: str | None = None
    new_damage_charge: Decimal
    claimed_damage_charge: Decimal = Decimal("0.00")
    damage_review_status: str = "NONE"
    reviewed_by_user_id: int | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    finalized_at: datetime | None = None
    total_distance_km: Decimal
    excess_distance_km: Decimal
    excess_mileage_charge: Decimal
    late_return_hours: Decimal
    late_return_charge: Decimal
    total_additional_charges: Decimal = Decimal("0.00")
    photos: list[Any]
    customer_acknowledged: bool
    responsible_user_id: int
    returned_at: datetime
    created_at: datetime
