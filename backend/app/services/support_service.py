from datetime import datetime, timezone
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.booking import Booking
from app.models.support import SupportMessage, SupportTicket
from app.models.user import User
from app.schemas.customer import (
    AdminSupportTicketUpdateRequest,
    SupportMessageCreateRequest,
    SupportMessageResponse,
    SupportTicketCreateRequest,
    SupportTicketResponse,
)


class SupportService:
    """Service managing customer support requests, message threads, and administrative triage."""

    def __init__(self, db: Session):
        self.db = db

    def create_ticket(
        self,
        user_id: int,
        data: SupportTicketCreateRequest,
        is_admin: bool = False,
    ) -> SupportTicket:
        """Create a support request, enforcing booking ownership if linked to a booking."""
        if data.booking_id is not None:
            booking = self.db.execute(
                select(Booking).where(Booking.id == data.booking_id)
            ).scalar_one_or_none()
            if not booking:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Linked booking '{data.booking_id}' not found.",
                )
            if not is_admin and booking.customer_id != user_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access forbidden: you can only link support tickets to your own bookings.",
                )

        ticket = SupportTicket(
            id=uuid.uuid4(),
            user_id=user_id,
            booking_id=data.booking_id,
            subject=data.subject.strip(),
            description=data.description.strip(),
            category=data.category.strip().upper() if data.category else "GENERAL",
            status="OPEN",
            priority=data.priority.strip().upper() if data.priority else "NORMAL",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.db.add(ticket)
        self.db.flush()
        return ticket

    def list_user_tickets(
        self,
        user_id: int,
        limit: int = 20,
        offset: int = 0,
        status_filter: str | None = None,
    ) -> tuple[list[SupportTicket], int]:
        """List tickets belonging strictly to the authenticated customer."""
        query = select(SupportTicket).where(SupportTicket.user_id == user_id)
        if status_filter:
            query = query.where(func.upper(SupportTicket.status) == status_filter.strip().upper())

        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        items = list(
            self.db.scalars(
                query.options(selectinload(SupportTicket.messages).selectinload(SupportMessage.sender))
                .order_by(SupportTicket.created_at.desc(), SupportTicket.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, total

    def get_ticket(
        self,
        ticket_id: uuid.UUID,
        user_id: int,
        is_admin: bool = False,
    ) -> SupportTicket:
        """Retrieve a specific ticket, enforcing customer data isolation."""
        ticket = self.db.execute(
            select(SupportTicket)
            .where(SupportTicket.id == ticket_id)
            .options(selectinload(SupportTicket.messages).selectinload(SupportMessage.sender))
        ).scalar_one_or_none()

        if not ticket:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Support ticket '{ticket_id}' not found.",
            )

        if not is_admin and ticket.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you do not have permission to view this support ticket.",
            )

        return ticket

    def add_message(
        self,
        ticket_id: uuid.UUID,
        sender: User,
        data: SupportMessageCreateRequest,
    ) -> SupportMessage:
        """Add a reply or follow-up message to a support ticket."""
        is_admin = getattr(sender, "current_role", sender.role) == "ADMIN"
        ticket = self.get_ticket(ticket_id=ticket_id, user_id=sender.id, is_admin=is_admin)

        if ticket.status == "CLOSED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot add messages to a closed support ticket.",
            )

        msg = SupportMessage(
            id=uuid.uuid4(),
            ticket_id=ticket.id,
            sender_user_id=sender.id,
            message=data.message.strip(),
            created_at=datetime.now(timezone.utc),
        )

        if is_admin and ticket.status == "OPEN":
            ticket.status = "IN_PROGRESS"

        ticket.updated_at = datetime.now(timezone.utc)
        self.db.add(msg)
        self.db.add(ticket)
        self.db.flush()

        # Notify customer when an admin replies to their support ticket
        if is_admin and ticket.user_id != sender.id:
            from app.services.notification_service import NotificationService
            from app.models.enums import NotificationEventType
            sender_name = f"{sender.first_name} {sender.last_name}".strip() or "GoCars Support"
            NotificationService(self.db).safe_dispatch(
                user_id=ticket.user_id,
                event_type=NotificationEventType.SUPPORT_TICKET_REPLY,
                context={
                    "ticket_subject": ticket.subject,
                    "sender_name": sender_name,
                    "reply_preview": msg.message[:140],
                },
                idempotency_key=f"support_reply:{msg.id}",
            )
        return msg

    def admin_list_tickets(
        self,
        limit: int = 20,
        offset: int = 0,
        status_filter: str | None = None,
        category_filter: str | None = None,
    ) -> tuple[list[SupportTicket], int]:
        """Administrative triage listing across all customer support tickets."""
        query = select(SupportTicket)
        if status_filter:
            query = query.where(func.upper(SupportTicket.status) == status_filter.strip().upper())
        if category_filter:
            query = query.where(func.upper(SupportTicket.category) == category_filter.strip().upper())

        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        items = list(
            self.db.scalars(
                query.options(selectinload(SupportTicket.messages).selectinload(SupportMessage.sender))
                .order_by(SupportTicket.created_at.desc(), SupportTicket.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, total

    def admin_update_ticket(
        self,
        ticket_id: uuid.UUID,
        admin_user_id: int,
        data: AdminSupportTicketUpdateRequest,
    ) -> SupportTicket:
        """Update ticket triage status, priority, or administrative internal notes."""
        ticket = self.db.execute(
            select(SupportTicket)
            .where(SupportTicket.id == ticket_id)
            .options(selectinload(SupportTicket.messages).selectinload(SupportMessage.sender))
            .with_for_update()
        ).scalar_one_or_none()

        if not ticket:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Support ticket '{ticket_id}' not found.",
            )

        if data.status is not None:
            new_status = data.status.strip().upper()
            if new_status in ("RESOLVED", "CLOSED"):
                ticket.resolved_at = datetime.now(timezone.utc)
                ticket.resolved_by_user_id = admin_user_id
            ticket.status = new_status

        if data.priority is not None:
            ticket.priority = data.priority.strip().upper()

        if data.admin_notes is not None:
            ticket.admin_notes = data.admin_notes.strip()

        ticket.updated_at = datetime.now(timezone.utc)
        self.db.add(ticket)
        self.db.flush()
        return ticket

    @staticmethod
    def format_ticket_response(ticket: SupportTicket) -> SupportTicketResponse:
        """Serialize a SupportTicket into a customer-safe DTO."""
        messages_dto: list[SupportMessageResponse] = []
        for m in getattr(ticket, "messages", []):
            sender_name = f"{m.sender.first_name} {m.sender.last_name}" if m.sender else f"User #{m.sender_user_id}"
            sender_role = m.sender.role if m.sender else "USER"
            messages_dto.append(
                SupportMessageResponse(
                    id=m.id,
                    ticket_id=m.ticket_id,
                    sender_user_id=m.sender_user_id,
                    sender_name=sender_name,
                    sender_role=sender_role,
                    message=m.message,
                    created_at=m.created_at,
                )
            )

        return SupportTicketResponse(
            id=ticket.id,
            user_id=ticket.user_id,
            booking_id=ticket.booking_id,
            subject=ticket.subject,
            description=ticket.description,
            category=ticket.category,
            status=ticket.status,
            priority=ticket.priority,
            admin_notes=ticket.admin_notes,
            resolved_at=ticket.resolved_at,
            resolved_by_user_id=ticket.resolved_by_user_id,
            created_at=ticket.created_at,
            updated_at=ticket.updated_at,
            messages=messages_dto,
        )
