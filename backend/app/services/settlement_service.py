from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import (
    IdempotencyConflictError,
    InvalidSettlementStateError,
    SettlementAllocationError,
    SettlementError,
)
from app.models.booking import Booking
from app.models.enums import (
    AdjustmentType,
    FinancialTransactionType,
    PartyType,
    PayoutEffect,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem
from app.repositories.ledger_repo import LedgerRepository
from app.repositories.settlement_repo import SettlementRepository
from app.schemas.financial import (
    AdminSettlementDetailResponse,
    AdminSettlementSummaryResponse,
    BookingSettlementBreakdown,
    DriverBookingEarningsItem,
    DriverEarningsSummaryResponse,
    FinancialTransactionCreate,
    LedgerLineCreate,
    OwnerBookingEarningsItem,
    OwnerEarningsSummaryResponse,
    PartnerDriverBalanceResponse,
    PartnerOwnerBalanceResponse,
    PartnerSettlementAdjustmentResponse,
    PartnerSettlementDetailResponse,
    PartnerSettlementItemResponse,
    PartnerSettlementSummaryResponse,
    SettlementAdjustmentCreate,
    SettlementItemCreate,
    UnsettledBookingItem,
)
from app.services.financial_calculator import FinancialCalculator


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
        Concurrency safety: Locks both target Settlement and target FinancialTransactionLine before headroom check.
        """
        settlement = self.repo.get_settlement_by_id(settlement_id, for_update=True)
        if not settlement:
            raise SettlementError(f"Settlement run '{settlement_id}' not found.")

        if settlement.status != SettlementStatus.DRAFT.value:
            raise InvalidSettlementStateError(
                f"Cannot allocate items to settlement in '{settlement.status}' status (must be DRAFT)."
            )

        # 1. Fetch and lock target FinancialTransactionLine using SELECT ... FOR UPDATE
        stmt = (
            select(FinancialTransactionLine)
            .where(FinancialTransactionLine.id == item_data.obligation_line_id)
            .with_for_update()
        )
        line = self.db.execute(stmt).scalar_one_or_none()
        if not line:
            raise SettlementError(f"Obligation ledger line '{item_data.obligation_line_id}' not found.")

        # 2. Determine settleable obligation amount direction-neutrally & validate approved account
        if line.account_code in ("LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE"):
            settleable_cap = line.credit
        elif line.account_code == "ASSET_AR_DRIVER":
            settleable_cap = line.debit
        else:
            raise SettlementAllocationError(
                f"Account '{line.account_code}' is not an approved partner settlement obligation account."
            )

        # 3. Verify obligation line belongs to the settlement recipient
        if line.party_id != settlement.recipient_id or line.party_type != settlement.recipient_type:
            raise SettlementAllocationError(
                f"Obligation line '{line.id}' belongs to party '{line.party_id}' ({line.party_type}), "
                f"not settlement recipient '{settlement.recipient_id}' ({settlement.recipient_type})."
            )

        # 4. Verify supplied booking_id matches obligation parent transaction's booking_id
        tx = self.db.get(FinancialTransaction, line.transaction_id)
        tx_booking_id = tx.booking_id if tx else None
        if tx_booking_id != item_data.booking_id:
            raise SettlementAllocationError(
                f"Supplied booking_id '{item_data.booking_id}' does not match obligation "
                f"parent transaction booking_id '{tx_booking_id}'."
            )

        # 4b. Verify currency is INR
        if tx and tx.currency != "INR":
            raise SettlementAllocationError(
                f"Obligation transaction currency '{tx.currency}' must be INR."
            )
        if settlement.currency != "INR":
            raise SettlementAllocationError(
                f"Settlement currency '{settlement.currency}' must be INR."
            )

        # 5. Enforce Direction-Neutral Headroom Rule (evaluated after acquiring row lock on line)
        already_allocated = self.repo.get_total_allocated_for_obligation(line.id)
        if already_allocated + item_data.allocated_amount > settleable_cap:
            raise SettlementAllocationError(
                f"Allocation of {item_data.allocated_amount} exceeds available obligation headroom. "
                f"Cap: {settleable_cap}, Already Allocated: {already_allocated}."
            )

        # 6. Create settlement item
        item = SettlementItem(
            settlement_id=settlement.id,
            obligation_line_id=line.id,
            booking_id=item_data.booking_id,
            item_type=item_data.item_type.value,
            allocated_amount=item_data.allocated_amount
        )
        self.repo.create_settlement_item(item)

        # 7. Update settlement gross / deductions / net totals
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
        """
        Add a manual or dispute adjustment to a settlement run.
        Requires target settlement to be in DRAFT status and validates financial_transaction_id linkage.
        """
        settlement: Settlement | None = None
        if adjustment_data.settlement_id:
            settlement = self.repo.get_settlement_by_id(adjustment_data.settlement_id, for_update=True)
            if not settlement:
                raise SettlementError(f"Settlement run '{adjustment_data.settlement_id}' not found.")
            if settlement.status != SettlementStatus.DRAFT.value:
                raise InvalidSettlementStateError(
                    f"Cannot add adjustment to settlement in '{settlement.status}' status (must be DRAFT)."
                )
            if (
                adjustment_data.recipient_id != settlement.recipient_id
                or adjustment_data.recipient_type.value != settlement.recipient_type
            ):
                raise SettlementError(
                    f"Adjustment recipient '{adjustment_data.recipient_id}' ({adjustment_data.recipient_type.value}) "
                    f"does not match settlement recipient '{settlement.recipient_id}' ({settlement.recipient_type})."
                )

        if adjustment_data.financial_transaction_id:
            tx = self.ledger_repo.get_transaction(adjustment_data.financial_transaction_id)
            if not tx:
                raise SettlementError(
                    f"Financial transaction '{adjustment_data.financial_transaction_id}' not found."
                )
            recipient_lines = [
                line for line in tx.lines
                if line.party_id == adjustment_data.recipient_id
            ]
            if not recipient_lines:
                raise SettlementError(
                    f"Financial transaction '{adjustment_data.financial_transaction_id}' has no lines "
                    f"associated with recipient '{adjustment_data.recipient_id}'."
                )
            settlement_currency = settlement.currency if settlement else "INR"
            if tx.currency != settlement_currency:
                raise SettlementError(
                    f"Financial transaction currency '{tx.currency}' does not match settlement currency '{settlement_currency}'."
                )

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

        if new_status == SettlementStatus.SETTLED:
            if not payout_reference or not payout_reference.strip():
                raise InvalidSettlementStateError("payout_reference is mandatory when transitioning to SETTLED status.")

        settlement.status = new_status.value
        if payout_reference:
            settlement.payout_reference = payout_reference.strip()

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

    def get_partner_balance(
        self,
        recipient_id: int,
        recipient_type: RecipientType
    ) -> PartnerOwnerBalanceResponse | PartnerDriverBalanceResponse:
        """
        Query partner financial balance following strict balance semantics:
        - ledger_partner_payable: GL normal balance for partner payable
        - settled_amount: sum of allocated obligation amounts in SETTLED runs
        - pending_settlement_amount: sum of allocated obligation amounts in DRAFT, PROCESSING, PENDING_RECOVERY runs
        - outstanding_partner_payable = ledger_partner_payable - settled_amount
        - available_settlement_headroom = max(0, ledger_partner_payable - settled_amount - pending_settlement_amount)
        """
        if recipient_type == RecipientType.OWNER:
            payable_code = "LIABILITY_OWNER_PAYABLE"
            receivable_code = "ASSET_AR_OWNER"
        else:
            payable_code = "LIABILITY_DRIVER_PAYABLE"
            receivable_code = "ASSET_AR_DRIVER"

        ledger_partner_payable = self.ledger_repo.get_account_balance(payable_code, party_id=recipient_id)
        partner_receivable = self.ledger_repo.get_account_balance(receivable_code, party_id=recipient_id)

        settled_amount = self.repo.get_partner_settlement_allocations_by_status(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            statuses=[SettlementStatus.SETTLED.value]
        )
        pending_settlement_amount = self.repo.get_partner_settlement_allocations_by_status(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            statuses=[
                SettlementStatus.DRAFT.value,
                SettlementStatus.PROCESSING.value,
                SettlementStatus.PENDING_RECOVERY.value
            ]
        )

        outstanding_partner_payable = ledger_partner_payable - settled_amount
        available_settlement_headroom = max(
            Decimal("0.00"),
            ledger_partner_payable - settled_amount - pending_settlement_amount
        )

        if recipient_type == RecipientType.OWNER:
            return PartnerOwnerBalanceResponse(
                recipient_id=recipient_id,
                recipient_type=RecipientType.OWNER,
                ledger_partner_payable=ledger_partner_payable,
                outstanding_partner_payable=outstanding_partner_payable,
                settled_amount=settled_amount,
                pending_settlement_amount=pending_settlement_amount,
                available_settlement_headroom=available_settlement_headroom,
                owner_receivable=partner_receivable,
                currency="INR"
            )
        else:
            return PartnerDriverBalanceResponse(
                recipient_id=recipient_id,
                recipient_type=RecipientType.DRIVER,
                ledger_partner_payable=ledger_partner_payable,
                outstanding_partner_payable=outstanding_partner_payable,
                settled_amount=settled_amount,
                pending_settlement_amount=pending_settlement_amount,
                available_settlement_headroom=available_settlement_headroom,
                driver_receivable=partner_receivable,
                currency="INR"
            )

    def list_partner_settlements(
        self,
        recipient_id: int,
        recipient_type: RecipientType,
        limit: int = 50,
        offset: int = 0
    ) -> list[PartnerSettlementSummaryResponse]:
        """Fetch partner-safe summary list of settlements for the authenticated partner."""
        settlements = self.repo.list_partner_settlements(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            limit=limit,
            offset=offset
        )
        return [
            PartnerSettlementSummaryResponse(
                id=s.id,
                period_start=s.period_start,
                period_end=s.period_end,
                gross_amount=s.gross_amount,
                deductions_amount=s.deductions_amount,
                net_amount=s.net_amount,
                currency=s.currency,
                status=SettlementStatus(s.status),
                payout_reference=s.payout_reference,
                created_at=s.created_at
            )
            for s in settlements
        ]

    def get_partner_settlement_detail(
        self,
        settlement_id: uuid.UUID,
        recipient_id: int,
        recipient_type: RecipientType
    ) -> PartnerSettlementDetailResponse | None:
        """Fetch partner-safe detail view of a specific settlement including items and adjustments."""
        settlement = self.repo.get_partner_settlement_detail(
            settlement_id=settlement_id,
            recipient_id=recipient_id,
            recipient_type=recipient_type.value
        )
        if not settlement:
            return None

        items = self.repo.get_items_for_settlement(settlement.id)
        adjustments = self.repo.get_adjustments_for_settlement(settlement.id)

        item_responses = [
            PartnerSettlementItemResponse(
                id=item.id,
                booking_id=item.booking_id,
                item_type=SettlementItemType(item.item_type),
                allocated_amount=item.allocated_amount,
                created_at=item.created_at
            )
            for item in items
        ]
        adjustment_responses = [
            PartnerSettlementAdjustmentResponse(
                id=adj.id,
                adjustment_type=AdjustmentType(adj.adjustment_type),
                amount=adj.amount,
                payout_effect=PayoutEffect(adj.payout_effect),
                reason=adj.reason,
                created_at=adj.created_at
            )
            for adj in adjustments
        ]

        return PartnerSettlementDetailResponse(
            id=settlement.id,
            period_start=settlement.period_start,
            period_end=settlement.period_end,
            gross_amount=settlement.gross_amount,
            deductions_amount=settlement.deductions_amount,
            net_amount=settlement.net_amount,
            currency=settlement.currency,
            status=SettlementStatus(settlement.status),
            payout_reference=settlement.payout_reference,
            created_at=settlement.created_at,
            items=item_responses,
            adjustments=adjustment_responses
        )

    def list_admin_settlements(
        self,
        limit: int = 50,
        offset: int = 0
    ) -> list[AdminSettlementSummaryResponse]:
        """Fetch paginated settlement runs for administrative inspection."""
        settlements = self.repo.list_all_settlements(limit=limit, offset=offset)
        return [
            AdminSettlementSummaryResponse(
                id=s.id,
                recipient_id=s.recipient_id,
                recipient_type=RecipientType(s.recipient_type),
                period_start=s.period_start,
                period_end=s.period_end,
                gross_amount=s.gross_amount,
                deductions_amount=s.deductions_amount,
                net_amount=s.net_amount,
                currency=s.currency,
                status=SettlementStatus(s.status),
                payout_reference=s.payout_reference,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
            for s in settlements
        ]

    def get_admin_settlement_detail(
        self,
        settlement_id: uuid.UUID
    ) -> AdminSettlementDetailResponse | None:
        """Fetch admin detail view of a specific settlement including items, adjustments, and recipient identity."""
        settlement = self.repo.get_settlement_by_id(settlement_id)
        if not settlement:
            return None

        items = self.repo.get_items_for_settlement(settlement.id)
        adjustments = self.repo.get_adjustments_for_settlement(settlement.id)

        item_responses = [
            PartnerSettlementItemResponse(
                id=item.id,
                booking_id=item.booking_id,
                item_type=SettlementItemType(item.item_type),
                allocated_amount=item.allocated_amount,
                created_at=item.created_at,
            )
            for item in items
        ]
        adjustment_responses = [
            PartnerSettlementAdjustmentResponse(
                id=adj.id,
                adjustment_type=AdjustmentType(adj.adjustment_type),
                amount=adj.amount,
                payout_effect=PayoutEffect(adj.payout_effect),
                reason=adj.reason,
                created_at=adj.created_at,
            )
            for adj in adjustments
        ]

        return AdminSettlementDetailResponse(
            id=settlement.id,
            recipient_id=settlement.recipient_id,
            recipient_type=RecipientType(settlement.recipient_type),
            period_start=settlement.period_start,
            period_end=settlement.period_end,
            gross_amount=settlement.gross_amount,
            deductions_amount=settlement.deductions_amount,
            net_amount=settlement.net_amount,
            currency=settlement.currency,
            status=SettlementStatus(settlement.status),
            payout_reference=settlement.payout_reference,
            created_at=settlement.created_at,
            updated_at=settlement.updated_at,
            items=item_responses,
            adjustments=adjustment_responses,
        )

    def reconcile_partner_balance(
        self,
        recipient_id: int,
        recipient_type: RecipientType
    ) -> dict[str, Any]:
        """
        Perform a rigorous, data-based reconciliation of partner balances against the General Ledger.
        Proves:
        1. Raw GL credit-side balance matches sum of obligation line amounts.
        2. Allocations grouped by status (SETTLED, PENDING [DRAFT, PROCESSING, PENDING_RECOVERY], FAILED).
        3. FAILED allocations do NOT consume headroom and are excluded from pending/settled.
        4. Line-by-line unallocated headroom matches available_settlement_headroom.
        5. Balance API response values match GL and allocation populations exactly.
        """
        payable_code = "LIABILITY_OWNER_PAYABLE" if recipient_type == RecipientType.OWNER else "LIABILITY_DRIVER_PAYABLE"
        receivable_code = "ASSET_AR_OWNER" if recipient_type == RecipientType.OWNER else "ASSET_AR_DRIVER"

        # 1. Authoritative GL balance from ledger repo
        ledger_payable = self.ledger_repo.get_account_balance(payable_code, party_id=recipient_id)
        ledger_receivable = self.ledger_repo.get_account_balance(receivable_code, party_id=recipient_id)

        # 2. Eligible obligation lines in the ledger
        lines = self.db.execute(
            select(FinancialTransactionLine)
            .where(
                FinancialTransactionLine.party_id == recipient_id,
                FinancialTransactionLine.account_code == payable_code
            )
        ).scalars().all()
        direct_payable_sum = sum(((line.credit - line.debit) for line in lines), Decimal("0.00"))

        # 3. Allocations by settlement status
        settled_allocations = self.repo.get_partner_settlement_allocations_by_status(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            statuses=[SettlementStatus.SETTLED.value]
        )
        pending_allocations = self.repo.get_partner_settlement_allocations_by_status(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            statuses=[
                SettlementStatus.DRAFT.value,
                SettlementStatus.PROCESSING.value,
                SettlementStatus.PENDING_RECOVERY.value
            ]
        )
        failed_allocations = self.repo.get_partner_settlement_allocations_by_status(
            recipient_id=recipient_id,
            recipient_type=recipient_type.value,
            statuses=[SettlementStatus.FAILED.value]
        )

        # 4. Line-by-line headroom evaluation
        total_line_headroom = Decimal("0.00")
        for line in lines:
            line_cap = line.credit
            active_allocated = self.repo.get_total_allocated_for_obligation(line.id)
            line_headroom = max(Decimal("0.00"), line_cap - active_allocated)
            total_line_headroom += line_headroom

        # 5. Derived values from balance service
        balance_resp = self.get_partner_balance(recipient_id=recipient_id, recipient_type=recipient_type)

        # Reconciliation assertion flags
        is_gl_consistent = (ledger_payable == direct_payable_sum)
        is_settled_consistent = (balance_resp.settled_amount == settled_allocations)
        is_pending_consistent = (balance_resp.pending_settlement_amount == pending_allocations)
        is_headroom_consistent = (
            balance_resp.available_settlement_headroom == total_line_headroom
            and balance_resp.available_settlement_headroom == max(Decimal("0.00"), ledger_payable - settled_allocations - pending_allocations)
        )
        is_outstanding_consistent = (
            balance_resp.outstanding_partner_payable == (ledger_payable - settled_allocations)
        )

        return {
            "recipient_id": recipient_id,
            "recipient_type": recipient_type.value,
            "payable_account": payable_code,
            "receivable_account": receivable_code,
            "ledger_partner_payable": ledger_payable,
            "direct_obligation_line_sum": direct_payable_sum,
            "settled_amount": settled_allocations,
            "pending_settlement_amount": pending_allocations,
            "failed_settlement_allocations": failed_allocations,
            "total_line_headroom": total_line_headroom,
            "available_settlement_headroom": balance_resp.available_settlement_headroom,
            "outstanding_partner_payable": balance_resp.outstanding_partner_payable,
            "ledger_receivable": ledger_receivable,
            "is_reconciled": (
                is_gl_consistent
                and is_settled_consistent
                and is_pending_consistent
                and is_headroom_consistent
                and is_outstanding_consistent
            ),
            "checks": {
                "gl_matches_lines": is_gl_consistent,
                "settled_matches_allocations": is_settled_consistent,
                "pending_matches_allocations": is_pending_consistent,
                "headroom_matches_unallocated_lines": is_headroom_consistent,
                "outstanding_matches_gl_minus_settled": is_outstanding_consistent,
            }
        }

    def validate_settlement_invariants(
        self,
        settlement_id: uuid.UUID
    ) -> dict[str, Any]:
        """
        Verify settlement totals, item types, adjustments, and lifecycle constraints against DB records.
        """
        settlement = self.repo.get_settlement_by_id(settlement_id)
        if not settlement:
            raise SettlementError(f"Settlement '{settlement_id}' not found.")

        items = self.repo.get_items_for_settlement(settlement.id)
        adjustments = self.repo.get_adjustments_for_settlement(settlement.id)

        # 1. Gross check: TRIP_EARNING only
        expected_gross = sum(
            (item.allocated_amount for item in items if item.item_type == SettlementItemType.TRIP_EARNING.value),
            Decimal("0.00")
        )

        # 2. Deductions check: OFFLINE_COLLECTION_OFFSET and COMMISSION_DEDUCTION
        expected_deductions = sum(
            (item.allocated_amount for item in items if item.item_type in (
                SettlementItemType.OFFLINE_COLLECTION_OFFSET.value,
                SettlementItemType.COMMISSION_DEDUCTION.value
            )),
            Decimal("0.00")
        )

        # 3. Adjustments net impact
        net = expected_gross - expected_deductions
        for adj in adjustments:
            if adj.payout_effect == PayoutEffect.INCREASE.value:
                net += adj.amount
            elif adj.payout_effect == PayoutEffect.REDUCE.value:
                net -= adj.amount
            # INFORMATIONAL has no impact
        expected_net = max(Decimal("0.00"), net)

        # 4. Payout reference invariant
        payout_ref_valid = True
        if settlement.status == SettlementStatus.SETTLED.value:
            payout_ref_valid = bool(settlement.payout_reference and settlement.payout_reference.strip())

        # 5. Currency invariant
        currency_valid = (settlement.currency == "INR")

        is_valid = (
            settlement.gross_amount == expected_gross
            and settlement.deductions_amount == expected_deductions
            and settlement.net_amount == expected_net
            and payout_ref_valid
            and currency_valid
        )

        return {
            "settlement_id": settlement.id,
            "status": settlement.status,
            "actual_gross": settlement.gross_amount,
            "expected_gross": expected_gross,
            "actual_deductions": settlement.deductions_amount,
            "expected_deductions": expected_deductions,
            "actual_net": settlement.net_amount,
            "expected_net": expected_net,
            "currency": settlement.currency,
            "payout_reference": settlement.payout_reference,
            "item_count": len(items),
            "adjustment_count": len(adjustments),
            "is_valid": is_valid,
            "checks": {
                "gross_consistent": settlement.gross_amount == expected_gross,
                "deductions_consistent": settlement.deductions_amount == expected_deductions,
                "net_consistent": settlement.net_amount == expected_net,
                "payout_ref_valid": payout_ref_valid,
                "currency_is_inr": currency_valid,
            }
        }

    # ==========================================================================
    # Milestone 6: Booking Settlement & Earnings Services
    # ==========================================================================

    def preview_booking_settlement(self, booking_id: uuid.UUID) -> BookingSettlementBreakdown:
        """
        Pure preview of booking settlement calculations. Zero database writes.
        """
        booking = self.db.get(Booking, booking_id)
        if not booking:
            raise SettlementError(f"Booking '{booking_id}' not found.")

        breakdown = FinancialCalculator.calculate_booking_settlement(booking)

        # Inspect if already settled in the General Ledger
        settle_tx = self.db.execute(
            select(FinancialTransaction).where(
                FinancialTransaction.booking_id == booking.id,
                FinancialTransaction.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value
            )
        ).scalars().first()

        if settle_tx:
            breakdown.is_settled = True
            breakdown.settlement_transaction_id = settle_tx.id
            breakdown.settled_at = settle_tx.created_at

        return breakdown

    def post_booking_settlement_obligation(
        self,
        booking_id: uuid.UUID,
        admin_user_id: int
    ) -> tuple[FinancialTransaction, BookingSettlementBreakdown]:
        """
        Safely and atomically post a booking's revenue recognition and partner settlement
        obligation to the General Ledger.

        Guarantees:
        - Row-level lock on Booking (SELECT ... FOR UPDATE).
        - Terminal eligibility check (must be COMPLETED, not CANCELLED, not REFUNDED).
        - Idempotency guard: Rejects duplicate posting with IdempotencyConflictError if already settled.
        - Strict balanced double-entry GL transaction.
        - Releases LIABILITY_CUSTOMER_HOLD into LIABILITY_OWNER_PAYABLE, LIABILITY_DRIVER_PAYABLE,
          and REVENUE_PLATFORM_COMMISSION.
        - Complete isolation of LIABILITY_SECURITY_DEPOSIT.
        """
        stmt = select(Booking).where(Booking.id == booking_id).with_for_update()
        booking = self.db.execute(stmt).scalar_one_or_none()
        if not booking:
            raise SettlementError(f"Booking '{booking_id}' not found.")

        # Check existing settlement in General Ledger under row lock
        existing_tx = self.db.execute(
            select(FinancialTransaction).where(
                FinancialTransaction.booking_id == booking.id,
                FinancialTransaction.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value
            )
        ).scalars().first()

        if existing_tx:
            raise IdempotencyConflictError(
                f"Booking '{booking_id}' is already settled (FinancialTransaction {existing_tx.id})."
            )

        breakdown = FinancialCalculator.calculate_booking_settlement(booking)
        if not breakdown.is_eligible:
            raise SettlementError(
                f"Booking '{booking_id}' is not eligible for settlement: {breakdown.ineligibility_reason}"
            )

        # Prepare double-entry ledger lines
        lines: list[LedgerLineCreate] = []

        # 1. Debits: Release customer-held funds
        if breakdown.customer_hold_released > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=booking.customer_id,
                    debit=breakdown.customer_hold_released,
                    credit=Decimal("0.00"),
                    currency="INR",
                )
            )

        if breakdown.promotional_discount > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="EXPENSE_PROMOTIONAL_SUBSIDY",
                    party_type=PartyType.PLATFORM,
                    debit=breakdown.promotional_discount,
                    credit=Decimal("0.00"),
                    currency="INR",
                )
            )

        # 2. Credits: Partner obligations & Platform commission
        if breakdown.net_owner_payable > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_OWNER_PAYABLE",
                    party_type=PartyType.OWNER,
                    party_id=booking.owner_of_record_id,
                    debit=Decimal("0.00"),
                    credit=breakdown.net_owner_payable,
                    currency="INR",
                )
            )

        if breakdown.net_driver_payable > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_DRIVER_PAYABLE",
                    party_type=PartyType.DRIVER,
                    party_id=booking.driver_id,
                    debit=Decimal("0.00"),
                    credit=breakdown.net_driver_payable,
                    currency="INR",
                )
            )

        if breakdown.platform_commission_to_recognize > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="REVENUE_PLATFORM_COMMISSION",
                    party_type=PartyType.PLATFORM,
                    debit=Decimal("0.00"),
                    credit=breakdown.platform_commission_to_recognize,
                    currency="INR",
                )
            )

        if breakdown.tax_liability_to_recognize > Decimal("0.00"):
            lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_TAX_PAYABLE",
                    party_type=PartyType.PLATFORM,
                    debit=Decimal("0.00"),
                    credit=breakdown.tax_liability_to_recognize,
                    currency="INR",
                )
            )

        # Ensure debits equal credits strictly without arbitrary plugs
        total_debits = sum(line.debit for line in lines)
        total_credits = sum(line.credit for line in lines)
        if total_debits != total_credits:
            raise SettlementError(
                f"Settlement lines unbalanced (Debits: {total_debits}, Credits: {total_credits}). Source amounts must reconcile exactly."
            )

        # Create financial transaction
        tx_data = FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"SETTLE_{booking.id.hex[:12]}",
            description=f"Internal settlement obligation posting for booking {booking.id}",
            currency="INR",
            booking_id=booking.id,
            lines=lines,
        )

        from app.services.ledger_service import LedgerService
        ledger_svc = LedgerService(self.db)
        tx = ledger_svc.post_transaction(tx_data)
        self.db.flush()

        breakdown.is_settled = True
        breakdown.settlement_transaction_id = tx.id
        breakdown.settled_at = tx.created_at

        return tx, breakdown

    def get_owner_earnings(self, owner_id: int) -> OwnerEarningsSummaryResponse:
        """
        Aggregate and list booking-level earnings for an authenticated vehicle owner.
        """
        bookings = (
            self.db.execute(
                select(Booking)
                .options(joinedload(Booking.car))
                .where(Booking.owner_of_record_id == owner_id)
                .order_by(Booking.start_time.desc())
            )
            .scalars()
            .all()
        )

        items: list[OwnerBookingEarningsItem] = []
        earned_bookings = 0
        total_gross = Decimal("0.00")
        total_deductions = Decimal("0.00")
        total_net = Decimal("0.00")
        total_settled = Decimal("0.00")
        total_remaining = Decimal("0.00")

        settled_booking_ids = set(
            self.db.execute(
                select(FinancialTransaction.booking_id)
                .join(FinancialTransactionLine)
                .where(
                    FinancialTransaction.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value,
                    FinancialTransactionLine.account_code == "LIABILITY_OWNER_PAYABLE",
                    FinancialTransactionLine.party_id == owner_id,
                )
            ).scalars().all()
        )

        # Include approved post-trip SettlementAdjustment amounts for reconciliation consistency
        adj_by_booking: dict[str, Decimal] = {}
        booking_id_strs = [str(b.id) for b in bookings]
        if booking_id_strs:
            adj_rows = self.db.execute(
                select(SettlementAdjustment).where(
                    SettlementAdjustment.recipient_id == owner_id,
                    SettlementAdjustment.recipient_type == RecipientType.OWNER.value,
                    SettlementAdjustment.reference_id.in_(booking_id_strs),
                )
            ).scalars().all()
            for adj in adj_rows:
                ref_key = adj.reference_id or ""
                if adj.payout_effect == PayoutEffect.INCREASE.value:
                    adj_by_booking[ref_key] = adj_by_booking.get(ref_key, Decimal("0.00")) + adj.amount
                elif adj.payout_effect == PayoutEffect.REDUCE.value:
                    adj_by_booking[ref_key] = adj_by_booking.get(ref_key, Decimal("0.00")) - adj.amount

        for b in bookings:
            gross = b.base_rental_amount
            deductions = Decimal("0.00")
            is_earned = b.status == "COMPLETED" and b.payment_stage != "REFUNDED"
            adj_delta = adj_by_booking.get(str(b.id), Decimal("0.00")) if is_earned else Decimal("0.00")
            net = max(Decimal("0.00"), gross + adj_delta) if is_earned else Decimal("0.00")
            if is_earned:
                earned_bookings += 1
                total_gross += gross
                total_deductions += deductions
                total_net += net

            car_name = f"{b.car.make} {b.car.model}" if b.car else "Vehicle"

            if not is_earned:
                status_str = "NOT_ELIGIBLE"
                settled = Decimal("0.00")
                remaining = Decimal("0.00")
            elif b.id in settled_booking_ids:
                status_str = "SETTLED"
                settled = net
                remaining = Decimal("0.00")
            else:
                status_str = "PENDING_SETTLEMENT"
                settled = Decimal("0.00")
                remaining = net

            total_settled += settled
            total_remaining += remaining

            items.append(
                OwnerBookingEarningsItem(
                    booking_id=b.id,
                    booking_type=b.booking_type,
                    car_id=b.car_id,
                    car_name=car_name,
                    gross_rental_amount=gross if is_earned else Decimal("0.00"),
                    platform_deduction=deductions,
                    net_owner_entitlement=net,
                    settled_amount=settled,
                    remaining_payable=remaining,
                    settlement_status=status_str,
                    booking_status=b.status,
                    created_at=b.start_time,
                )
            )

        return OwnerEarningsSummaryResponse(
            total_bookings=earned_bookings,
            gross_rental_earnings=total_gross,
            platform_deductions=total_deductions,
            net_owner_entitlement=total_net,
            settled_amount=total_settled,
            remaining_payable_amount=total_remaining,
            items=items,
        )

    def get_driver_earnings(self, driver_id: int) -> DriverEarningsSummaryResponse:
        """
        Aggregate and list booking-level earnings for an authenticated driver.
        """
        bookings = (
            self.db.execute(
                select(Booking)
                .where(Booking.driver_id == driver_id)
                .order_by(Booking.start_time.desc())
            )
            .scalars()
            .all()
        )

        items: list[DriverBookingEarningsItem] = []
        earned_bookings = 0
        total_charges = Decimal("0.00")
        total_cash_collected = Decimal("0.00")
        total_net = Decimal("0.00")
        total_settled = Decimal("0.00")
        total_remaining = Decimal("0.00")

        settled_booking_ids = set(
            self.db.execute(
                select(FinancialTransaction.booking_id)
                .join(FinancialTransactionLine)
                .where(
                    FinancialTransaction.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value,
                    FinancialTransactionLine.account_code == "LIABILITY_DRIVER_PAYABLE",
                    FinancialTransactionLine.party_id == driver_id,
                )
            ).scalars().all()
        )

        for b in bookings:
            is_earned = b.status == "COMPLETED" and b.payment_stage != "REFUNDED"
            charge = b.driver_charge if is_earned else Decimal("0.00")
            cash_coll = b.amount_collected_by_driver if is_earned else Decimal("0.00")
            net = max(Decimal("0.00"), charge - cash_coll)

            if is_earned:
                earned_bookings += 1
                total_charges += charge
                total_cash_collected += cash_coll
                total_net += charge

            if not is_earned:
                status_str = "NOT_ELIGIBLE"
                settled = Decimal("0.00")
                remaining = Decimal("0.00")
            elif b.id in settled_booking_ids:
                status_str = "SETTLED"
                settled = net
                remaining = Decimal("0.00")
            else:
                status_str = "PENDING_SETTLEMENT"
                settled = Decimal("0.00")
                remaining = net

            total_settled += settled
            total_remaining += remaining

            items.append(
                DriverBookingEarningsItem(
                    booking_id=b.id,
                    booking_type=b.booking_type,
                    driver_charge_gross=charge,
                    cash_collected_by_driver=cash_coll,
                    net_driver_entitlement=charge,
                    settled_amount=settled,
                    remaining_payable=remaining,
                    settlement_status=status_str,
                    booking_status=b.status,
                    created_at=b.start_time,
                )
            )

        return DriverEarningsSummaryResponse(
            total_bookings=earned_bookings,
            total_driver_charges=total_charges,
            total_cash_collected=total_cash_collected,
            net_driver_entitlement=total_net,
            settled_amount=total_settled,
            remaining_payable_amount=total_remaining,
            items=items,
        )

    def list_unsettled_bookings(
        self,
        limit: int = 50,
        offset: int = 0
    ) -> list[UnsettledBookingItem]:
        """
        List completed bookings that have not yet been settled.
        """
        settled_subquery = select(FinancialTransaction.booking_id).where(
            FinancialTransaction.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value,
            FinancialTransaction.booking_id.is_not(None)
        ).scalar_subquery()

        bookings = (
            self.db.execute(
                select(Booking)
                .where(
                    Booking.status == "COMPLETED",
                    Booking.id.not_in(settled_subquery)
                )
                .order_by(Booking.end_time.desc())
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )

        results: list[UnsettledBookingItem] = []
        for b in bookings:
            breakdown = FinancialCalculator.calculate_booking_settlement(b)
            results.append(
                UnsettledBookingItem(
                    booking_id=b.id,
                    booking_type=b.booking_type,
                    customer_id=b.customer_id,
                    owner_id=b.owner_of_record_id,
                    driver_id=b.driver_id,
                    trip_status=b.status,
                    payment_stage=b.payment_stage,
                    start_time=b.start_time,
                    end_time=b.end_time,
                    total_paid=b.amount_paid,
                    owner_entitlement=breakdown.owner_entitlement,
                    driver_entitlement=breakdown.driver_entitlement,
                    platform_fee=breakdown.platform_fee,
                    is_eligible=breakdown.is_eligible,
                    eligibility_reason=breakdown.ineligibility_reason,
                )
            )
        return results

