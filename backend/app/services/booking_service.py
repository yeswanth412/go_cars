from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.booking import Booking, BookingStatusHistory
from app.models.car import Car, CarMaintenanceBlock
from app.models.dispatch import DispatchOffer
from app.models.driver import DriverProfile
from app.models.enums import BookingPaymentStage, BookingStatus, BookingType, PaymentOption
from app.models.user import User
from app.schemas.booking import BookingCreateRequest
from app.services.car_service import (
    active_hold_cutoff,
    evaluate_vehicle_eligibility,
    is_start_time_in_past,
    non_expired_blocking_booking_clause,
)
from app.services.pricing_service import PricingService

# Authoritative booking statuses that block vehicle availability
BLOCKING_BOOKING_STATUSES = [
    BookingStatus.PENDING.value,
    BookingStatus.AWAITING_PAYMENT.value,
    BookingStatus.CONFIRMED.value,
    BookingStatus.IN_PROGRESS.value,
]


def record_booking_status_transition(
    db: Session,
    booking: Booking,
    to_status: str,
    changed_by_user_id: int | None = None,
    reason: str | None = None,
) -> BookingStatusHistory:
    """
    Transactionally record an authoritative booking lifecycle transition and append to status history.
    """
    from_status = booking.status
    history = BookingStatusHistory(
        id=uuid.uuid4(),
        booking_id=booking.id,
        from_status=from_status,
        to_status=to_status,
        changed_by_user_id=changed_by_user_id,
        reason=reason,
        created_at=datetime.now(timezone.utc),
    )
    booking.status = to_status
    db.add(history)
    db.add(booking)
    return history


def cancel_open_dispatch_offers(
    db: Session,
    booking_id: uuid.UUID,
    exclude_offer_id: uuid.UUID | None = None,
) -> int:
    """Cancel all remaining OFFERED dispatch offers for a booking."""
    stmt = (
        update(DispatchOffer)
        .where(
            DispatchOffer.booking_id == booking_id,
            DispatchOffer.status == "OFFERED",
        )
        .values(status="CANCELLED")
    )
    if exclude_offer_id is not None:
        stmt = stmt.where(DispatchOffer.id != exclude_offer_id)
    res = db.execute(stmt)
    return int(res.rowcount or 0)


class BookingService:
    """Service handling customer booking discovery, creation, isolation, and pre-trip cancellation."""

    def __init__(self, db: Session):
        self.db = db

    def _expire_stale_pending_for_filter(
        self,
        cutoff: datetime,
        car_id: uuid.UUID | None = None,
        driver_id: int | None = None,
        limit: int = 100,
    ) -> list[Booking]:
        """Expire unpaid PENDING/AWAITING_PAYMENT holds older than cutoff and close open dispatch offers."""
        stmt = (
            select(Booking.id)
            .where(
                Booking.status.in_((BookingStatus.PENDING.value, BookingStatus.AWAITING_PAYMENT.value)),
                Booking.amount_paid == Decimal("0.00"),
                Booking.created_at < cutoff,
            )
            .limit(limit)
        )
        if car_id is not None:
            stmt = stmt.where(Booking.car_id == car_id)
        if driver_id is not None:
            stmt = stmt.where(Booking.driver_id == driver_id)

        stale_ids = self.db.execute(stmt).scalars().all()
        expired: list[Booking] = []
        for bid in stale_ids:
            b = self.db.execute(
                select(Booking).where(Booking.id == bid).with_for_update()
            ).scalar_one_or_none()
            if (
                b
                and b.status in (BookingStatus.PENDING.value, BookingStatus.AWAITING_PAYMENT.value)
                and b.amount_paid == Decimal("0.00")
            ):
                reason = f"Payment pending window expired ({settings.payment_pending_timeout_minutes}m limit)"
                b.cancelled_at = datetime.now(timezone.utc)
                b.cancellation_reason = reason
                record_booking_status_transition(
                    db=self.db,
                    booking=b,
                    to_status=BookingStatus.CANCELLED.value,
                    changed_by_user_id=None,
                    reason=reason,
                )
                cancel_open_dispatch_offers(self.db, b.id)
                self.db.flush()
                expired.append(b)
        return expired

    def expire_stale_pending_bookings(
        self,
        max_age_minutes: int | None = None,
        limit: int = 100
    ) -> list[Booking]:
        """
        Sweep and cancel stale unconfirmed bookings that exceeded the payment timeout window.
        Safely releases vehicle/driver interval locks and closes open dispatch offers.
        """
        age_limit = max_age_minutes if max_age_minutes is not None else settings.payment_pending_timeout_minutes
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=age_limit)
        return self._expire_stale_pending_for_filter(cutoff=cutoff, limit=limit)

    def list_customer_bookings(
        self,
        customer_id: int,
        limit: int = 20,
        offset: int = 0
    ) -> tuple[list[Booking], int]:
        """
        List bookings belonging strictly to the authenticated customer.
        Returns paginated list of bookings with eager-loaded car specifications and total count.
        """
        count_stmt = select(func.count(Booking.id)).where(Booking.customer_id == customer_id)
        total = self.db.execute(count_stmt).scalar() or 0

        stmt = (
            select(Booking)
            .options(joinedload(Booking.car))
            .where(Booking.customer_id == customer_id)
            .order_by(Booking.created_at.desc(), Booking.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(self.db.execute(stmt).scalars().all())
        return items, total

    def get_booking_by_id(
        self,
        booking_id: uuid.UUID,
        current_user_id: int,
        is_admin: bool = False
    ) -> Booking:
        """
        Fetch a single booking by UUID, enforcing participant isolation.
        """
        stmt = (
            select(Booking)
            .options(joinedload(Booking.car))
            .where(Booking.id == booking_id)
        )
        booking = self.db.execute(stmt).scalar_one_or_none()
        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found."
            )

        is_participant = (
            booking.customer_id == current_user_id
            or booking.driver_id == current_user_id
            or booking.owner_of_record_id == current_user_id
        )
        if not is_participant and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you do not have permission to view this booking."
            )

        return booking

    def create_booking(
        self,
        customer_id: int,
        request: BookingCreateRequest,
    ) -> Booking:
        """
        Authoritatively create a customer booking under row-level locks.
        Canonical lock order: Car (if vehicle booking) -> DriverProfile (if preferred driver).
        """
        now_utc = datetime.now(timezone.utc)
        cutoff = active_hold_cutoff(now_utc)
        start_time = request.start_time
        end_time = request.end_time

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
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_time cannot be in the past.",
            )

        if request.booking_type in (BookingType.SELF_DRIVE, BookingType.WITH_DRIVER):
            if request.car_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"car_id is required for {request.booking_type.value} bookings.",
                )

            if request.booking_type == BookingType.SELF_DRIVE:
                if request.preferred_driver_id is not None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="preferred_driver_id must not be provided for SELF_DRIVE bookings.",
                    )
                from app.services.verification_service import VerificationService
                is_eligible, reason = VerificationService(db=self.db).is_customer_self_drive_eligible(customer_id)
                if not is_eligible:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Cannot book SELF_DRIVE rental: {reason}",
                    )

            # Row-level lock on Car FIRST (canonical lock order: Car -> DriverProfile)
            car = self.db.execute(
                select(Car)
                .where(Car.id == request.car_id)
                .with_for_update()
            ).scalar_one_or_none()

            if not car:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Car '{request.car_id}' not found.",
                )

            is_car_eligible, car_reason = evaluate_vehicle_eligibility(self.db, car, today=now_utc.date())
            if not is_car_eligible:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=car_reason,
                )

            # Auto-expire stale holds on this car so expired holds never block valid bookings
            self._expire_stale_pending_for_filter(cutoff=cutoff, car_id=car.id)

            # Reject if car has an overlapping scheduled maintenance block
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
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Vehicle is scheduled for maintenance during the requested interval.",
                )

            # Recheck active non-expired booking overlap for half-open intervals [start, end)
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
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Vehicle is not available for the requested interval due to an existing booking.",
                )

            pricing_service = PricingService(self.db)
            quote = pricing_service.calculate_quote(
                car_id=car.id,
                booking_type=request.booking_type,
                start_time=start_time,
                end_time=end_time,
                add_ons=request.add_ons,
                payment_option=request.payment_option,
            )

            target_car_id = car.id
            target_owner_id = car.owner_id
            pickup = (request.pickup_location or "").strip() or f"{car.location_city} Hub"
            dropoff = (request.dropoff_location or "").strip() or f"{car.location_city} Hub"
        elif request.booking_type == BookingType.DRIVER_ONLY:
            if request.car_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="car_id must not be provided for DRIVER_ONLY bookings.",
                )

            pricing_service = PricingService(self.db)
            quote = pricing_service.calculate_quote(
                car_id=None,
                booking_type=request.booking_type,
                start_time=start_time,
                end_time=end_time,
                add_ons=request.add_ons,
                payment_option=request.payment_option,
            )

            target_car_id = None
            target_owner_id = None
            pickup = (request.pickup_location or "").strip() or "Customer Designated Location"
            dropoff = (request.dropoff_location or "").strip() or "Customer Designated Location"
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported booking type '{request.booking_type}'.",
            )

        # Preserve & validate preferred driver if requested for DRIVER_ONLY or WITH_DRIVER
        assigned_driver_id: int | None = None
        if request.preferred_driver_id is not None and request.booking_type in (BookingType.DRIVER_ONLY, BookingType.WITH_DRIVER):
            from app.services.driver_service import DriverService

            driver_profile = self.db.execute(
                select(DriverProfile)
                .where(DriverProfile.user_id == request.preferred_driver_id)
                .with_for_update()
            ).scalar_one_or_none()
            driver_user = self.db.get(User, request.preferred_driver_id)
            if not driver_profile or not driver_user:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Selected driver '{request.preferred_driver_id}' not found.",
                )

            drv_ok, drv_reason = DriverService.check_eligibility(driver_profile, driver_user)
            if not drv_ok:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Selected driver is not eligible for booking: {drv_reason}",
                )

            self._expire_stale_pending_for_filter(cutoff=cutoff, driver_id=request.preferred_driver_id)

            driver_conflict_id = self.db.execute(
                select(Booking.id)
                .where(
                    Booking.driver_id == request.preferred_driver_id,
                    non_expired_blocking_booking_clause(cutoff),
                    Booking.start_time < end_time,
                    Booking.end_time > start_time,
                )
                .limit(1)
            ).scalar_one_or_none()
            if driver_conflict_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Selected driver is not available for the requested interval due to a conflicting booking.",
                )

            assigned_driver_id = request.preferred_driver_id

        booking = Booking(
            id=uuid.uuid4(),
            customer_id=customer_id,
            car_id=target_car_id,
            driver_id=assigned_driver_id,
            owner_of_record_id=target_owner_id,
            cancellation_policy_id=None,
            booking_type=request.booking_type.value,
            status=BookingStatus.PENDING.value,
            start_time=start_time,
            end_time=end_time,
            pickup_location=pickup,
            dropoff_location=dropoff,
            payment_stage=BookingPaymentStage.UNPAID.value,
            payment_option=request.payment_option.value,
            base_rental_amount=quote.base_rental_amount,
            driver_charge=quote.driver_charge,
            promotional_discount=quote.promotional_discount,
            platform_fee=quote.platform_fee,
            tax_amount=quote.tax_amount,
            security_deposit_amount=quote.security_deposit_amount,
            customer_obligation_amount=quote.customer_obligation_amount,
            pricing_snapshot=quote.model_dump(mode="json"),
            amount_collected_by_gocars=Decimal("0.00"),
            amount_collected_by_driver=Decimal("0.00"),
            amount_paid=Decimal("0.00"),
            amount_due=quote.customer_obligation_amount,
            amount_refunded=Decimal("0.00"),
            net_paid=Decimal("0.00"),
            cancellation_fee=Decimal("0.00"),
            refund_amount=Decimal("0.00"),
        )

        self.db.add(booking)
        self.db.flush()

        init_reason = (
            f"Booking created with preferred driver {assigned_driver_id}"
            if assigned_driver_id is not None
            else "Booking created"
        )
        init_history = BookingStatusHistory(
            id=uuid.uuid4(),
            booking_id=booking.id,
            from_status=None,
            to_status=BookingStatus.PENDING.value,
            changed_by_user_id=customer_id,
            reason=init_reason,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(init_history)
        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(self.db).safe_dispatch(
            user_id=customer_id,
            event_type=NotificationEventType.BOOKING_CREATED,
            context={
                "booking_ref": booking.id.hex[:8].upper(),
                "booking_type": booking.booking_type,
                "amount": str(booking.customer_obligation_amount),
                "pickup_location": booking.pickup_location,
            },
            idempotency_key=f"booking_created:{booking.id}",
        )

        stmt = (
            select(Booking)
            .options(joinedload(Booking.car))
            .where(Booking.id == booking.id)
        )
        return self.db.execute(stmt).scalar_one()

    def cancel_booking(
        self,
        booking_id: uuid.UUID,
        current_user_id: int,
        is_admin: bool = False,
        reason: str | None = None
    ) -> Booking:
        """
        Cancel a booking under row-level lock before trip start.
        Closes open dispatch offers so cancelled bookings cannot be claimed via stale offers.
        """
        stmt = (
            select(Booking)
            .where(Booking.id == booking_id)
            .with_for_update()
        )
        booking = self.db.execute(stmt).scalar_one_or_none()
        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found."
            )

        if booking.customer_id != current_user_id and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you can only cancel your own bookings."
            )

        if booking.status == "CANCELLED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Booking is already cancelled."
            )
        if booking.status == "COMPLETED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Completed bookings cannot be cancelled."
            )
        if booking.status == "IN_PROGRESS":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot cancel an in-progress booking. Mid-trip cancellation is not supported."
            )
        if booking.status not in ("PENDING", "AWAITING_PAYMENT", "CONFIRMED"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot cancel booking with current status '{booking.status}'."
            )

        from app.services.refund_service import RefundService
        refund_svc = RefundService(self.db)
        calc_result = refund_svc.calculate_cancellation_refund(booking)

        cancellation_fee = calc_result["cancellation_fee"]
        eligible_refund = calc_result["eligible_refund"]
        if calc_result.get("policy_id"):
            booking.cancellation_policy_id = calc_result["policy_id"]

        booking.cancelled_at = datetime.now(timezone.utc)
        booking.cancellation_reason = reason or "Cancelled by customer"
        booking.cancellation_fee = cancellation_fee
        booking.refund_amount = eligible_refund

        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=BookingStatus.CANCELLED.value,
            changed_by_user_id=current_user_id,
            reason=booking.cancellation_reason,
        )
        cancel_open_dispatch_offers(self.db, booking.id)

        self.db.add(booking)
        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(self.db).safe_dispatch(
            user_id=booking.customer_id,
            event_type=NotificationEventType.BOOKING_CANCELLED,
            context={
                "booking_ref": booking.id.hex[:8].upper(),
                "reason": booking.cancellation_reason or "Cancelled",
            },
            idempotency_key=f"booking_cancelled:{booking.id}",
        )
        return booking

    def approve_booking_by_owner(
        self,
        booking_id: uuid.UUID,
        owner_user_id: int,
    ) -> Booking:
        """
        Vehicle owner approval for a pending booking under row-level lock.
        Strictly prevents owner from independently confirming an unpaid booking.
        """
        stmt = (
            select(Booking)
            .where(Booking.id == booking_id)
            .with_for_update()
        )
        booking = self.db.execute(stmt).scalar_one_or_none()
        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.owner_of_record_id != owner_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you are not the vehicle owner of record for this booking.",
            )

        if booking.status not in (BookingStatus.PENDING.value, BookingStatus.AWAITING_PAYMENT.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot approve booking with current status '{booking.status}'. Booking must be PENDING or AWAITING_PAYMENT.",
            )

        if booking.amount_paid <= Decimal("0.00") or booking.payment_stage == BookingPaymentStage.UNPAID.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot confirm unpaid booking. Customer payment is required prior to confirmation.",
            )

        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=BookingStatus.CONFIRMED.value,
            changed_by_user_id=owner_user_id,
            reason="Owner approved booking",
        )
        self.db.add(booking)
        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(self.db).safe_dispatch(
            user_id=booking.customer_id,
            event_type=NotificationEventType.BOOKING_CONFIRMED,
            context={
                "booking_ref": booking.id.hex[:8].upper(),
                "booking_type": booking.booking_type,
                "pickup_location": booking.pickup_location,
            },
            idempotency_key=f"booking_confirmed:{booking.id}",
        )
        return booking
