from datetime import date
import uuid
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.driver import DriverProfile
from app.models.user import User
from app.schemas.admin import (
    AdminDriverDecisionResponse,
    AdminDriverReviewItem,
    AdminPendingDriversResponse,
)


class AdminDriverService:
    """Authoritative service for administrator review and driver credential verification."""

    def __init__(self, db: Session):
        self.db = db

    def _resolve_profile_with_user(self, driver_identifier: str, for_update: bool = False) -> tuple[DriverProfile, User]:
        """
        Locate driver profile and associated user record by either profile UUID or user integer ID.
        """
        profile = None
        # 1. Try resolving as DriverProfile UUID
        try:
            profile_uuid = uuid.UUID(driver_identifier)
            stmt = select(DriverProfile).where(DriverProfile.id == profile_uuid)
            if for_update:
                stmt = stmt.with_for_update()
            profile = self.db.execute(stmt).scalar_one_or_none()
        except ValueError:
            pass

        # 2. Try resolving as User ID integer
        if not profile:
            try:
                user_id = int(driver_identifier)
                stmt = select(DriverProfile).where(DriverProfile.user_id == user_id)
                if for_update:
                    stmt = stmt.with_for_update()
                profile = self.db.execute(stmt).scalar_one_or_none()
            except ValueError:
                pass

        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Driver profile '{driver_identifier}' not found.",
            )

        user = self.db.get(User, profile.user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User account for driver profile '{driver_identifier}' not found.",
            )

        return profile, user

    def _to_review_item(self, profile: DriverProfile, user: User) -> AdminDriverReviewItem:
        return AdminDriverReviewItem(
            profile_id=profile.id,
            user_id=profile.user_id,
            full_name=f"{user.first_name} {user.last_name}".strip(),
            email=user.email,
            phone=user.phone,
            license_number=profile.license_number,
            license_expiry_date=profile.license_expiry_date,
            experience_years=profile.experience_years,
            rating=profile.rating,
            is_available=profile.is_available,
            is_verified=profile.is_verified,
            is_license_expired=(profile.license_expiry_date < date.today()),
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

    def list_pending_drivers(self, limit: int = 20, offset: int = 0) -> AdminPendingDriversResponse:
        """
        List all drivers awaiting platform verification, ordered FIFO by application date.
        """
        base_query = (
            select(DriverProfile, User)
            .join(User, DriverProfile.user_id == User.id)
            .where(DriverProfile.is_verified.is_(False))
        )

        total_stmt = select(func.count()).select_from(base_query.subquery())
        total = self.db.execute(total_stmt).scalar() or 0

        drivers_stmt = (
            base_query
            .order_by(DriverProfile.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        rows = self.db.execute(drivers_stmt).all()

        items = [self._to_review_item(profile, user) for profile, user in rows]
        return AdminPendingDriversResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_driver_review(self, driver_identifier: str) -> AdminDriverReviewItem:
        """
        Retrieve minimum necessary review details for an individual driver application.
        """
        profile, user = self._resolve_profile_with_user(driver_identifier)
        return self._to_review_item(profile, user)

    def verify_driver(self, driver_identifier: str, admin_user_id: int | None = None) -> AdminDriverDecisionResponse:
        """
        Approve driver application. Enforces that license is not expired and driver is not already verified.
        Drivers/admins cannot verify their own profiles.
        """
        profile, user = self._resolve_profile_with_user(driver_identifier, for_update=True)

        if admin_user_id is not None and profile.user_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot verify their own driver applications.",
            )

        if profile.is_verified:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Driver is already verified.",
            )

        if profile.license_expiry_date < date.today():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot verify driver with an expired driving license.",
            )

        profile.is_verified = True
        self.db.add(profile)
        self.db.flush()

        return AdminDriverDecisionResponse(
            profile_id=profile.id,
            user_id=profile.user_id,
            is_verified=True,
            is_available=profile.is_available,
            message="Driver application verified successfully.",
        )

    def reject_driver(
        self,
        driver_identifier: str,
        reason: str | None = None,
        admin_user_id: int | None = None,
    ) -> AdminDriverDecisionResponse:
        """
        Reject driver application. Marks driver as unverified and offline.
        Can be reconsidered later by admin if updated documentation is presented.
        Drivers/admins cannot reject their own profiles.
        """
        profile, user = self._resolve_profile_with_user(driver_identifier, for_update=True)

        if admin_user_id is not None and profile.user_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot reject their own driver applications.",
            )

        # If already rejected and offline, return 409
        if not profile.is_verified and not profile.is_available:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Driver application has already been rejected.",
            )

        profile.is_verified = False
        profile.is_available = False
        self.db.add(profile)
        self.db.flush()

        msg = f"Driver application rejected: {reason.strip()}" if reason and reason.strip() else "Driver application rejected."
        return AdminDriverDecisionResponse(
            profile_id=profile.id,
            user_id=profile.user_id,
            is_verified=False,
            is_available=False,
            message=msg,
        )

