from decimal import Decimal
from typing import Sequence
import uuid
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem


class SettlementRepository:
    """Repository for managing partner settlements, settlement items, and adjustments."""

    def __init__(self, db: Session):
        self.db = db

    def create_settlement(self, settlement: Settlement) -> Settlement:
        self.db.add(settlement)
        self.db.flush()
        return settlement

    def get_settlement_by_id(self, settlement_id: uuid.UUID, for_update: bool = False) -> Settlement | None:
        stmt = select(Settlement).where(Settlement.id == settlement_id)
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self.db.execute(stmt).scalar_one_or_none()

    def get_settlements_for_recipient(self, recipient_id: int) -> Sequence[Settlement]:
        return self.db.execute(
            select(Settlement)
            .where(Settlement.recipient_id == recipient_id)
            .order_by(Settlement.created_at.desc())
        ).scalars().all()

    def create_settlement_item(self, item: SettlementItem) -> SettlementItem:
        self.db.add(item)
        self.db.flush()
        return item

    def get_items_for_settlement(self, settlement_id: uuid.UUID) -> Sequence[SettlementItem]:
        return self.db.execute(
            select(SettlementItem).where(SettlementItem.settlement_id == settlement_id)
        ).scalars().all()

    def create_adjustment(self, adjustment: SettlementAdjustment) -> SettlementAdjustment:
        self.db.add(adjustment)
        self.db.flush()
        return adjustment

    def get_adjustments_for_settlement(self, settlement_id: uuid.UUID) -> Sequence[SettlementAdjustment]:
        return self.db.execute(
            select(SettlementAdjustment).where(SettlementAdjustment.settlement_id == settlement_id)
        ).scalars().all()

    def get_total_allocated_for_obligation(self, obligation_line_id: uuid.UUID) -> Decimal:
        """
        Calculate total allocated amount across all non-FAILED settlement runs for an obligation line.
        Used to enforce the direction-neutral allocation headroom rule.
        """
        stmt = (
            select(func.coalesce(func.sum(SettlementItem.allocated_amount), Decimal("0.00")))
            .join(Settlement, SettlementItem.settlement_id == Settlement.id)
            .where(
                SettlementItem.obligation_line_id == obligation_line_id,
                Settlement.status != "FAILED"
            )
        )
        total = self.db.execute(stmt).scalar_one()
        return Decimal(total)

    def get_partner_settlement_allocations_by_status(
        self,
        recipient_id: int,
        recipient_type: str,
        statuses: list[str]
    ) -> Decimal:
        """
        Calculate cumulative allocated amount across settlement runs matching the specified statuses.
        Used to determine settled_amount (SETTLED) and pending_settlement_amount (DRAFT, PROCESSING, PENDING_RECOVERY).
        """
        stmt = (
            select(func.coalesce(func.sum(SettlementItem.allocated_amount), Decimal("0.00")))
            .join(Settlement, SettlementItem.settlement_id == Settlement.id)
            .where(
                Settlement.recipient_id == recipient_id,
                Settlement.recipient_type == recipient_type,
                Settlement.status.in_(statuses)
            )
        )
        total = self.db.execute(stmt).scalar_one()
        return Decimal(total)

    def list_partner_settlements(
        self,
        recipient_id: int,
        recipient_type: str,
        limit: int = 50,
        offset: int = 0
    ) -> Sequence[Settlement]:
        """Fetch settlement runs belonging to a specific partner, ordered newest first."""
        stmt = (
            select(Settlement)
            .where(
                Settlement.recipient_id == recipient_id,
                Settlement.recipient_type == recipient_type
            )
            .order_by(Settlement.created_at.desc(), Settlement.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return self.db.execute(stmt).scalars().all()

    def get_partner_settlement_detail(
        self,
        settlement_id: uuid.UUID,
        recipient_id: int,
        recipient_type: str
    ) -> Settlement | None:
        """Fetch a settlement run ensuring strict recipient ownership."""
        stmt = (
            select(Settlement)
            .where(
                Settlement.id == settlement_id,
                Settlement.recipient_id == recipient_id,
                Settlement.recipient_type == recipient_type
            )
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def list_all_settlements(
        self,
        limit: int = 50,
        offset: int = 0
    ) -> Sequence[Settlement]:
        """Fetch all settlement runs for admin inspection, ordered newest first."""
        stmt = (
            select(Settlement)
            .order_by(Settlement.created_at.desc(), Settlement.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return self.db.execute(stmt).scalars().all()


