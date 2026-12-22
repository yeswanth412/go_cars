from typing import Any
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.routes.auth import get_allowed_roles
from app.db.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.auth import UserResponse
from app.services.verification_service import VerificationService

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get current authenticated user profile and onboarding status",
)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve profile details, role, and authoritative onboarding state for authenticated user.
    Identity and role are derived strictly from the validated Bearer JWT.
    """
    role = getattr(current_user, "current_role", current_user.role)
    if role == "CAR_OWNER":
        role = "OWNER"

    temp_user = User(
        id=current_user.id,
        first_name=current_user.first_name,
        last_name=current_user.last_name,
        email=current_user.email,
        phone=current_user.phone,
        password_hash=current_user.password_hash,
        role=role,
        is_active=current_user.is_active,
    )

    verification_svc = VerificationService(db=db)
    onboarding_status = verification_svc.get_onboarding_status(temp_user, db)
    allowed_roles = get_allowed_roles(current_user, db)

    return UserResponse(
        id=current_user.id,
        first_name=current_user.first_name,
        last_name=current_user.last_name,
        email=current_user.email,
        phone=current_user.phone,
        role=role,
        is_active=current_user.is_active,
        allowed_roles=allowed_roles,
        onboarding_status=onboarding_status,
        emergency_contact_name=getattr(current_user, "emergency_contact_name", None),
        emergency_contact_phone=getattr(current_user, "emergency_contact_phone", None),
    )
