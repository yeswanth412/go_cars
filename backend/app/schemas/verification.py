import uuid
from datetime import date, datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator


class OnboardingStatusResponse(BaseModel):
    """Authoritative onboarding, role capabilities, and verification state."""
    role: str
    verification_status: str  # "NOT_STARTED", "IN_PROGRESS", "SUBMITTED", "APPROVED", "REJECTED", "EXPIRED"
    is_verified: bool
    is_eligible: bool
    recommended_destination: str
    rejection_reason: str | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class CustomerVerificationSubmitRequest(BaseModel):
    """Customer driving eligibility and identity verification submission."""
    legal_name: str = Field(..., min_length=2, max_length=150)
    identity_doc_type: str = Field(..., min_length=2, max_length=50)  # e.g., "DRIVING_LICENSE", "PASSPORT", "VOTER_ID"
    license_number: str = Field(..., min_length=4, max_length=50)
    license_expiry_date: date
    document_id: uuid.UUID | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("legal_name", mode="after")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Legal name cannot be empty.")
        return cleaned

    @field_validator("identity_doc_type", mode="after")
    @classmethod
    def clean_doc_type(cls, v: str) -> str:
        allowed = {"DRIVING_LICENSE", "PASSPORT", "VOTER_ID", "NATIONAL_ID"}
        upper_v = v.strip().upper()
        if upper_v not in allowed:
            raise ValueError(f"Invalid identity_doc_type '{v}'. Allowed: {', '.join(sorted(allowed))}")
        return upper_v

    @field_validator("license_number", mode="after")
    @classmethod
    def clean_license(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("License number cannot be empty.")
        return cleaned


class CustomerVerificationResponse(BaseModel):
    """Customer verification record representation."""
    user_id: int
    legal_name: str
    identity_doc_type: str
    license_number: str
    license_expiry_date: date
    status: str  # "SUBMITTED", "APPROVED", "REJECTED", "EXPIRED"
    is_eligible: bool
    rejection_reason: str | None = None
    document_id: uuid.UUID | None = None
    submitted_at: datetime
    reviewed_at: datetime | None = None
    reviewed_by: int | None = None

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class AdminDecisionRequest(BaseModel):
    """Administrative approval or rejection request."""
    reason: str | None = Field(default=None, max_length=255)

    model_config = ConfigDict(extra="forbid")


class AdminCarReviewItem(BaseModel):
    """Vehicle attachment review item for administrative inspection."""
    car_id: uuid.UUID
    owner_id: int
    owner_name: str
    owner_email: str
    owner_phone: str
    make: str
    model: str
    year: int
    license_plate: str
    vin: str | None = None
    color: str | None = None
    category: str | None = None
    odometer_km: int | None = None
    service_area: str | None = None
    seating_capacity: int
    fuel_type: str
    transmission: str
    location_city: str
    is_active: bool
    is_available: bool
    verification_status: str  # "SUBMITTED", "APPROVED", "REJECTED", "SUSPENDED"
    rejection_reason: str | None = None
    suspension_reason: str | None = None
    rc_number: str | None = None
    insurance_policy_number: str | None = None
    insurance_expiry: date | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class DocumentUploadResponse(BaseModel):
    """Metadata response for an uploaded private verification document."""
    id: uuid.UUID
    user_id: int
    doc_type: str
    original_filename: str
    content_type: str
    file_size_bytes: int
    status: str = "UPLOADED"
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class StorageConfigStatusResponse(BaseModel):
    """Current document storage provider configuration status."""
    is_enabled: bool
    provider: str  # "local_secure", "external_s3", "unconfigured"
    max_file_size_mb: int
    allowed_types: list[str]

    model_config = ConfigDict(from_attributes=True, extra="ignore")
