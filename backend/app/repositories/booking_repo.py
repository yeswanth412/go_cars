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
            stmt = stmt.with_for_update()
        return self.db.execute(stmt).scalar_one_or_none()

    def save(self, booking: Booking) -> Booking:
        """Persist booking updates."""
        self.db.add(booking)
        self.db.flush()
        return booking
