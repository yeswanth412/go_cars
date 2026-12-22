from contextlib import contextmanager
from datetime import date, datetime, timezone
import os
from typing import Any, Iterator
import uuid

from fastapi import HTTPException, status
import sqlalchemy as sa
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.models.car import Car, CarDocument
from app.models.driver import DriverProfile
from app.models.owner import OwnerProfile
from app.models.user import User
from app.models.verification import CustomerVerification
from app.schemas.owner import AdminOwnerReviewItem
from app.schemas.verification import (
    AdminCarReviewItem,
    CustomerVerificationResponse,
    CustomerVerificationSubmitRequest,
    OnboardingStatusResponse,
)


class VerificationService:
    """
    Authoritative domain service managing cross-role verification workflows:
    - Customer driving eligibility for SELF_DRIVE rentals (persisted in PostgreSQL customer_verifications)
    - Vehicle attachment verification and availability approval for car owners
    - Comprehensive post-login onboarding status calculation
    - Administrative approval/rejection queues with row-level locking
    """

    _enforce_self_drive: bool = True  # Can be toggled for strict policy verification

    def __init__(self, db: Session | None = None):
        self.db = db

    @contextmanager
    def _session_scope(
        self,
        db: Session | None = None,
        hint_obj: Any = None,
        commit_if_owned: bool = False,
    ) -> Iterator[Session]:
        """Resolve an active SQLAlchemy session or manage a short-lived fallback session."""
        resolved = db or self.db
        if resolved is None and hint_obj is not None:
            try:
                resolved = sa.inspect(hint_obj).session
            except Exception:
                resolved = None
        if resolved is not None:
            yield resolved
            return

        owned = SessionLocal()
        try:
            yield owned
            if commit_if_owned:
                owned.commit()
        except Exception:
            owned.rollback()
            raise
        finally:
            owned.close()

    @staticmethod
    def _to_customer_response(row: CustomerVerification) -> CustomerVerificationResponse:
        status_val = row.status
        if row.license_expiry_date < date.today() and status_val == "APPROVED":
            status_val = "EXPIRED"
        is_eligible = status_val == "APPROVED"
        return CustomerVerificationResponse(
            user_id=row.user_id,
            legal_name=row.legal_name,
            identity_doc_type=row.identity_doc_type,
            license_number=row.license_number,
            license_expiry_date=row.license_expiry_date,
            status=status_val,
            is_eligible=is_eligible,
            rejection_reason=row.rejection_reason,
            document_id=row.document_id,
            submitted_at=row.submitted_at,
            reviewed_at=row.reviewed_at,
            reviewed_by=row.reviewed_by,
        )

    # -------------------------------------------------------------------------
    # 1. Authoritative Onboarding State Engine
    # -------------------------------------------------------------------------

    def get_onboarding_status(self, user: User, db: Session) -> OnboardingStatusResponse:
        """
        Dynamically calculate authoritative onboarding, verification, and role capabilities.
        Determines the safe post-login destination without guessing or frontend inference.
        """
        role = user.role.upper()
        if role == "CAR_OWNER":
            role = "OWNER"

        if role == "ADMIN":
            return OnboardingStatusResponse(
                role="ADMIN",
                verification_status="APPROVED",
                is_verified=True,
                is_eligible=True,
                recommended_destination="/admin/drivers",
                details={"scope": "Full platform administration and verification queues"},
            )

        if role == "DRIVER":
            profile = db.execute(
                select(DriverProfile).where(DriverProfile.user_id == user.id)
            ).scalar_one_or_none()

            if not profile:
                return OnboardingStatusResponse(
                    role="DRIVER",
                    verification_status="NOT_STARTED",
                    is_verified=False,
                    is_eligible=False,
                    recommended_destination="/driver/profile",
                    details={"message": "Driver profile not yet created. Submit license credentials to apply."},
                )

            is_expired = profile.license_expiry_date < date.today()
            if is_expired:
                v_status = "EXPIRED"
                is_eligible = False
                rec_dest = "/driver/profile"
                msg = "Driving license has expired. Please update license credentials."
            elif profile.is_verified:
                v_status = "APPROVED"
                is_eligible = profile.is_available
                rec_dest = "/driver/profile"
                msg = "Verified driver partner. Eligible to accept bookings and operate trips."
            elif not profile.is_available:
                v_status = "REJECTED"
                is_eligible = False
                rec_dest = "/driver/profile"
                msg = "Driver verification application was rejected by administrator."
            else:
                v_status = "SUBMITTED"
                is_eligible = False
                rec_dest = "/driver/profile"
                msg = "Driver credentials submitted for administrative review."

            return OnboardingStatusResponse(
                role="DRIVER",
                verification_status=v_status,
                is_verified=profile.is_verified and not is_expired,
                is_eligible=is_eligible,
                recommended_destination=rec_dest,
                submitted_at=profile.created_at,
                reviewed_at=profile.updated_at if (profile.is_verified or not profile.is_available) else None,
                details={
                    "license_number": profile.license_number,
                    "license_expiry_date": profile.license_expiry_date.isoformat(),
                    "experience_years": profile.experience_years,
                    "is_available": profile.is_available,
                    "message": msg,
                },
            )

        if role == "OWNER":
            profile = db.execute(
                select(OwnerProfile).where(OwnerProfile.user_id == user.id)
            ).scalar_one_or_none()

            cars = list(db.scalars(select(Car).where(Car.owner_id == user.id)).all())
            total_cars = len(cars)
            approved_cars = sum(1 for c in cars if c.is_active and c.is_available and c.verification_status == "APPROVED")
            pending_cars = sum(1 for c in cars if c.is_active and (not c.is_available or c.verification_status in ["SUBMITTED", "UNDER_REVIEW"]))
            rejected_cars = sum(1 for c in cars if not c.is_active or c.verification_status == "REJECTED")

            profile_status = profile.verification_status if profile else "NOT_STARTED"

            if profile_status == "SUSPENDED":
                return OnboardingStatusResponse(
                    role="OWNER",
                    verification_status="SUSPENDED",
                    is_verified=False,
                    is_eligible=False,
                    recommended_destination="/owner/cars",
                    rejection_reason=profile.suspension_reason if profile else None,
                    details={"total_cars": total_cars, "profile_status": profile_status, "message": "Owner account suspended by administrator."},
                )

            if profile_status == "REJECTED":
                return OnboardingStatusResponse(
                    role="OWNER",
                    verification_status="REJECTED",
                    is_verified=False,
                    is_eligible=False,
                    recommended_destination="/owner/cars",
                    rejection_reason=profile.rejection_reason if profile else None,
                    details={"total_cars": total_cars, "profile_status": profile_status, "message": "Owner profile verification rejected."},
                )

            if approved_cars > 0:
                v_status = "APPROVED"
                is_verified = True
                is_eligible = True
                msg = f"Owner verified with {approved_cars} approved vehicle(s) ready for booking."
            elif pending_cars > 0 or profile_status in ["SUBMITTED", "UNDER_REVIEW"]:
                v_status = "SUBMITTED"
                is_verified = False
                is_eligible = False
                msg = f"Owner onboarding/vehicle listing pending administrative review."
            elif total_cars == 0:
                v_status = "APPROVED" if profile_status == "APPROVED" else "NOT_STARTED"
                is_verified = (profile_status == "APPROVED")
                is_eligible = False
                msg = "No vehicles attached. Register a vehicle to begin onboarding."
            else:
                v_status = "REJECTED"
                is_verified = False
                is_eligible = False
                msg = "All attached vehicle listings are currently deactivated or rejected."

            return OnboardingStatusResponse(
                role="OWNER",
                verification_status=v_status,
                is_verified=is_verified,
                is_eligible=is_eligible,
                recommended_destination="/owner/cars",
                details={
                    "total_cars": total_cars,
                    "approved_cars": approved_cars,
                    "pending_cars": pending_cars,
                    "rejected_cars": rejected_cars,
                    "profile_status": profile_status,
                    "message": msg,
                },
            )

        # Default role: CUSTOMER
        cust_verif = self.get_customer_verification(user.id, db=db)
        if not cust_verif:
            return OnboardingStatusResponse(
                role="CUSTOMER",
                verification_status="NOT_STARTED",
                is_verified=False,
                is_eligible=False,  # Unverified for SELF_DRIVE; chauffeur/driver bookings remain eligible
                recommended_destination="/cars",
                details={
                    "self_drive_eligible": False,
                    "driver_assisted_eligible": True,
                    "message": "Account active. Identity & driving license required before SELF_DRIVE bookings.",
                },
            )

        is_self_drive = cust_verif.is_eligible
        rec_dest = "/cars" if is_self_drive else "/customer/verification"
        return OnboardingStatusResponse(
            role="CUSTOMER",
            verification_status=cust_verif.status,
            is_verified=cust_verif.status == "APPROVED",
            is_eligible=is_self_drive,
            recommended_destination=rec_dest,
            rejection_reason=cust_verif.rejection_reason,
            submitted_at=cust_verif.submitted_at,
            reviewed_at=cust_verif.reviewed_at,
            details={
                "self_drive_eligible": is_self_drive,
                "driver_assisted_eligible": True,
                "identity_doc_type": cust_verif.identity_doc_type,
                "license_expiry_date": cust_verif.license_expiry_date.isoformat(),
            },
        )

    # -------------------------------------------------------------------------
    # 2. Customer Driving & Identity Verification (PostgreSQL Authoritative)
    # -------------------------------------------------------------------------

    def get_customer_verification(
        self,
        user_id: int,
        db: Session | None = None,
    ) -> CustomerVerificationResponse | None:
        """Fetch customer verification submission from PostgreSQL if present."""
        with self._session_scope(db=db) as session:
            row = session.execute(
                select(CustomerVerification).where(CustomerVerification.user_id == user_id)
            ).scalar_one_or_none()
            if not row:
                return None
            return self._to_customer_response(row)

    def submit_customer_verification(
        self,
        customer_user: User,
        req: CustomerVerificationSubmitRequest,
        db: Session | None = None,
    ) -> CustomerVerificationResponse:
        """
        Submit customer identity and driving license evidence for administrative review.
        Uses row-level locking on upsert to prevent concurrent corruption.
        """
        if req.license_expiry_date < date.today():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot submit an expired driving license.",
            )

        now = datetime.now(timezone.utc)
        with self._session_scope(db=db, hint_obj=customer_user, commit_if_owned=True) as session:
            row = session.execute(
                select(CustomerVerification)
                .where(CustomerVerification.user_id == customer_user.id)
                .with_for_update()
            ).scalar_one_or_none()

            if row:
                row.legal_name = req.legal_name.strip()
                row.identity_doc_type = req.identity_doc_type
                row.license_number = req.license_number.strip().upper()
                row.license_expiry_date = req.license_expiry_date
                row.status = "SUBMITTED"
                row.rejection_reason = None
                row.document_id = req.document_id
                row.submitted_at = now
                row.reviewed_at = None
                row.reviewed_by = None
                row.version += 1
                row.updated_at = now
            else:
                row = CustomerVerification(
                    id=uuid.uuid4(),
                    user_id=customer_user.id,
                    legal_name=req.legal_name.strip(),
                    identity_doc_type=req.identity_doc_type,
                    license_number=req.license_number.strip().upper(),
                    license_expiry_date=req.license_expiry_date,
                    status="SUBMITTED",
                    rejection_reason=None,
                    document_id=req.document_id,
                    submitted_at=now,
                    reviewed_at=None,
                    reviewed_by=None,
                    version=1,
                )
                session.add(row)

            session.flush()
            return self._to_customer_response(row)

    def is_customer_self_drive_eligible(
        self,
        customer_id: int,
        strict: bool | None = None,
        db: Session | None = None,
    ) -> tuple[bool, str | None]:
        """
        Check if customer is authorized to book and operate a SELF_DRIVE trip.
        """
        verif = self.get_customer_verification(customer_id, db=db)
        if not verif:
            if strict is True or os.environ.get("ENFORCE_CUSTOMER_VERIFICATION", "").lower() in ("true", "1"):
                return False, "Customer identity and driving license verification not submitted."
            return True, None
        if verif.status == "SUBMITTED":
            return False, "Customer driving verification application is currently pending administrative review."
        if verif.status == "REJECTED":
            reason = verif.rejection_reason or "Verification application was rejected."
            return False, f"Driving license verification rejected: {reason}"
        if verif.status == "EXPIRED" or verif.license_expiry_date < date.today():
            return False, "Submitted driving license has expired."
        if verif.status == "APPROVED":
            return True, None
        return False, f"Verification status '{verif.status}' not approved."

    def list_pending_customers(self, db: Session | None = None) -> list[CustomerVerificationResponse]:
        """List customer driving verification submissions awaiting admin decision."""
        with self._session_scope(db=db) as session:
            rows = session.execute(
                select(CustomerVerification)
                .where(CustomerVerification.status == "SUBMITTED")
                .order_by(CustomerVerification.submitted_at.asc())
            ).scalars().all()
            return [self._to_customer_response(row) for row in rows]

    def approve_customer_verification(
        self,
        customer_user_id: int,
        admin_user_id: int,
        db: Session | None = None,
    ) -> CustomerVerificationResponse:
        """Approve customer driving license verification under row-level lock."""
        if customer_user_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot approve their own verification application.",
            )

        with self._session_scope(db=db, commit_if_owned=True) as session:
            row = session.execute(
                select(CustomerVerification)
                .where(CustomerVerification.user_id == customer_user_id)
                .with_for_update()
            ).scalar_one_or_none()
            if not row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Customer verification application for user '{customer_user_id}' not found.",
                )

            if row.license_expiry_date < date.today():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot approve verification with an expired driving license.",
                )

            now = datetime.now(timezone.utc)
            reviewer_id = admin_user_id if session.get(User, admin_user_id) is not None else None
            row.status = "APPROVED"
            row.rejection_reason = None
            row.reviewed_at = now
            row.reviewed_by = reviewer_id
            row.version += 1
            row.updated_at = now
            session.add(row)
            session.flush()
            return self._to_customer_response(row)

    def reject_customer_verification(
        self,
        customer_user_id: int,
        reason: str | None,
        admin_user_id: int,
        db: Session | None = None,
    ) -> CustomerVerificationResponse:
        """Reject customer driving verification with documented domain reason under row-level lock."""
        if customer_user_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot reject their own verification application.",
            )

        with self._session_scope(db=db, commit_if_owned=True) as session:
            row = session.execute(
                select(CustomerVerification)
                .where(CustomerVerification.user_id == customer_user_id)
                .with_for_update()
            ).scalar_one_or_none()
            if not row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Customer verification application for user '{customer_user_id}' not found.",
                )

            now = datetime.now(timezone.utc)
            reviewer_id = admin_user_id if session.get(User, admin_user_id) is not None else None
            row.status = "REJECTED"
            row.rejection_reason = reason.strip() if reason and reason.strip() else "Document credentials did not meet criteria."
            row.reviewed_at = now
            row.reviewed_by = reviewer_id
            row.version += 1
            row.updated_at = now
            session.add(row)
            session.flush()
            return self._to_customer_response(row)

    # -------------------------------------------------------------------------
    # 3. Vehicle Attachment & Car Approval Management
    # -------------------------------------------------------------------------

    def _car_to_review_item(self, car: Car, owner: User | None) -> AdminCarReviewItem:
        return AdminCarReviewItem(
            car_id=car.id,
            owner_id=car.owner_id,
            owner_name=f"{owner.first_name} {owner.last_name}".strip() if owner else "Owner",
            owner_email=owner.email if owner else "",
            owner_phone=owner.phone if owner else "",
            make=car.make,
            model=car.model,
            year=car.year,
            license_plate=car.license_plate,
            vin=car.vin,
            color=car.color,
            category=car.category,
            odometer_km=car.odometer_km,
            service_area=car.service_area,
            seating_capacity=car.seating_capacity,
            fuel_type=car.fuel_type,
            transmission=car.transmission,
            location_city=car.location_city,
            is_active=car.is_active,
            is_available=car.is_available,
            verification_status=car.verification_status,
            rejection_reason=car.rejection_reason,
            suspension_reason=car.suspension_reason,
            rc_number=car.rc_number,
            insurance_policy_number=car.insurance_policy_number,
            insurance_expiry=car.insurance_expiry,
            created_at=car.created_at,
        )

    def list_pending_cars(self, db: Session) -> list[AdminCarReviewItem]:
        """
        List all owner cars awaiting platform verification (is_active=True, is_available=False or SUBMITTED/UNDER_REVIEW).
        """
        stmt = (
            select(Car, User)
            .join(User, Car.owner_id == User.id)
            .where(
                Car.is_active.is_(True),
                or_(
                    Car.is_available.is_(False),
                    Car.verification_status.in_(["SUBMITTED", "UNDER_REVIEW"]),
                ),
            )
            .order_by(Car.created_at.asc())
        )
        rows = db.execute(stmt).all()

        results = []
        for car, owner in rows:
            results.append(self._car_to_review_item(car, owner))
        return results

    def approve_car(self, car_id: uuid.UUID, admin_user_id: int, db: Session) -> AdminCarReviewItem:
        """
        Approve vehicle attachment and activate public listing availability.
        Admin cannot approve their own car.
        """
        car = db.get(Car, car_id)
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle '{car_id}' not found.",
            )

        if car.owner_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot approve their own vehicles.",
            )

        today = datetime.now(timezone.utc).date()
        owner = db.get(User, car.owner_id)
        if not owner or not owner.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot approve vehicle for an inactive or suspended owner account.",
            )
        if car.rc_expiry and car.rc_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot approve vehicle with an expired RC certificate.",
            )
        if car.insurance_expiry and car.insurance_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot approve vehicle with an expired insurance policy.",
            )
        for doc_type in ("RC", "INSURANCE"):
            latest_doc = db.execute(
                select(CarDocument)
                .where(CarDocument.car_id == car.id, CarDocument.doc_type == doc_type)
                .order_by(CarDocument.created_at.desc(), CarDocument.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if latest_doc is not None:
                if latest_doc.verification_status == "REJECTED":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Cannot approve vehicle with a rejected {doc_type} document.",
                    )
                if latest_doc.expiry_date and latest_doc.expiry_date < today:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Cannot approve vehicle with an expired {doc_type} document.",
                    )

        if car.is_active and car.is_available and car.verification_status == "APPROVED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Vehicle listing is already approved and active.",
            )

        now = datetime.now(timezone.utc)
        car.is_active = True
        car.is_available = True
        car.verification_status = "APPROVED"
        car.verified_at = now
        car.verified_by_user_id = admin_user_id
        car.rejection_reason = None
        car.suspended_at = None
        car.suspension_reason = None
        db.add(car)
        db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(db).safe_dispatch(
            user_id=car.owner_id,
            event_type=NotificationEventType.VEHICLE_VERIFICATION_DECISION,
            context={
                "vehicle_label": f"{car.year} {car.make} {car.model} ({car.license_plate})",
                "decision": "APPROVED",
                "notes": "Your vehicle is now active and discoverable by customers.",
            },
            idempotency_key=f"vehicle_verify:{car.id}:APPROVED",
        )

        owner = db.get(User, car.owner_id)
        return self._car_to_review_item(car, owner)

    def reject_car(
        self,
        car_id: uuid.UUID,
        reason: str | None,
        admin_user_id: int,
        db: Session,
    ) -> AdminCarReviewItem:
        """
        Reject vehicle attachment application and deactivate listing.
        Admin cannot reject their own car.
        """
        car = db.get(Car, car_id)
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle '{car_id}' not found.",
            )

        if car.owner_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot reject their own vehicles.",
            )

        now = datetime.now(timezone.utc)
        car.is_active = False
        car.is_available = False
        car.verification_status = "REJECTED"
        car.rejection_reason = reason.strip() if reason and reason.strip() else "Vehicle did not meet listing standards."
        car.verified_at = now
        car.verified_by_user_id = admin_user_id
        db.add(car)
        db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(db).safe_dispatch(
            user_id=car.owner_id,
            event_type=NotificationEventType.VEHICLE_VERIFICATION_DECISION,
            context={
                "vehicle_label": f"{car.year} {car.make} {car.model} ({car.license_plate})",
                "decision": "REJECTED",
                "notes": car.rejection_reason or "",
            },
            idempotency_key=f"vehicle_verify:{car.id}:REJECTED:{int(now.timestamp())}",
        )

        owner = db.get(User, car.owner_id)
        return self._car_to_review_item(car, owner)

    def suspend_car(
        self,
        car_id: uuid.UUID,
        reason: str | None,
        admin_user_id: int,
        db: Session,
    ) -> AdminCarReviewItem:
        """Suspend an approved or active vehicle from bookings."""
        car = db.get(Car, car_id)
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle '{car_id}' not found.",
            )

        now = datetime.now(timezone.utc)
        car.verification_status = "SUSPENDED"
        car.is_available = False
        car.suspended_at = now
        car.suspension_reason = reason.strip() if reason and reason.strip() else "Vehicle suspended by administrator."
        db.add(car)
        db.flush()

        owner = db.get(User, car.owner_id)
        return self._car_to_review_item(car, owner)

    def reactivate_car(
        self,
        car_id: uuid.UUID,
        admin_user_id: int,
        db: Session,
    ) -> AdminCarReviewItem:
        """Reactivate a suspended vehicle after administrative review."""
        car = db.get(Car, car_id)
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Vehicle '{car_id}' not found.",
            )

        today = datetime.now(timezone.utc).date()
        owner = db.get(User, car.owner_id)
        if not owner or not owner.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot reactivate vehicle for an inactive or suspended owner account.",
            )
        if car.rc_expiry and car.rc_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot reactivate vehicle with an expired RC certificate.",
            )
        if car.insurance_expiry and car.insurance_expiry < today:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot reactivate vehicle with an expired insurance policy.",
            )

        now = datetime.now(timezone.utc)
        car.verification_status = "APPROVED"
        car.is_active = True
        car.is_available = True
        car.suspended_at = None
        car.suspension_reason = None
        car.verified_at = now
        car.verified_by_user_id = admin_user_id
        db.add(car)
        db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(db).safe_dispatch(
            user_id=car.owner_id,
            event_type=NotificationEventType.VEHICLE_VERIFICATION_DECISION,
            context={
                "vehicle_label": f"{car.year} {car.make} {car.model} ({car.license_plate})",
                "decision": "REACTIVATED",
                "notes": "Your vehicle has been reactivated and restored to public catalog.",
            },
            idempotency_key=f"vehicle_verify:{car.id}:REACTIVATED:{int(now.timestamp())}",
        )

        owner = db.get(User, car.owner_id)
        return self._car_to_review_item(car, owner)

    def verify_car_document(
        self,
        car_id: uuid.UUID,
        doc_id: uuid.UUID,
        is_approved: bool,
        reason: str | None,
        admin_user_id: int,
        db: Session,
    ) -> CarDocument:
        """Review and approve or reject a vehicle compliance document."""
        stmt = select(CarDocument).where(
            CarDocument.id == doc_id,
            CarDocument.car_id == car_id,
        )
        doc = db.execute(stmt).scalar_one_or_none()
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document '{doc_id}' for vehicle '{car_id}' not found.",
            )

        now = datetime.now(timezone.utc)
        if is_approved:
            today = now.date()
            if doc.expiry_date and doc.expiry_date < today:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot approve an expired compliance document.",
                )
            doc.verification_status = "APPROVED"
            doc.rejection_reason = None
        else:
            doc.verification_status = "REJECTED"
            doc.rejection_reason = reason.strip() if reason and reason.strip() else "Document rejected by administrator."

        doc.verified_at = now
        doc.verified_by_user_id = admin_user_id
        db.add(doc)
        db.flush()
        return doc

    # -------------------------------------------------------------------------
    # 4. Owner Onboarding & Profile Verification Management
    # -------------------------------------------------------------------------

    def list_pending_owners(self, db: Session) -> list[AdminOwnerReviewItem]:
        """List all owner profiles awaiting administrative verification."""
        stmt = (
            select(OwnerProfile, User)
            .join(User, OwnerProfile.user_id == User.id)
            .where(OwnerProfile.verification_status.in_(["SUBMITTED", "UNDER_REVIEW"]))
            .order_by(OwnerProfile.updated_at.asc(), OwnerProfile.created_at.asc())
        )
        rows = db.execute(stmt).all()
        results = []
        for profile, user in rows:
            car_count = db.scalar(
                select(func.count(Car.id)).where(Car.owner_id == user.id)
            ) or 0
            results.append(
                AdminOwnerReviewItem(
                    owner_id=user.id,
                    name=f"{user.first_name} {user.last_name}".strip(),
                    email=user.email,
                    phone=user.phone or "",
                    profile_id=profile.id,
                    business_name=profile.business_name,
                    business_type=profile.business_type,
                    city=profile.city,
                    state=profile.state,
                    pan_number=profile.pan_number,
                    gst_number=profile.gst_number,
                    verification_status=profile.verification_status,
                    is_verified=profile.is_verified,
                    is_active=user.is_active,
                    id_proof_doc_id=profile.id_proof_doc_id,
                    address_proof_doc_id=profile.address_proof_doc_id,
                    total_cars=car_count,
                    submitted_at=profile.updated_at,
                    rejection_reason=profile.rejection_reason,
                )
            )
        return results

    def approve_owner(self, owner_id: int, admin_user_id: int, db: Session) -> OwnerProfile:
        """Approve an owner onboarding profile."""
        if owner_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot approve their own owner profile.",
            )
        profile = db.execute(
            select(OwnerProfile).where(OwnerProfile.user_id == owner_id)
        ).scalar_one_or_none()
        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Owner profile for user '{owner_id}' not found.",
            )

        now = datetime.now(timezone.utc)
        profile.verification_status = "APPROVED"
        profile.is_verified = True
        profile.rejection_reason = None
        profile.verified_at = now
        profile.verified_by_user_id = admin_user_id
        db.add(profile)
        db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(db).safe_dispatch(
            user_id=owner_id,
            event_type=NotificationEventType.OWNER_VERIFICATION_DECISION,
            context={
                "decision": profile.verification_status,
                "notes": profile.rejection_reason or "Your owner account is verified.",
            },
            idempotency_key=f"owner_verify:{owner_id}:{profile.verification_status}:{int(now.timestamp())}",
        )
        return profile

    def reject_owner(self, owner_id: int, reason: str | None, admin_user_id: int, db: Session) -> OwnerProfile:
        """Reject an owner onboarding profile."""
        if owner_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot reject their own owner profile.",
            )
        profile = db.execute(
            select(OwnerProfile).where(OwnerProfile.user_id == owner_id)
        ).scalar_one_or_none()
        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Owner profile for user '{owner_id}' not found.",
            )

        now = datetime.now(timezone.utc)
        profile.verification_status = "REJECTED"
        profile.is_verified = False
        profile.rejection_reason = reason.strip() if reason and reason.strip() else "Owner profile does not meet platform criteria."
        profile.verified_at = now
        profile.verified_by_user_id = admin_user_id
        db.add(profile)
        db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(db).safe_dispatch(
            user_id=owner_id,
            event_type=NotificationEventType.OWNER_VERIFICATION_DECISION,
            context={
                "decision": profile.verification_status,
                "notes": profile.rejection_reason or "Your owner account is verified.",
            },
            idempotency_key=f"owner_verify:{owner_id}:{profile.verification_status}:{int(now.timestamp())}",
        )
        return profile

    def suspend_owner(self, owner_id: int, reason: str | None, admin_user_id: int, db: Session) -> User:
        """Suspend owner account and all associated vehicles."""
        if owner_id == admin_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot suspend their own account.",
            )
        user = db.get(User, owner_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User '{owner_id}' not found.",
            )

        now = datetime.now(timezone.utc)
        suspension_note = reason.strip() if reason and reason.strip() else "Account suspended by administrator."
        user.is_active = False

        profile = db.execute(
            select(OwnerProfile).where(OwnerProfile.user_id == owner_id)
        ).scalar_one_or_none()
        if profile:
            profile.verification_status = "SUSPENDED"
            profile.is_verified = False
            profile.suspension_reason = suspension_note
            profile.suspended_at = now
            db.add(profile)

        # Suspend all owner cars
        cars = list(db.scalars(select(Car).where(Car.owner_id == owner_id)).all())
        for car in cars:
            car.is_available = False
            car.verification_status = "SUSPENDED"
            car.suspension_reason = f"Owner suspended: {suspension_note}"
            car.suspended_at = now
            db.add(car)

        db.add(user)
        db.flush()
        return user

    def reactivate_owner(self, owner_id: int, admin_user_id: int, db: Session) -> User:
        """Reactivate a suspended owner account."""
        user = db.get(User, owner_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User '{owner_id}' not found.",
            )

        user.is_active = True
        profile = db.execute(
            select(OwnerProfile).where(OwnerProfile.user_id == owner_id)
        ).scalar_one_or_none()
        if profile and profile.verification_status == "SUSPENDED":
            profile.verification_status = "APPROVED"
            profile.is_verified = True
            profile.suspension_reason = None
            profile.suspended_at = None
            db.add(profile)

        db.add(user)
        db.flush()
        return user
