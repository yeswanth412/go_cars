from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.trip import TripHandoffResponse, TripReturnResponse, TripTelemetryResponse
from app.schemas.verification import OnboardingStatusResponse


class CustomerProfileResponse(BaseModel):
    """Customer-safe authenticated user profile representation."""
    id: int
    first_name: str
    last_name: str
    email: str
    phone: str
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    role: str
    is_active: bool
    is_verified: bool = False
    onboarding_status: OnboardingStatusResponse | None = None

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CustomerProfileUpdateRequest(BaseModel):
    """Customer-submitted profile updates."""
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    phone: str | None = Field(default=None, min_length=7, max_length=20)
    emergency_contact_name: str | None = Field(default=None, max_length=100)
    emergency_contact_phone: str | None = Field(default=None, max_length=20)

    model_config = ConfigDict(extra="forbid")


class CustomerDriverItemResponse(BaseModel):
    """Customer-safe summary of an eligible driver available for hire."""
    id: uuid.UUID
    user_id: int
    first_name: str
    last_name: str
    experience_years: int
    rating: Decimal
    is_available: bool

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CustomerDriverListResponse(BaseModel):
    """Paginated collection of available drivers."""
    items: list[CustomerDriverItemResponse]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(extra="forbid")


class CustomerTripDetailResponse(BaseModel):
    """Customer-safe comprehensive trip progress and telemetry view."""
    booking_id: uuid.UUID
    status: str
    booking_type: str
    start_time: datetime
    end_time: datetime
    pickup_location: str
    dropoff_location: str
    handoff: TripHandoffResponse | None = None
    latest_telemetry: TripTelemetryResponse | None = None
    telemetry_history: list[TripTelemetryResponse] = Field(default_factory=list)
    trip_return: TripReturnResponse | None = None

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class SupportMessageCreateRequest(BaseModel):
    """Content for creating or replying to a support ticket."""
    message: str = Field(..., min_length=1)

    model_config = ConfigDict(extra="forbid")


class SupportMessageResponse(BaseModel):
    """Customer-safe support message item."""
    id: uuid.UUID
    ticket_id: uuid.UUID
    sender_user_id: int
    sender_name: str
    sender_role: str
    message: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class SupportTicketCreateRequest(BaseModel):
    """Payload to create a new customer support ticket."""
    booking_id: uuid.UUID | None = None
    subject: str = Field(..., min_length=3, max_length=150)
    description: str = Field(..., min_length=5)
    category: str = Field(default="GENERAL")
    priority: str = Field(default="NORMAL")

    model_config = ConfigDict(extra="forbid")


class SupportTicketResponse(BaseModel):
    """Customer-safe support ticket representation."""
    id: uuid.UUID
    user_id: int
    booking_id: uuid.UUID | None = None
    subject: str
    description: str
    category: str
    status: str
    priority: str
    admin_notes: str | None = None
    resolved_at: datetime | None = None
    resolved_by_user_id: int | None = None
    created_at: datetime
    updated_at: datetime
    messages: list[SupportMessageResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class SupportTicketListResponse(BaseModel):
    """Paginated collection of support tickets."""
    items: list[SupportTicketResponse]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(extra="forbid")


class AdminSupportTicketUpdateRequest(BaseModel):
    """Admin update payload for a support ticket."""
    status: str | None = None
    priority: str | None = None
    admin_notes: str | None = None

    model_config = ConfigDict(extra="forbid")
