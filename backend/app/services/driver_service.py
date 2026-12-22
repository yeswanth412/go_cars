from datetime import datetime, timezone
from decimal import Decimal
import uuid
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.booking import Booking
from app.models.dispatch import DispatchOffer
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType
from app.models.user import User
from app.schemas.driver import DriverProfileCreateRequest
from app.services.car_service import (
    active_hold_cutoff,
    is_start_time_in_past,
    non_expired_blocking_booking_clause,
)


class DriverService:
    """Authoritative service for driver onboarding, profile management, and operational eligibility."""

    def __init__(self, db: Session):
        self.db = db

    def get_profile(self, user_id: int) -> DriverProfile:
        """
        Retrieve driver profile for the authenticated user.
        Raises HTTP 404 if profile has not been created yet.
        """
        profile = self.db.execute(
            select(DriverProfile).where(DriverProfile.user_id == user_id)
        ).scalar_one_or_none()

        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Driver profile not found. Please complete driver onboarding.",
            )
        return profile

    def create_profile(self, user_id: int, data: DriverProfileCreateRequest) -> DriverProfile:
        """
        Create a new driver profile for the authenticated driver.
        Enforces:
        - 1:1 relationship between user and driver profile (409 Conflict if already exists).
        - License number uniqueness across all drivers (409 Conflict if duplicate).
        - is_verified is strictly False (drivers cannot self-verify).
        """
        existing_profile = self.db.execute(
            select(DriverProfile).where(DriverProfile.user_id == user_id)
        ).scalar_one_or_none()
        if existing_profile:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Driver profile already exists for this account.",
            )

        cleaned_license = data.license_number.strip().upper()
        existing_license = self.db.execute(
            select(DriverProfile).where(func.upper(DriverProfile.license_number) == cleaned_license)
        ).scalar_one_or_none()
        if existing_license:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"License number '{cleaned_license}' is already registered.",
            )

        profile = DriverProfile(
            user_id=user_id,
            license_number=cleaned_license,
            license_expiry_date=data.license_expiry_date,
            experience_years=data.experience_years,
            rating=Decimal("5.00"),
            is_available=True,
            is_verified=False,
        )
        self.db.add(profile)
        self.db.flush()
        return profile

    def list_available_drivers_for_hire(
        self,
        min_experience_years: int | None = None,
        min_rating: Decimal | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[DriverProfile], int]:
        """
        List verified, active, and available drivers eligible for customer hire.
        Excludes unverified, suspended/inactive, expired-license, or interval-conflicting drivers.
        """
        now_utc = datetime.now(timezone.utc)
        today = now_utc.date()

        if (start_time is None) != (end_time is None):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Both start_time and end_time must be provided together.",
            )

        if start_time is not None and end_time is not None:
            if start_time.tzinfo is None:
                start_time = start_time.replace(tzinfo=timezone.utc)
            if end_time.tzinfo is None:
                end_time = end_time.replace(tzinfo=timezone.utc)
            if start_time >= end_time:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="start_time must be strictly before end_time.",
                )
            if is_start_time_in_past(start_time, now_utc):
                return [], 0

        query = (
            select(DriverProfile)
            .join(User, User.id == DriverProfile.user_id)
            .where(
                User.is_active.is_(True),
                DriverProfile.is_verified.is_(True),
                DriverProfile.is_available.is_(True),
                DriverProfile.license_expiry_date >= today,
            )
        )

        if min_experience_years is not None:
            query = query.where(DriverProfile.experience_years >= min_experience_years)
        if min_rating is not None:
            query = query.where(DriverProfile.rating >= min_rating)

        if start_time is not None and end_time is not None:
            cutoff = active_hold_cutoff(now_utc)
            subq_driver_conflict = (
                select(Booking.driver_id)
                .where(
                    Booking.driver_id.is_not(None),
                    non_expired_blocking_booking_clause(cutoff),
                    Booking.start_time < end_time,
                    Booking.end_time > start_time,
                )
            )
            query = query.where(DriverProfile.user_id.not_in(subq_driver_conflict))

        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        items = list(
            self.db.scalars(
                query.options(joinedload(DriverProfile.user))
                .order_by(DriverProfile.rating.desc(), DriverProfile.experience_years.desc(), DriverProfile.id.asc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, total

    def update_availability(self, user_id: int, is_available: bool) -> DriverProfile:
        """
        Update operational availability status for the authenticated driver.
        """
        profile = self.get_profile(user_id)
        profile.is_available = is_available
        self.db.flush()
        return profile

    @staticmethod
    def check_eligibility(
        profile: DriverProfile | None,
        user: User | None = None,
    ) -> tuple[bool, str | None]:
        """
        Authoritative eligibility verification rule for driver booking, dispatch, and claiming.
        Enforces active user account, admin verification, availability, and unexpired license (UTC).
        """
        if user is not None and not user.is_active:
            return False, "Driver account is suspended or inactive."

        if profile is None:
            return False, "Driver profile does not exist."

        if not profile.is_verified:
            return False, "Driver is not verified by platform administration."

        if not profile.is_available:
            return False, "Driver is currently marked unavailable."

        if profile.license_expiry_date < datetime.now(timezone.utc).date():
            return False, "Driver license has expired."

        return True, None

    def list_available_bookings(
        self,
        driver_id: int,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Booking], int]:
        """
        Authoritative discovery for bookings awaiting driver assignment.
        Only accessible by active, verified, available, and unexpired drivers.
        Returns only eligible DRIVER_ONLY and WITH_DRIVER bookings in CONFIRMED state with no driver.
        """
        profile = self.get_profile(driver_id)
        driver_user = self.db.get(User, driver_id)
        is_eligible, reason = self.check_eligibility(profile, driver_user)
        if not is_eligible:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Driver not eligible for booking discovery: {reason}",
            )

        now_utc = datetime.now(timezone.utc)
        base_query = (
            select(Booking)
            .where(
                Booking.booking_type.in_([BookingType.DRIVER_ONLY.value, BookingType.WITH_DRIVER.value]),
                Booking.status == BookingStatus.CONFIRMED.value,
                Booking.driver_id.is_(None),
                Booking.end_time > now_utc,
            )
        )

        total_stmt = select(func.count()).select_from(base_query.subquery())
        total = self.db.execute(total_stmt).scalar() or 0

        bookings_stmt = (
            base_query
            .options(joinedload(Booking.car))
            .order_by(Booking.start_time.asc())
            .limit(limit)
            .offset(offset)
        )
        bookings = self.db.execute(bookings_stmt).scalars().all()
        return list(bookings), total

    def claim_booking(self, driver_id: int, booking_id: uuid.UUID) -> Booking:
        """
        Securely and atomically claim an eligible booking.
        Canonical lock order: DriverProfile -> Booking.
        Closes open dispatch offers and records status history.
        """
        from app.services.booking_service import cancel_open_dispatch_offers, record_booking_status_transition

        # 1. Lock driver's profile FIRST (canonical lock order: DriverProfile -> Booking)
        profile = self.db.execute(
            select(DriverProfile)
            .where(DriverProfile.user_id == driver_id)
            .with_for_update()
        ).scalar_one_or_none()

        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Driver profile not found. Please complete driver onboarding.",
            )

        driver_user = self.db.get(User, driver_id)
        is_eligible, reason = self.check_eligibility(profile, driver_user)
        if not is_eligible:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Driver not eligible to claim bookings: {reason}",
            )

        # 2. Lock target booking row
        booking = self.db.execute(
            select(Booking)
            .where(Booking.id == booking_id)
            .with_for_update()
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        # 3. Check product type
        if booking.booking_type not in (BookingType.DRIVER_ONLY.value, BookingType.WITH_DRIVER.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Booking type '{booking.booking_type}' does not accept driver assignment.",
            )

        # 4. Check status
        if booking.status in (BookingStatus.CANCELLED.value, BookingStatus.COMPLETED.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot claim booking with status '{booking.status}'.",
            )
        if booking.status != BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot claim booking: status is '{booking.status}'. Booking must be CONFIRMED.",
            )

        # 5. Check already claimed
        if booking.driver_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Booking has already been claimed by another driver.",
            )

        # 6. Check time validity
        now_utc = datetime.now(timezone.utc)
        if booking.end_time <= now_utc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot claim booking: schedule has already passed.",
            )

        # 7. Driver schedule conflict check across non-expired blocking bookings
        cutoff = active_hold_cutoff(now_utc)
        overlap_stmt = (
            select(Booking.id)
            .where(
                Booking.driver_id == driver_id,
                Booking.id != booking.id,
                non_expired_blocking_booking_clause(cutoff),
                Booking.start_time < booking.end_time,
                Booking.end_time > booking.start_time,
            )
            .limit(1)
        )
        conflicting_booking_id = self.db.execute(overlap_stmt).scalar_one_or_none()
        if conflicting_booking_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Driver has a conflicting scheduled booking during this time interval.",
            )

        # 8. Assign driver, close open dispatch offers, and record history
        booking.driver_id = driver_id
        own_offer = self.db.execute(
            select(DispatchOffer)
            .where(
                DispatchOffer.booking_id == booking.id,
                DispatchOffer.driver_id == driver_id,
                DispatchOffer.status == "OFFERED",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if own_offer is not None:
            own_offer.status = "ACCEPTED"
            own_offer.response_at = now_utc
            self.db.add(own_offer)

        cancel_open_dispatch_offers(
            self.db,
            booking.id,
            exclude_offer_id=own_offer.id if own_offer else None,
        )
        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=booking.status,
            changed_by_user_id=driver_id,
            reason=f"Driver {driver_id} claimed booking",
        )

        self.db.add(booking)
        self.db.flush()
        return booking

    def list_assigned_bookings(self, driver_id: int) -> list[Booking]:
        """
        List all bookings assigned to the authenticated driver.
        """
        bookings = self.db.execute(
            select(Booking)
            .where(Booking.driver_id == driver_id)
            .options(joinedload(Booking.car))
            .order_by(Booking.start_time.asc())
        ).scalars().all()
        return list(bookings)
