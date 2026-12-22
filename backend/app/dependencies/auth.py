from datetime import datetime, timedelta, timezone
from typing import Any
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import RecipientType
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=True)

ALLOWED_CANONICAL_ROLES = frozenset({"CUSTOMER", "OWNER", "DRIVER", "ADMIN"})
ALLOWED_TOKEN_ROLES = frozenset({"CUSTOMER", "OWNER", "CAR_OWNER", "DRIVER", "ADMIN"})


def normalize_role(role: str | None) -> str:
    """Normalize role string and canonicalize CAR_OWNER -> OWNER."""
    normalized = (role or "").strip().upper()
    if normalized == "CAR_OWNER":
        return "OWNER"
    return normalized


def resolve_user_allowed_roles(user: User, db: Session) -> list[str]:
    """Derive authoritative list of roles the user is currently permitted to assume in DB."""
    base_role = normalize_role(user.role)
    if base_role == "ADMIN":
        return ["ADMIN", "CUSTOMER", "DRIVER", "OWNER"]

    roles = {"CUSTOMER"}
    if base_role in ALLOWED_CANONICAL_ROLES:
        roles.add(base_role)

    has_driver = db.scalar(
        select(DriverProfile.id).where(DriverProfile.user_id == user.id).limit(1)
    )
    if has_driver:
        roles.add("DRIVER")

    has_car = db.scalar(
        select(Car.id).where(Car.owner_id == user.id).limit(1)
    )
    if has_car:
        roles.add("OWNER")

    return sorted(list(roles))


def create_access_token(
    user_id: int,
    role: str = "CUSTOMER",
    expires_delta: timedelta | None = None,
    extra_claims: dict[str, Any] | None = None
) -> str:
    """Create signed HMAC-SHA256 JWT access token."""
    if role == "CAR_OWNER":
        role = "OWNER"
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.jwt_access_token_expire_minutes)

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp())
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db)
) -> User:
    """
    Authenticate request via standard Bearer JWT.
    Validates token signature, expiration, user existence, and active status.
    """
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm]
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"}
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"}
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token claims: missing subject",
            headers={"WWW-Authenticate": "Bearer"}
        )

    try:
        user_id = int(user_id_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token claims: subject must be integer user ID",
            headers={"WWW-Authenticate": "Bearer"}
        )

    user = db.get(User, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"}
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account"
        )

    # Validate JWT role claim strictly against allowed roles and current DB authorization
    raw_role = payload.get("role")
    if not isinstance(raw_role, str) or not raw_role.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token claims: missing role",
            headers={"WWW-Authenticate": "Bearer"},
        )

    normalized_claim = raw_role.strip().upper()
    if normalized_claim not in ALLOWED_TOKEN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token claims: unsupported role",
            headers={"WWW-Authenticate": "Bearer"},
        )

    canonical_claim = normalize_role(normalized_claim)
    db_base_role = normalize_role(user.role)
    if db_base_role not in ALLOWED_CANONICAL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: account role is invalid.",
        )

    allowed_roles = resolve_user_allowed_roles(user, db)
    if canonical_claim not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access forbidden: token role '{canonical_claim}' is not authorized for this account.",
        )

    user.current_role = canonical_claim
    return user


class RequireRole:
    """Dependency factory ensuring authenticated user possesses one of allowed roles."""

    def __init__(self, allowed_roles: list[str]):
        self.allowed_roles = allowed_roles

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        role = getattr(current_user, "current_role", current_user.role)
        if role == "CAR_OWNER":
            role = "OWNER"
        effective_roles = set(self.allowed_roles)
        if "OWNER" in effective_roles:
            effective_roles.add("CAR_OWNER")
        if role not in effective_roles and role != "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access forbidden: required role in {self.allowed_roles}"
            )
        return current_user


def require_booking_customer(booking: Booking, user: User) -> None:
    """Ensure user is either the booking customer or an admin."""
    if getattr(user, "current_role", "CUSTOMER") == "ADMIN":
        return
    if booking.customer_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you are not the customer for this booking"
        )


def require_booking_driver(booking: Booking, user: User) -> None:
    """Ensure user is either the assigned driver or an admin."""
    if getattr(user, "current_role", "CUSTOMER") == "ADMIN":
        return
    if booking.driver_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you are not the assigned driver for this booking"
        )


def require_booking_owner(booking: Booking, user: User) -> None:
    """Ensure user is either the vehicle owner of record or an admin."""
    if getattr(user, "current_role", "CUSTOMER") == "ADMIN":
        return
    if booking.owner_of_record_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you are not the owner of record for this booking"
        )


def get_current_partner(
    current_user: User = Depends(get_current_user)
) -> tuple[User, RecipientType]:
    """
    Ensure authenticated user possesses an approved partner role (CAR_OWNER, OWNER, or DRIVER).
    Returns a tuple of (current_user, RecipientType).
    Customers and other non-partner roles are strictly forbidden.
    """
    role = getattr(current_user, "current_role", "CUSTOMER")
    if role in ("CAR_OWNER", "OWNER"):
        return current_user, RecipientType.OWNER
    elif role == "DRIVER":
        return current_user, RecipientType.DRIVER
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: registered partner role required (CAR_OWNER or DRIVER)."
        )

