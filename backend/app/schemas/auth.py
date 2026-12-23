from datetime import date, datetime
import re
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.verification import OnboardingStatusResponse

EMAIL_REGEX = re.compile(r"^[\w\.\+\-]+@[\w\-]+\.[a-zA-Z]{2,}$")


class UserRegisterRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=255)
    phone: str = Field(..., min_length=7, max_length=20)
    password: str = Field(..., min_length=6, max_length=128)
    role: str = Field(default="CUSTOMER")
    # Optional driver registration fields
    license_number: str | None = Field(default=None, max_length=50)
    license_expiry_date: date | None = None
    experience_years: int | None = Field(default=None, ge=0)

    model_config = ConfigDict(extra="forbid")

    @field_validator("email", mode="after")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned

    @field_validator("role", mode="after")
    @classmethod
    def validate_role(cls, v: str) -> str:
        role_upper = v.upper()
        if role_upper == "ADMIN":
            raise ValueError("Registration as ADMIN is not permitted.")
        if role_upper == "CAR_OWNER":
            role_upper = "OWNER"
        if role_upper not in ("CUSTOMER", "OWNER", "DRIVER"):
            raise ValueError(f"Invalid registration role '{v}'. Allowed roles: CUSTOMER, OWNER, DRIVER.")
        return role_upper

    @field_validator("phone", mode="after")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Phone number cannot be empty.")
        return cleaned


class UserLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1)

    model_config = ConfigDict(extra="forbid")

    @field_validator("email", mode="after")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned


class SwitchRoleRequest(BaseModel):
    role: str

    model_config = ConfigDict(extra="forbid")

    @field_validator("role", mode="after")
    @classmethod
    def validate_role(cls, v: str) -> str:
        role_upper = v.upper()
        if role_upper == "CAR_OWNER":
            role_upper = "OWNER"
        if role_upper not in ("CUSTOMER", "OWNER", "DRIVER", "ADMIN"):
            raise ValueError(f"Invalid role '{v}'. Allowed roles: CUSTOMER, OWNER, DRIVER, ADMIN.")
        return role_upper


class UserResponse(BaseModel):
    id: int
    first_name: str
    last_name: str
    email: str
    phone: str
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    role: str
    is_active: bool
    email_verified: bool = False
    allowed_roles: list[str] = Field(default_factory=lambda: ["CUSTOMER"])
    onboarding_status: OnboardingStatusResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

    model_config = ConfigDict(from_attributes=True)


class GenericMessageResponse(BaseModel):
    status: str = "ok"
    message: str

    model_config = ConfigDict(extra="forbid")


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=8, max_length=255)

    model_config = ConfigDict(extra="forbid")


class EmailActionRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)

    model_config = ConfigDict(extra="forbid")

    @field_validator("email", mode="after")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=8, max_length=255)
    new_password: str = Field(..., min_length=6, max_length=128)

    model_config = ConfigDict(extra="forbid")


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)

    model_config = ConfigDict(extra="forbid")


def _normalize_optional_role(v: str | None) -> str | None:
    if v is None or not v.strip():
        return None
    role_upper = v.strip().upper()
    if role_upper == "CAR_OWNER":
        role_upper = "OWNER"
    if role_upper not in ("CUSTOMER", "OWNER", "DRIVER", "ADMIN"):
        raise ValueError(f"Invalid role '{v}'.")
    return role_upper


class OtpRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    role: str | None = Field(default=None)

    model_config = ConfigDict(extra="forbid")

    @field_validator("email", mode="after")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned

    @field_validator("role", mode="after")
    @classmethod
    def validate_role(cls, v: str | None) -> str | None:
        return _normalize_optional_role(v)


class OtpVerifyRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    otp: str = Field(..., min_length=6, max_length=6)
    role: str | None = Field(default=None)

    model_config = ConfigDict(extra="forbid")

    @field_validator("email", mode="after")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned

    @field_validator("otp", mode="after")
    @classmethod
    def validate_otp(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned.isdigit() or len(cleaned) != 6:
            raise ValueError("OTP must be a 6-digit numeric code.")
        return cleaned

    @field_validator("role", mode="after")
    @classmethod
    def validate_role(cls, v: str | None) -> str | None:
        return _normalize_optional_role(v)


class DevEmailOutboxItem(BaseModel):
    id: uuid.UUID
    recipient_email: str
    sender_email: str
    purpose: str
    subject: str
    text_body: str
    html_body: str
    delivery_mode: str
    status: str
    provider_message_id: str | None = None
    error_message: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EmailLinkRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)

    model_config = ConfigDict(extra="forbid")

    @field_validator("email", mode="after")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned


class EmailLinkVerifyRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=2048)

    model_config = ConfigDict(extra="forbid")
