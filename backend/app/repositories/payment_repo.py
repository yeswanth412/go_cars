from decimal import Decimal
from typing import Sequence
import uuid
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.payment import Payment, Refund, RefundAllocation


class PaymentRepository:
    """Repository for Payments, Refunds, and multi-payment Refund Allocations."""

    def __init__(self, db: Session):
        self.db = db

    # -------------------------------------------------------------------------
    # Payments
    # -------------------------------------------------------------------------
    def create_payment(self, payment: Payment) -> Payment:
        self.db.add(payment)
        self.db.flush()
        return payment

    def get_payment_by_id(self, payment_id: uuid.UUID, for_update: bool = False) -> Payment | None:
        stmt = select(Payment).where(Payment.id == payment_id)
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self.db.execute(stmt).scalar_one_or_none()

    def get_payment_by_idempotency_key(self, key: str) -> Payment | None:
        return self.db.execute(
            select(Payment).where(Payment.idempotency_key == key)
        ).scalar_one_or_none()

    def get_payments_for_booking(self, booking_id: uuid.UUID) -> Sequence[Payment]:
        return self.db.execute(
            select(Payment)
            .where(Payment.booking_id == booking_id)
            .order_by(Payment.created_at)
        ).scalars().all()

    def get_payment_by_gateway_payment_id(self, gateway_payment_id: str) -> Payment | None:
        return self.db.execute(
            select(Payment).where(Payment.gateway_payment_id == gateway_payment_id)
        ).scalar_one_or_none()

    def get_payment_by_gateway_order_id(self, gateway_order_id: str) -> Payment | None:
        return self.db.execute(
            select(Payment).where(Payment.gateway_order_id == gateway_order_id)
        ).scalar_one_or_none()

    def get_successful_payments_for_booking(self, booking_id: uuid.UUID) -> Sequence[Payment]:
        return self.db.execute(
            select(Payment)
            .where(Payment.booking_id == booking_id, Payment.status == "SUCCESSFUL")
            .order_by(Payment.created_at)
        ).scalars().all()

    # -------------------------------------------------------------------------
    # Refunds & Allocations
    # -------------------------------------------------------------------------
    def create_refund(self, refund: Refund) -> Refund:
        self.db.add(refund)
        self.db.flush()
        return refund

    def get_refund_by_id(self, refund_id: uuid.UUID) -> Refund | None:
        return self.db.execute(
            select(Refund).where(Refund.id == refund_id)
        ).scalar_one_or_none()

    def get_refund_by_idempotency_key(self, key: str) -> Refund | None:
        return self.db.execute(
            select(Refund).where(Refund.idempotency_key == key)
        ).scalar_one_or_none()

    def get_refunds_for_booking(self, booking_id: uuid.UUID) -> Sequence[Refund]:
        return self.db.execute(
            select(Refund)
            .where(Refund.booking_id == booking_id)
            .order_by(Refund.created_at)
        ).scalars().all()

    def create_refund_allocation(self, allocation: RefundAllocation) -> RefundAllocation:
        self.db.add(allocation)
        self.db.flush()
        return allocation

    def get_total_refunded_for_payment(self, payment_id: uuid.UUID) -> Decimal:
        """Calculate the sum of all allocated refund amounts against a specific payment."""
        stmt = select(
            func.coalesce(func.sum(RefundAllocation.allocated_amount), Decimal("0.00"))
        ).join(Refund, Refund.id == RefundAllocation.refund_id).where(
            RefundAllocation.payment_id == payment_id,
            Refund.status.in_(["PROCESSED", "PENDING"])
        )
        total = self.db.execute(stmt).scalar_one()
        return Decimal(total)
