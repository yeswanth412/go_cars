from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import BookingType, PaymentOption


class BookingCustomerCarSummary(BaseModel):
    """Customer-safe representation of the booked car."""
    id: uuid.UUID
    make: str
    model: str
    year: int
    color: str | None = None
    transmission: str
    fuel_type: str
    location_city: str

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class BookingCreateRequest(BaseModel):
    """
    Customer input required to create a new booking.
    Strictly forbids client-supplied monetary, driver, or owner fields.
    """
    model_config = ConfigDict(extra="forbid")

    car_id: uuid.UUID | None = Field(default=None, description="Target vehicle UUID (required for SELF_DRIVE/WITH_DRIVER, must be null for DRIVER_ONLY)")
    booking_type: BookingType = Field(..., description="Rental type: SELF_DRIVE, WITH_DRIVER, or DRIVER_ONLY")
    start_time: datetime = Field(..., description="Requested start time in UTC")
    end_time: datetime = Field(..., description="Requested return time in UTC")
    pickup_location: str | None = Field(default=None, max_length=255, description="Pickup location or hub")
    dropoff_location: str | None = Field(default=None, max_length=255, description="Dropoff location or hub")
    payment_option: PaymentOption = Field(default=PaymentOption.FULL_100, description="Payment option")
    add_ons: list[str] = Field(default_factory=list, description="Optional server-catalog add-on codes")
    preferred_driver_id: int | None = Field(
        default=None,
        gt=0,
        description="Optional customer-selected driver user ID for DRIVER_ONLY or WITH_DRIVER bookings",
    )

    @field_validator("start_time", "end_time")
    @classmethod
    def ensure_tz_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v

    @model_validator(mode="after")
    def validate_product_car_rules(self) -> "BookingCreateRequest":
        if self.booking_type in (BookingType.SELF_DRIVE, BookingType.WITH_DRIVER):
            if self.car_id is None:
                raise ValueError("car_id is required for SELF_DRIVE and WITH_DRIVER bookings.")
        elif self.booking_type == BookingType.DRIVER_ONLY:
            if self.car_id is not None:
                raise ValueError("car_id must be null for DRIVER_ONLY bookings.")
        if self.booking_type == BookingType.SELF_DRIVE and self.preferred_driver_id is not None:
            raise ValueError("preferred_driver_id must not be provided for SELF_DRIVE bookings.")
        return self


class BookingListItemResponse(BaseModel):
    """Customer-safe summary of a booking for history listings."""
    id: uuid.UUID
    car_id: uuid.UUID | None = None
    car: BookingCustomerCarSummary | None = None
    booking_type: str
    status: str
    start_time: datetime
    end_time: datetime
    pickup_location: str
    dropoff_location: str
    payment_stage: str
    customer_obligation_amount: Decimal
    amount_paid: Decimal
    amount_due: Decimal
    amount_refunded: Decimal
    net_paid: Decimal
    tax_amount: Decimal = Decimal("0.00")
    security_deposit_amount: Decimal
    deposit_status: str = "NONE"
    security_deposit_held_amount: Decimal = Decimal("0.00")
    security_deposit_captured_amount: Decimal = Decimal("0.00")
    security_deposit_released_amount: Decimal = Decimal("0.00")
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class BookingListResponse(BaseModel):
    """Paginated collection envelope for customer booking history."""
    items: list[BookingListItemResponse]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(extra="forbid")


class BookingStatusHistoryResponse(BaseModel):
    id: uuid.UUID
    booking_id: uuid.UUID
    from_status: str | None = None
    to_status: str
    changed_by_user_id: int | None = None
    reason: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class BookingDetailResponse(BaseModel):
    """Customer-safe detailed representation of a booking including authoritative financial snapshot."""
    id: uuid.UUID
    car_id: uuid.UUID | None = None
    driver_id: int | None = None
    car: BookingCustomerCarSummary | None = None
    booking_type: str
    status: str
    start_time: datetime
    end_time: datetime
    pickup_location: str
    dropoff_location: str
    payment_stage: str
    payment_option: str

    # Authoritative Commercial Snapshot
    base_rental_amount: Decimal
    driver_charge: Decimal
    platform_fee: Decimal
    tax_amount: Decimal = Decimal("0.00")
    security_deposit_amount: Decimal
    deposit_status: str = "NONE"
    security_deposit_held_amount: Decimal = Decimal("0.00")
    security_deposit_captured_amount: Decimal = Decimal("0.00")
    security_deposit_released_amount: Decimal = Decimal("0.00")
    promotional_discount: Decimal
    customer_obligation_amount: Decimal
    pricing_snapshot: dict[str, Any] | None = None

    # Operational Balances
    amount_paid: Decimal
    amount_due: Decimal
    amount_refunded: Decimal
    net_paid: Decimal
    cancellation_fee: Decimal = Decimal("0.00")
    refund_amount: Decimal = Decimal("0.00")

    cancellation_reason: str | None = None
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    status_history: list[BookingStatusHistoryResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class BookingCancelRequest(BaseModel):
    """Optional reason when requesting cancellation."""
    reason: str | None = Field(default=None, max_length=255)

    model_config = ConfigDict(extra="forbid")


class BookingCancelResponse(BaseModel):
    """Result of technical booking cancellation."""
    booking_id: uuid.UUID
    status: str
    cancelled_at: datetime
    cancellation_reason: str | None = None
    cancellation_fee: Decimal = Decimal("0.00")
    refund_amount: Decimal = Decimal("0.00")
    message: str

    model_config = ConfigDict(extra="forbid")
