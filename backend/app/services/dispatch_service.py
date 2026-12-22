from datetime import datetime, timedelta, timezone
from typing import Any
import uuid
from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.models.booking import Booking
from app.models.dispatch import DispatchOffer
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType
from app.models.user import User
from app.services.booking_service import cancel_open_dispatch_offers, record_booking_status_transition
from app.services.car_service import active_hold_cutoff, non_expired_blocking_booking_clause
from app.services.driver_service import DriverService


class DispatchService:
    """Authoritative domain service managing driver dispatch offers, allocations, and administrative assignments."""

    def __init__(self, db: Session):
        self.db = db

    def create_dispatch_offers(
        self,
        booking_id: uuid.UUID,
        driver_ids: list[int] | None = None,
        timeout_minutes: int = 15,
    ) -> list[DispatchOffer]:
        """
        Generate and broadcast dispatch offers to eligible drivers for a confirmed booking.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id)
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.booking_type not in (BookingType.DRIVER_ONLY.value, BookingType.WITH_DRIVER.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Booking type '{booking.booking_type}' does not accept driver dispatch.",
            )

        if booking.status != BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot dispatch booking: status is '{booking.status}'. Booking must be CONFIRMED.",
            )

        if booking.driver_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Booking is already assigned to driver {booking.driver_id}.",
            )

        now_utc = datetime.now(timezone.utc)
        cutoff = active_hold_cutoff(now_utc)
        if booking.end_time <= now_utc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot dispatch booking: schedule has already passed.",
            )

        expires_at = now_utc + timedelta(minutes=timeout_minutes)

        candidate_driver_ids: list[int] = []
        if driver_ids is not None:
            candidate_driver_ids = driver_ids
        else:
            eligible_profiles = self.db.execute(
                select(DriverProfile)
                .join(User, User.id == DriverProfile.user_id)
                .where(
                    User.is_active.is_(True),
                    DriverProfile.is_verified.is_(True),
                    DriverProfile.is_available.is_(True),
                    DriverProfile.license_expiry_date >= now_utc.date(),
                )
            ).scalars().all()
            candidate_driver_ids = [p.user_id for p in eligible_profiles]

        if not candidate_driver_ids:
            return []

        created_offers: list[DispatchOffer] = []
        for d_id in candidate_driver_ids:
            profile = self.db.execute(
                select(DriverProfile).where(DriverProfile.user_id == d_id)
            ).scalar_one_or_none()
            user = self.db.get(User, d_id)
            is_eligible, _ = DriverService.check_eligibility(profile, user)
            if not is_eligible:
                continue

            overlap_stmt = (
                select(Booking.id)
                .where(
                    Booking.driver_id == d_id,
                    Booking.id != booking.id,
                    non_expired_blocking_booking_clause(cutoff),
                    Booking.start_time < booking.end_time,
                    Booking.end_time > booking.start_time,
                )
                .limit(1)
            )
            if self.db.execute(overlap_stmt).scalar_one_or_none():
                continue

            existing_offer = self.db.execute(
                select(DispatchOffer).where(
                    DispatchOffer.booking_id == booking_id,
                    DispatchOffer.driver_id == d_id,
                    DispatchOffer.status == "OFFERED",
                    DispatchOffer.expires_at > now_utc,
                )
            ).scalar_one_or_none()
            if existing_offer:
                created_offers.append(existing_offer)
                continue

            offer = DispatchOffer(
                booking_id=booking_id,
                driver_id=d_id,
                status="OFFERED",
                expires_at=expires_at,
            )
            self.db.add(offer)
            created_offers.append(offer)

        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        notif_svc = NotificationService(self.db)
        for offer in created_offers:
            notif_svc.safe_dispatch(
                user_id=offer.driver_id,
                event_type=NotificationEventType.DISPATCH_OFFER_SENT,
                context={
                    "booking_ref": booking.id.hex[:8].upper(),
                    "booking_type": booking.booking_type,
                    "pickup_location": booking.pickup_location,
                },
                idempotency_key=f"dispatch_offer_sent:{offer.id}",
            )
        return created_offers

    def get_driver_offers(self, driver_id: int) -> list[dict[str, Any]]:
        """
        List active, unexpired dispatch offers for the authenticated eligible driver.
        """
        now_utc = datetime.now(timezone.utc)
        profile = self.db.execute(
            select(DriverProfile).where(DriverProfile.user_id == driver_id)
        ).scalar_one_or_none()
        user = self.db.get(User, driver_id)
        is_eligible, _ = DriverService.check_eligibility(profile, user)
        if not is_eligible:
            return []

        stmt = (
            select(DispatchOffer)
            .join(Booking, DispatchOffer.booking_id == Booking.id)
            .options(
                joinedload(DispatchOffer.booking).joinedload(Booking.car)
            )
            .where(
                DispatchOffer.driver_id == driver_id,
                DispatchOffer.status == "OFFERED",
                DispatchOffer.expires_at > now_utc,
                Booking.status == BookingStatus.CONFIRMED.value,
                Booking.driver_id.is_(None),
                Booking.end_time > now_utc,
            )
            .order_by(DispatchOffer.created_at.desc())
        )
        offers = self.db.execute(stmt).scalars().all()

        results = []
        for o in offers:
            bk = o.booking
            results.append({
                "id": o.id,
                "booking_id": o.booking_id,
                "driver_id": o.driver_id,
                "status": o.status,
                "expires_at": o.expires_at,
                "response_at": o.response_at,
                "created_at": o.created_at,
                "booking_type": bk.booking_type if bk else None,
                "start_time": bk.start_time if bk else None,
                "end_time": bk.end_time if bk else None,
                "pickup_location": bk.pickup_location if bk else None,
                "dropoff_location": bk.dropoff_location if bk else None,
                "driver_charge": bk.driver_charge if bk else None,
                "car": bk.car if bk else None,
            })
        return results

    def accept_offer(self, driver_id: int, offer_id: uuid.UUID) -> Booking:
        """
        Driver accepts a dispatch offer atomically.
        Enforces canonical lock order (DriverProfile -> Booking -> DispatchOffer)
        to prevent deadlocks under concurrent claim/accept attempts.
        """
        now_utc = datetime.now(timezone.utc)
        cutoff = active_hold_cutoff(now_utc)

        # 1. Read offer metadata without row locking
        offer_meta = self.db.execute(
            select(DispatchOffer.booking_id, DispatchOffer.driver_id)
            .where(DispatchOffer.id == offer_id)
        ).first()

        if not offer_meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dispatch offer '{offer_id}' not found.",
            )

        target_booking_id, offer_driver_id = offer_meta

        if offer_driver_id != driver_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Dispatch offer belongs to another driver.",
            )

        # 2. Lock DriverProfile FIRST (canonical lock order: DriverProfile -> Booking -> DispatchOffer)
        profile = self.db.execute(
            select(DriverProfile).where(DriverProfile.user_id == driver_id).with_for_update()
        ).scalar_one_or_none()
        driver_user = self.db.get(User, driver_id)
        is_eligible, reason = DriverService.check_eligibility(profile, driver_user)
        if not is_eligible:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Driver not eligible to accept offer: {reason}",
            )

        # 3. Lock target booking
        booking = self.db.execute(
            select(Booking).where(Booking.id == target_booking_id).with_for_update()
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{target_booking_id}' not found.",
            )

        if booking.status != BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Booking cannot be accepted: status is '{booking.status}'.",
            )

        if booking.end_time <= now_utc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot accept offer: booking schedule has already passed.",
            )

        if booking.driver_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Booking has already been claimed by another driver.",
            )

        # 4. Lock this driver's specific offer row
        offer = self.db.execute(
            select(DispatchOffer).where(DispatchOffer.id == offer_id).with_for_update()
        ).scalar_one_or_none()

        if not offer:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dispatch offer '{offer_id}' not found.",
            )

        if offer.status != "OFFERED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Offer cannot be accepted: status is '{offer.status}'.",
            )

        if offer.expires_at <= now_utc:
            offer.status = "EXPIRED"
            self.db.flush()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Dispatch offer has expired.",
            )

        # 5. Check schedule overlap across active blocking bookings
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
        if self.db.execute(overlap_stmt).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Driver has a conflicting scheduled booking during this time interval.",
            )

        # 6. Assign driver, accept offer, cancel competing offers, record status history
        booking.driver_id = driver_id
        offer.status = "ACCEPTED"
        offer.response_at = now_utc

        cancel_open_dispatch_offers(self.db, booking.id, exclude_offer_id=offer.id)

        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=booking.status,
            changed_by_user_id=driver_id,
            reason=f"Driver {driver_id} accepted dispatch offer {offer_id}",
        )

        self.db.add(booking)
        self.db.add(offer)
        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        driver_name = f"{driver_user.first_name} {driver_user.last_name}".strip() if driver_user else f"Driver #{driver_id}"
        NotificationService(self.db).safe_dispatch(
            user_id=booking.customer_id,
            event_type=NotificationEventType.DISPATCH_OFFER_ACCEPTED,
            context={
                "booking_ref": booking.id.hex[:8].upper(),
                "driver_name": driver_name,
                "pickup_location": booking.pickup_location,
            },
            idempotency_key=f"dispatch_offer_accepted:{offer.id}",
        )
        return booking

    def reject_offer(self, driver_id: int, offer_id: uuid.UUID) -> DispatchOffer:
        """
        Driver rejects an active dispatch offer and records the event in booking status history.
        """
        now_utc = datetime.now(timezone.utc)
        offer_meta = self.db.execute(
            select(DispatchOffer.booking_id, DispatchOffer.driver_id).where(DispatchOffer.id == offer_id)
        ).first()
        if not offer_meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dispatch offer '{offer_id}' not found.",
            )

        target_booking_id, offer_driver_id = offer_meta
        if offer_driver_id != driver_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Dispatch offer belongs to another driver.",
            )

        booking = self.db.execute(
            select(Booking).where(Booking.id == target_booking_id).with_for_update()
        ).scalar_one_or_none()
        offer = self.db.execute(
            select(DispatchOffer).where(DispatchOffer.id == offer_id).with_for_update()
        ).scalar_one_or_none()

        if not offer:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dispatch offer '{offer_id}' not found.",
            )

        if offer.status != "OFFERED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Offer cannot be rejected: status is '{offer.status}'.",
            )

        if offer.expires_at <= now_utc:
            offer.status = "EXPIRED"
            self.db.flush()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Dispatch offer has expired.",
            )

        if booking and booking.status in (BookingStatus.CANCELLED.value, BookingStatus.COMPLETED.value):
            offer.status = "CANCELLED"
            self.db.flush()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Offer cannot be rejected: booking status is '{booking.status}'.",
            )

        offer.status = "REJECTED"
        offer.response_at = now_utc
        self.db.add(offer)

        if booking is not None:
            record_booking_status_transition(
                db=self.db,
                booking=booking,
                to_status=booking.status,
                changed_by_user_id=driver_id,
                reason=f"Driver {driver_id} rejected dispatch offer {offer_id}",
            )

        self.db.flush()
        return offer

    def expire_stale_offers(self) -> int:
        """
        Mark all expired offered dispatches as EXPIRED.
        """
        now_utc = datetime.now(timezone.utc)
        result = self.db.execute(
            update(DispatchOffer)
            .where(
                DispatchOffer.status == "OFFERED",
                DispatchOffer.expires_at <= now_utc,
            )
            .values(status="EXPIRED")
        )
        self.db.flush()
        return result.rowcount

    def admin_assign_driver(self, booking_id: uuid.UUID, driver_id: int, admin_user_id: int) -> Booking:
        """
        Admin assigns a driver directly to an unassigned confirmed booking.
        Canonical lock order: DriverProfile -> Booking.
        """
        now_utc = datetime.now(timezone.utc)
        cutoff = active_hold_cutoff(now_utc)

        profile = self.db.execute(
            select(DriverProfile).where(DriverProfile.user_id == driver_id).with_for_update()
        ).scalar_one_or_none()
        driver_user = self.db.get(User, driver_id)
        is_eligible, reason = DriverService.check_eligibility(profile, driver_user)
        if not is_eligible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Driver not eligible for assignment: {reason}",
            )

        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.booking_type not in (BookingType.DRIVER_ONLY.value, BookingType.WITH_DRIVER.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Booking type '{booking.booking_type}' does not accept driver assignment.",
            )

        if booking.status != BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot assign driver: booking status is '{booking.status}'. Booking must be CONFIRMED.",
            )

        if booking.end_time <= now_utc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot assign driver: booking schedule has already passed.",
            )

        if booking.driver_id is not None and booking.driver_id != driver_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Booking is already assigned to driver {booking.driver_id}. Use reassign if changing drivers.",
            )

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
        if self.db.execute(overlap_stmt).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Target driver has a conflicting scheduled booking during this time interval.",
            )

        booking.driver_id = driver_id
        cancel_open_dispatch_offers(self.db, booking.id)

        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=booking.status,
            changed_by_user_id=admin_user_id,
            reason=f"Admin assigned driver {driver_id}",
        )

        self.db.add(booking)
        self.db.flush()
        return booking

    def admin_reassign_driver(
        self,
        booking_id: uuid.UUID,
        new_driver_id: int,
        admin_user_id: int,
        reason: str,
    ) -> Booking:
        """
        Admin reassigns a booking to another driver with audit history and open-offer cleanup.
        Canonical lock order: DriverProfile -> Booking.
        """
        now_utc = datetime.now(timezone.utc)
        cutoff = active_hold_cutoff(now_utc)

        profile = self.db.execute(
            select(DriverProfile).where(DriverProfile.user_id == new_driver_id).with_for_update()
        ).scalar_one_or_none()
        driver_user = self.db.get(User, new_driver_id)
        is_eligible, check_reason = DriverService.check_eligibility(profile, driver_user)
        if not is_eligible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Driver not eligible for reassignment: {check_reason}",
            )

        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.booking_type not in (BookingType.DRIVER_ONLY.value, BookingType.WITH_DRIVER.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Booking type '{booking.booking_type}' does not accept driver assignment.",
            )

        if booking.status not in (BookingStatus.CONFIRMED.value, BookingStatus.IN_PROGRESS.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot reassign driver: booking status is '{booking.status}'.",
            )

        if booking.end_time <= now_utc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot reassign driver: booking schedule has already passed.",
            )

        overlap_stmt = (
            select(Booking.id)
            .where(
                Booking.driver_id == new_driver_id,
                Booking.id != booking.id,
                non_expired_blocking_booking_clause(cutoff),
                Booking.start_time < booking.end_time,
                Booking.end_time > booking.start_time,
            )
            .limit(1)
        )
        if self.db.execute(overlap_stmt).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Target driver has a conflicting scheduled booking during this time interval.",
            )

        previous_driver_id = booking.driver_id
        booking.driver_id = new_driver_id
        cancel_open_dispatch_offers(self.db, booking.id)

        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=booking.status,
            changed_by_user_id=admin_user_id,
            reason=f"Admin reassigned driver from {previous_driver_id} to {new_driver_id}: {reason}",
        )

        self.db.add(booking)
        self.db.flush()
        return booking
