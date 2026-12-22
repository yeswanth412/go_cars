import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.booking import Booking


class BookingRepository:
    """Repository for managing Booking state and operational financial projections."""

    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, booking_id: uuid.UUID, for_update: bool = False) -> Booking | None:
        """Fetch a booking by UUID, optionally with row-level locking."""
        stmt = select(Booking).where(Booking.id == booking_id)
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self.db.execute(stmt).scalar_one_or_none()

    def save(self, booking: Booking) -> Booking:
        """Persist booking updates."""
        self.db.add(booking)
        self.db.flush()
        return booking

    def cancel_booking(self, booking_id: uuid.UUID, reason: str | None = None) -> Booking:
        """Cancel a booking under row-level lock, persisting cancellation timestamp and closing open offers."""
        from datetime import datetime, timezone
        from sqlalchemy import update
        from app.models.booking import BookingStatusHistory
        from app.models.dispatch import DispatchOffer
        booking = self.get_by_id(booking_id, for_update=True)
        if not booking:
            raise ValueError(f"Booking '{booking_id}' not found.")
        from_status = booking.status
        booking.status = "CANCELLED"
        booking.cancellation_reason = reason
        booking.cancelled_at = datetime.now(timezone.utc)
        history = BookingStatusHistory(
            id=uuid.uuid4(),
            booking_id=booking.id,
            from_status=from_status,
            to_status="CANCELLED",
            changed_by_user_id=None,
            reason=reason or "Booking cancelled",
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(history)
        self.db.execute(
            update(DispatchOffer)
            .where(DispatchOffer.booking_id == booking.id, DispatchOffer.status == "OFFERED")
            .values(status="CANCELLED")
        )
        return self.save(booking)

