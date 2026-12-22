from datetime import date, datetime
from decimal import Decimal
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field


class OwnerProfileCreateRequest(BaseModel):
    business_name: str | None = Field(default=None, max_length=150)
    business_type: str = Field(default="INDIVIDUAL", max_length=50)
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=20)
    address_line1: str | None = Field(default=None, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    pan_number: str | None = Field(default=None, max_length=20)
    gst_number: str | None = Field(default=None, max_length=20)
    id_proof_doc_id: uuid.UUID | None = None
    address_proof_doc_id: uuid.UUID | None = None

    model_config = ConfigDict(extra="forbid")


class OwnerProfileUpdateRequest(BaseModel):
    business_name: str | None = Field(default=None, max_length=150)
    business_type: str | None = Field(default=None, max_length=50)
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=20)
    address_line1: str | None = Field(default=None, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    pan_number: str | None = Field(default=None, max_length=20)
    gst_number: str | None = Field(default=None, max_length=20)
    id_proof_doc_id: uuid.UUID | None = None
    address_proof_doc_id: uuid.UUID | None = None

    model_config = ConfigDict(extra="forbid")


class OwnerProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: int
    business_name: str | None = None
    business_type: str
    contact_email: str | None = None
    contact_phone: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    pan_number: str | None = None
    gst_number: str | None = None
    id_proof_doc_id: uuid.UUID | None = None
    address_proof_doc_id: uuid.UUID | None = None
    verification_status: str
    rejection_reason: str | None = None
    is_verified: bool
    verified_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminOwnerReviewItem(BaseModel):
    owner_id: int
    name: str
    email: str
    phone: str
    profile_id: uuid.UUID | None = None
    business_name: str | None = None
    business_type: str | None = None
    city: str | None = None
    state: str | None = None
    pan_number: str | None = None
    gst_number: str | None = None
    verification_status: str
    is_verified: bool
    is_active: bool
    id_proof_doc_id: uuid.UUID | None = None
    address_proof_doc_id: uuid.UUID | None = None
    total_cars: int = 0
    submitted_at: datetime | None = None
    rejection_reason: str | None = None

    model_config = ConfigDict(from_attributes=True)


class OwnerCarDocumentCreateRequest(BaseModel):
    doc_type: str = Field(..., max_length=50, description="RC, INSURANCE, PUC, FITNESS, PERMIT")
    document_id: uuid.UUID = Field(..., description="Document ID returned from document upload")
    document_number: str | None = Field(default=None, max_length=100)
    expiry_date: date | None = None

    model_config = ConfigDict(extra="forbid")


class OwnerCarDocumentResponse(BaseModel):
    id: uuid.UUID
    car_id: uuid.UUID
    doc_type: str
    document_id: uuid.UUID
    document_number: str | None = None
    expiry_date: date | None = None
    verification_status: str
    rejection_reason: str | None = None
    verified_at: datetime | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminCarDocumentVerifyRequest(BaseModel):
    is_approved: bool
    reason: str | None = Field(default=None, max_length=255)

    model_config = ConfigDict(extra="forbid")


class CarMaintenanceBlockCreateRequest(BaseModel):
    start_time: datetime
    end_time: datetime
    reason: str = Field(..., min_length=2, max_length=100)

    model_config = ConfigDict(extra="forbid")


class CarMaintenanceBlockResponse(BaseModel):
    id: uuid.UUID
    car_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    reason: str
    status: str
    created_by_user_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OwnerVehicleAvailabilityUpdateRequest(BaseModel):
    is_available: bool
    reason: str | None = Field(default=None, max_length=255)

    model_config = ConfigDict(extra="forbid")


class OwnerVehiclePricingResponse(BaseModel):
    car_id: uuid.UUID
    category: str
    location_city: str
    base_daily_rate: Decimal
    driver_daily_charge: Decimal
    platform_fee_percent: Decimal
    security_deposit: Decimal
    currency: str = "INR"


class OwnerTripSummaryResponse(BaseModel):
    booking_id: uuid.UUID
    car_id: uuid.UUID
    car_make_model: str
    license_plate: str
    customer_name: str
    booking_type: str
    status: str
    start_time: datetime
    end_time: datetime
    total_amount: Decimal
    owner_earnings: Decimal
    currency: str = "INR"

    model_config = ConfigDict(from_attributes=True)
