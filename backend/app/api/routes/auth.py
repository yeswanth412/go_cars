from typing import Any
import re
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import (
    rate_limit_email_verify,
    rate_limit_login,
    rate_limit_otp_request,
    rate_limit_otp_verify,
    rate_limit_password_change,
    rate_limit_password_reset,
    rate_limit_register,
)
from app.core.security import hash_password, verify_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token, get_current_user, resolve_user_allowed_roles
from app.dependencies.transaction import get_db_transaction
from app.models.auth_token import DevEmailOutbox
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    DevEmailOutboxItem,
    EmailActionRequest,
    EmailLinkRequest,
    EmailLinkVerifyRequest,
    GenericMessageResponse,
    OtpRequest,
    OtpVerifyRequest,
    ResetPasswordRequest,
    SwitchRoleRequest,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.services.auth_email_service import AuthEmailService
from app.services.verification_service import VerificationService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def get_allowed_roles(user: User, db: Session) -> list[str]:
    """Derive list of roles the user is authorized to assume."""
    return resolve_user_allowed_roles(user, db)


def _build_user_response(user: User, active_role: str, db: Session) -> UserResponse:
    temp_user = User(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        phone=user.phone,
        password_hash=user.password_hash,
        role=active_role,
        is_active=user.is_active,
        email_verified=bool(getattr(user, "email_verified", False)),
    )
    onboarding_status = VerificationService(db=db).get_onboarding_status(temp_user, db)
    allowed_roles = get_allowed_roles(user, db)
    return UserResponse(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        phone=user.phone,
        emergency_contact_name=user.emergency_contact_name,
        emergency_contact_phone=user.emergency_contact_phone,
        role=active_role,
        is_active=user.is_active,
        email_verified=bool(getattr(user, "email_verified", False)),
        allowed_roles=allowed_roles,
        onboarding_status=onboarding_status,
    )


def _build_token_response(user: User, active_role: str, db: Session) -> TokenResponse:
    token = create_access_token(user_id=user.id, role=active_role)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_build_user_response(user, active_role, db),
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account with role-specific credentials",
    dependencies=[Depends(rate_limit_register)],
)
def register(
    req: UserRegisterRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Register a new user account with Argon2 password hashing and send SMTP email verification.
    Client cannot self-assign the ADMIN role.
    """
    existing_email = db.execute(select(User).where(User.email == req.email)).scalar_one_or_none()
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email address already exists.",
        )

    existing_phone = db.execute(select(User).where(User.phone == req.phone)).scalar_one_or_none()
    if existing_phone:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this phone number already exists.",
        )

    user = User(
        first_name=req.first_name.strip(),
        last_name=req.last_name.strip(),
        email=req.email.lower().strip(),
        phone=req.phone.strip(),
        password_hash=hash_password(req.password),
        role=req.role,
        is_active=True,
        email_verified=False,
    )
    db.add(user)
    db.flush()

    if req.role == "DRIVER" and req.license_number and req.license_expiry_date:
        existing_license = db.execute(
            select(DriverProfile).where(DriverProfile.license_number == req.license_number.strip().upper())
        ).scalar_one_or_none()
        if existing_license:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A driver profile with this license number already exists.",
            )

        driver_profile = DriverProfile(
            user_id=user.id,
            license_number=req.license_number.strip().upper(),
            license_expiry_date=req.license_expiry_date,
            experience_years=req.experience_years or 0,
            is_available=True,
            is_verified=False,
        )
        db.add(driver_profile)
        db.flush()

    # Dispatch email verification challenge via configurable email adapter
    AuthEmailService(db).issue_email_verification(user, enforce_cooldown=False)

    active_role = "OWNER" if user.role == "CAR_OWNER" else user.role
    return _build_token_response(user, active_role, db)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate user and issue JWT token with authoritative onboarding status",
    dependencies=[Depends(rate_limit_login)],
)
def login(
    req: UserLoginRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    """Authenticate user credentials against Argon2 password hash."""
    user = db.execute(select(User).where(User.email == req.email.lower().strip())).scalar_one_or_none()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account. Please contact support.",
        )

    role = "OWNER" if user.role == "CAR_OWNER" else user.role
    return _build_token_response(user, role, db)


@router.post(
    "/verify-email",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify user email address from emailed token",
    dependencies=[Depends(rate_limit_email_verify)],
)
def verify_email(
    req: VerifyEmailRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    user = AuthEmailService(db).verify_email_token(req.token)
    return GenericMessageResponse(
        status="verified",
        message=f"Email '{user.email}' has been verified successfully.",
    )


@router.post(
    "/resend-verification",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Resend verification email (anti-enumeration safe)",
    dependencies=[Depends(rate_limit_otp_request)],
)
def resend_verification(
    req: EmailActionRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    AuthEmailService(db).resend_verification_for_email(req.email)
    return GenericMessageResponse(
        status="sent",
        message="If an unverified active account matches that email, a verification link has been sent.",
    )


@router.post(
    "/forgot-password",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Request password reset link via email (anti-enumeration safe)",
    dependencies=[Depends(rate_limit_password_reset)],
)
def forgot_password(
    req: EmailActionRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    AuthEmailService(db).request_password_reset(req.email)
    return GenericMessageResponse(
        status="sent",
        message="If an active account matches that email, password reset instructions have been sent.",
    )


@router.post(
    "/reset-password",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Reset password using single-use emailed reset token",
    dependencies=[Depends(rate_limit_password_reset)],
)
def reset_password(
    req: ResetPasswordRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    AuthEmailService(db).reset_password_with_token(req.token, req.new_password)
    return GenericMessageResponse(
        status="reset",
        message="Your password has been reset successfully. You may now sign in.",
    )


@router.post(
    "/change-password",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Change password for authenticated user",
    dependencies=[Depends(rate_limit_password_change)],
)
def change_password(
    req: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_transaction),
) -> Any:
    AuthEmailService(db).change_password(
        user=current_user,
        current_password=req.current_password,
        new_password=req.new_password,
    )
    return GenericMessageResponse(
        status="changed",
        message="Your password has been updated and confirmation email sent.",
    )


@router.post(
    "/otp/request",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Request 6-digit Email OTP login code",
    dependencies=[Depends(rate_limit_otp_request)],
)
def request_login_otp(
    req: OtpRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    AuthEmailService(db).request_email_otp(email=req.email, role_hint=req.role)
    return GenericMessageResponse(
        status="sent",
        message="If an active account matches that email, a one-time login code has been sent.",
    )


@router.post(
    "/otp/verify",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify 6-digit Email OTP and create authenticated session",
    dependencies=[Depends(rate_limit_otp_verify)],
)
def verify_login_otp(
    req: OtpVerifyRequest,
    db: Session = Depends(get_db),
) -> Any:
    """
    Validate 6-digit OTP challenge. Uses explicit commit even on invalid attempts so
    failed attempt counters and lockouts persist across failed requests.
    """
    service = AuthEmailService(db)
    user, ok, err_msg = service.verify_email_otp(email=req.email, otp_code=req.otp)
    if db.in_nested_transaction():
        db.flush()
    else:
        db.commit()

    if not ok or not user:
        http_status = (
            status.HTTP_429_TOO_MANY_REQUESTS
            if "Maximum OTP" in err_msg
            else status.HTTP_401_UNAUTHORIZED
        )
        raise HTTPException(status_code=http_status, detail=err_msg)

    allowed = get_allowed_roles(user, db)
    base_role = "OWNER" if user.role.upper() == "CAR_OWNER" else user.role.upper()
    active_role = base_role

    if req.role:
        if req.role == "ADMIN" and user.role.upper() != "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: verified email does not grant administrator privileges.",
            )
        if req.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"User is not authorized for role '{req.role}'. Allowed roles: {allowed}",
            )
        active_role = req.role

    return _build_token_response(user, active_role, db)


def _resolve_trusted_frontend_origin(request: Request) -> str:
    """Resolve safe frontend origin matching CORS allowlist/regex, defaulting to settings.frontend_base_url."""
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if not origin:
        return settings.frontend_base_url.rstrip("/")
    allowed = {o.strip().rstrip("/") for o in (settings.cors_origins or [])}
    if origin in allowed:
        return origin
    if settings.cors_origin_regex:
        try:
            if re.fullmatch(settings.cors_origin_regex, origin):
                return origin
        except re.error:
            pass
    return settings.frontend_base_url.rstrip("/")


@router.post(
    "/email-link/request",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Send a verification link to any valid email address via SMTP or local dev outbox",
    dependencies=[Depends(rate_limit_otp_request)],
)
def request_email_access_link(
    req: EmailLinkRequest,
    request: Request,
    db: Session = Depends(get_db_transaction),
) -> Any:
    frontend_origin = _resolve_trusted_frontend_origin(request)
    delivery_mode = AuthEmailService(db).request_email_access_link(
        email=req.email,
        frontend_base_url=frontend_origin,
    )
    return GenericMessageResponse(
        status="sent",
        message=(
            f"Verification link prepared for {req.email} ({delivery_mode}). "
            "Open the link in your email to verify access and continue."
        ),
    )


@router.post(
    "/email-link/verify",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify email access link token and establish an authenticated session",
    dependencies=[Depends(rate_limit_otp_verify)],
)
def verify_email_access_link(
    req: EmailLinkVerifyRequest,
    db: Session = Depends(get_db_transaction),
) -> Any:
    user, active_role = AuthEmailService(db).verify_email_access_link(token=req.token)
    return _build_token_response(user, active_role, db)


@router.get(
    "/dev-emails",
    response_model=list[DevEmailOutboxItem],
    status_code=status.HTTP_200_OK,
    summary="Inspect local development/test outbound emails (explicit dev/testing environments only)",
)
def list_dev_emails(
    recipient: str | None = Query(default=None, description="Filter by recipient email"),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Any:
    if not settings.is_dev_email_outbox_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Development email outbox is disabled in this environment.",
        )

    stmt = select(DevEmailOutbox).order_by(DevEmailOutbox.created_at.desc()).limit(limit)
    if recipient and recipient.strip():
        stmt = (
            select(DevEmailOutbox)
            .where(DevEmailOutbox.recipient_email == recipient.strip().lower())
            .order_by(DevEmailOutbox.created_at.desc())
            .limit(limit)
        )
    rows = db.scalars(stmt).all()
    return [DevEmailOutboxItem.model_validate(r) for r in rows]


@router.post(
    "/switch-role",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Switch active session role if user is authorized",
)
def switch_role(
    req: SwitchRoleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Switch active session role and mint new JWT token with updated role claims.
    Verifies that the user possesses authorization for the requested role.
    """
    target_role = req.role
    allowed = get_allowed_roles(current_user, db)
    if target_role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User is not authorized for role '{target_role}'. Allowed roles: {allowed}",
        )

    return _build_token_response(current_user, target_role, db)


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get authenticated user info with dynamic onboarding status",
)
def get_auth_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve authoritative user identity, roles, and onboarding/verification status.
    """
    role = getattr(current_user, "current_role", current_user.role)
    if role == "CAR_OWNER":
        role = "OWNER"

    return _build_user_response(current_user, role, db)
