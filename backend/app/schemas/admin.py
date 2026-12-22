from datetime import date, datetime
from decimal import Decimal
import uuid
from pydantic import BaseModel, ConfigDict, Field


class AdminDriverReviewItem(BaseModel):
    """Admin review representation of a driver applicant."""
    profile_id: uuid.UUID
    user_id: int
    full_name: str
    email: str
    phone: str
    license_number: str
    license_expiry_date: date
    experience_years: int
    rating: Decimal
    is_available: bool
    is_verified: bool
    is_license_expired: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class AdminPendingDriversResponse(BaseModel):
    """Paginated collection of pending driver verification applications."""
    items: list[AdminDriverReviewItem]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(extra="forbid")


class AdminDriverRejectRequest(BaseModel):
    """Optional validation reason when rejecting driver verification."""
    reason: str | None = Field(default=None, max_length=255)

    model_config = ConfigDict(extra="forbid")


class AdminDriverDecisionResponse(BaseModel):
    """Result of admin verification decision."""
    profile_id: uuid.UUID
    user_id: int
    is_verified: bool
    is_available: bool
    message: str

    model_config = ConfigDict(extra="forbid")
