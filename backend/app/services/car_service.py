from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi import HTTPException, status
from sqlalchemy import and_, exists, func, not_, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.models.booking import Booking
from app.models.car import Car, CarDocument, CarMaintenanceBlock
from app.models.enums import BookingStatus
from app.models.owner import OwnerProfile
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.schemas.car import CarAvailabilityResponse


# Authoritative booking statuses that block vehicle/driver availability.
# Terminal statuses (CANCELLED, COMPLETED) do not block future or non-conflicting intervals.
BLOCKING_BOOKING_STATUSES = [
    BookingStatus.PENDING.value,
    BookingStatus.AWAITING_PAYMENT.value,
    BookingStatus.CONFIRMED.value,
    BookingStatus.IN_PROGRESS.value,
]

REQUIRED_VEHICLE_DOC_TYPES = ("RC", "INSURANCE")
START_TIME_SKEW_LEEWAY_SECONDS = 30


def active_hold_cutoff(now_utc: datetime | None = None) -> datetime:
    """Return cutoff timestamp before which unpaid PENDING/AWAITING_PAYMENT holds are expired."""
    now = now_utc or datetime.now(timezone.utc)
    return now - timedelta(minutes=settings.payment_pending_timeout_minutes)


def non_expired_blocking_booking_clause(cutoff: datetime):
    """
    SQLAlchemy predicate identifying bookings that actively block availability.
    Excludes expired unpaid PENDING/AWAITING_PAYMENT holds older than payment_pending_timeout_minutes.
    """
    return or_(
        Booking.status.in_([BookingStatus.CONFIRMED.value, BookingStatus.IN_PROGRESS.value]),
        and_(
            Booking.status.in_([BookingStatus.PENDING.value, BookingStatus.AWAITING_PAYMENT.value]),
            or_(
                Booking.amount_paid > Decimal("0.00"),
                Booking.created_at >= cutoff,
            ),
        ),
    )


def is_start_time_in_past(start_time: datetime, now_utc: datetime | None = None) -> bool:
    """Return True if start_time is strictly in the past beyond small clock-skew leeway."""
    now = now_utc or datetime.now(timezone.utc)
    return start_time < (now - timedelta(seconds=START_TIME_SKEW_LEEWAY_SECONDS))


def evaluate_car_doc_type_compliance(
    db: Session,
    car: Car,
    doc_type: str,
    today: date | None = None,
) -> tuple[bool, str | None]:
    """
    Validate RC or INSURANCE compliance on a vehicle.
    Blocks missing, rejected, and expired documents/expiry dates consistently.
    """
    check_date = today or datetime.now(timezone.utc).date()
    car_expiry = car.rc_expiry if doc_type == "RC" else car.insurance_expiry
    label = "RC" if doc_type == "RC" else "insurance"

    if car_expiry is not None and car_expiry < check_date:
        return False, f"Vehicle {label} has expired."

    docs = list(
        db.scalars(
            select(CarDocument)
            .where(CarDocument.car_id == car.id, CarDocument.doc_type == doc_type)
            .order_by(CarDocument.created_at.desc(), CarDocument.id.desc())
        ).all()
    )

    if docs:
        latest = docs[0]
        if latest.verification_status == "REJECTED":
            return False, f"Vehicle {label} document has been rejected."
        if latest.expiry_date is not None and latest.expiry_date < check_date:
            return False, f"Vehicle {label} document has expired."
        return True, None

    if car_expiry is None:
        return False, f"Vehicle is missing required valid {label} document."

    return True, None


def evaluate_vehicle_eligibility(
    db: Session,
    car: Car,
    today: date | None = None,
    require_available_flag: bool = True,
) -> tuple[bool, str | None]:
    """
    Authoritative vehicle + owner + compliance eligibility evaluation.
    Shared by public discovery, availability checks, owner controls, and booking creation.
    """
    check_date = today or datetime.now(timezone.utc).date()

    if not car.is_active:
        return False, "Car is deactivated and unavailable for booking."

    if car.suspended_at is not None or car.verification_status == "SUSPENDED":
        return False, "Vehicle is suspended and unavailable for booking."

    if car.verification_status != "APPROVED":
        return False, f"Car is not approved for booking (verification status: {car.verification_status})."

    if require_available_flag and not car.is_available:
        return False, "Car is currently unavailable for bookings."

    owner = db.get(User, car.owner_id)
    if not owner or not owner.is_active:
        return False, "Vehicle owner account is inactive or suspended."

    owner_profile = db.execute(
        select(OwnerProfile).where(OwnerProfile.user_id == car.owner_id)
    ).scalar_one_or_none()
    if owner_profile is not None:
        if (
            not owner_profile.is_verified
            or owner_profile.verification_status != "APPROVED"
        ):
            return False, "Vehicle owner account is not verified or is suspended."

    for doc_type in REQUIRED_VEHICLE_DOC_TYPES:
        ok, reason = evaluate_car_doc_type_compliance(db, car, doc_type, today=check_date)
        if not ok:
            return False, reason

    return True, None


def _build_doc_type_sql_filter(doc_type: str, today: date):
    """SQLAlchemy filter mirroring evaluate_car_doc_type_compliance for catalog discovery."""
    car_expiry_col = Car.rc_expiry if doc_type == "RC" else Car.insurance_expiry
    has_any_doc = exists(
        select(CarDocument.id).where(CarDocument.car_id == Car.id, CarDocument.doc_type == doc_type)
    )
    has_rejected_doc = exists(
        select(CarDocument.id).where(
            CarDocument.car_id == Car.id,
            CarDocument.doc_type == doc_type,
            CarDocument.verification_status == "REJECTED",
        )
    )
    has_valid_nonrejected_doc = exists(
        select(CarDocument.id).where(
            CarDocument.car_id == Car.id,
            CarDocument.doc_type == doc_type,
            CarDocument.verification_status != "REJECTED",
            or_(CarDocument.expiry_date.is_(None), CarDocument.expiry_date >= today),
        )
    )
    has_expired_doc = exists(
        select(CarDocument.id).where(
            CarDocument.car_id == Car.id,
            CarDocument.doc_type == doc_type,
            CarDocument.verification_status != "REJECTED",
            CarDocument.expiry_date.is_not(None),
            CarDocument.expiry_date < today,
        )
    )

    return and_(
        or_(car_expiry_col.is_(None), car_expiry_col >= today),
        or_(
            and_(has_valid_nonrejected_doc, not_(has_rejected_doc), not_(has_expired_doc)),
            and_(not_(has_any_doc), car_expiry_col.is_not(None), car_expiry_col >= today),
        ),
    )


class CarService:
    """
    Authoritative domain service for customer car discovery and availability checks.
    Enforces customer privacy by operating strictly on customer-safe query projections.
    """

    def __init__(self, db: Session):
        self.db = db

    def list_cars(
        self,
        location_city: str | None = None,
        fuel_type: str | None = None,
        transmission: str | None = None,
        seating_capacity: int | None = None,
        make: str | None = None,
        category: str | None = None,
        service_area: str | None = None,
        max_daily_rate: Decimal | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Car], int]:
        """
        List active cars eligible for customer discovery with optional filters and pagination.
        Applies the exact same vehicle, owner, compliance, maintenance, and booking eligibility rules
        as booking creation, while ignoring expired unpaid reservation holds.
        """
        now = datetime.now(timezone.utc)
        today = now.date()
        cutoff = active_hold_cutoff(now)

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
            if is_start_time_in_past(start_time, now):
                return [], 0

        active_owner_exists = exists(
            select(User.id).where(User.id == Car.owner_id, User.is_active.is_(True))
        )
        ineligible_owner_profile_exists = exists(
            select(OwnerProfile.id).where(
                OwnerProfile.user_id == Car.owner_id,
                or_(
                    OwnerProfile.is_verified.is_(False),
                    OwnerProfile.verification_status != "APPROVED",
                ),
            )
        )

        query = (
            select(Car)
            .where(
                Car.is_active.is_(True),
                Car.is_available.is_(True),
                Car.verification_status == "APPROVED",
                Car.suspended_at.is_(None),
                active_owner_exists,
                not_(ineligible_owner_profile_exists),
                _build_doc_type_sql_filter("RC", today),
                _build_doc_type_sql_filter("INSURANCE", today),
            )
        )

        if location_city:
            query = query.where(
                or_(
                    func.lower(Car.location_city).ilike(f"%{location_city.strip().lower()}%"),
                    func.lower(Car.service_area).ilike(f"%{location_city.strip().lower()}%"),
                )
            )
        if service_area:
            query = query.where(func.lower(Car.service_area).ilike(f"%{service_area.strip().lower()}%"))
        if category:
            query = query.where(func.upper(Car.category) == category.strip().upper())
        if fuel_type:
            query = query.where(func.lower(Car.fuel_type) == fuel_type.strip().lower())
        if transmission:
            query = query.where(func.lower(Car.transmission) == transmission.strip().lower())
        if seating_capacity is not None:
            query = query.where(Car.seating_capacity >= seating_capacity)
        if make:
            query = query.where(func.lower(Car.make).ilike(f"%{make.strip().lower()}%"))
        if max_daily_rate is not None:
            car_rate_sq = (
                select(PricingConfiguration.daily_rate)
                .where(PricingConfiguration.car_id == Car.id, PricingConfiguration.is_active.is_(True))
                .limit(1)
                .scalar_subquery()
            )
            cat_rate_sq = (
                select(PricingConfiguration.daily_rate)
                .where(
                    PricingConfiguration.car_id.is_(None),
                    PricingConfiguration.category == func.upper(Car.category),
                    PricingConfiguration.is_active.is_(True),
                )
                .limit(1)
                .scalar_subquery()
            )
            global_rate_sq = (
                select(PricingConfiguration.daily_rate)
                .where(
                    PricingConfiguration.car_id.is_(None),
                    PricingConfiguration.category.is_(None),
                    PricingConfiguration.is_active.is_(True),
                )
                .limit(1)
                .scalar_subquery()
            )
            effective_daily_rate = func.coalesce(car_rate_sq, cat_rate_sq, global_rate_sq)
            query = query.where(effective_daily_rate.is_not(None), effective_daily_rate <= max_daily_rate)

        # Interval availability filter if requested
        if start_time is not None and end_time is not None:
            subq_booking_conflict = (
                select(Booking.car_id)
                .where(
                    Booking.car_id.is_not(None),
                    non_expired_blocking_booking_clause(cutoff),
                    Booking.start_time < end_time,
                    Booking.end_time > start_time,
                )
            )
            query = query.where(Car.id.not_in(subq_booking_conflict))

            subq_maint_conflict = (
                select(CarMaintenanceBlock.car_id)
                .where(
                    CarMaintenanceBlock.status == "SCHEDULED",
                    CarMaintenanceBlock.start_time < end_time,
                    CarMaintenanceBlock.end_time > start_time,
                )
            )
            query = query.where(Car.id.not_in(subq_maint_conflict))
        else:
            subq_active_maint = (
                select(CarMaintenanceBlock.car_id)
                .where(
                    CarMaintenanceBlock.status == "SCHEDULED",
                    CarMaintenanceBlock.start_time <= now,
                    CarMaintenanceBlock.end_time >= now,
                )
            )
            query = query.where(Car.id.not_in(subq_active_maint))

        total = self.db.scalar(select(func.count()).select_from(query.distinct().subquery())) or 0

        items = list(
            self.db.scalars(
                query.distinct()
                .options(selectinload(Car.images))
                .order_by(Car.make.asc(), Car.model.asc(), Car.id.asc())
                .offset(offset)
                .limit(limit)
            ).all()
        )

        return items, total

    def get_car(self, car_id: uuid.UUID) -> Car:
        """
        Retrieve a single active car by ID with images eagerly loaded.
        Raises HTTP 404 if the car does not exist or is inactive.
        """
        car = self.db.execute(
            select(Car)
            .where(Car.id == car_id, Car.is_active.is_(True))
            .options(selectinload(Car.images))
        ).scalar_one_or_none()

        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Car '{car_id}' not found.",
            )
        return car

    def check_availability(
        self,
        car_id: uuid.UUID,
        start_time: datetime,
        end_time: datetime,
    ) -> CarAvailabilityResponse:
        """
        Determine whether a vehicle is available for a specified interval [start_time, end_time).

        CONCURRENCY & SAFETY NOTE:
        This check is an uncommitted read-only query for customer discovery and UI guidance.
        It does NOT guarantee availability at checkout time.
        The eventual booking transaction must re-verify availability with row-level locks
        (SELECT FOR UPDATE) on the Car/Booking records to prevent double-booking race conditions.
        """
        car = self.get_car(car_id)

        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)

        if start_time >= end_time:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_time must be strictly before end_time.",
            )

        now = datetime.now(timezone.utc)
        if is_start_time_in_past(start_time, now):
            return CarAvailabilityResponse(
                car_id=car.id,
                start_time=start_time,
                end_time=end_time,
                is_available=False,
                message="Requested start_time cannot be in the past.",
            )

        is_eligible, ineligible_reason = evaluate_vehicle_eligibility(self.db, car, today=now.date())
        if not is_eligible:
            return CarAvailabilityResponse(
                car_id=car.id,
                start_time=start_time,
                end_time=end_time,
                is_available=False,
                message=ineligible_reason,
            )

        overlap_maint_id = self.db.execute(
            select(CarMaintenanceBlock.id)
            .where(
                CarMaintenanceBlock.car_id == car.id,
                CarMaintenanceBlock.status == "SCHEDULED",
                CarMaintenanceBlock.start_time < end_time,
                CarMaintenanceBlock.end_time > start_time,
            )
            .limit(1)
        ).scalar_one_or_none()

        if overlap_maint_id is not None:
            return CarAvailabilityResponse(
                car_id=car.id,
                start_time=start_time,
                end_time=end_time,
                is_available=False,
                message="Vehicle is scheduled for maintenance during the requested interval.",
            )

        cutoff = active_hold_cutoff(now)
        overlap_booking_id = self.db.execute(
            select(Booking.id)
            .where(
                Booking.car_id == car.id,
                non_expired_blocking_booking_clause(cutoff),
                Booking.start_time < end_time,
                Booking.end_time > start_time,
            )
            .limit(1)
        ).scalar_one_or_none()

        if overlap_booking_id is not None:
            return CarAvailabilityResponse(
                car_id=car.id,
                start_time=start_time,
                end_time=end_time,
                is_available=False,
                message="Vehicle has a conflicting booking during the requested interval.",
            )

        return CarAvailabilityResponse(
            car_id=car.id,
            start_time=start_time,
            end_time=end_time,
            is_available=True,
            message="Vehicle is available for the requested interval.",
        )
