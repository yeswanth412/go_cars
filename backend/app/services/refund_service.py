from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    InvalidRefundAllocationError,
    RefundAllocationMismatchError,
    RefundError,
    RefundExceedsPaymentError,
)
from app.gateways.base import PaymentGatewayAdapter
from app.gateways.factory import get_gateway_adapter
from app.gateways.mock import MockPaymentGateway
from app.models.cancellation_policy import CancellationPolicy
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
        self.gateway_adapter = gateway_adapter or get_gateway_adapter()

    def resolve_cancellation_policy(
        self,
        booking: Any,
        as_of_time: datetime | None = None
    ) -> tuple[CancellationPolicy | None, Decimal, Decimal]:
        """
        Resolve the effective cancellation policy for a booking based on hours before trip start.
        Returns: tuple of (policy, cancellation_fee_percentage, refund_percentage)
        """
        now_utc = as_of_time or datetime.now(timezone.utc)
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=timezone.utc)
        start_utc = booking.start_time if booking.start_time.tzinfo else booking.start_time.replace(tzinfo=timezone.utc)
        hours_before = Decimal(str(max(0.0, (start_utc - now_utc).total_seconds() / 3600.0)))

        # 1. If explicit policy assigned to booking and active
        if getattr(booking, "cancellation_policy_id", None):
            policy = self.db.execute(
                select(CancellationPolicy).where(CancellationPolicy.id == booking.cancellation_policy_id)
            ).scalar_one_or_none()
            if policy and policy.is_active and hours_before >= policy.min_hours_before_start:
                return policy, policy.cancellation_fee_percentage, policy.refund_percentage

        # 2. Query active policies for this booking type ordered by min_hours_before_start desc and priority desc
        b_type = getattr(booking, "booking_type", "SELF_DRIVE")
        policies = self.db.execute(
            select(CancellationPolicy)
            .where(
                CancellationPolicy.booking_type == b_type,
                CancellationPolicy.is_active == True,
            )
            .order_by(CancellationPolicy.min_hours_before_start.desc(), CancellationPolicy.priority.desc())
        ).scalars().all()

        for p in policies:
            if hours_before >= p.min_hours_before_start:
                return p, p.cancellation_fee_percentage, p.refund_percentage

        # 3. Documented defaults fallback if no matching policy in DB
        if hours_before >= Decimal("24.00"):
            return None, Decimal("10.00"), Decimal("90.00")
        elif hours_before >= Decimal("6.00"):
            return None, Decimal("25.00"), Decimal("75.00")
        else:
            return None, Decimal("50.00"), Decimal("50.00")

    def calculate_cancellation_refund(
        self,
        booking: Any,
        as_of_time: datetime | None = None
    ) -> dict[str, Any]:
        """
        Calculate authoritative cancellation fee and refundable amount explicitly.
        Avoids hardcoded 0% fees or 100% refunds.
        """
        now_utc = as_of_time or datetime.now(timezone.utc)
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=timezone.utc)
        start_utc = booking.start_time if booking.start_time.tzinfo else booking.start_time.replace(tzinfo=timezone.utc)
        hours_before = Decimal(str(max(0.0, (start_utc - now_utc).total_seconds() / 3600.0)))

        policy, fee_pct, refund_pct = self.resolve_cancellation_policy(booking, as_of_time=now_utc)

        amount_paid = getattr(booking, "amount_paid", Decimal("0.00")) or Decimal("0.00")
        if amount_paid <= Decimal("0.00"):
            cancellation_fee = Decimal("0.00")
            eligible_refund = Decimal("0.00")
        else:
            cancellation_fee = (amount_paid * (fee_pct / Decimal("100.00"))).quantize(Decimal("0.01"))
            # Eligible refund is remaining net paid capped to refund percentage
            eligible_refund = (amount_paid - cancellation_fee).quantize(Decimal("0.01"))
            if eligible_refund < Decimal("0.00"):
                eligible_refund = Decimal("0.00")

        return {
            "cancellation_fee": cancellation_fee,
            "eligible_refund": eligible_refund,
            "cancellation_fee_percentage": fee_pct,
            "refund_percentage": refund_pct,
            "policy_id": policy.id if policy else None,
            "policy_code": policy.policy_code if policy else "DEFAULT_POLICY",
            "hours_before_start": hours_before,
        }

    def process_refund(
        self,
        booking_id: uuid.UUID,
        amount: Decimal,
        reason: str,
        idempotency_key: str,
        allocations: list[RefundAllocationCreate] | None = None,
        actor_role: str = "SYSTEM",
        is_security_deposit_release: bool = False,
    ) -> Refund:
        """
        Execute a refund against a booking, allocating across one or more previous payments.
        Customer-initiated refunds require the booking to be CANCELLED with a valid refundable balance.
        Admins/System may issue operational refunds subject to strict financial balance validation.
        """
        if amount <= Decimal("0.00"):
            raise RefundError("Refund amount must be strictly greater than zero.")

        booking = self.booking_repo.get_by_id(booking_id, for_update=True)
        if not booking:
            raise RefundError(f"Booking '{booking_id}' not found.")

        normalized_role = (actor_role or "SYSTEM").strip().upper()
        if is_security_deposit_release:
            if booking.status not in ("COMPLETED", "CANCELLED"):
                raise RefundError(
                    f"Security deposit release is only permitted for COMPLETED or CANCELLED bookings (current status: '{booking.status}')."
                )
        elif normalized_role not in ("ADMIN", "SYSTEM") and booking.status != "CANCELLED":
            raise RefundError(
                f"Customer-initiated refunds are only permitted for CANCELLED bookings (current status: '{booking.status}')."
            )

        # Check existing refund with idempotency key
        existing_refund = self.payment_repo.get_refund_by_idempotency_key(idempotency_key)
        if existing_refund:
            if existing_refund.booking_id != booking.id:
                raise RefundError("Idempotency key already used for a different booking.")
            if existing_refund.amount != amount:
                raise RefundError(
                    f"Idempotency key already used with refund amount {existing_refund.amount}, cannot reuse for {amount}."
                )
            if existing_refund.status == RefundStatus.FAILED.value:
                raise RefundError(
                    f"Previous refund attempt with this idempotency key failed: {existing_refund.reason}. Use a new idempotency key to retry."
                )
            return existing_refund

        # Guard against pending post-trip damage inspection locking the deposit
        from app.models.trip import TripReturn
        trip_ret = self.db.execute(
            select(TripReturn).where(TripReturn.booking_id == booking.id)
        ).scalar_one_or_none()
        if trip_ret and trip_ret.damage_review_status == "PENDING_REVIEW":
            raise RefundError(
                "Cannot process refund or release security deposit while post-trip damage inspection is PENDING_REVIEW."
            )

        if booking.status == "COMPLETED" and booking.amount_due > Decimal("0.00") and not is_security_deposit_release:
            raise RefundError(
                f"Cannot issue refund while booking has unpaid post-trip charges due ({booking.amount_due})."
            )

        held_dep = getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")
        captured_dep = getattr(booking, "security_deposit_captured_amount", Decimal("0.00")) or Decimal("0.00")
        released_dep = getattr(booking, "security_deposit_released_amount", Decimal("0.00")) or Decimal("0.00")
        remaining_dep_held = max(Decimal("0.00"), held_dep - captured_dep - released_dep)

        if is_security_deposit_release and amount > remaining_dep_held:
            raise RefundExceedsPaymentError(
                f"Requested deposit release {amount} exceeds releasable deposit balance {remaining_dep_held}."
            )

        # Validate that refund does not exceed net refundable funds (excluding retained cancellation fee and captured deposit)
        retained_fee = (
            (getattr(booking, "cancellation_fee", Decimal("0.00")) or Decimal("0.00"))
            if booking.status == "CANCELLED"
            else Decimal("0.00")
        )
        available_to_refund = max(
            Decimal("0.00"),
            booking.amount_paid - retained_fee - captured_dep - booking.amount_refunded,
        )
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
            seen_pids = set()
            for a in allocations:
                if a.payment_id in seen_pids:
                    raise InvalidRefundAllocationError(
                        f"Duplicate payment_id '{a.payment_id}' found in refund allocations."
                    )
                seen_pids.add(a.payment_id)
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

        # Query current booking-level GL balances for LIABILITY_CUSTOMER_HOLD and LIABILITY_SECURITY_DEPOSIT
        from sqlalchemy import func
        from app.models.ledger import FinancialTransaction, FinancialTransactionLine

        def _acct_gl_balance(acct: str) -> Decimal:
            return max(
                Decimal("0.00"),
                self.db.execute(
                    select(
                        func.coalesce(
                            func.sum(FinancialTransactionLine.credit - FinancialTransactionLine.debit),
                            Decimal("0.00"),
                        )
                    )
                    .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
                    .where(
                        FinancialTransaction.booking_id == booking.id,
                        FinancialTransactionLine.account_code == acct,
                    )
                ).scalar_one(),
            )

        rem_hold_gl = _acct_gl_balance("LIABILITY_CUSTOMER_HOLD")
        rem_dep_gl = _acct_gl_balance("LIABILITY_SECURITY_DEPOSIT")

        # Validate each individual allocation and resolve exact GL liability split
        payment_map = {p.id: p for p in successful_payments}
        debit_by_account: dict[str, Decimal] = {}
        sim_rem_dep = rem_dep_gl
        hold_alloc_total = Decimal("0.00")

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

            if is_security_deposit_release:
                from_dep = min(alloc_amt, sim_rem_dep)
                if from_dep < alloc_amt:
                    raise RefundError(
                        f"Insufficient security deposit liability balance ({sim_rem_dep}) for deposit release {alloc_amt}."
                    )
                sim_rem_dep -= from_dep
                debit_by_account["LIABILITY_SECURITY_DEPOSIT"] = debit_by_account.get("LIABILITY_SECURITY_DEPOSIT", Decimal("0.00")) + from_dep
            elif payment.payment_stage == PaymentStage.SECURITY_DEPOSIT.value:
                sim_rem_dep = max(Decimal("0.00"), sim_rem_dep - alloc_amt)
                debit_by_account["LIABILITY_SECURITY_DEPOSIT"] = debit_by_account.get("LIABILITY_SECURITY_DEPOSIT", Decimal("0.00")) + alloc_amt
            elif booking.status == "CANCELLED":
                # Cancelled bookings refund held deposit and trip hold together
                p_dep_credited = self.db.execute(
                    select(func.coalesce(func.sum(FinancialTransactionLine.credit), Decimal("0.00")))
                    .join(FinancialTransaction, FinancialTransaction.id == FinancialTransactionLine.transaction_id)
                    .where(
                        FinancialTransaction.payment_id == p_id,
                        FinancialTransaction.transaction_type == FinancialTransactionType.CUSTOMER_PAYMENT.value,
                        FinancialTransactionLine.account_code == "LIABILITY_SECURITY_DEPOSIT",
                    )
                ).scalar_one()
                from_dep = min(alloc_amt, sim_rem_dep, p_dep_credited)
                from_hold = alloc_amt - from_dep
                sim_rem_dep -= from_dep
                if from_dep > Decimal("0.00"):
                    debit_by_account["LIABILITY_SECURITY_DEPOSIT"] = debit_by_account.get("LIABILITY_SECURITY_DEPOSIT", Decimal("0.00")) + from_dep
                if from_hold > Decimal("0.00"):
                    debit_by_account["LIABILITY_CUSTOMER_HOLD"] = debit_by_account.get("LIABILITY_CUSTOMER_HOLD", Decimal("0.00")) + from_hold
                    hold_alloc_total += from_hold
            else:
                # Non-cancellation operational refunds draw strictly from trip hold, keeping trust deposit isolated
                debit_by_account["LIABILITY_CUSTOMER_HOLD"] = debit_by_account.get("LIABILITY_CUSTOMER_HOLD", Decimal("0.00")) + alloc_amt
                hold_alloc_total += alloc_amt

        if hold_alloc_total > Decimal("0.00"):
            has_settlement = self.db.execute(
                select(FinancialTransaction.id).where(
                    FinancialTransaction.booking_id == booking.id,
                    FinancialTransaction.transaction_type == FinancialTransactionType.REVENUE_RECOGNITION.value,
                ).limit(1)
            ).scalar_one_or_none()
            if has_settlement and rem_hold_gl < hold_alloc_total:
                raise RefundError(
                    "Cannot issue gateway refund from customer hold after booking settlement has already recognized and released funds."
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
                    failed_refund = Refund(
                        booking_id=booking_id,
                        amount=amount,
                        currency="INR",
                        reason=f"{reason} [Gateway Error: {gw_res.error_message}]",
                        status=RefundStatus.FAILED.value,
                        gateway_refund_id=None,
                        idempotency_key=idempotency_key
                    )
                    self.payment_repo.create_refund(failed_refund)
                    self.db.flush()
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

        # Update booking projections and independent deposit release tracking
        booking.amount_refunded += amount
        booking.refund_amount = max(
            booking.refund_amount or Decimal("0.00"),
            booking.amount_refunded,
        )
        dep_debited = debit_by_account.get("LIABILITY_SECURITY_DEPOSIT", Decimal("0.00"))
        if dep_debited > Decimal("0.00") and held_dep > Decimal("0.00"):
            booking.security_deposit_released_amount = min(
                max(Decimal("0.00"), held_dep - captured_dep),
                released_dep + dep_debited,
            )
            if captured_dep > Decimal("0.00") and booking.security_deposit_released_amount > Decimal("0.00"):
                booking.deposit_status = "PARTIALLY_CAPTURED"
            elif booking.security_deposit_released_amount >= held_dep:
                booking.deposit_status = "RELEASED"
        FinancialCalculator.refresh_booking_balances(booking)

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

        # Recognize any retained cancellation fee on the General Ledger (idempotent per booking)
        if booking.status == "CANCELLED" and retained_fee > Decimal("0.00"):
            from sqlalchemy import func
            from app.models.ledger import FinancialTransaction, FinancialTransactionLine

            fee_ref = f"CANC_FEE_{booking.id.hex[:12]}"
            existing_fee_tx = self.db.execute(
                select(FinancialTransaction).where(
                    FinancialTransaction.booking_id == booking.id,
                    FinancialTransaction.reference_id == fee_ref,
                )
            ).scalar_one_or_none()
            if not existing_fee_tx:
                remaining_hold = _acct_gl_balance("LIABILITY_CUSTOMER_HOLD")
                remaining_dep_gl = _acct_gl_balance("LIABILITY_SECURITY_DEPOSIT")
                if remaining_hold + remaining_dep_gl >= retained_fee:
                    fee_from_hold = min(retained_fee, remaining_hold)
                    fee_from_dep = retained_fee - fee_from_hold
                    fee_lines: list[LedgerLineCreate] = []
                    if fee_from_hold > Decimal("0.00"):
                        fee_lines.append(
                            LedgerLineCreate(
                                account_code="LIABILITY_CUSTOMER_HOLD",
                                party_type=PartyType.CUSTOMER,
                                party_id=booking.customer_id,
                                debit=fee_from_hold,
                                credit=Decimal("0.00"),
                                currency="INR",
                            )
                        )
                    if fee_from_dep > Decimal("0.00"):
                        fee_lines.append(
                            LedgerLineCreate(
                                account_code="LIABILITY_SECURITY_DEPOSIT",
                                party_type=PartyType.CUSTOMER,
                                party_id=booking.customer_id,
                                debit=fee_from_dep,
                                credit=Decimal("0.00"),
                                currency="INR",
                            )
                        )
                        booking.security_deposit_captured_amount = min(
                            held_dep,
                            (getattr(booking, "security_deposit_captured_amount", Decimal("0.00")) or Decimal("0.00")) + fee_from_dep,
                        )
                    fee_lines.append(
                        LedgerLineCreate(
                            account_code="REVENUE_PLATFORM_COMMISSION",
                            party_type=PartyType.PLATFORM,
                            party_id=None,
                            debit=Decimal("0.00"),
                            credit=retained_fee,
                            currency="INR",
                        )
                    )
                    fee_tx = FinancialTransactionCreate(
                        transaction_type=FinancialTransactionType.SETTLEMENT_ADJUSTMENT,
                        reference_id=fee_ref,
                        description=f"Cancellation fee revenue recognition for booking {booking_id}",
                        currency="INR",
                        booking_id=booking_id,
                        lines=fee_lines,
                    )
                    self.ledger_service.post_transaction(fee_tx)
                    self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        NotificationService(self.db).safe_dispatch(
            user_id=booking.customer_id,
            event_type=NotificationEventType.REFUND_UPDATED,
            context={
                "booking_ref": booking.id.hex[:8].upper(),
                "amount": str(refund.amount),
                "refund_status": refund.status,
            },
            idempotency_key=f"refund_updated:{refund.id}:{refund.status}",
        )
        return refund

    def release_security_deposit(
        self,
        booking_id: uuid.UUID,
        actor_role: str = "SYSTEM",
        idempotency_key: str | None = None,
        reason: str = "Automatic post-trip security deposit release",
    ) -> Refund | None:
        """
        Idempotently release any remaining uncaptured security deposit back to the customer
        through the existing gateway refund workflow.
        Never releases deposits that are captured, already released, or awaiting damage review.
        """
        booking = self.booking_repo.get_by_id(booking_id, for_update=True)
        if not booking:
            raise RefundError(f"Booking '{booking_id}' not found.")

        held = getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")
        captured = getattr(booking, "security_deposit_captured_amount", Decimal("0.00")) or Decimal("0.00")
        released = getattr(booking, "security_deposit_released_amount", Decimal("0.00")) or Decimal("0.00")
        remaining = max(Decimal("0.00"), held - captured - released)

        if held <= Decimal("0.00"):
            booking.deposit_status = "NONE"
            self.db.flush()
            return None

        if remaining <= Decimal("0.00"):
            if captured > Decimal("0.00") and released > Decimal("0.00"):
                booking.deposit_status = "PARTIALLY_CAPTURED"
            elif captured > Decimal("0.00"):
                booking.deposit_status = "CAPTURED"
            else:
                booking.deposit_status = "RELEASED"
            self.db.flush()
            return None

        idem_key = idempotency_key or f"dep_release_{booking.id}"
        return self.process_refund(
            booking_id=booking.id,
            amount=remaining,
            reason=reason,
            idempotency_key=idem_key,
            actor_role=actor_role,
            is_security_deposit_release=True,
        )
