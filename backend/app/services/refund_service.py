from decimal import Decimal
import uuid
from sqlalchemy.orm import Session

from app.core.exceptions import (
    InvalidRefundAllocationError,
    RefundAllocationMismatchError,
    RefundError,
    RefundExceedsPaymentError,
)
from app.gateways.base import PaymentGatewayAdapter
from app.gateways.mock import MockPaymentGateway
from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentStage,
    RefundStatus,
)
from app.models.payment import Refund, RefundAllocation
from app.repositories.booking_repo import BookingRepository
from app.repositories.payment_repo import PaymentRepository
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate, RefundAllocationCreate
from app.services.financial_calculator import FinancialCalculator
from app.services.ledger_service import LedgerService


class RefundService:
    """
    Service managing refunds and multi-payment allocations.
    Adheres strictly to the 16-table schema without refunds.payment_id.
    """

    def __init__(
        self,
        db: Session,
        gateway_adapter: PaymentGatewayAdapter | None = None
    ):
        self.db = db
        self.booking_repo = BookingRepository(db)
        self.payment_repo = PaymentRepository(db)
        self.ledger_service = LedgerService(db)
        self.gateway_adapter = gateway_adapter or MockPaymentGateway()

    def process_refund(
        self,
        booking_id: uuid.UUID,
        amount: Decimal,
        reason: str,
        idempotency_key: str,
        allocations: list[RefundAllocationCreate] | None = None
    ) -> Refund:
        """
        Execute a refund against a booking, allocating across one or more previous payments.
        """
        if amount <= Decimal("0.00"):
            raise RefundError("Refund amount must be strictly greater than zero.")

        booking = self.booking_repo.get_by_id(booking_id, for_update=True)
        if not booking:
            raise RefundError(f"Booking '{booking_id}' not found.")

        # Check existing refund with idempotency key
        existing_refund = self.payment_repo.get_refund_by_idempotency_key(idempotency_key)
        if existing_refund:
            return existing_refund

        # Validate that refund does not exceed net paid funds
        available_to_refund = booking.amount_paid - booking.amount_refunded
        if amount > available_to_refund:
            raise RefundExceedsPaymentError(
                f"Requested refund {amount} exceeds refundable balance {available_to_refund} on booking."
            )

        # Retrieve successful payments
        successful_payments = self.payment_repo.get_successful_payments_for_booking(booking_id)
        if not successful_payments:
            raise RefundError("No successful payments found to refund against.")

        # Determine allocations if not provided
        resolved_allocations: list[tuple[uuid.UUID, Decimal]] = []
        if allocations:
            alloc_total = sum(a.allocated_amount for a in allocations)
            if alloc_total != amount:
                raise RefundAllocationMismatchError(
                    f"Sum of allocations ({alloc_total}) does not equal total refund amount ({amount})."
                )
            for a in allocations:
                resolved_allocations.append((a.payment_id, a.allocated_amount))
        else:
            # Deterministic allocation (FIFO across refundable online payments)
            remaining_to_allocate = amount
            for p in successful_payments:
                if remaining_to_allocate <= Decimal("0.00"):
                    break
                # Only online gateway payments can be refunded via automated gateway cash outflow
                if p.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value:
                    continue
                already_refunded = self.payment_repo.get_total_refunded_for_payment(p.id)
                refundable_on_payment = p.amount - already_refunded
                if refundable_on_payment > Decimal("0.00"):
                    alloc_amt = min(remaining_to_allocate, refundable_on_payment)
                    resolved_allocations.append((p.id, alloc_amt))
                    remaining_to_allocate -= alloc_amt

            if remaining_to_allocate > Decimal("0.00"):
                raise RefundExceedsPaymentError(
                    "Insufficient individual online payment balances to cover the refund amount."
                )

        # Validate each individual allocation
        payment_map = {p.id: p for p in successful_payments}
        for p_id, alloc_amt in resolved_allocations:
            payment = payment_map.get(p_id)
            if not payment:
                raise InvalidRefundAllocationError(f"Payment '{p_id}' not found for booking '{booking_id}'.")
            if payment.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value:
                raise RefundError(
                    f"Automated gateway refund is not supported for offline driver payment '{p_id}'. "
                    "Offline cash was collected directly by driver and not received through the gateway. "
                    "Offline cash refund accounting remains blocked pending commercial rule resolution."
                )
            already_refunded = self.payment_repo.get_total_refunded_for_payment(p_id)
            if alloc_amt > (payment.amount - already_refunded):
                raise RefundExceedsPaymentError(
                    f"Allocation of {alloc_amt} exceeds refundable balance on payment '{p_id}'."
                )

        # Process external gateway refunds
        gateway_refund_ids: list[str] = []
        for p_id, alloc_amt in resolved_allocations:
            payment = payment_map[p_id]
            if payment.gateway_payment_id:
                gw_res = self.gateway_adapter.process_refund(
                    gateway_payment_id=payment.gateway_payment_id,
                    amount=alloc_amt,
                    currency=payment.currency,
                    idempotency_key=f"{idempotency_key}_{p_id.hex[:6]}",
                    reason=reason
                )
                if not gw_res.success:
                    raise RefundError(f"Gateway refund processing failed: {gw_res.error_message}")
                gateway_refund_ids.append(gw_res.gateway_refund_id)

        # Create Refund header (note: NO payment_id on refunds table)
        primary_gw_ref = gateway_refund_ids[0] if gateway_refund_ids else None
        refund = Refund(
            booking_id=booking_id,
            amount=amount,
            currency="INR",
            reason=reason,
            status=RefundStatus.PROCESSED.value,
            gateway_refund_id=primary_gw_ref,
            idempotency_key=idempotency_key
        )
        self.payment_repo.create_refund(refund)

        # Create Refund Allocations
        for p_id, alloc_amt in resolved_allocations:
            alloc_model = RefundAllocation(
                refund_id=refund.id,
                payment_id=p_id,
                allocated_amount=alloc_amt
            )
            self.payment_repo.create_refund_allocation(alloc_model)

        # Update booking projections
        booking.amount_refunded += amount
        booking.refund_amount = booking.amount_refunded
        FinancialCalculator.refresh_booking_balances(booking)

        # Post balanced double-entry ledger transaction dynamically resolving debit account
        # Security deposits reverse LIABILITY_SECURITY_DEPOSIT; trip payments reverse LIABILITY_CUSTOMER_HOLD
        debit_by_account: dict[str, Decimal] = {}
        for p_id, alloc_amt in resolved_allocations:
            payment = payment_map[p_id]
            account_code = (
                "LIABILITY_SECURITY_DEPOSIT"
                if payment.payment_stage == PaymentStage.SECURITY_DEPOSIT.value
                else "LIABILITY_CUSTOMER_HOLD"
            )
            debit_by_account[account_code] = debit_by_account.get(account_code, Decimal("0.00")) + alloc_amt

        tx_lines: list[LedgerLineCreate] = []
        for acct_code, deb_amt in debit_by_account.items():
            tx_lines.append(
                LedgerLineCreate(
                    account_code=acct_code,
                    party_type=PartyType.CUSTOMER,
                    party_id=booking.customer_id,
                    debit=deb_amt,
                    credit=Decimal("0.00"),
                    currency="INR"
                )
            )

        tx_lines.append(
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("0.00"),
                credit=amount,
                currency="INR"
            )
        )

        tx_data = FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REFUND,
            reference_id=f"RFND_{refund.id.hex[:12]}",
            description=f"Refund processing for booking {booking_id}: {reason}",
            currency="INR",
            booking_id=booking_id,
            refund_id=refund.id,
            lines=tx_lines
        )
        self.ledger_service.post_transaction(tx_data)
        self.db.flush()
        return refund
