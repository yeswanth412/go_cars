import uuid
from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field


class CarPricingPreview(BaseModel):
    """Read-only server-derived tariff schedule for vehicle catalog & detail pages."""
    category: str = "SEDAN"
    tier_source: str = "GLOBAL_DEFAULT"
    hourly_rate: Decimal
    daily_rate: Decimal
    weekly_rate: Decimal | None = None
    driver_hourly_rate: Decimal
    driver_daily_rate: Decimal
    security_deposit: Decimal
    platform_fee_percentage: Decimal
    tax_percentage: Decimal = Decimal("0.00")
    included_km_per_day: int = 250
    included_km_per_hour: int = 20
    extra_km_rate: Decimal = Decimal("15.00")

    model_config = ConfigDict(extra="forbid")


class CarImageResponse(BaseModel):
    """Customer-safe metadata for an uploaded vehicle photograph."""
    id: uuid.UUID
    car_id: uuid.UUID
    image_url: str
    is_primary: bool
    display_order: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CarImageDeleteResponse(BaseModel):
    """Result of vehicle image deletion."""
    car_id: uuid.UUID
    image_id: uuid.UUID
    status: str
    message: str

    model_config = ConfigDict(extra="forbid")


class CarListItemResponse(BaseModel):
    """Customer-safe car summary for catalog discovery and search listings."""
    id: uuid.UUID
    make: str
    model: str
    year: int
    category: str = "SEDAN"
    color: str | None = None
    seating_capacity: int
    fuel_type: str
    transmission: str
    location_city: str
    is_available: bool
    primary_image_url: str | None = None
    pricing_preview: CarPricingPreview | None = None

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CarDetailResponse(BaseModel):
    """Customer-safe detailed car information for vehicle overview pages."""
    id: uuid.UUID
    make: str
    model: str
    year: int
    category: str = "SEDAN"
    color: str | None = None
    seating_capacity: int
    fuel_type: str
    transmission: str
    location_city: str
    is_available: bool
    created_at: datetime
    primary_image_url: str | None = None
    images: list[CarImageResponse] = Field(default_factory=list)
    pricing_preview: CarPricingPreview | None = None

    model_config = ConfigDict(from_attributes=True, extra="forbid")



class CarListResponse(BaseModel):
    """Paginated response containing customer-safe car listings."""
    items: list[CarListItemResponse]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(extra="forbid")


class CarAvailabilityResponse(BaseModel):
    """Availability query result for a specified requested time window [start, end)."""
    car_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    is_available: bool
    message: str | None = None

    model_config = ConfigDict(extra="forbid")


class OwnerCarCreateRequest(BaseModel):
    """Authoritative input schema for an owner registering a vehicle on GoCars."""
    make: str = Field(..., min_length=1, max_length=50)
    model: str = Field(..., min_length=1, max_length=50)
    year: int = Field(..., ge=1990)
    license_plate: str = Field(..., min_length=2, max_length=20)
    category: str = Field(default="SEDAN", max_length=30)
    odometer_km: int = Field(default=0, ge=0)
    service_area: str | None = Field(default=None, max_length=100)
    rc_number: str | None = Field(default=None, max_length=50)
    rc_expiry: date | None = None
    insurance_policy_number: str | None = Field(default=None, max_length=100)
    insurance_expiry: date | None = None
    vin: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, max_length=30)
    seating_capacity: int = Field(..., gt=0)
    fuel_type: str = Field(..., min_length=2, max_length=20)
    transmission: str = Field(..., min_length=2, max_length=20)
    location_city: str = Field(..., min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid")


class OwnerCarResponse(BaseModel):
    """Authoritative response schema for an owner vehicle."""
    id: uuid.UUID
    owner_id: int
    make: str
    model: str
    year: int
    category: str = "SEDAN"
    odometer_km: int = 0
    service_area: str | None = None
    license_plate: str
    vin: str | None = None
    color: str | None = None
    seating_capacity: int
    fuel_type: str
    transmission: str
    location_city: str
    verification_status: str = "APPROVED"
    rejection_reason: str | None = None
    rc_number: str | None = None
    rc_expiry: date | None = None
    insurance_policy_number: str | None = None
    insurance_expiry: date | None = None
    is_active: bool
    is_available: bool
    created_at: datetime
    updated_at: datetime
    primary_image_url: str | None = None
    images: list[CarImageResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class OwnerCarListResponse(BaseModel):
    """List response for owner's registered vehicles."""
    items: list[OwnerCarResponse]
    total: int

    model_config = ConfigDict(extra="forbid")


class OwnerCarUpdateRequest(BaseModel):
    """Authoritative input schema for updating vehicle listing fields."""
    make: str | None = Field(default=None, min_length=1, max_length=50)
    model: str | None = Field(default=None, min_length=1, max_length=50)
    year: int | None = Field(default=None, ge=1990)
    category: str | None = Field(default=None, max_length=30)
    odometer_km: int | None = Field(default=None, ge=0)
    service_area: str | None = Field(default=None, max_length=100)
    license_plate: str | None = Field(default=None, min_length=2, max_length=20)
    vin: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, max_length=30)
    seating_capacity: int | None = Field(default=None, gt=0)
    fuel_type: str | None = Field(default=None, min_length=2, max_length=20)
    transmission: str | None = Field(default=None, min_length=2, max_length=20)
    location_city: str | None = Field(default=None, min_length=1, max_length=100)
    rc_number: str | None = Field(default=None, max_length=50)
    rc_expiry: date | None = None
    insurance_policy_number: str | None = Field(default=None, max_length=100)
    insurance_expiry: date | None = None
    is_available: bool | None = Field(default=None)
    is_active: bool | None = Field(default=None)

    model_config = ConfigDict(extra="forbid")


class OwnerCarDeleteResponse(BaseModel):
    """Result of owner vehicle deletion or deactivation."""
    car_id: uuid.UUID
    status: str
    message: str

    model_config = ConfigDict(extra="forbid")



