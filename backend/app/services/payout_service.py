from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import (
    DuplicateSettlementPayoutError,
    InvalidPayoutRunStateError,
    PayoutError,
)
from app.gateways.mock_banking import MockBankingAdapter
from app.gateways.payout_base import (
    BankingBatchFile,
    BaseBankingAdapter,
    PayoutTransferRequest,
)
from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PayoutItemStatus,
    PayoutRunStatus,
    RecipientType,
    ReconciliationStatus,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.payout import PayoutItem, PayoutRun
from app.models.settlement import Settlement, SettlementItem
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementItemCreate,
)
from app.services.ledger_service import LedgerService
from app.services.settlement_service import SettlementService


class PayoutService:
    """Service managing partner payout runs, batch aggregation, banking disbursement,

    failure retries, reconciliation, and General Ledger integration.
    """

    def __init__(self, db: Session, banking_adapter: BaseBankingAdapter | None = None):
        self.db = db
        self.banking_adapter = banking_adapter or MockBankingAdapter()
        self.settlement_service = SettlementService(db)
        self.ledger_service = LedgerService(db)

    def create_payout_run(
        self,
        admin_user_id: int,
        period_start: datetime,
        period_end: datetime,
        currency: str = "INR",
        partner_type: str | None = None,
        settlement_ids: list[uuid.UUID] | None = None,
    ) -> PayoutRun:
        """Create a new DRAFT payout run aggregating eligible partner settlements."""
        if period_start >= period_end:
            raise PayoutError("period_start must be strictly earlier than period_end.")

        # 0. Automatically materialize DRAFT partner settlements for any settled booking
        # REVENUE_RECOGNITION ledger liabilities not yet allocated to a Settlement batch.
        if not settlement_ids:
            self._materialize_unallocated_settlements(
                period_start=period_start,
                period_end=period_end,
                currency=currency,
                partner_type=partner_type,
            )

        # 1. Query settlements already in active or successful payout items
        active_settlement_ids_stmt = select(PayoutItem.settlement_id).where(
            PayoutItem.status != PayoutItemStatus.FAILED.value,
            PayoutItem.settlement_id.is_not(None),
        )
        active_settlement_ids = set(self.db.execute(active_settlement_ids_stmt).scalars().all())

        # 2. Build query for eligible settlements
        stmt = select(Settlement).where(
            Settlement.currency == currency,
            Settlement.net_amount > Decimal("0.00"),
        )

        if settlement_ids:
            # Check if any requested settlement is already active/settled in a payout
            conflicts = [s_id for s_id in settlement_ids if s_id in active_settlement_ids]
            if conflicts:
                raise DuplicateSettlementPayoutError(
                    f"Settlement '{conflicts[0]}' is already included in an active or successful payout run."
                )
            stmt = stmt.where(Settlement.id.in_(settlement_ids))
        else:
            stmt = stmt.where(
                Settlement.status.in_([SettlementStatus.DRAFT.value, SettlementStatus.PROCESSING.value]),
                Settlement.period_start <= period_end,
                Settlement.period_end >= period_start,
            )
            if active_settlement_ids:
                stmt = stmt.where(Settlement.id.not_in(active_settlement_ids))

        if partner_type:
            stmt = stmt.where(Settlement.recipient_type == partner_type)

        stmt = stmt.order_by(Settlement.recipient_id, Settlement.created_at)
        eligible_settlements = self.db.execute(stmt).scalars().all()

        if not eligible_settlements:
            raise PayoutError("No eligible settlements found for the specified period and criteria.")

        # 3. Create PayoutRun record
        now = datetime.now(timezone.utc)
        batch_ref = f"PAYOUT_{now.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6].upper()}"

        unique_partners = {s.recipient_id for s in eligible_settlements}
        total_gross = sum((s.gross_amount for s in eligible_settlements), Decimal("0.00"))
        total_deductions = sum((s.deductions_amount for s in eligible_settlements), Decimal("0.00"))
        total_net = sum((s.net_amount for s in eligible_settlements), Decimal("0.00"))

        payout_run = PayoutRun(
            batch_reference=batch_ref,
            period_start=period_start,
            period_end=period_end,
            total_partners=len(unique_partners),
            total_gross_amount=total_gross,
            total_deductions_amount=total_deductions,
            total_net_amount=total_net,
            currency=currency,
            status=PayoutRunStatus.DRAFT.value,
            created_by_user_id=admin_user_id,
        )
        self.db.add(payout_run)
        self.db.flush()

        # 4. Create PayoutItem records with masked bank accounts
        for settlement in eligible_settlements:
            # Deterministic, privacy-safe account mask and IFSC for testing and production
            account_mask = f"XXXX-XXXX-{str(settlement.recipient_id % 10000).zfill(4)}"
            ifsc_code = "HDFC0001234"

            item = PayoutItem(
                payout_run_id=payout_run.id,
                partner_id=settlement.recipient_id,
                partner_type=settlement.recipient_type,
                settlement_id=settlement.id,
                gross_amount=settlement.gross_amount,
                deductions_amount=settlement.deductions_amount,
                net_amount=settlement.net_amount,
                currency=settlement.currency,
                status=PayoutItemStatus.PENDING.value,
                bank_account_mask=account_mask,
                bank_ifsc_code=ifsc_code,
                reconciliation_status=ReconciliationStatus.UNRECONCILED.value,
            )
            self.db.add(item)

        self.db.flush()
        return payout_run

    def _materialize_unallocated_settlements(
        self,
        period_start: datetime,
        period_end: datetime,
        currency: str = "INR",
        partner_type: str | None = None,
    ) -> list[Settlement]:
        """
        Convert unallocated REVENUE_RECOGNITION partner payable lines in the General Ledger
        into DRAFT Settlement records so Admin Payout Runs can immediately disburse settled trips.
        """
        account_codes: list[str] = []
        if partner_type in (None, "OWNER"):
            account_codes.append("LIABILITY_OWNER_PAYABLE")
        if partner_type in (None, "DRIVER"):
            account_codes.append("LIABILITY_DRIVER_PAYABLE")
        if not account_codes:
            return []

        stmt = (
            select(FinancialTransactionLine, FinancialTransaction)
            .join(
                FinancialTransaction,
                FinancialTransaction.id == FinancialTransactionLine.transaction_id,
            )
            .where(
                FinancialTransaction.transaction_type.in_(
                    [
                        FinancialTransactionType.REVENUE_RECOGNITION.value,
                        FinancialTransactionType.SETTLEMENT_ADJUSTMENT.value,
                    ]
                ),
                FinancialTransaction.currency == currency,
                FinancialTransaction.created_at >= period_start,
                FinancialTransaction.created_at <= period_end,
                FinancialTransaction.booking_id.is_not(None),
                FinancialTransactionLine.account_code.in_(account_codes),
                FinancialTransactionLine.credit > Decimal("0.00"),
                FinancialTransactionLine.party_id.is_not(None),
            )
            .order_by(FinancialTransaction.created_at)
        )
        rows = self.db.execute(stmt).all()
        if not rows:
            return []

        grouped: dict[tuple[int, str], list[tuple[FinancialTransactionLine, uuid.UUID, Decimal]]] = {}
        for line, tx in rows:
            allocated = self.db.execute(
                select(func.coalesce(func.sum(SettlementItem.allocated_amount), Decimal("0.00"))).where(
                    SettlementItem.obligation_line_id == line.id
                )
            ).scalar_one()
            headroom = line.credit - allocated
            if headroom <= Decimal("0.00") or tx.booking_id is None:
                continue
            r_type = "OWNER" if line.account_code == "LIABILITY_OWNER_PAYABLE" else "DRIVER"
            grouped.setdefault((int(line.party_id), r_type), []).append((line, tx.booking_id, headroom))

        created: list[Settlement] = []
        for (party_id, r_type), items in grouped.items():
            settlement = self.settlement_service.create_settlement_run(
                recipient_id=party_id,
                recipient_type=RecipientType(r_type),
                period_start=period_start,
                period_end=period_end,
                currency=currency,
            )
            for line, bk_id, headroom in items:
                self.settlement_service.allocate_obligation_item(
                    settlement_id=settlement.id,
                    item_data=SettlementItemCreate(
                        obligation_line_id=line.id,
                        booking_id=bk_id,
                        item_type=SettlementItemType.TRIP_EARNING,
                        allocated_amount=headroom,
                    ),
                )
            created.append(settlement)
        if created:
            self.db.flush()
        return created

    def get_payout_run(self, payout_run_id: uuid.UUID, for_update: bool = False) -> PayoutRun | None:
        """Retrieve payout run with items."""
        stmt = (
            select(PayoutRun)
            .where(PayoutRun.id == payout_run_id)
            .options(selectinload(PayoutRun.items))
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.execute(stmt).scalar_one_or_none()

    def list_payout_runs(
        self,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PayoutRun]:
        """List payout runs with optional status filtering."""
        stmt = select(PayoutRun).options(selectinload(PayoutRun.items)).order_by(PayoutRun.created_at.desc())
        if status:
            stmt = stmt.where(PayoutRun.status == status)
        stmt = stmt.limit(limit).offset(offset)
        return list(self.db.execute(stmt).scalars().all())

    def approve_payout_run(self, payout_run_id: uuid.UUID, admin_user_id: int) -> PayoutRun:
        """Approve a DRAFT payout run for disbursement."""
        run = self.get_payout_run(payout_run_id, for_update=True)
        if not run:
            raise PayoutError(f"Payout run '{payout_run_id}' not found.")

        if run.status != PayoutRunStatus.DRAFT.value:
            raise InvalidPayoutRunStateError(
                f"Cannot approve payout run in '{run.status}' state (must be DRAFT)."
            )

        run.status = PayoutRunStatus.APPROVED.value
        run.approved_by_user_id = admin_user_id
        run.updated_at = datetime.now(timezone.utc)
        self.db.flush()
        return run

    def process_payout_run(
        self,
        payout_run_id: uuid.UUID,
        admin_user_id: int,
        banking_adapter: BaseBankingAdapter | None = None,
    ) -> PayoutRun:
        """Process disbursement for an approved or partially settled payout run."""
        run = self.get_payout_run(payout_run_id, for_update=True)
        if not run:
            raise PayoutError(f"Payout run '{payout_run_id}' not found.")

        if run.status not in (PayoutRunStatus.APPROVED.value, PayoutRunStatus.PARTIALLY_SETTLED.value):
            raise InvalidPayoutRunStateError(
                f"Cannot process payout run in '{run.status}' state (must be APPROVED or PARTIALLY_SETTLED)."
            )

        run.status = PayoutRunStatus.PROCESSING.value
        run.processed_at = datetime.now(timezone.utc)
        run.updated_at = datetime.now(timezone.utc)
        self.db.flush()

        adapter = banking_adapter or self.banking_adapter
        items_to_process = [
            item for item in run.items
            if item.status in (PayoutItemStatus.PENDING.value, PayoutItemStatus.FAILED.value)
        ]

        now = datetime.now(timezone.utc)

        for item in items_to_process:
            req = PayoutTransferRequest(
                payout_item_id=item.id,
                partner_id=item.partner_id,
                partner_type=item.partner_type,
                amount=item.net_amount,
                currency=item.currency,
                bank_account_mask=item.bank_account_mask,
                bank_ifsc_code=item.bank_ifsc_code,
                batch_reference=run.batch_reference,
            )

            result = adapter.disburse_transfer(req)

            if result.status == "SUCCESS":
                item.status = PayoutItemStatus.SETTLED.value
                item.banking_reference = result.banking_reference
                item.disbursed_at = now
                item.reconciliation_status = ReconciliationStatus.MATCHED.value
                item.failure_reason = None

                # Post authoritative balanced General Ledger transaction
                payable_code = (
                    "LIABILITY_OWNER_PAYABLE"
                    if item.partner_type == RecipientType.OWNER.value
                    else "LIABILITY_DRIVER_PAYABLE"
                )
                party_type = (
                    PartyType.OWNER
                    if item.partner_type == RecipientType.OWNER.value
                    else PartyType.DRIVER
                )

                debit_line = LedgerLineCreate(
                    account_code=payable_code,
                    party_type=party_type,
                    party_id=item.partner_id,
                    debit=item.net_amount,
                    credit=Decimal("0.00"),
                    currency=item.currency,
                )
                credit_line = LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    party_type=PartyType.GATEWAY,
                    party_id=None,
                    debit=Decimal("0.00"),
                    credit=item.net_amount,
                    currency=item.currency,
                )

                tx = self.ledger_service.post_transaction(
                    FinancialTransactionCreate(
                        transaction_type=FinancialTransactionType.SETTLEMENT_DISBURSEMENT,
                        reference_id=f"DISBURSE_{result.banking_reference}_{item.id.hex[:8]}",
                        currency=item.currency,
                        description=(
                            f"Banking payout disbursement to {item.partner_type} {item.partner_id} "
                            f"(batch {run.batch_reference}, ref {result.banking_reference})"
                        ),
                        lines=[debit_line, credit_line],
                    )
                )
                item.financial_transaction_id = tx.id

                # Update linked settlement to SETTLED
                if item.settlement_id:
                    settlement = self.db.get(Settlement, item.settlement_id)
                    if settlement:
                        settlement.status = SettlementStatus.SETTLED.value
                        settlement.payout_reference = result.banking_reference
                        settlement.updated_at = now

            elif result.status == "PENDING":
                item.status = PayoutItemStatus.SUBMITTED.value
                item.banking_reference = result.banking_reference
                item.failure_reason = None

            else:  # FAILED
                item.status = PayoutItemStatus.FAILED.value
                item.banking_reference = result.banking_reference
                item.failure_reason = result.failure_reason or "Banking disbursement failed"

            item.updated_at = now

        # Update run status based on item outcomes
        all_items = run.items
        settled_count = sum(1 for i in all_items if i.status == PayoutItemStatus.SETTLED.value)
        failed_count = sum(1 for i in all_items if i.status == PayoutItemStatus.FAILED.value)
        submitted_count = sum(1 for i in all_items if i.status == PayoutItemStatus.SUBMITTED.value)

        if settled_count == len(all_items):
            run.status = PayoutRunStatus.SETTLED.value
            run.settled_at = now
            run.failure_reason = None
        elif settled_count > 0 or submitted_count > 0:
            run.status = PayoutRunStatus.PARTIALLY_SETTLED.value
            run.failure_reason = f"{failed_count} item(s) failed disbursement."
        else:
            run.status = PayoutRunStatus.FAILED.value
            run.failure_reason = "All payout items failed banking disbursement."

        run.updated_at = now
        self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        notif_svc = NotificationService(self.db)
        for item in all_items:
            if item.status == PayoutItemStatus.SETTLED.value:
                notif_svc.safe_dispatch(
                    user_id=item.partner_id,
                    event_type=NotificationEventType.PAYOUT_SUCCESS,
                    context={
                        "amount": str(item.net_amount),
                        "batch_reference": run.batch_reference,
                        "banking_reference": item.banking_reference or "SETTLED",
                    },
                    idempotency_key=f"payout_success:{item.id}",
                )
            elif item.status == PayoutItemStatus.FAILED.value:
                notif_svc.safe_dispatch(
                    user_id=item.partner_id,
                    event_type=NotificationEventType.PAYOUT_FAILED,
                    context={
                        "amount": str(item.net_amount),
                        "batch_reference": run.batch_reference,
                        "reason": item.failure_reason or "Disbursement rejected",
                    },
                    idempotency_key=f"payout_failed:{item.id}:{int(now.timestamp())}",
                )
        return run

    def retry_failed_items(
        self,
        payout_run_id: uuid.UUID,
        admin_user_id: int,
        banking_adapter: BaseBankingAdapter | None = None,
    ) -> PayoutRun:
        """Retry only the failed items in a payout run without re-paying settled items."""
        run = self.get_payout_run(payout_run_id, for_update=True)
        if not run:
            raise PayoutError(f"Payout run '{payout_run_id}' not found.")

        if run.status not in (PayoutRunStatus.PARTIALLY_SETTLED.value, PayoutRunStatus.FAILED.value):
            raise InvalidPayoutRunStateError(
                f"Cannot retry items on payout run in '{run.status}' state (must be PARTIALLY_SETTLED or FAILED)."
            )

        failed_items = [i for i in run.items if i.status == PayoutItemStatus.FAILED.value]
        if not failed_items:
            raise PayoutError("No failed items available to retry in this payout run.")

        return self.process_payout_run(payout_run_id, admin_user_id, banking_adapter=banking_adapter)

    def export_banking_batch(self, payout_run_id: uuid.UUID) -> dict[str, Any]:
        """Generate safe, masked banking batch records for file export."""
        run = self.get_payout_run(payout_run_id)
        if not run:
            raise PayoutError(f"Payout run '{payout_run_id}' not found.")

        requests = [
            PayoutTransferRequest(
                payout_item_id=item.id,
                partner_id=item.partner_id,
                partner_type=item.partner_type,
                amount=item.net_amount,
                currency=item.currency,
                bank_account_mask=item.bank_account_mask,
                bank_ifsc_code=item.bank_ifsc_code,
                batch_reference=run.batch_reference,
            )
            for item in run.items
        ]

        batch_file: BankingBatchFile = self.banking_adapter.generate_batch_file(
            run.batch_reference,
            requests,
        )

        return {
            "batch_reference": batch_file.batch_reference,
            "total_records": batch_file.total_records,
            "total_amount": str(batch_file.total_amount),
            "currency": batch_file.currency,
            "generated_at": batch_file.generated_at,
            "records": batch_file.records,
        }

    def reconcile_banking_results(
        self,
        payout_run_id: uuid.UUID,
        confirmations: list[dict[str, Any]],
        admin_user_id: int,
    ) -> dict[str, Any]:
        """Reconcile external bank confirmation records against payout items by banking reference."""
        run = self.get_payout_run(payout_run_id, for_update=True)
        if not run:
            raise PayoutError(f"Payout run '{payout_run_id}' not found.")

        item_map: dict[str, PayoutItem] = {
            item.banking_reference: item
            for item in run.items
            if item.banking_reference
        }

        matched_count = 0
        mismatch_count = 0
        unknown_count = 0
        details: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc)

        for conf in confirmations:
            ref = conf.get("banking_reference")
            conf_status = conf.get("status", "SUCCESS")
            conf_amount = Decimal(str(conf.get("amount", "0.00")))

            if not ref or ref not in item_map:
                unknown_count += 1
                details.append({
                    "banking_reference": ref,
                    "reconciliation_status": "UNKNOWN_REFERENCE",
                    "message": "Banking reference does not match any item in this payout run.",
                })
                continue

            item = item_map[ref]

            if conf_amount != item.net_amount:
                mismatch_count += 1
                item.reconciliation_status = ReconciliationStatus.AMOUNT_MISMATCH.value
                details.append({
                    "banking_reference": ref,
                    "payout_item_id": str(item.id),
                    "reconciliation_status": "AMOUNT_MISMATCH",
                    "expected_amount": str(item.net_amount),
                    "confirmed_amount": str(conf_amount),
                })
                continue

            # Reference and amount matched
            matched_count += 1
            item.reconciliation_status = ReconciliationStatus.MATCHED.value

            # If item was SUBMITTED/PENDING and confirmation is SUCCESS, complete settlement
            if item.status in (PayoutItemStatus.SUBMITTED.value, PayoutItemStatus.PENDING.value) and conf_status == "SUCCESS":
                item.status = PayoutItemStatus.SETTLED.value
                item.disbursed_at = now

                # Post GL transaction
                payable_code = (
                    "LIABILITY_OWNER_PAYABLE"
                    if item.partner_type == RecipientType.OWNER.value
                    else "LIABILITY_DRIVER_PAYABLE"
                )
                party_type = (
                    PartyType.OWNER
                    if item.partner_type == RecipientType.OWNER.value
                    else PartyType.DRIVER
                )

                debit_line = LedgerLineCreate(
                    account_code=payable_code,
                    party_type=party_type,
                    party_id=item.partner_id,
                    debit=item.net_amount,
                    credit=Decimal("0.00"),
                    currency=item.currency,
                )
                credit_line = LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    party_type=PartyType.GATEWAY,
                    party_id=None,
                    debit=Decimal("0.00"),
                    credit=item.net_amount,
                    currency=item.currency,
                )

                tx = self.ledger_service.post_transaction(
                    FinancialTransactionCreate(
                        transaction_type=FinancialTransactionType.SETTLEMENT_DISBURSEMENT,
                        reference_id=f"RECON_{ref}_{item.id.hex[:8]}",
                        currency=item.currency,
                        description=f"Reconciled payout disbursement to {item.partner_type} {item.partner_id} ref {ref}",
                        lines=[debit_line, credit_line],
                    )
                )
                item.financial_transaction_id = tx.id

                if item.settlement_id:
                    settlement = self.db.get(Settlement, item.settlement_id)
                    if settlement:
                        settlement.status = SettlementStatus.SETTLED.value
                        settlement.payout_reference = ref
                        settlement.updated_at = now

            details.append({
                "banking_reference": ref,
                "payout_item_id": str(item.id),
                "reconciliation_status": "MATCHED",
                "item_status": item.status,
            })

        # Update run status if all items settled
        all_settled = all(i.status == PayoutItemStatus.SETTLED.value for i in run.items)
        if all_settled and run.status != PayoutRunStatus.SETTLED.value:
            run.status = PayoutRunStatus.SETTLED.value
            run.settled_at = now

        self.db.flush()

        return {
            "payout_run_id": run.id,
            "total_processed": len(confirmations),
            "matched_count": matched_count,
            "mismatch_count": mismatch_count,
            "unknown_count": unknown_count,
            "details": details,
        }

    def get_partner_payout_history(
        self,
        partner_id: int,
        partner_type: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PayoutItem]:
        """Fetch payout disbursement history for a specific partner."""
        stmt = (
            select(PayoutItem)
            .where(
                PayoutItem.partner_id == partner_id,
                PayoutItem.partner_type == partner_type,
            )
            .order_by(PayoutItem.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.db.execute(stmt).scalars().all())

    def get_partner_pending_payable(
        self,
        partner_id: int,
        partner_type: str,
    ) -> dict[str, Any]:
        """Retrieve authoritative pending payable balance and available headroom for a partner."""
        rec_type = RecipientType.OWNER if partner_type == "OWNER" else RecipientType.DRIVER
        balance_resp = self.settlement_service.get_partner_balance(
            recipient_id=partner_id,
            recipient_type=rec_type,
        )
        return {
            "partner_id": partner_id,
            "partner_type": partner_type,
            "currency": balance_resp.currency,
            "ledger_partner_payable": balance_resp.ledger_partner_payable,
            "settled_amount": balance_resp.settled_amount,
            "pending_settlement_amount": balance_resp.pending_settlement_amount,
            "outstanding_payable": balance_resp.outstanding_partner_payable,
            "available_headroom": balance_resp.available_settlement_headroom,
        }
