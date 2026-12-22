from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.booking import Booking
from app.models.car import Car, CarDocument, CarMaintenanceBlock
from app.models.enums import BookingStatus
from app.models.owner import OwnerProfile
from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem
from app.models.user import User
from app.schemas.car import (
    OwnerCarCreateRequest,
    OwnerCarDeleteResponse,
    OwnerCarUpdateRequest,
)
from app.schemas.owner import (
    CarMaintenanceBlockCreateRequest,
    OwnerCarDocumentCreateRequest,
    OwnerProfileCreateRequest,
    OwnerProfileUpdateRequest,
)
from app.services.car_service import (
    active_hold_cutoff,
    evaluate_car_doc_type_compliance,
    evaluate_vehicle_eligibility,
    non_expired_blocking_booking_clause,
)
from app.services.pricing_service import PricingService

BLOCKING_BOOKING_STATUSES = [
    BookingStatus.PENDING.value,
    BookingStatus.AWAITING_PAYMENT.value,
    BookingStatus.CONFIRMED.value,
    BookingStatus.IN_PROGRESS.value,
]


class OwnerService:
    """Authoritative service for vehicle owner onboarding, vehicle registration,

    document management, fleet operations, maintenance scheduling, and earnings tracking.
    """

    def __init__(self, db: Session):
        self.db = db

    # -------------------------------------------------------------------------
    # 1. Owner Profile & Onboarding Management
    # -------------------------------------------------------------------------

    def get_owner_profile(self, user_id: int | None = None, owner_id: int | None = None) -> OwnerProfile | None:
        """Fetch owner profile by user ID or owner ID."""
        target_id = user_id if user_id is not None else owner_id
        if target_id is None:
            raise ValueError("user_id or owner_id must be provided")
        return self.db.execute(
            select(OwnerProfile).where(OwnerProfile.user_id == target_id)
        ).scalar_one_or_none()

    def create_or_update_profile(
        self,
        user_id: int | None = None,
        data: OwnerProfileCreateRequest | OwnerProfileUpdateRequest | None = None,
        owner_id: int | None = None,
    ) -> OwnerProfile:
        """Create or update owner onboarding profile."""
        target_id = user_id if user_id is not None else owner_id
        if target_id is None:
            raise ValueError("user_id or owner_id must be provided")
        if data is None:
            raise ValueError("data must be provided")
        profile = self.get_owner_profile(user_id=target_id)
        now = datetime.now(timezone.utc)

        if not profile:
            profile = OwnerProfile(
                user_id=target_id,
                business_name=data.business_name.strip() if data.business_name else None,
                business_type=data.business_type.strip().upper() if getattr(data, "business_type", None) else "INDIVIDUAL",
                contact_email=data.contact_email.strip() if data.contact_email else None,
                contact_phone=data.contact_phone.strip() if data.contact_phone else None,
                address_line1=data.address_line1.strip() if data.address_line1 else None,
                address_line2=data.address_line2.strip() if data.address_line2 else None,
                city=data.city.strip() if data.city else None,
                state=data.state.strip() if data.state else None,
                postal_code=data.postal_code.strip() if data.postal_code else None,
                pan_number=data.pan_number.strip().upper() if data.pan_number else None,
                gst_number=data.gst_number.strip().upper() if data.gst_number else None,
                id_proof_doc_id=data.id_proof_doc_id,
                address_proof_doc_id=data.address_proof_doc_id,
                verification_status="NOT_STARTED",
                is_verified=False,
            )
            self.db.add(profile)
        else:
            if data.business_name is not None:
                profile.business_name = data.business_name.strip() if data.business_name.strip() else None
            if getattr(data, "business_type", None) is not None:
                profile.business_type = data.business_type.strip().upper()
            if data.contact_email is not None:
                profile.contact_email = data.contact_email.strip() if data.contact_email.strip() else None
            if data.contact_phone is not None:
                profile.contact_phone = data.contact_phone.strip() if data.contact_phone.strip() else None
            if data.address_line1 is not None:
                profile.address_line1 = data.address_line1.strip() if data.address_line1.strip() else None
            if data.address_line2 is not None:
                profile.address_line2 = data.address_line2.strip() if data.address_line2.strip() else None
            if data.city is not None:
                profile.city = data.city.strip() if data.city.strip() else None
            if data.state is not None:
                profile.state = data.state.strip() if data.state.strip() else None
            if data.postal_code is not None:
                profile.postal_code = data.postal_code.strip() if data.postal_code.strip() else None
            if data.pan_number is not None:
                profile.pan_number = data.pan_number.strip().upper() if data.pan_number.strip() else None
            if data.gst_number is not None:
                profile.gst_number = data.gst_number.strip().upper() if data.gst_number.strip() else None
            if data.id_proof_doc_id is not None:
                profile.id_proof_doc_id = data.id_proof_doc_id
            if data.address_proof_doc_id is not None:
                profile.address_proof_doc_id = data.address_proof_doc_id

            profile.updated_at = now

        self.db.flush()
        return profile

    def submit_profile_for_verification(
        self,
        user_id: int | None = None,
        owner_id: int | None = None,
    ) -> OwnerProfile:
        """Submit owner profile for administrative review."""
        target_id = user_id if user_id is not None else owner_id
        if target_id is None:
            raise ValueError("user_id or owner_id must be provided")
        profile = self.get_owner_profile(user_id=target_id)
        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Owner profile not found. Please create a profile before submitting.",
            )

        if not profile.address_line1 or not profile.city or not profile.state:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Address information (address_line1, city, state) is mandatory for owner verification.",
            )

        if not profile.id_proof_doc_id and not profile.pan_number:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Identity proof document or PAN number is required for verification.",
            )

        profile.verification_status = "SUBMITTED"
        profile.rejection_reason = None
        profile.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        return profile

    # -------------------------------------------------------------------------
    # 2. Vehicle Registration & Listing Management
    # -------------------------------------------------------------------------

    def list_owner_cars(
        self,
        owner_id: int,
        verification_status: str | None = None,
        is_available: bool | None = None,
    ) -> tuple[list[Car], int]:
        """List all vehicles attached to the specified owner with images loaded."""
        query = (
            select(Car)
            .where(Car.owner_id == owner_id)
            .options(selectinload(Car.images), selectinload(Car.documents))
            .order_by(Car.created_at.desc())
        )
        if verification_status:
            query = query.where(Car.verification_status == verification_status.upper())
        if is_available is not None:
            query = query.where(Car.is_available == is_available)

        items = list(self.db.scalars(query).all())
        return items, len(items)

    def get_owner_car(self, car_id: uuid.UUID, owner_id: int) -> Car:
        """Retrieve vehicle details for the authenticated owner with images and documents loaded."""
        car = self.db.execute(
            select(Car)
            .where(Car.id == car_id)
            .options(
                selectinload(Car.images),
                selectinload(Car.documents),
                selectinload(Car.maintenance_blocks),
            )
        ).scalar_one_or_none()
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Car '{car_id}' not found.",
            )
        if car.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you do not have permission to view this vehicle.",
            )
        return car

    def create_owner_car(self, owner_id: int, data: OwnerCarCreateRequest) -> Car:
        """Register a new vehicle under the authenticated owner.

        Normalizes registration number and enforces uniqueness.
        """
        cleaned_plate = " ".join(data.license_plate.strip().upper().split())
        normalized_plate = "".join(c for c in data.license_plate.upper() if c.isalnum())
        existing_plate = self.db.execute(
            select(Car).where(
                func.replace(func.replace(func.upper(Car.license_plate), "-", ""), " ", "") == normalized_plate
            )
        ).scalar_one_or_none()
        if existing_plate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Vehicle with license plate '{cleaned_plate}' is already registered.",
            )

        cleaned_vin = data.vin.strip().upper() if data.vin else None
        if cleaned_vin:
            existing_vin = self.db.execute(
                select(Car).where(func.upper(Car.vin) == cleaned_vin)
            ).scalar_one_or_none()
            if existing_vin:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Vehicle with VIN '{cleaned_vin}' is already registered.",
                )

        cleaned_color = data.color.strip() if data.color else None
        category = getattr(data, "category", "SEDAN") or "SEDAN"
        odometer_km = getattr(data, "odometer_km", 0) or 0
        service_area = getattr(data, "service_area", None)
        rc_number = getattr(data, "rc_number", None)
        rc_expiry = getattr(data, "rc_expiry", None)
        insurance_policy_number = getattr(data, "insurance_policy_number", None)
        insurance_expiry = getattr(data, "insurance_expiry", None)

        car = Car(
            owner_id=owner_id,
            make=data.make.strip(),
            model=data.model.strip(),
            year=data.year,
            category=category.strip().upper(),
            odometer_km=odometer_km,
            service_area=service_area.strip() if service_area else None,
            license_plate=cleaned_plate,
            vin=cleaned_vin,
            color=cleaned_color,
            seating_capacity=data.seating_capacity,
            fuel_type=data.fuel_type.strip().upper(),
            transmission=data.transmission.strip().upper(),
            location_city=data.location_city.strip(),
            rc_number=rc_number.strip() if rc_number else None,
            rc_expiry=rc_expiry,
            insurance_policy_number=insurance_policy_number.strip() if insurance_policy_number else None,
            insurance_expiry=insurance_expiry,
            is_active=True,
            is_available=True,
            verification_status="DRAFT",
        )
        self.db.add(car)
        self.db.flush()
        return car

    def update_owner_car(self, car_id: uuid.UUID, owner_id: int, data: OwnerCarUpdateRequest) -> Car:
        """Update vehicle listing fields.

        Re-validates uniqueness and triggers re-verification if critical identity fields change.
        """
        car = self.get_owner_car(car_id, owner_id)
        critical_field_modified = False

        # 1. License plate update with uniqueness check
        if data.license_plate is not None:
            cleaned_plate = " ".join(data.license_plate.strip().upper().split())
            if not cleaned_plate:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="License plate cannot be empty.",
                )
            if cleaned_plate != car.license_plate:
                new_normalized = "".join(c for c in cleaned_plate if c.isalnum())
                existing = self.db.execute(
                    select(Car).where(
                        Car.id != car.id,
                        func.replace(func.replace(func.upper(Car.license_plate), "-", ""), " ", "") == new_normalized,
                    )
                ).scalar_one_or_none()
                if existing:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Vehicle with license plate '{cleaned_plate}' is already registered.",
                    )
                car.license_plate = cleaned_plate
                critical_field_modified = True

        # 2. VIN update with uniqueness check
        if data.vin is not None:
            cleaned_vin = data.vin.strip().upper() if data.vin.strip() else None
            if cleaned_vin and cleaned_vin != car.vin:
                existing = self.db.execute(
                    select(Car).where(Car.id != car.id, func.upper(Car.vin) == cleaned_vin)
                ).scalar_one_or_none()
                if existing:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Vehicle with VIN '{cleaned_vin}' is already registered.",
                    )
                car.vin = cleaned_vin
                critical_field_modified = True

        # 3. Active booking check if deactivating listing or toggling unavailable
        cutoff = active_hold_cutoff()
        if data.is_active is False and car.is_active is True:
            active_booking = self.db.execute(
                select(Booking.id)
                .where(
                    Booking.car_id == car.id,
                    non_expired_blocking_booking_clause(cutoff),
                )
                .limit(1)
            ).scalar_one_or_none()
            if active_booking:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot deactivate vehicle while active or in-progress bookings exist.",
                )

        if data.is_available is False and car.is_available is True:
            self._ensure_no_active_bookings_for_unavailability(car)

        today = datetime.now(timezone.utc).date()
        if getattr(data, "rc_expiry", None) is not None and data.rc_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="RC expiry date cannot be in the past.",
            )
        if getattr(data, "insurance_expiry", None) is not None and data.insurance_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Insurance expiry date cannot be in the past.",
            )

        # 4. Apply editable fields
        if data.make is not None:
            car.make = data.make.strip()
        if data.model is not None:
            car.model = data.model.strip()
        if data.year is not None:
            car.year = data.year
        if getattr(data, "category", None) is not None:
            car.category = data.category.strip().upper()
        if getattr(data, "odometer_km", None) is not None:
            car.odometer_km = data.odometer_km
        if getattr(data, "service_area", None) is not None:
            car.service_area = data.service_area.strip() if data.service_area.strip() else None
        if data.color is not None:
            car.color = data.color.strip() if data.color.strip() else None
        if data.seating_capacity is not None:
            car.seating_capacity = data.seating_capacity
        if data.fuel_type is not None:
            car.fuel_type = data.fuel_type.strip().upper()
        if data.transmission is not None:
            car.transmission = data.transmission.strip().upper()
        if data.location_city is not None:
            car.location_city = data.location_city.strip()
        if getattr(data, "rc_number", None) is not None:
            car.rc_number = data.rc_number.strip() if data.rc_number.strip() else None
        if getattr(data, "rc_expiry", None) is not None:
            car.rc_expiry = data.rc_expiry
        if getattr(data, "insurance_policy_number", None) is not None:
            car.insurance_policy_number = data.insurance_policy_number.strip() if data.insurance_policy_number.strip() else None
        if getattr(data, "insurance_expiry", None) is not None:
            car.insurance_expiry = data.insurance_expiry
        if data.is_active is not None:
            car.is_active = data.is_active

        # If critical identity changed, require re-verification
        if critical_field_modified and car.verification_status == "APPROVED":
            car.verification_status = "DRAFT"
            car.is_available = False

        # Enforce approval + owner + compliance rules if attempting to make vehicle available
        if data.is_available is True and not critical_field_modified:
            self._validate_owner_can_activate_car(car, owner_id)
            car.is_available = True
        elif data.is_available is False:
            car.is_available = False

        self.db.add(car)
        self.db.flush()
        return car

    def submit_car_for_verification(self, car_id: uuid.UUID, owner_id: int) -> Car:
        """Submit vehicle for administrative verification after documents are attached."""
        car = self.get_owner_car(car_id, owner_id)

        if not car.make or not car.model or not car.license_plate:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Vehicle make, model, and registration number are required before submission.",
            )

        # Check RC and insurance expiry if provided
        today = datetime.now(timezone.utc).date()
        if car.rc_expiry and car.rc_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot submit vehicle with expired RC certificate.",
            )
        if car.insurance_expiry and car.insurance_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot submit vehicle with expired insurance certificate.",
            )

        car.verification_status = "SUBMITTED"
        car.is_available = False
        car.rejection_reason = None
        car.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        return car

    def _validate_owner_can_activate_car(self, car: Car, owner_id: int) -> None:
        """Enforce owner approval/active state, car approval, and RC/insurance compliance before going online."""
        owner = self.db.get(User, owner_id)
        if not owner or not owner.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Owner account is inactive or suspended and cannot make vehicles available.",
            )

        owner_profile = self.get_owner_profile(user_id=owner_id)
        if owner_profile is not None and (
            not owner_profile.is_verified
            or owner_profile.verification_status != "APPROVED"
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Owner account must be approved and not suspended before making vehicles available.",
            )

        if not car.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot make deactivated vehicle available.",
            )
        if car.suspended_at is not None or car.verification_status == "SUSPENDED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot make suspended vehicle available.",
            )
        if car.verification_status != "APPROVED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot make vehicle available: verification status is '{car.verification_status}' (must be APPROVED).",
            )

        today = datetime.now(timezone.utc).date()
        for doc_type in ("RC", "INSURANCE"):
            ok, doc_reason = evaluate_car_doc_type_compliance(self.db, car, doc_type, today=today)
            if not ok:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Cannot make vehicle available: {doc_reason}",
                )

    def _ensure_no_active_bookings_for_unavailability(self, car: Car) -> None:
        """Prevent marking a vehicle offline while confirmed, in-progress, or active pending holds exist."""
        cutoff = active_hold_cutoff()
        active = self.db.execute(
            select(Booking.id)
            .where(
                Booking.car_id == car.id,
                non_expired_blocking_booking_clause(cutoff),
            )
            .limit(1)
        ).scalar_one_or_none()
        if active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot mark vehicle unavailable while active, confirmed, or in-progress bookings exist.",
            )

    def set_car_availability(
        self,
        car_id: uuid.UUID,
        owner_id: int,
        is_available: bool,
        reason: str | None = None,
    ) -> Car:
        """Toggle vehicle availability for bookings."""
        car = self.get_owner_car(car_id, owner_id)

        if is_available:
            self._validate_owner_can_activate_car(car, owner_id)
            car.is_available = True
        else:
            self._ensure_no_active_bookings_for_unavailability(car)
            car.is_available = False

        car.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        return car

    def delete_owner_car(self, car_id: uuid.UUID, owner_id: int) -> OwnerCarDeleteResponse:
        """Safely delete or deactivate vehicle listing under authenticated owner."""
        car = self.get_owner_car(car_id, owner_id)

        active_booking = self.db.execute(
            select(Booking.id)
            .where(
                Booking.car_id == car.id,
                Booking.status.in_([
                    BookingStatus.CONFIRMED.value,
                    BookingStatus.IN_PROGRESS.value,
                    BookingStatus.PENDING.value,
                    BookingStatus.AWAITING_PAYMENT.value,
                ]),
            )
            .limit(1)
        ).scalar_one_or_none()

        if active_booking:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete or deactivate vehicle with active or pending bookings. Please complete or cancel active bookings first.",
            )

        historical_booking = self.db.execute(
            select(Booking.id).where(Booking.car_id == car.id).limit(1)
        ).scalar_one_or_none()

        if historical_booking:
            car.is_active = False
            car.is_available = False
            self.db.flush()
            return OwnerCarDeleteResponse(
                car_id=car.id,
                status="DEACTIVATED",
                message="Vehicle listing deactivated to preserve historical booking records.",
            )
        else:
            self.db.delete(car)
            self.db.flush()
            return OwnerCarDeleteResponse(
                car_id=car_id,
                status="DELETED",
                message="Vehicle listing deleted successfully.",
            )

    # -------------------------------------------------------------------------
    # 3. Vehicle Document Management
    # -------------------------------------------------------------------------

    def add_car_document(
        self,
        car_id: uuid.UUID,
        owner_id: int,
        data: OwnerCarDocumentCreateRequest,
    ) -> CarDocument:
        """Attach verification document to owner vehicle."""
        car = self.get_owner_car(car_id, owner_id)

        doc_type = data.doc_type.strip().upper()
        allowed_types = {"RC", "INSURANCE", "PUC", "FITNESS", "PERMIT", "OTHER"}
        if doc_type not in allowed_types:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid doc_type '{data.doc_type}'. Allowed: {', '.join(sorted(allowed_types))}",
            )

        if data.expiry_date and data.expiry_date < date.today():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot attach an expired compliance document (expiry date cannot be in the past).",
            )

        doc = CarDocument(
            car_id=car.id,
            doc_type=doc_type,
            document_id=data.document_id,
            document_number=data.document_number.strip() if data.document_number else None,
            expiry_date=data.expiry_date,
            verification_status="PENDING",
        )
        self.db.add(doc)

        # Sync document info to car row
        if doc_type == "RC":
            if data.document_number:
                car.rc_number = data.document_number.strip()
            if data.expiry_date:
                car.rc_expiry = data.expiry_date
        elif doc_type == "INSURANCE":
            if data.document_number:
                car.insurance_policy_number = data.document_number.strip()
            if data.expiry_date:
                car.insurance_expiry = data.expiry_date

        self.db.flush()
        return doc

    def list_car_documents(self, car_id: uuid.UUID, owner_id: int) -> list[CarDocument]:
        """List documents attached to vehicle."""
        self.get_owner_car(car_id, owner_id)
        stmt = select(CarDocument).where(CarDocument.car_id == car_id).order_by(CarDocument.created_at.desc())
        return list(self.db.execute(stmt).scalars().all())

    def delete_car_document(self, car_id: uuid.UUID, doc_id: uuid.UUID, owner_id: int) -> dict[str, Any]:
        """Remove document attachment from vehicle."""
        self.get_owner_car(car_id, owner_id)
        doc = self.db.get(CarDocument, doc_id)
        if not doc or doc.car_id != car_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document '{doc_id}' not found on this vehicle.",
            )
        self.db.delete(doc)
        self.db.flush()
        return {"status": "DELETED", "document_id": str(doc_id)}

    # -------------------------------------------------------------------------
    # 4. Maintenance / Unavailability Scheduling
    # -------------------------------------------------------------------------

    def create_maintenance_block(
        self,
        car_id: uuid.UUID,
        owner_id: int,
        data: CarMaintenanceBlockCreateRequest,
    ) -> CarMaintenanceBlock:
        """Schedule a maintenance or planned downtime period for an owner vehicle."""
        car = self.get_owner_car(car_id, owner_id)

        start = data.start_time if data.start_time.tzinfo else data.start_time.replace(tzinfo=timezone.utc)
        end = data.end_time if data.end_time.tzinfo else data.end_time.replace(tzinfo=timezone.utc)

        if start >= end:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_time must be strictly earlier than end_time.",
            )

        # Check for conflicting non-expired active bookings
        cutoff = active_hold_cutoff()
        conflicting_booking = self.db.execute(
            select(Booking)
            .where(
                Booking.car_id == car.id,
                non_expired_blocking_booking_clause(cutoff),
                Booking.start_time < end,
                Booking.end_time > start,
            )
            .limit(1)
        ).scalar_one_or_none()

        if conflicting_booking:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot schedule maintenance: conflicting booking '{conflicting_booking.id}' exists during interval.",
            )

        block = CarMaintenanceBlock(
            car_id=car.id,
            start_time=start,
            end_time=end,
            reason=data.reason.strip(),
            status="SCHEDULED",
            created_by_user_id=owner_id,
        )
        self.db.add(block)
        self.db.flush()
        return block

    def list_maintenance_blocks(self, car_id: uuid.UUID, owner_id: int) -> list[CarMaintenanceBlock]:
        """List maintenance blocks for an owner vehicle."""
        self.get_owner_car(car_id, owner_id)
        stmt = (
            select(CarMaintenanceBlock)
            .where(CarMaintenanceBlock.car_id == car_id)
            .order_by(CarMaintenanceBlock.start_time.asc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def cancel_maintenance_block(
        self,
        car_id: uuid.UUID,
        block_id: uuid.UUID,
        owner_id: int,
    ) -> CarMaintenanceBlock:
        """Cancel an existing maintenance block."""
        self.get_owner_car(car_id, owner_id)
        block = self.db.get(CarMaintenanceBlock, block_id)
        if not block or block.car_id != car_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Maintenance block '{block_id}' not found on this vehicle.",
            )
        block.status = "CANCELLED"
        block.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        return block

    # -------------------------------------------------------------------------
    # 5. Fleet Reservations, Trips & Earnings
    # -------------------------------------------------------------------------

    def list_owner_bookings(
        self,
        owner_id: int,
        car_id: uuid.UUID | None = None,
        booking_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Booking]:
        """List bookings across owner fleet with optional vehicle or status filter."""
        stmt = (
            select(Booking)
            .where(Booking.owner_of_record_id == owner_id)
            .order_by(Booking.start_time.desc())
        )
        if car_id:
            self.get_owner_car(car_id, owner_id)
            stmt = stmt.where(Booking.car_id == car_id)
        if booking_status:
            stmt = stmt.where(Booking.status == booking_status.upper())

        stmt = stmt.offset(offset).limit(limit)
        return list(self.db.execute(stmt).scalars().all())

    def list_owner_trips(
        self,
        owner_id: int,
        status_filter: str | None = None,
        active_only: bool | None = None,
    ) -> list[dict[str, Any]]:
        """List trips for owner fleet formatted for frontend overview."""
        stmt = (
            select(Booking, Car, User)
            .join(Car, Booking.car_id == Car.id)
            .join(User, Booking.customer_id == User.id)
            .where(Booking.owner_of_record_id == owner_id)
            .order_by(Booking.start_time.desc())
        )
        if active_only is True:
            stmt = stmt.where(Booking.status.in_([BookingStatus.IN_PROGRESS.value, BookingStatus.CONFIRMED.value]))
        elif active_only is False:
            stmt = stmt.where(Booking.status.in_([BookingStatus.COMPLETED.value, BookingStatus.CANCELLED.value]))
        elif status_filter:
            stmt = stmt.where(Booking.status == status_filter.upper())

        rows = self.db.execute(stmt).all()
        booking_ids = [b.id for b, _, _ in rows]
        adj_by_booking: dict[str, Decimal] = {}
        if booking_ids:
            ref_strs = [str(bid) for bid in booking_ids]
            adj_rows = self.db.execute(
                select(SettlementAdjustment)
                .where(
                    SettlementAdjustment.recipient_id == owner_id,
                    SettlementAdjustment.recipient_type == "OWNER",
                    SettlementAdjustment.reference_id.in_(ref_strs),
                )
            ).scalars().all()
            for adj in adj_rows:
                ref_key = adj.reference_id or ""
                if adj.payout_effect == "INCREASE":
                    adj_by_booking[ref_key] = adj_by_booking.get(ref_key, Decimal("0.00")) + adj.amount
                elif adj.payout_effect == "REDUCE":
                    adj_by_booking[ref_key] = adj_by_booking.get(ref_key, Decimal("0.00")) - adj.amount

        trips = []
        for booking, car, customer in rows:
            is_unearned = booking.status in ("CANCELLED", "PENDING", "AWAITING_PAYMENT") or booking.payment_stage == "REFUNDED"
            # Approved BASELINE policy: Owner receives 100% of base_rental_amount plus approved post-trip adjustments
            base_entitlement = Decimal("0.00") if is_unearned else booking.base_rental_amount
            adj_delta = adj_by_booking.get(str(booking.id), Decimal("0.00"))
            owner_earnings = max(Decimal("0.00"), base_entitlement + adj_delta)
            trips.append({
                "booking_id": booking.id,
                "car_id": car.id,
                "car_make_model": f"{car.make} {car.model}",
                "license_plate": car.license_plate,
                "customer_name": f"{customer.first_name} {customer.last_name}".strip(),
                "booking_type": booking.booking_type,
                "status": booking.status,
                "start_time": booking.start_time,
                "end_time": booking.end_time,
                "total_amount": booking.customer_obligation_amount,
                "owner_earnings": owner_earnings,
                "currency": "INR",
            })
        return trips

    def get_car_earnings(self, car_id: uuid.UUID, owner_id: int) -> dict[str, Any]:
        """Compute aggregated earnings and settlement metrics for a vehicle under BASELINE policy."""
        car = self.get_owner_car(car_id, owner_id)

        completed_bookings = list(
            self.db.execute(
                select(Booking)
                .where(
                    Booking.car_id == car.id,
                    Booking.status == BookingStatus.COMPLETED.value,
                    Booking.payment_stage != "REFUNDED",
                )
            ).scalars().all()
        )

        total_gross = sum((b.base_rental_amount for b in completed_bookings), Decimal("0.00"))
        # Approved BASELINE policy: 100% of base rental tariff + post-trip adjustments to owner (0% deduction from rental tariff)
        total_commission = Decimal("0.00")
        adj_total = Decimal("0.00")
        if completed_bookings:
            ref_strs = [str(b.id) for b in completed_bookings]
            adj_rows = self.db.execute(
                select(SettlementAdjustment).where(
                    SettlementAdjustment.recipient_id == owner_id,
                    SettlementAdjustment.recipient_type == "OWNER",
                    SettlementAdjustment.reference_id.in_(ref_strs),
                )
            ).scalars().all()
            for adj in adj_rows:
                if adj.payout_effect == "INCREASE":
                    adj_total += adj.amount
                elif adj.payout_effect == "REDUCE":
                    adj_total -= adj.amount

        total_net = max(Decimal("0.00"), total_gross + adj_total)

        return {
            "car_id": car.id,
            "make": car.make,
            "model": car.model,
            "license_plate": car.license_plate,
            "completed_trips_count": len(completed_bookings),
            "total_gross_earnings": str(total_gross),
            "platform_commission": str(total_commission),
            "total_net_earnings": str(total_net),
            "currency": "INR",
        }

    # -------------------------------------------------------------------------
    # 6. Platform Pricing View (Authoritative Platform-Controlled Rates)
    # -------------------------------------------------------------------------

    def get_car_pricing(self, car_id: uuid.UUID, owner_id: int) -> dict[str, Any]:
        """Fetch authoritative platform-defined pricing applicable to owner's vehicle.

        Owners cannot set rental prices; they view platform-defined rates.
        """
        car = self.get_owner_car(car_id, owner_id)
        pricing_svc = PricingService(self.db)
        config = pricing_svc.get_pricing_configuration(car.id)

        return {
            "car_id": car.id,
            "category": car.category,
            "location_city": car.location_city,
            "base_daily_rate": config.daily_rate,
            "driver_daily_charge": config.driver_daily_rate,
            "platform_fee_percent": config.platform_fee_percentage,
            "security_deposit": config.security_deposit,
            "currency": "INR",
        }
