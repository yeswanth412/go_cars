from datetime import datetime, timezone
from decimal import Decimal
import uuid
from sqlalchemy.orm import Session

from app.core.exceptions import InvalidSettlementStateError, SettlementAllocationError, SettlementError
from app.models.enums import RecipientType, SettlementItemType, SettlementStatus
from app.models.ledger import FinancialTransactionLine
from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem
from app.repositories.ledger_repo import LedgerRepository
from app.repositories.settlement_repo import SettlementRepository
from app.schemas.financial import SettlementAdjustmentCreate, SettlementItemCreate


class SettlementService:
    """
    Service managing partner settlements, direction-neutral obligation allocations, and adjustments.
    
    Adheres strictly to Stage 3.1D-B v1.0.8:
    - Direction-neutral headroom rule for credit- and debit-based obligations.
    - COMMISSION_DEDUCTION reduces partner payable obligations (LIABILITY_OWNER_PAYABLE / LIABILITY_DRIVER_PAYABLE).
    """

    def __init__(self, db: Session):
        self.db = db
        self.repo = SettlementRepository(db)
        self.ledger_repo = LedgerRepository(db)

    def create_settlement_run(
        self,
        recipient_id: int,
        recipient_type: RecipientType,
        period_start: datetime,
        period_end: datetime,
        currency: str = "INR"
    ) -> Settlement:
        """Initialize a new DRAFT partner settlement run."""
        settlement = Settlement(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            period_start=period_start,
            period_end=period_end,
            gross_amount=Decimal("0.00"),
            deductions_amount=Decimal("0.00"),
            net_amount=Decimal("0.00"),
            currency=currency,
            status=SettlementStatus.DRAFT.value
        )
        return self.repo.create_settlement(settlement)

    def allocate_obligation_item(
        self,
        settlement_id: uuid.UUID,
        item_data: SettlementItemCreate
    ) -> SettlementItem:
        """
        Allocate an obligation ledger line to a settlement run under the direction-neutral headroom rule.
        """
        settlement = self.repo.get_settlement_by_id(settlement_id, for_update=True)
        if not settlement:
            raise SettlementError(f"Settlement run '{settlement_id}' not found.")

        if settlement.status != SettlementStatus.DRAFT.value:
            raise InvalidSettlementStateError(
                f"Cannot allocate items to settlement in '{settlement.status}' status (must be DRAFT)."
            )

        # 1. Fetch obligation line
        line = self.db.get(FinancialTransactionLine, item_data.obligation_line_id)
        if not line:
            raise SettlementError(f"Obligation ledger line '{item_data.obligation_line_id}' not found.")

        # 2. Determine settleable obligation amount direction-neutrally
        if line.account_code in ("LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE"):
            settleable_cap = line.credit
        elif line.account_code == "ASSET_AR_DRIVER":
            settleable_cap = line.debit
        else:
            raise SettlementAllocationError(
                f"Account '{line.account_code}' is not an approved partner settlement obligation account."
            )

        # 3. Enforce Direction-Neutral Headroom Rule
        already_allocated = self.repo.get_total_allocated_for_obligation(line.id)
        if already_allocated + item_data.allocated_amount > settleable_cap:
            raise SettlementAllocationError(
                f"Allocation of {item_data.allocated_amount} exceeds available obligation headroom. "
                f"Cap: {settleable_cap}, Already Allocated: {already_allocated}."
            )

        # 4. Create settlement item
        item = SettlementItem(
            settlement_id=settlement.id,
            obligation_line_id=line.id,
            booking_id=item_data.booking_id,
            item_type=item_data.item_type.value,
            allocated_amount=item_data.allocated_amount
        )
        self.repo.create_settlement_item(item)

        # 5. Update settlement gross / deductions / net totals
        if item_data.item_type == SettlementItemType.TRIP_EARNING:
            settlement.gross_amount += item_data.allocated_amount
        elif item_data.item_type in (
            SettlementItemType.OFFLINE_COLLECTION_OFFSET,
            SettlementItemType.COMMISSION_DEDUCTION
        ):
            settlement.deductions_amount += item_data.allocated_amount

        self._recalculate_net(settlement)
        self.db.flush()
        return item

    def add_adjustment(
        self,
        adjustment_data: SettlementAdjustmentCreate
    ) -> SettlementAdjustment:
        """Add a manual or dispute adjustment to a settlement run."""
        adj = SettlementAdjustment(
            recipient_id=adjustment_data.recipient_id,
            recipient_type=adjustment_data.recipient_type.value,
            adjustment_type=adjustment_data.adjustment_type.value,
            amount=adjustment_data.amount,
            payout_effect=adjustment_data.payout_effect.value,
            reason=adjustment_data.reason,
            reference_id=adjustment_data.reference_id,
            settlement_id=adjustment_data.settlement_id,
            financial_transaction_id=adjustment_data.financial_transaction_id
        )
        self.repo.create_adjustment(adj)

        if adjustment_data.settlement_id:
            settlement = self.repo.get_settlement_by_id(adjustment_data.settlement_id, for_update=True)
            if settlement:
                self._recalculate_net(settlement)

        self.db.flush()
        return adj

    def transition_status(
        self,
        settlement_id: uuid.UUID,
        new_status: SettlementStatus,
        payout_reference: str | None = None
    ) -> Settlement:
        """Transition settlement lifecycle state (DRAFT -> PROCESSING -> SETTLED)."""
        settlement = self.repo.get_settlement_by_id(settlement_id, for_update=True)
        if not settlement:
            raise SettlementError(f"Settlement '{settlement_id}' not found.")

        # Valid transitions
        valid_transitions = {
            SettlementStatus.DRAFT.value: [SettlementStatus.PROCESSING.value, SettlementStatus.FAILED.value],
            SettlementStatus.PROCESSING.value: [
                SettlementStatus.SETTLED.value,
                SettlementStatus.FAILED.value,
                SettlementStatus.PENDING_RECOVERY.value
            ],
            SettlementStatus.PENDING_RECOVERY.value: [SettlementStatus.SETTLED.value],
        }

        allowed = valid_transitions.get(settlement.status, [])
        if new_status.value not in allowed:
            raise InvalidSettlementStateError(
                f"Cannot transition settlement from '{settlement.status}' to '{new_status.value}'."
            )

        settlement.status = new_status.value
        if payout_reference:
            settlement.payout_reference = payout_reference

        self.db.flush()
        return settlement

    def _recalculate_net(self, settlement: Settlement) -> None:
        """Recalculate net payout amount from gross, deductions, and adjustments."""
        net = settlement.gross_amount - settlement.deductions_amount
        adjustments = self.repo.get_adjustments_for_settlement(settlement.id)
        for adj in adjustments:
            if adj.payout_effect == "INCREASE":
                net += adj.amount
            elif adj.payout_effect == "REDUCE":
                net -= adj.amount

        settlement.net_amount = max(Decimal("0.00"), net)
