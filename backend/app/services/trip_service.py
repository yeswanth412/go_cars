from datetime import datetime, timezone
from decimal import Decimal
import math
from typing import Any
import uuid
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.dependencies.auth import require_booking_customer, require_booking_driver
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import (
    AdjustmentType,
    BookingStatus,
    BookingType,
    DamageReviewStatus,
    FinancialTransactionType,
    PartyType,
    PaymentStage,
    PayoutEffect,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.settlement import SettlementAdjustment
from app.models.trip import TripHandoff, TripReturn, TripTelemetry
from app.models.user import User
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate
from app.schemas.trip import (
    TripDamageReviewRequest,
    TripHandoffCreateRequest,
    TripReturnCreateRequest,
    TripTelemetryCreateRequest,
)
from app.services.booking_service import record_booking_status_transition
from app.services.financial_calculator import FinancialCalculator
from app.services.ledger_service import LedgerService


class TripService:
    """
    Authoritative domain service managing operational trip lifecycle:
    CONFIRMED -> IN_PROGRESS -> COMPLETED

    Guarantees:
    - Row-level locking (with_for_update) serializing concurrent transitions.
    - Strict financial payment guard (amount_due == 0 required for IN_PROGRESS).
    - Role-based actor authorization separating SELF_DRIVE (customer) vs WITH_DRIVER (assigned driver).
    - Mandatory vehicle handoff inspection prior to trip start for SELF_DRIVE and WITH_DRIVER (skipped for DRIVER_ONLY).
    - Trip telemetry recording and participant-isolated history inspection.
    - Mandatory post-trip return inspection and charge calculation (excess distance, late return, damages).
    - Double-entry balanced General Ledger adjustments and owner settlement adjustments.
    """

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _is_admin_actor(actor: User) -> bool:
        active_role = (getattr(actor, "current_role", None) or actor.role or "").strip().upper()
        return active_role == "ADMIN"

    def _resolve_return_pricing_terms(self, booking: Booking) -> tuple[Decimal, Decimal, Decimal]:
        """
        Resolve authoritative (total_allowed_km, extra_km_rate, late_hourly_rate)
        from booking.pricing_snapshot first, falling back to PricingConfiguration.
        Fails safely if configuration/rates are missing rather than inventing defaults.
        """
        duration_seconds = max(3600.0, (booking.end_time - booking.start_time).total_seconds())
        billable_hours = max(1, int(math.ceil(duration_seconds / 3600.0)))
        full_days = billable_hours // 24
        remainder_hours = billable_hours % 24

        snapshot = booking.pricing_snapshot if isinstance(booking.pricing_snapshot, dict) else None
        if snapshot:
            raw_included = snapshot.get("included_km")
            raw_extra_rate = snapshot.get("extra_km_rate")
            raw_breakdown = snapshot.get("breakdown") if isinstance(snapshot.get("breakdown"), dict) else {}
            raw_hourly = raw_breakdown.get("hourly_rate")
            if (
                raw_included is not None
                and raw_extra_rate is not None
                and raw_hourly is not None
            ):
                included_km = Decimal(str(raw_included)).quantize(Decimal("0.01"))
                extra_rate = Decimal(str(raw_extra_rate)).quantize(Decimal("0.01"))
                hourly_rate = Decimal(str(raw_hourly)).quantize(Decimal("0.01"))
                return included_km, extra_rate, hourly_rate

        from app.services.pricing_service import PricingService

        try:
            config = PricingService(self.db).get_pricing_configuration(
                car_id=booking.car_id,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Missing pricing configuration required to calculate return mileage charges: {exc}",
            ) from exc

        if (
            config.included_km_per_day is None
            or config.included_km_per_hour is None
            or config.extra_km_rate is None
            or config.hourly_rate is None
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Incomplete pricing configuration: mileage allowance or extra-km/hourly rates missing.",
            )

        included_int = (full_days * int(config.included_km_per_day)) + min(
            remainder_hours * int(config.included_km_per_hour),
            int(config.included_km_per_day),
        )
        return (
            Decimal(str(included_int)).quantize(Decimal("0.01")),
            Decimal(str(config.extra_km_rate)).quantize(Decimal("0.01")),
            Decimal(str(config.hourly_rate)).quantize(Decimal("0.01")),
        )

    def review_damage_inspection(
        self,
        booking_id: uuid.UUID,
        admin_user: User,
        req: TripDamageReviewRequest,
    ) -> TripReturn:
        """
        Administrator review and approval/rejection of post-trip vehicle damage claim.
        Prevents customers or drivers from unilaterally finalizing damage charges,
        and locks finalized inspections against subsequent tampering.
        """
        if not self._is_admin_actor(admin_user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only authorized administrators can review post-trip damage claims.",
            )

        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        ).scalar_one_or_none()
        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        trip_return = self.db.execute(
            select(TripReturn).where(TripReturn.booking_id == booking_id).with_for_update()
        ).scalar_one_or_none()
        if not trip_return:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle return inspection not found for booking '{booking_id}'.",
            )

        if trip_return.finalized_at is not None or booking.status == BookingStatus.COMPLETED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Post-trip return inspection is finalized and cannot be modified.",
            )

        decision_upper = req.decision.strip().upper()
        now_utc = datetime.now(timezone.utc)
        if decision_upper == "APPROVED":
            trip_return.damage_review_status = DamageReviewStatus.APPROVED.value
            trip_return.new_damage_charge = req.approved_damage_charge.quantize(Decimal("0.01"))
        else:
            trip_return.damage_review_status = DamageReviewStatus.REJECTED.value
            trip_return.new_damage_charge = Decimal("0.00")

        trip_return.reviewed_by_user_id = admin_user.id
        trip_return.reviewed_at = now_utc
        trip_return.review_notes = req.review_notes

        # Unblock deposit status from PENDING_REVIEW back to HELD for trip completion settlement
        if (getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")) > Decimal("0.00"):
            if getattr(booking, "deposit_status", "NONE") == "PENDING_REVIEW":
                booking.deposit_status = "HELD"

        self.db.flush()
        return trip_return

    def submit_vehicle_handoff(
        self,
        booking_id: uuid.UUID,
        actor: User,
        data: TripHandoffCreateRequest,
    ) -> TripHandoff:
        """
        Record pre-trip vehicle handoff inspection for SELF_DRIVE or WITH_DRIVER booking.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.booking_type == BookingType.DRIVER_ONLY.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vehicle handoff inspection is not applicable for DRIVER_ONLY bookings.",
            )

        if booking.status != BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot perform handoff inspection: booking status is '{booking.status}'. Booking must be CONFIRMED.",
            )

        # Actor authorization
        if not self._is_admin_actor(actor):
            if booking.booking_type == BookingType.SELF_DRIVE.value:
                if actor.id not in (booking.customer_id, booking.owner_of_record_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only booking customer, vehicle owner, or admin can perform handoff inspection.",
                    )
            elif booking.booking_type == BookingType.WITH_DRIVER.value:
                if actor.id not in (booking.driver_id, booking.owner_of_record_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only assigned driver, vehicle owner, or admin can perform handoff inspection.",
                    )

        # Check if already submitted
        existing = self.db.execute(
            select(TripHandoff).where(TripHandoff.booking_id == booking_id)
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Vehicle handoff inspection has already been submitted for this booking.",
            )

        if not booking.car_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot perform vehicle handoff on a booking without an assigned car.",
            )

        car = self.db.execute(
            select(Car).where(Car.id == booking.car_id).with_for_update()
        ).scalar_one_or_none()
        if car and car.odometer_km and data.start_odometer < Decimal(str(car.odometer_km)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Starting odometer ({data.start_odometer}) cannot be less than vehicle recorded odometer ({car.odometer_km}).",
            )

        handoff = TripHandoff(
            booking_id=booking.id,
            car_id=booking.car_id,
            start_odometer=data.start_odometer,
            start_fuel_percentage=data.start_fuel_percentage,
            existing_damage=data.existing_damage,
            inspection_checklist=data.inspection_checklist,
            photos=data.photos,
            customer_acknowledged=bool(data.customer_acknowledged) if (actor.id == booking.customer_id or self._is_admin_actor(actor)) else False,
            responsible_user_id=actor.id,
        )
        self.db.add(handoff)
        self.db.flush()
        return handoff

    def get_vehicle_handoff(self, booking_id: uuid.UUID, actor: User) -> TripHandoff:
        """
        Retrieve vehicle handoff record for an authorized participant.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id)
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if not self._is_admin_actor(actor) and actor.id not in (booking.customer_id, booking.driver_id, booking.owner_of_record_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you are not a participant in this booking.",
            )

        handoff = self.db.execute(
            select(TripHandoff).where(TripHandoff.booking_id == booking_id)
        ).scalar_one_or_none()

        if not handoff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle handoff record not found for booking '{booking_id}'.",
            )
        return handoff

    def submit_telemetry(
        self,
        booking_id: uuid.UUID,
        actor: User,
        data: TripTelemetryCreateRequest,
    ) -> TripTelemetry:
        """
        Submit operational telemetry ping during an active IN_PROGRESS trip.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id)
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.status != BookingStatus.IN_PROGRESS.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot record telemetry: booking status is '{booking.status}'. Trip must be IN_PROGRESS.",
            )

        # Actor authorization
        if not self._is_admin_actor(actor):
            if booking.booking_type == BookingType.SELF_DRIVE.value:
                if actor.id != booking.customer_id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only the booking customer or admin can submit telemetry for SELF_DRIVE trips.",
                    )
            elif booking.booking_type in (BookingType.WITH_DRIVER.value, BookingType.DRIVER_ONLY.value):
                if actor.id != booking.driver_id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only the assigned driver or admin can submit telemetry for driver trips.",
                    )

        # Odometer validation against handoff and highest prior telemetry ping
        if data.current_odometer is not None and booking.booking_type != BookingType.DRIVER_ONLY.value:
            handoff = self.db.execute(
                select(TripHandoff).where(TripHandoff.booking_id == booking_id)
            ).scalar_one_or_none()
            if handoff and data.current_odometer < handoff.start_odometer:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Current odometer ({data.current_odometer}) cannot be less than starting odometer ({handoff.start_odometer}).",
                )
            max_prior_odo = self.db.execute(
                select(func.max(TripTelemetry.current_odometer)).where(
                    TripTelemetry.booking_id == booking_id,
                    TripTelemetry.current_odometer.is_not(None),
                )
            ).scalar_one_or_none()
            if max_prior_odo is not None and data.current_odometer < max_prior_odo:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Current odometer ({data.current_odometer}) cannot decrease below previously recorded odometer ({max_prior_odo}).",
                )

        telemetry = TripTelemetry(
            booking_id=booking.id,
            recorded_by_user_id=actor.id,
            current_odometer=data.current_odometer,
            latitude=data.latitude,
            longitude=data.longitude,
            event_type=data.event_type,
            notes=data.notes,
        )
        self.db.add(telemetry)
        self.db.flush()
        return telemetry

    def get_telemetry_history(self, booking_id: uuid.UUID, actor: User) -> list[TripTelemetry]:
        """
        List telemetry pings for an authorized booking participant.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id)
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if not self._is_admin_actor(actor) and actor.id not in (booking.customer_id, booking.driver_id, booking.owner_of_record_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you are not a participant in this booking.",
            )

        pings = self.db.execute(
            select(TripTelemetry)
            .where(TripTelemetry.booking_id == booking_id)
            .order_by(TripTelemetry.recorded_at.asc())
        ).scalars().all()
        return list(pings)

    def submit_vehicle_return(
        self,
        booking_id: uuid.UUID,
        actor: User,
        data: TripReturnCreateRequest,
    ) -> TripReturn:
        """
        Submit vehicle return inspection and calculate excess mileage & late return charges.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id).with_for_update()
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if booking.booking_type == BookingType.DRIVER_ONLY.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vehicle return inspection is not applicable for DRIVER_ONLY bookings.",
            )

        if booking.status != BookingStatus.IN_PROGRESS.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot record vehicle return: booking status is '{booking.status}'. Trip must be IN_PROGRESS.",
            )

        # Actor authorization
        if not self._is_admin_actor(actor):
            if booking.booking_type == BookingType.SELF_DRIVE.value:
                if actor.id not in (booking.customer_id, booking.owner_of_record_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only booking customer, vehicle owner, or admin can perform return inspection.",
                    )
            elif booking.booking_type == BookingType.WITH_DRIVER.value:
                if actor.id not in (booking.driver_id, booking.owner_of_record_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only assigned driver, vehicle owner, or admin can perform return inspection.",
                    )

        # Check if return already recorded
        existing = self.db.execute(
            select(TripReturn).where(TripReturn.booking_id == booking_id)
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Vehicle return inspection has already been submitted for this booking.",
            )

        # Retrieve starting handoff
        handoff = self.db.execute(
            select(TripHandoff).where(TripHandoff.booking_id == booking_id)
        ).scalar_one_or_none()
        if not handoff:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot submit return: initial vehicle handoff inspection is missing.",
            )

        if data.end_odometer < handoff.start_odometer:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"End odometer ({data.end_odometer}) cannot be less than starting odometer ({handoff.start_odometer}).",
            )

        max_telemetry_odo = self.db.execute(
            select(func.max(TripTelemetry.current_odometer)).where(
                TripTelemetry.booking_id == booking_id,
                TripTelemetry.current_odometer.is_not(None),
            )
        ).scalar_one_or_none()
        if max_telemetry_odo is not None and data.end_odometer < max_telemetry_odo:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"End odometer ({data.end_odometer}) cannot be less than latest trip telemetry odometer ({max_telemetry_odo}).",
            )

        if booking.car_id:
            car = self.db.execute(
                select(Car).where(Car.id == booking.car_id)
            ).scalar_one_or_none()
            if car and car.odometer_km and data.end_odometer < Decimal(str(car.odometer_km)):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"End odometer ({data.end_odometer}) cannot be less than vehicle odometer ({car.odometer_km}).",
                )

        total_distance_km = data.end_odometer - handoff.start_odometer

        # Authoritative mileage allowance & rates from frozen pricing_snapshot -> active PricingConfiguration
        total_allowed_km, excess_rate_per_km, late_hourly_rate = self._resolve_return_pricing_terms(booking)
        excess_distance_km = max(Decimal("0.00"), total_distance_km - total_allowed_km)
        excess_mileage_charge = (excess_distance_km * excess_rate_per_km).quantize(Decimal("0.01"))

        # Late return check using authoritative hourly tariff
        now_utc = datetime.now(timezone.utc)
        returned_at = now_utc
        late_return_hours = Decimal("0.00")
        late_return_charge = Decimal("0.00")
        if returned_at > booking.end_time:
            late_seconds = (returned_at - booking.end_time).total_seconds()
            hours = late_seconds / 3600.0
            late_return_hours = Decimal(f"{hours:.2f}")
            late_return_charge = (late_return_hours * late_hourly_rate).quantize(Decimal("0.01"))

        is_admin = self._is_admin_actor(actor)
        is_customer_actor = (actor.id == booking.customer_id) and not is_admin
        claimed_damage = max(Decimal("0.00"), data.new_damage_charge or Decimal("0.00"))
        if is_customer_actor and claimed_damage > Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Customers cannot assess or approve their own damage charges. Submit observations for administrator review.",
            )

        has_damage_claim = (
            claimed_damage > Decimal("0.00")
            or (data.return_condition or "").strip().upper() == "DAMAGED"
            or bool((data.new_damage_observations or "").strip())
        )

        reviewed_by_user_id: int | None = None
        reviewed_at: datetime | None = None
        review_notes: str | None = None

        if not has_damage_claim:
            damage_review_status = DamageReviewStatus.NONE.value
            approved_damage_charge = Decimal("0.00")
        elif is_admin:
            damage_review_status = DamageReviewStatus.APPROVED.value
            approved_damage_charge = claimed_damage
            reviewed_by_user_id = actor.id
            reviewed_at = returned_at
            review_notes = "Assessed and approved during administrator return inspection."
        else:
            damage_review_status = DamageReviewStatus.PENDING_REVIEW.value
            approved_damage_charge = Decimal("0.00")
            if getattr(booking, "security_deposit_held_amount", Decimal("0.00")) > Decimal("0.00"):
                booking.deposit_status = "PENDING_REVIEW"

        trip_return = TripReturn(
            booking_id=booking.id,
            car_id=booking.car_id,
            end_odometer=data.end_odometer,
            end_fuel_percentage=data.end_fuel_percentage,
            return_condition=data.return_condition,
            new_damage_observations=data.new_damage_observations,
            new_damage_charge=approved_damage_charge,
            claimed_damage_charge=claimed_damage,
            damage_review_status=damage_review_status,
            reviewed_by_user_id=reviewed_by_user_id,
            reviewed_at=reviewed_at,
            review_notes=review_notes,
            total_distance_km=total_distance_km,
            excess_distance_km=excess_distance_km,
            excess_mileage_charge=excess_mileage_charge,
            late_return_hours=late_return_hours,
            late_return_charge=late_return_charge,
            photos=data.photos,
            customer_acknowledged=bool(data.customer_acknowledged) if (actor.id == booking.customer_id or is_admin) else False,
            responsible_user_id=actor.id,
            returned_at=returned_at,
        )
        self.db.add(trip_return)
        self.db.flush()
        return trip_return

    def get_vehicle_return(self, booking_id: uuid.UUID, actor: User) -> TripReturn:
        """
        Retrieve vehicle return record for an authorized participant.
        """
        booking = self.db.execute(
            select(Booking).where(Booking.id == booking_id)
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking '{booking_id}' not found.",
            )

        if not self._is_admin_actor(actor) and actor.id not in (booking.customer_id, booking.driver_id, booking.owner_of_record_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you are not a participant in this booking.",
            )

        trip_return = self.db.execute(
            select(TripReturn).where(TripReturn.booking_id == booking_id)
        ).scalar_one_or_none()

        if not trip_return:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle return record not found for booking '{booking_id}'.",
            )
        return trip_return

    def start_trip(
        self,
        booking_id: uuid.UUID,
        actor: User,
    ) -> Booking:
        """
        Transition a CONFIRMED booking to IN_PROGRESS.

        Enforces:
        - Booking exists and is currently CONFIRMED.
        - Booking is fully paid (amount_due <= 0.00).
        - Terminal states (CANCELLED, COMPLETED) and unconfirmed states cannot be started.
        - SELF_DRIVE: Authenticated booking customer (or admin).
        - WITH_DRIVER: Assigned driver partner (or admin). Customers cannot start driver trips.
        - DRIVER_ONLY: Assigned driver partner (or admin).
        - Mandatory vehicle handoff inspection for SELF_DRIVE and WITH_DRIVER (skipped for DRIVER_ONLY).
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

        # Enforce state machine rules
        if booking.status == BookingStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot start trip: Booking is CANCELLED.",
            )
        if booking.status == BookingStatus.COMPLETED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot start trip: Booking is already COMPLETED.",
            )
        if booking.status == BookingStatus.IN_PROGRESS.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot start trip: Booking is already IN_PROGRESS.",
            )
        if booking.status in (BookingStatus.PENDING.value, BookingStatus.AWAITING_PAYMENT.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot start trip: Booking status is '{booking.status}'. Booking must be CONFIRMED.",
            )
        if booking.status != BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot start trip: Booking must be CONFIRMED, but current status is '{booking.status}'.",
            )

        # Strict Payment Gate: amount_due must be 0
        if booking.amount_due is not None and booking.amount_due > Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot start trip: Outstanding balance of ₹{booking.amount_due} remains due. Full payment is required before trip start.",
            )

        # Actor Authorization
        if booking.booking_type == BookingType.SELF_DRIVE.value:
            require_booking_customer(booking, actor)
            from app.services.verification_service import VerificationService
            is_eligible, reason = VerificationService(db=self.db).is_customer_self_drive_eligible(actor.id, db=self.db)
            if not is_eligible:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Cannot start SELF_DRIVE trip: {reason}",
                )
        elif booking.booking_type in (BookingType.WITH_DRIVER.value, BookingType.DRIVER_ONLY.value):
            if booking.driver_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Access forbidden: Cannot start {booking.booking_type} trip without an assigned driver partner.",
                )
            require_booking_driver(booking, actor)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported booking type '{booking.booking_type}'.",
            )

        # Mandatory vehicle handoff gate (unconditionally enforced for vehicle bookings)
        handoff = None
        if booking.booking_type in (BookingType.SELF_DRIVE.value, BookingType.WITH_DRIVER.value):
            handoff = self.db.execute(
                select(TripHandoff).where(TripHandoff.booking_id == booking_id)
            ).scalar_one_or_none()
            if not handoff:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Mandatory vehicle handoff inspection must be completed before starting trip.",
                )

        # Authoritative state transition
        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=BookingStatus.IN_PROGRESS.value,
            changed_by_user_id=actor.id,
            reason="Trip started",
        )

        # Auto-record START telemetry event
        start_telemetry = TripTelemetry(
            booking_id=booking.id,
            recorded_by_user_id=actor.id,
            current_odometer=handoff.start_odometer if handoff else None,
            event_type="START",
            notes="Trip successfully started",
        )
        self.db.add(start_telemetry)

        self.db.add(booking)
        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(self.db).safe_dispatch(
            user_id=booking.customer_id,
            event_type=NotificationEventType.TRIP_STARTED,
            context={"booking_ref": booking.id.hex[:8].upper()},
            idempotency_key=f"trip_started:{booking.id}",
        )
        return booking

    def complete_trip(
        self,
        booking_id: uuid.UUID,
        actor: User,
        require_return: bool = True,
    ) -> Booking:
        """
        Transition an IN_PROGRESS booking to COMPLETED.

        Enforces:
        - Booking exists and is currently IN_PROGRESS.
        - Disallowed from PENDING, CONFIRMED, COMPLETED, or CANCELLED.
        - SELF_DRIVE: Authenticated booking customer (or admin).
        - WITH_DRIVER: Assigned driver partner (or admin).
        - DRIVER_ONLY: Assigned driver partner (or admin).
        - Post-trip return inspection check for vehicle bookings.
        - Post-trip financial adjustment posting to General Ledger and settlement adjustments.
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

        # State machine validations
        if booking.status == BookingStatus.COMPLETED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot complete trip: Booking is already COMPLETED.",
            )
        if booking.status == BookingStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot complete trip: Booking is CANCELLED.",
            )
        if booking.status == BookingStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot complete trip: Booking is CONFIRMED and has not been started.",
            )
        if booking.status != BookingStatus.IN_PROGRESS.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot complete trip: Booking must be IN_PROGRESS, but current status is '{booking.status}'.",
            )

        # Actor Authorization
        if booking.booking_type == BookingType.SELF_DRIVE.value:
            require_booking_customer(booking, actor)
        elif booking.booking_type in (BookingType.WITH_DRIVER.value, BookingType.DRIVER_ONLY.value):
            if booking.driver_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Access forbidden: Cannot complete {booking.booking_type} trip without an assigned driver partner.",
                )
            require_booking_driver(booking, actor)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported booking type '{booking.booking_type}'.",
            )

        # Vehicle return check for vehicle bookings (always required for vehicle rentals)
        trip_return = None
        if booking.booking_type in (BookingType.SELF_DRIVE.value, BookingType.WITH_DRIVER.value):
            trip_return = self.db.execute(
                select(TripReturn).where(TripReturn.booking_id == booking_id).with_for_update()
            ).scalar_one_or_none()
            if not trip_return:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Mandatory vehicle return inspection must be completed before completing trip.",
                )
            if trip_return.damage_review_status == DamageReviewStatus.PENDING_REVIEW.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot complete trip while post-trip damage inspection is PENDING_REVIEW by an administrator.",
                )

        now_utc = datetime.now(timezone.utc)
        excess_unpaid = Decimal("0.00")

        # Process approved post-trip charges (excess mileage, late return, admin-approved damage)
        if trip_return:
            if trip_return.finalized_at is None:
                trip_return.finalized_at = now_utc

            if booking.car_id:
                locked_car = self.db.execute(
                    select(Car).where(Car.id == booking.car_id).with_for_update()
                ).scalar_one_or_none()
                if locked_car:
                    current_odo = Decimal(str(locked_car.odometer_km or 0))
                    if trip_return.end_odometer > current_odo:
                        locked_car.odometer_km = int(trip_return.end_odometer)

            approved_damage = (
                trip_return.new_damage_charge
                if trip_return.damage_review_status in (DamageReviewStatus.APPROVED.value, DamageReviewStatus.NONE.value)
                else Decimal("0.00")
            )
            total_charges = (
                trip_return.excess_mileage_charge
                + trip_return.late_return_charge
                + approved_damage
            ).quantize(Decimal("0.01"))

            existing_post_tx = self.db.execute(
                select(FinancialTransaction).where(
                    FinancialTransaction.reference_id == f"POST_TRIP_{booking.id}"
                )
            ).scalar_one_or_none()

            if total_charges > Decimal("0.00") and booking.owner_of_record_id and not existing_post_tx:
                # Approved Policy: 10% platform commission on operational charges (mileage + late), 100% approved damage to owner
                operational_charges = trip_return.excess_mileage_charge + trip_return.late_return_charge
                total_platform_cut = (operational_charges * Decimal("0.10")).quantize(Decimal("0.01"))
                total_owner_cut = (total_charges - total_platform_cut).quantize(Decimal("0.01"))

                held_dep = getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")
                captured_dep = getattr(booking, "security_deposit_captured_amount", Decimal("0.00")) or Decimal("0.00")
                released_dep = getattr(booking, "security_deposit_released_amount", Decimal("0.00")) or Decimal("0.00")
                deposit_available = max(Decimal("0.00"), held_dep - captured_dep - released_dep)

                captured_from_deposit = min(total_charges, deposit_available).quantize(Decimal("0.01"))
                excess_unpaid = (total_charges - captured_from_deposit).quantize(Decimal("0.01"))

                if captured_from_deposit > Decimal("0.00"):
                    if excess_unpaid == Decimal("0.00"):
                        captured_platform = total_platform_cut
                        captured_owner = total_owner_cut
                    else:
                        ratio = captured_from_deposit / total_charges
                        captured_platform = min(
                            total_platform_cut,
                            (total_platform_cut * ratio).quantize(Decimal("0.01")),
                        )
                        captured_owner = (captured_from_deposit - captured_platform).quantize(Decimal("0.01"))

                    lines: list[LedgerLineCreate] = [
                        LedgerLineCreate(
                            account_code="LIABILITY_SECURITY_DEPOSIT",
                            debit=captured_from_deposit,
                            credit=Decimal("0.00"),
                            party_type=PartyType.CUSTOMER,
                            party_id=booking.customer_id,
                        ),
                    ]
                    if captured_owner > Decimal("0.00"):
                        lines.append(
                            LedgerLineCreate(
                                account_code="LIABILITY_OWNER_PAYABLE",
                                debit=Decimal("0.00"),
                                credit=captured_owner,
                                party_type=PartyType.OWNER,
                                party_id=booking.owner_of_record_id,
                            )
                        )
                    if captured_platform > Decimal("0.00"):
                        lines.append(
                            LedgerLineCreate(
                                account_code="REVENUE_PLATFORM_COMMISSION",
                                debit=Decimal("0.00"),
                                credit=captured_platform,
                                party_type=PartyType.PLATFORM,
                                party_id=None,
                            )
                        )

                    ledger_service = LedgerService(self.db)
                    tx = ledger_service.post_transaction(
                        FinancialTransactionCreate(
                            transaction_type=FinancialTransactionType.SETTLEMENT_ADJUSTMENT,
                            reference_id=f"POST_TRIP_{booking.id}",
                            description=f"Post-trip deposit capture for booking {booking.id}",
                            booking_id=booking.id,
                            lines=lines,
                        )
                    )

                    if captured_owner > Decimal("0.00"):
                        existing_adj = self.db.execute(
                            select(SettlementAdjustment).where(
                                SettlementAdjustment.financial_transaction_id == tx.id,
                            )
                        ).scalar_one_or_none()
                        if not existing_adj:
                            adjustment_type = (
                                AdjustmentType.DISPUTE_DAMAGE_DEDUCTION.value
                                if approved_damage > Decimal("0.00")
                                else AdjustmentType.POST_TRIP_USAGE_CHARGE.value
                            )
                            self.db.add(
                                SettlementAdjustment(
                                    recipient_id=booking.owner_of_record_id,
                                    recipient_type="OWNER",
                                    adjustment_type=adjustment_type,
                                    amount=captured_owner,
                                    payout_effect=PayoutEffect.INCREASE.value,
                                    reason=f"Post-trip earnings from deposit capture for booking {booking.id} (excess km={trip_return.excess_distance_km}, late hrs={trip_return.late_return_hours}, damage={approved_damage})",
                                    reference_id=str(booking.id),
                                    financial_transaction_id=tx.id,
                                )
                            )

                    booking.security_deposit_captured_amount = captured_dep + captured_from_deposit
                    booking.deposit_status = (
                        "CAPTURED"
                        if (booking.security_deposit_captured_amount >= held_dep)
                        else "HELD"
                    )

                # Approved Policy C (Option B): Any remaining charge > held deposit becomes unpaid customer obligation (never debit CASH without real payment)
                if excess_unpaid > Decimal("0.00"):
                    booking.customer_obligation_amount = (
                        booking.customer_obligation_amount + excess_unpaid
                    ).quantize(Decimal("0.01"))
                    FinancialCalculator.refresh_booking_balances(booking)

        # Auto-record END telemetry event
        end_telemetry = TripTelemetry(
            booking_id=booking.id,
            recorded_by_user_id=actor.id,
            current_odometer=trip_return.end_odometer if trip_return else None,
            event_type="END",
            notes="Trip successfully completed",
        )
        self.db.add(end_telemetry)

        # Release car availability
        if booking.car:
            booking.car.is_available = True
            self.db.add(booking.car)

        # Authoritative state transition
        record_booking_status_transition(
            db=self.db,
            booking=booking,
            to_status=BookingStatus.COMPLETED.value,
            changed_by_user_id=actor.id,
            reason="Trip completed",
        )
        self.db.add(booking)
        self.db.flush()

        # Automatically release any remaining clean/residual held security deposit (Policy D)
        if excess_unpaid == Decimal("0.00") and (getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")) > Decimal("0.00"):
            from app.services.refund_service import RefundService
            RefundService(self.db).release_security_deposit(
                booking_id=booking.id,
                actor_role="SYSTEM",
                idempotency_key=f"dep_release_{booking.id}",
                reason=f"Automatic security deposit release after trip completion for booking {booking.id.hex[:8].upper()}",
            )

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(self.db).safe_dispatch(
            user_id=booking.customer_id,
            event_type=NotificationEventType.TRIP_COMPLETED,
            context={"booking_ref": booking.id.hex[:8].upper()},
            idempotency_key=f"trip_completed:{booking.id}",
        )
        return booking

    def recognize_post_trip_payment(self, booking: Booking, payment: Any) -> None:
        """
        Recognize collected POST_TRIP payment from LIABILITY_CUSTOMER_HOLD into
        LIABILITY_OWNER_PAYABLE and REVENUE_PLATFORM_COMMISSION, matching exact remaining
        approved post-trip obligations. Idempotent per payment.id.
        """
        ref_id = f"POST_TRIP_PAY_{payment.id.hex[:12]}"
        if self.db.execute(
            select(FinancialTransaction).where(FinancialTransaction.reference_id == ref_id)
        ).scalar_one_or_none():
            return

        trip_return = self.db.execute(
            select(TripReturn).where(TripReturn.booking_id == booking.id)
        ).scalar_one_or_none()
        if not trip_return or not booking.owner_of_record_id:
            return

        approved_damage = (
            trip_return.new_damage_charge
            if trip_return.damage_review_status in (DamageReviewStatus.APPROVED.value, DamageReviewStatus.NONE.value)
            else Decimal("0.00")
        )
        operational = trip_return.excess_mileage_charge + trip_return.late_return_charge
        total_charges = (operational + approved_damage).quantize(Decimal("0.01"))
        if total_charges <= Decimal("0.00"):
            return

        total_platform = (operational * Decimal("0.10")).quantize(Decimal("0.01"))
        total_owner = (total_charges - total_platform).quantize(Decimal("0.01"))

        already_owner = self.db.execute(
            select(func.coalesce(func.sum(FinancialTransactionLine.credit), Decimal("0.00")))
            .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
            .where(
                FinancialTransaction.booking_id == booking.id,
                FinancialTransaction.transaction_type == FinancialTransactionType.SETTLEMENT_ADJUSTMENT.value,
                FinancialTransactionLine.account_code == "LIABILITY_OWNER_PAYABLE",
            )
        ).scalar_one()
        already_platform = self.db.execute(
            select(func.coalesce(func.sum(FinancialTransactionLine.credit), Decimal("0.00")))
            .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
            .where(
                FinancialTransaction.booking_id == booking.id,
                FinancialTransaction.transaction_type == FinancialTransactionType.SETTLEMENT_ADJUSTMENT.value,
                FinancialTransactionLine.account_code == "REVENUE_PLATFORM_COMMISSION",
            )
        ).scalar_one()

        rem_owner = max(Decimal("0.00"), total_owner - already_owner)
        rem_platform = max(Decimal("0.00"), total_platform - already_platform)
        rem_total = rem_owner + rem_platform
        collected = min(payment.amount, rem_total) if rem_total > Decimal("0.00") else Decimal("0.00")
        if collected <= Decimal("0.00"):
            return

        if collected >= rem_total:
            plat_part = rem_platform
            own_part = rem_owner
        else:
            plat_part = min(rem_platform, (collected * (rem_platform / rem_total)).quantize(Decimal("0.01")))
            own_part = (collected - plat_part).quantize(Decimal("0.01"))

        lines: list[LedgerLineCreate] = [
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                debit=collected,
                credit=Decimal("0.00"),
                party_type=PartyType.CUSTOMER,
                party_id=booking.customer_id,
            )
        ]
        if own_part > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_OWNER_PAYABLE",
                    debit=Decimal("0.00"),
                    credit=own_part,
                    party_type=PartyType.OWNER,
                    party_id=booking.owner_of_record_id,
                )
            )
        if plat_part > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="REVENUE_PLATFORM_COMMISSION",
                    debit=Decimal("0.00"),
                    credit=plat_part,
                    party_type=PartyType.PLATFORM,
                    party_id=None,
                )
            )

        tx = LedgerService(self.db).post_transaction(
            FinancialTransactionCreate(
                transaction_type=FinancialTransactionType.SETTLEMENT_ADJUSTMENT,
                reference_id=ref_id,
                description=f"Post-trip payment recognition for booking {booking.id}",
                booking_id=booking.id,
                payment_id=payment.id,
                lines=lines,
            )
        )
        if own_part > Decimal("0.00"):
            adjustment_type = (
                AdjustmentType.DISPUTE_DAMAGE_DEDUCTION.value
                if approved_damage > Decimal("0.00")
                else AdjustmentType.POST_TRIP_USAGE_CHARGE.value
            )
            self.db.add(
                SettlementAdjustment(
                    recipient_id=booking.owner_of_record_id,
                    recipient_type="OWNER",
                    adjustment_type=adjustment_type,
                    amount=own_part,
                    payout_effect=PayoutEffect.INCREASE.value,
                    reason=f"Post-trip additional payment recognition for booking {booking.id}",
                    reference_id=str(booking.id),
                    financial_transaction_id=tx.id,
                )
            )
        self.db.flush()
