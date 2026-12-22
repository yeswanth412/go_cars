from datetime import datetime, timezone
from decimal import Decimal
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import BookingType, PaymentOption


ADDON_CATALOG: dict[str, dict[str, object]] = {
    "GPS_NAV": {
        "code": "GPS_NAV",
        "label": "GPS Navigation Unit",
        "daily_rate": Decimal("150.00"),
        "description": "Turn-by-turn mounted GPS navigation with live traffic alerts.",
    },
    "CHILD_SEAT": {
        "code": "CHILD_SEAT",
        "label": "ISOFIX Child Safety Seat",
        "daily_rate": Decimal("250.00"),
        "description": "Sanitized ergonomic child seat rated for ages 1–6.",
    },
    "ROOF_RACK": {
        "code": "ROOF_RACK",
        "label": "Luggage Roof Carrier",
        "daily_rate": Decimal("200.00"),
        "description": "Weatherproof highway luggage carrier for long family trips.",
    },
    "ZERO_DEP_COVER": {
        "code": "ZERO_DEP_COVER",
        "label": "Zero-Depreciation Shield",
        "daily_rate": Decimal("350.00"),
        "description": "Enhanced trip protection reducing minor scuff liability.",
    },
}


class PricingAddonCatalogItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    daily_rate: Decimal
    description: str


class PricingAddonItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    daily_rate: Decimal
    billable_days: int
    total_amount: Decimal


class PricingQuoteRequest(BaseModel):
    """
    Client request for an authoritative server-side pricing quote.
    Strictly forbids client-supplied monetary or calculation fields.
    """
    model_config = ConfigDict(extra="forbid")

    car_id: uuid.UUID | None = Field(default=None, description="Target vehicle ID (required for SELF_DRIVE/WITH_DRIVER, must be null for DRIVER_ONLY)")
    booking_type: BookingType = Field(..., description="Booking type: SELF_DRIVE, WITH_DRIVER, or DRIVER_ONLY")
    start_time: datetime = Field(..., description="Requested rental start time (UTC)")
    end_time: datetime = Field(..., description="Requested rental end time (UTC)")
    add_ons: list[str] = Field(default_factory=list, description="Optional server-catalog add-on codes")
    payment_option: PaymentOption = Field(default=PaymentOption.FULL_100, description="FULL_100 or ADVANCE_20")

    @field_validator("add_ons")
    @classmethod
    def normalize_add_ons(cls, v: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in v:
            code = raw.strip().upper()
            if code not in ADDON_CATALOG:
                raise ValueError(f"Unsupported add-on code '{raw}'. Supported: {sorted(ADDON_CATALOG)}.")
            if code not in seen:
                seen.add(code)
                normalized.append(code)
        return normalized

    @field_validator("start_time", "end_time")
    @classmethod
    def ensure_tz_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v

    @model_validator(mode="after")
    def validate_car_requirement(self) -> "PricingQuoteRequest":
        if self.booking_type in (BookingType.SELF_DRIVE, BookingType.WITH_DRIVER):
            if self.car_id is None:
                raise ValueError("car_id is required for SELF_DRIVE and WITH_DRIVER quotes.")
        elif self.booking_type == BookingType.DRIVER_ONLY:
            if self.car_id is not None:
                raise ValueError("car_id must be null for DRIVER_ONLY quotes.")
        return self


class PricingBreakdown(BaseModel):
    """Informational breakdown of commercial pricing components."""
    model_config = ConfigDict(extra="forbid")

    hourly_rate: Decimal
    daily_rate: Decimal
    weekly_rate: Decimal | None = None
    driver_hourly_rate: Decimal
    driver_daily_rate: Decimal
    platform_fee_percentage: Decimal
    tax_percentage: Decimal = Decimal("0.00")
    included_km_per_day: int = 250
    included_km_per_hour: int = 20
    extra_km_rate: Decimal = Decimal("15.00")
    pricing_tier_source: str = "GLOBAL_DEFAULT"
    vehicle_category: str | None = None


class PricingQuoteResponse(BaseModel):
    """
    Authoritative server-derived pricing quote.
    Informational only; does NOT create a booking or reserve the vehicle.
    """
    model_config = ConfigDict(extra="forbid")

    car_id: uuid.UUID | None = None
    vehicle_category: str | None = None
    pricing_tier_source: str = "GLOBAL_DEFAULT"
    booking_type: BookingType
    start_time: datetime
    end_time: datetime

    # Duration metrics
    billable_hours: int
    full_days: int
    remainder_hours: int

    # Authoritative monetary components
    vehicle_rate_subtotal: Decimal = Decimal("0.00")
    multi_day_discount_amount: Decimal = Decimal("0.00")
    add_ons_amount: Decimal = Decimal("0.00")
    selected_add_ons: list[PricingAddonItem] = Field(default_factory=list)
    base_rental_amount: Decimal
    driver_charge: Decimal
    platform_service_fee: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    tax_percentage: Decimal = Decimal("0.00")
    platform_fee: Decimal
    security_deposit_amount: Decimal
    promotional_discount: Decimal
    customer_obligation_amount: Decimal
    advance_payable_amount: Decimal = Decimal("0.00")
    remaining_payable_amount: Decimal = Decimal("0.00")

    # Mileage policy
    included_km: int = 0
    extra_km_rate: Decimal = Decimal("0.00")

    # Commercial metadata
    currency: str = "INR"
    payment_option: str = "FULL_100"
    is_available: bool = True
    quote_disclaimer: str = (
        "This quote is informational and server-derived. It does not constitute a booking guarantee "
        "or vehicle hold. Final availability and rate lock occur upon booking submission."
    )
    breakdown: PricingBreakdown | None = None

