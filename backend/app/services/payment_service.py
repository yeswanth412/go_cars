from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import (
    PaymentAlreadyProcessedError,
    PaymentGatewayError,
    PaymentValidationError,
)
from app.gateways.base import PaymentGatewayAdapter
from app.gateways.factory import get_gateway_adapter
from app.gateways.mock import MockPaymentGateway
from app.models.booking import Booking
from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
)
from app.models.payment import Payment
from app.repositories.booking_repo import BookingRepository
from app.repositories.payment_repo import PaymentRepository
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate
from app.services.financial_calculator import FinancialCalculator
from app.services.idempotency_service import IdempotencyService
from app.services.ledger_service import LedgerService


class PaymentService:
    """
    Service managing payment lifecycle, gateway orchestration, and double-entry accounting.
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
        self.idempotency_service = IdempotencyService(db)
        self._custom_adapter = gateway_adapter is not None
        self.gateway_adapter = gateway_adapter or get_gateway_adapter()

    def is_payment_expired(self, payment: Payment) -> bool:
        """
        Check if a pending payment intent has exceeded the configured timeout window.
        """
        if payment.status != PaymentStatus.PENDING.value:
            return False
        created_at = payment.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        timeout = timedelta(minutes=settings.payment_pending_timeout_minutes)
        return (now - created_at) > timeout

    def expire_pending_payment(
        self,
        payment_id: uuid.UUID,
        reason: str = "Payment pending window expired"
    ) -> Payment:
        """
        Safely expire a pending payment and release vehicle availability if the booking
        is in PENDING or AWAITING_PAYMENT status.
        """
        locked_payment = self.payment_repo.get_payment_by_id(payment_id, for_update=True)
        if not locked_payment:
            raise PaymentValidationError(f"Payment '{payment_id}' not found.")

        if locked_payment.status != PaymentStatus.PENDING.value:
            return locked_payment

        locked_payment.status = PaymentStatus.CANCELLED.value
        booking = self.booking_repo.get_by_id(locked_payment.booking_id, for_update=True)
        if booking and booking.status in ("PENDING", "AWAITING_PAYMENT"):
            booking.cancelled_at = datetime.now(timezone.utc)
            booking.cancellation_reason = reason
            from app.services.booking_service import record_booking_status_transition
            record_booking_status_transition(
                db=self.db,
                booking=booking,
                to_status="CANCELLED",
                changed_by_user_id=None,
                reason=reason,
            )

        self.db.flush()
        return locked_payment

    def expire_stale_pending_payments(
        self,
        max_age_minutes: int | None = None,
        limit: int = 100
    ) -> list[Payment]:
        """
        Sweep and expire all pending payments exceeding the timeout threshold.
        Releases booking availability by transitioning unconfirmed bookings to CANCELLED.
        Uses a bounded limit (default 100) to ensure deterministic transaction size in production sweeps.
        """
        age_limit = max_age_minutes if max_age_minutes is not None else settings.payment_pending_timeout_minutes
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=age_limit)

        stmt = (
            select(Payment.id)
            .where(
                Payment.status == PaymentStatus.PENDING.value,
                Payment.created_at < cutoff
            )
            .limit(limit)
        )
        stale_ids = self.db.execute(stmt).scalars().all()
        expired: list[Payment] = []
        for pid in stale_ids:
            exp_p = self.expire_pending_payment(pid, reason="Payment pending window expired")
            expired.append(exp_p)
        return expired

    def initiate_online_payment(
        self,
        booking_id: uuid.UUID,
        user_id: int,
        stage: PaymentStage,
        gateway: PaymentGateway,
        idempotency_key: str,
        payment_method: str | None = None,
    ) -> Payment:
        """
        Step 1: Initiate an online payment intent with the external gateway.
        Calculates authoritative amount from booking state; never trusts client amount.
        """
        if isinstance(stage, str):
            stage = PaymentStage(stage)
        if isinstance(gateway, str):
            gateway = PaymentGateway(gateway)

        booking = self.booking_repo.get_by_id(booking_id, for_update=False)
        if not booking:
            raise PaymentValidationError(f"Booking '{booking_id}' not found.")

        if booking.status == "CANCELLED":
            raise PaymentValidationError("Cannot initiate payment for a cancelled booking.")

        if booking.status == "COMPLETED":
            if stage != PaymentStage.POST_TRIP or booking.amount_due <= Decimal("0.00"):
                raise PaymentValidationError("Completed bookings can only initiate POST_TRIP payments for unpaid excess charges.")

        if booking.customer_id != user_id:
            raise PaymentValidationError("Only the booking customer can initiate payments.")

        if gateway == PaymentGateway.OFFLINE_DRIVER:
            raise PaymentValidationError("OFFLINE_DRIVER gateway is not valid for online payment initiation.")

        # Check existing payment by idempotency key
        existing_payment = self.payment_repo.get_payment_by_idempotency_key(idempotency_key)
        if existing_payment:
            if existing_payment.booking_id != booking.id or existing_payment.user_id != user_id:
                raise PaymentValidationError("Idempotency key already used for a different booking or user.")
            if existing_payment.payment_stage != stage.value or existing_payment.payment_gateway != gateway.value:
                raise PaymentValidationError("Idempotency key already used for different payment parameters.")
            return existing_payment

        if stage == PaymentStage.ADVANCE_20 and booking.amount_paid > Decimal("0.00"):
            raise PaymentValidationError("Advance payment has already been made for this booking.")

        if stage == PaymentStage.SECURITY_DEPOSIT and (getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")) >= (booking.security_deposit_amount or Decimal("0.00")):
            raise PaymentValidationError("Security deposit has already been collected for this booking.")

        # Derive amount server-side
        required_amount = FinancialCalculator.calculate_payment_amount_for_stage(booking, stage)
        if required_amount <= Decimal("0.00"):
            raise PaymentValidationError(f"No payment amount due for stage {stage.value}.")

        # Select adapter (respect custom injected adapter, else resolve for requested gateway)
        adapter = self.gateway_adapter
        if not self._custom_adapter and gateway != PaymentGateway.OFFLINE_DRIVER:
            adapter = get_gateway_adapter(gateway.value)

        # Create gateway order outside database row lock
        gateway_res = adapter.create_order(
            amount=required_amount,
            currency="INR",
            idempotency_key=idempotency_key,
            metadata={"booking_id": str(booking_id), "user_id": user_id, "stage": stage.value}
        )

        payment = Payment(
            booking_id=booking.id,
            user_id=user_id,
            amount=required_amount,
            currency="INR",
            payment_stage=stage.value,
            payment_gateway=gateway.value,
            payment_method=payment_method,
            status=PaymentStatus.PENDING.value,
            gateway_order_id=gateway_res.order_id,
            idempotency_key=idempotency_key,
            gateway_response=gateway_res.raw_response
        )
        return self.payment_repo.create_payment(payment)

    def confirm_online_payment(
        self,
        payment_id: uuid.UUID,
        gateway_payment_id: str,
        gateway_order_id: str | None = None,
        gateway_signature: str | None = None,
        verified_by_webhook: bool = False,
    ) -> Payment:
        """
        Step 2: Verify gateway capture and atomically post to General Ledger & update Booking.
        Outbound gateway verification call is performed without holding database row locks.
        """
        # Initial status inspection without row lock
        payment = self.payment_repo.get_payment_by_id(payment_id, for_update=False)
        if not payment:
            raise PaymentValidationError(f"Payment '{payment_id}' not found.")

        if payment.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value:
            raise PaymentValidationError("Cannot confirm offline driver payment through online gateway confirmation.")

        if payment.status == PaymentStatus.SUCCESSFUL.value:
            if payment.gateway_payment_id and payment.gateway_payment_id != gateway_payment_id:
                raise PaymentValidationError(
                    f"Payment '{payment_id}' is already confirmed with gateway_payment_id '{payment.gateway_payment_id}', cannot confirm with '{gateway_payment_id}'."
                )
            return payment
        if payment.status in (PaymentStatus.FAILED.value, PaymentStatus.CANCELLED.value):
            raise PaymentAlreadyProcessedError(f"Payment is already in terminal state: {payment.status}.")

        # Check if pending payment has timed out
        if self.is_payment_expired(payment):
            self.expire_pending_payment(
                payment.id,
                reason=f"Payment pending window expired ({settings.payment_pending_timeout_minutes}m limit)"
            )
            raise PaymentValidationError(
                f"Payment '{payment_id}' has expired (timeout limit {settings.payment_pending_timeout_minutes} minutes) and cannot be confirmed."
            )

        # Razorpay checkout confirmations must supply a non-empty gateway signature unless
        # already verified cryptographically via webhook signature + payload amount check.
        if (
            payment.payment_gateway == PaymentGateway.RAZORPAY.value
            and not verified_by_webhook
            and (not gateway_signature or not gateway_signature.strip())
        ):
            raise PaymentValidationError(
                "Razorpay payment confirmation requires a non-empty gateway_signature."
            )

        # Select adapter (respect custom injected adapter, else resolve for stored gateway)
        adapter = self.gateway_adapter
        if not self._custom_adapter and payment.payment_gateway != PaymentGateway.OFFLINE_DRIVER.value:
            adapter = get_gateway_adapter(payment.payment_gateway)

        # Verify gateway execution outside database row locks
        effective_order_id = gateway_order_id or payment.gateway_order_id
        if verified_by_webhook and payment.payment_gateway == PaymentGateway.RAZORPAY.value:
            verify_res = None
        else:
            try:
                verify_res = adapter.verify_payment(
                    gateway_payment_id=gateway_payment_id,
                    gateway_order_id=effective_order_id,
                    expected_amount=payment.amount,
                    signature=gateway_signature,
                )
            except TypeError as err:
                if "signature" in str(err):
                    verify_res = adapter.verify_payment(
                        gateway_payment_id=gateway_payment_id,
                        gateway_order_id=effective_order_id,
                        expected_amount=payment.amount,
                    )
                else:
                    raise

        # Acquire exclusive row locks for internal atomic state update & GL posting
        locked_payment = self.payment_repo.get_payment_by_id(payment_id, for_update=True)
        if not locked_payment:
            raise PaymentValidationError(f"Payment '{payment_id}' not found.")

        if locked_payment.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value:
            raise PaymentValidationError("Cannot confirm offline driver payment through online gateway confirmation.")

        if locked_payment.status == PaymentStatus.SUCCESSFUL.value:
            if locked_payment.gateway_payment_id and locked_payment.gateway_payment_id != gateway_payment_id:
                raise PaymentValidationError(
                    f"Payment '{payment_id}' is already confirmed with gateway_payment_id '{locked_payment.gateway_payment_id}', cannot confirm with '{gateway_payment_id}'."
                )
            return locked_payment
        if locked_payment.status in (PaymentStatus.FAILED.value, PaymentStatus.CANCELLED.value):
            raise PaymentAlreadyProcessedError(f"Payment is already in terminal state: {locked_payment.status}.")

        if self.is_payment_expired(locked_payment):
            locked_payment.status = PaymentStatus.CANCELLED.value
            b = self.booking_repo.get_by_id(locked_payment.booking_id, for_update=True)
            if b and b.status in ("PENDING", "AWAITING_PAYMENT"):
                exp_reason = f"Payment pending window expired ({settings.payment_pending_timeout_minutes}m limit)"
                b.cancelled_at = datetime.now(timezone.utc)
                b.cancellation_reason = exp_reason
                from app.services.booking_service import record_booking_status_transition
                record_booking_status_transition(
                    db=self.db,
                    booking=b,
                    to_status="CANCELLED",
                    changed_by_user_id=None,
                    reason=exp_reason,
                )
            self.db.flush()
            raise PaymentValidationError(
                f"Payment '{payment_id}' has expired (timeout limit {settings.payment_pending_timeout_minutes} minutes) and cannot be confirmed."
            )

        if verify_res is not None and not verify_res.success:
            err_msg = verify_res.error_message or "Gateway verification failed"
            locked_payment.status = PaymentStatus.FAILED.value
            locked_payment.failure_reason = err_msg[:255]
            locked_payment.gateway_payment_id = gateway_payment_id
            locked_payment.gateway_response = verify_res.raw_response
            self.db.flush()
            from app.services.notification_service import NotificationService
            from app.models.enums import NotificationEventType
            NotificationService(self.db).safe_dispatch(
                user_id=locked_payment.user_id,
                event_type=NotificationEventType.PAYMENT_FAILED,
                context={
                    "booking_ref": locked_payment.booking_id.hex[:8].upper(),
                    "amount": str(locked_payment.amount),
                    "reason": err_msg,
                },
                idempotency_key=f"payment_failed:{locked_payment.id}",
            )
            raise PaymentGatewayError(err_msg)

        # Verify server-expected amount against gateway response
        if verify_res is not None and verify_res.amount is not None and verify_res.amount != locked_payment.amount:
            err_msg = (
                f"Gateway verified amount ({verify_res.amount}) does not match expected payment amount ({locked_payment.amount})."
            )
            locked_payment.status = PaymentStatus.FAILED.value
            locked_payment.failure_reason = err_msg[:255]
            locked_payment.gateway_payment_id = gateway_payment_id
            locked_payment.gateway_response = verify_res.raw_response
            self.db.flush()
            raise PaymentGatewayError(err_msg)

        # Verify gateway order identifier consistency if provided
        if verify_res is not None and verify_res.gateway_order_id and locked_payment.gateway_order_id and verify_res.gateway_order_id != locked_payment.gateway_order_id:
            err_msg = (
                f"Gateway order ID ({verify_res.gateway_order_id}) does not match payment order ID ({locked_payment.gateway_order_id})."
            )
            locked_payment.status = PaymentStatus.FAILED.value
            locked_payment.failure_reason = err_msg[:255]
            locked_payment.gateway_payment_id = gateway_payment_id
            locked_payment.gateway_response = verify_res.raw_response
            self.db.flush()
            raise PaymentGatewayError(err_msg)

        # Mark payment successful
        locked_payment.status = PaymentStatus.SUCCESSFUL.value
        locked_payment.gateway_payment_id = gateway_payment_id
        locked_payment.gateway_response = (
            verify_res.raw_response
            if verify_res is not None
            else {
                **(locked_payment.gateway_response or {}),
                "status": "captured",
                "gateway": locked_payment.payment_gateway,
                "gateway_payment_id": gateway_payment_id,
                "gateway_order_id": effective_order_id,
                "verified_via": "webhook",
            }
        )

        # Update booking projections under row lock
        booking = self.booking_repo.get_by_id(locked_payment.booking_id, for_update=True)
        if not booking:
            raise PaymentValidationError(f"Associated booking '{locked_payment.booking_id}' not found.")

        if booking.status == "CANCELLED":
            locked_payment.status = PaymentStatus.FAILED.value
            self.db.flush()
            raise PaymentValidationError(f"Cannot confirm payment for a CANCELLED booking '{booking.id}'.")

        if booking.status == "COMPLETED" and locked_payment.payment_stage != PaymentStage.POST_TRIP.value:
            locked_payment.status = PaymentStatus.FAILED.value
            self.db.flush()
            raise PaymentValidationError(
                f"Cannot confirm non-POST_TRIP payment for already COMPLETED booking '{booking.id}'."
            )

        if booking.amount_paid + locked_payment.amount > booking.customer_obligation_amount:
            raise PaymentValidationError(
                f"Payment amount {locked_payment.amount} would cause total paid "
                f"to exceed customer obligation {booking.customer_obligation_amount}."
            )

        prev_paid = booking.amount_paid
        prev_dep_held = getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")

        booking.amount_collected_by_gocars += locked_payment.amount
        FinancialCalculator.refresh_booking_balances(booking)

        if booking.status in ("PENDING", "AWAITING_PAYMENT"):
            from app.services.booking_service import record_booking_status_transition
            record_booking_status_transition(
                db=self.db,
                booking=booking,
                to_status="CONFIRMED",
                changed_by_user_id=locked_payment.user_id,
                reason=f"Online payment confirmed ({locked_payment.payment_stage})",
            )

        # Isolate security deposit portion into LIABILITY_SECURITY_DEPOSIT and trip portion into LIABILITY_CUSTOMER_HOLD
        contracted_deposit = getattr(booking, "security_deposit_amount", Decimal("0.00")) or Decimal("0.00")
        needed_deposit = max(Decimal("0.00"), contracted_deposit - prev_dep_held)
        deposit_part = Decimal("0.00")
        hold_part = locked_payment.amount

        if locked_payment.payment_stage == PaymentStage.SECURITY_DEPOSIT.value:
            deposit_part = locked_payment.amount
            hold_part = Decimal("0.00")
        elif locked_payment.payment_stage in (PaymentStage.FULL_100.value, PaymentStage.REMAINING.value) and needed_deposit > Decimal("0.00"):
            trip_subtotal = max(
                Decimal("0.00"),
                booking.base_rental_amount
                + booking.driver_charge
                - booking.promotional_discount
                + booking.platform_fee,
            )
            prev_trip_covered = max(Decimal("0.00"), prev_paid - prev_dep_held)
            remaining_trip = max(Decimal("0.00"), trip_subtotal - prev_trip_covered)
            hold_for_trip = min(locked_payment.amount, remaining_trip)
            deposit_part = min(needed_deposit, max(Decimal("0.00"), locked_payment.amount - hold_for_trip))
            hold_part = locked_payment.amount - deposit_part

        if deposit_part > Decimal("0.00"):
            booking.security_deposit_held_amount = prev_dep_held + min(deposit_part, needed_deposit) if needed_deposit > Decimal("0.00") else prev_dep_held + deposit_part
            if getattr(booking, "deposit_status", "NONE") == "NONE":
                booking.deposit_status = "HELD"

        gl_lines: list[LedgerLineCreate] = [
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=locked_payment.amount,
                credit=Decimal("0.00"),
                currency=locked_payment.currency
            )
        ]
        if hold_part > Decimal("0.00"):
            gl_lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_CUSTOMER_HOLD",
                    party_type=PartyType.CUSTOMER,
                    party_id=locked_payment.user_id,
                    debit=Decimal("0.00"),
                    credit=hold_part,
                    currency=locked_payment.currency
                )
            )
        if deposit_part > Decimal("0.00"):
            gl_lines.append(
                LedgerLineCreate(
                    account_code="LIABILITY_SECURITY_DEPOSIT",
                    party_type=PartyType.CUSTOMER,
                    party_id=locked_payment.user_id,
                    debit=Decimal("0.00"),
                    credit=deposit_part,
                    currency=locked_payment.currency
                )
            )

        # Atomically post to General Ledger
        tx_data = FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"PAY_{locked_payment.id.hex[:12]}",
            description=f"Online customer payment capture for booking {booking.id}",
            currency=locked_payment.currency,
            booking_id=booking.id,
            payment_id=locked_payment.id,
            lines=gl_lines,
        )
        self.ledger_service.post_transaction(tx_data)
        self.db.flush()

        # If this was a POST_TRIP excess payment on a COMPLETED booking, recognize collected post-trip revenue & owner adjustment
        if locked_payment.payment_stage == PaymentStage.POST_TRIP.value:
            from app.services.trip_service import TripService
            TripService(self.db).recognize_post_trip_payment(
                booking=booking,
                payment=locked_payment,
            )
            self.db.flush()

        from app.services.notification_service import NotificationService
        from app.models.enums import NotificationEventType
        notif_svc = NotificationService(self.db)
        notif_svc.safe_dispatch(
            user_id=locked_payment.user_id,
            event_type=NotificationEventType.PAYMENT_SUCCESS,
            context={
                "booking_ref": booking.id.hex[:8].upper(),
                "amount": str(locked_payment.amount),
                "payment_ref": locked_payment.gateway_payment_id or locked_payment.id.hex[:10],
            },
            idempotency_key=f"payment_success:{locked_payment.id}",
        )
        if booking.status == "CONFIRMED":
            notif_svc.safe_dispatch(
                user_id=booking.customer_id,
                event_type=NotificationEventType.BOOKING_CONFIRMED,
                context={
                    "booking_ref": booking.id.hex[:8].upper(),
                    "booking_type": booking.booking_type,
                    "pickup_location": booking.pickup_location,
                },
                idempotency_key=f"booking_confirmed:{booking.id}",
            )
        return locked_payment

    def process_demo_payment_outcome(
        self,
        payment_id: uuid.UUID,
        outcome: str,
        payment_method: str | None = None,
        failure_reason: str | None = None,
    ) -> Payment:
        """
        Process explicit simulated demo outcomes ('SUCCESS', 'FAILED', 'CANCELLED', 'PENDING')
        against a MOCK gateway payment intent. Never touches real payment providers.
        """
        if settings.environment.lower() == "production" or settings.payment_gateway_provider.upper() != "MOCK":
            raise PaymentValidationError("Demo payment simulation is disabled when live payment mode is active.")

        locked_payment = self.payment_repo.get_payment_by_id(payment_id, for_update=True)
        if not locked_payment:
            raise PaymentValidationError(f"Payment '{payment_id}' not found.")

        if locked_payment.payment_gateway != PaymentGateway.MOCK.value:
            raise PaymentValidationError("Demo outcome simulation is only supported for MOCK payments.")

        outcome_upper = outcome.strip().upper()
        if payment_method:
            locked_payment.payment_method = payment_method

        # Terminal state protection (except idempotent SUCCESS replay on already-successful payment)
        if locked_payment.status in (PaymentStatus.FAILED.value, PaymentStatus.CANCELLED.value):
            raise PaymentAlreadyProcessedError(
                f"Payment '{payment_id}' is already in terminal state '{locked_payment.status}'. Please start a new payment attempt."
            )
        if locked_payment.status == PaymentStatus.SUCCESSFUL.value:
            if outcome_upper == "SUCCESS":
                return locked_payment
            raise PaymentAlreadyProcessedError(
                f"Payment '{payment_id}' has already been confirmed and cannot be altered to '{outcome_upper}'."
            )

        if outcome_upper == "SUCCESS":
            demo_ref = locked_payment.gateway_payment_id or f"demo_pay_{locked_payment.id.hex[:12]}"
            self.db.flush()
            return self.confirm_online_payment(
                payment_id=locked_payment.id,
                gateway_payment_id=demo_ref,
                gateway_order_id=locked_payment.gateway_order_id,
            )

        if outcome_upper == "FAILED":
            reason = (failure_reason or "Demo payment authorization failed (simulated decline).").strip()[:255]
            locked_payment.status = PaymentStatus.FAILED.value
            locked_payment.failure_reason = reason
            locked_payment.gateway_payment_id = locked_payment.gateway_payment_id or f"demo_fail_{locked_payment.id.hex[:10]}"
            locked_payment.gateway_response = {
                **(locked_payment.gateway_response or {}),
                "status": "failed",
                "demo_outcome": "FAILED",
                "reason": reason,
                "payment_method": locked_payment.payment_method,
            }
            self.db.flush()
            from app.services.notification_service import NotificationService
            from app.models.enums import NotificationEventType
            NotificationService(self.db).safe_dispatch(
                user_id=locked_payment.user_id,
                event_type=NotificationEventType.PAYMENT_FAILED,
                context={
                    "booking_ref": locked_payment.booking_id.hex[:8].upper(),
                    "amount": str(locked_payment.amount),
                    "reason": reason,
                },
                idempotency_key=f"payment_failed:{locked_payment.id}",
            )
            return locked_payment

        if outcome_upper == "CANCELLED":
            reason = (failure_reason or "Customer cancelled demo checkout before completion.").strip()[:255]
            locked_payment.status = PaymentStatus.CANCELLED.value
            locked_payment.failure_reason = reason
            locked_payment.gateway_response = {
                **(locked_payment.gateway_response or {}),
                "status": "cancelled",
                "demo_outcome": "CANCELLED",
                "reason": reason,
                "payment_method": locked_payment.payment_method,
            }
            self.db.flush()
            return locked_payment

        if outcome_upper == "PENDING":
            pending_note = (failure_reason or "Awaiting asynchronous demo bank confirmation.").strip()[:255]
            locked_payment.status = PaymentStatus.PENDING.value
            locked_payment.failure_reason = pending_note
            locked_payment.gateway_response = {
                **(locked_payment.gateway_response or {}),
                "status": "pending",
                "demo_outcome": "PENDING",
                "reason": pending_note,
                "payment_method": locked_payment.payment_method,
            }
            self.db.flush()
            return locked_payment

        raise PaymentValidationError(f"Unsupported demo outcome '{outcome}'.")

    def record_direct_driver_collection(
        self,
        booking_id: uuid.UUID,
        driver_user_id: int,
        idempotency_key: str,
        collected_amount: Decimal | None = None
    ) -> Payment:
        """
        Record offline direct cash collection by a driver partner.
        
        Preserves Approved Rules:
        - Customer obligation remains unchanged.
        - amount_collected_by_driver increases.
        - amount_collected_by_gocars remains unchanged.
        - amount_due decreases to 0.00 (or remaining balance).
        - GoCars platform fee becomes driver receivable on ASSET_AR_DRIVER.
        """
        booking = self.booking_repo.get_by_id(booking_id, for_update=True)
        if not booking:
            raise PaymentValidationError(f"Booking '{booking_id}' not found.")

        if booking.status == "CANCELLED":
            raise PaymentValidationError("Cannot record driver collection for a cancelled booking.")

        if booking.booking_type != "WITH_DRIVER":
            raise PaymentValidationError("Direct driver collection is only permitted for WITH_DRIVER bookings.")

        if booking.driver_id != driver_user_id:
            raise PaymentValidationError("Only the assigned driver can collect payment for this booking.")

        existing = self.payment_repo.get_payment_by_idempotency_key(idempotency_key)
        if existing:
            if existing.booking_id != booking.id or existing.user_id != booking.customer_id:
                raise PaymentValidationError("Idempotency key already used for a different booking or user.")
            if collected_amount is not None and existing.amount != collected_amount:
                raise PaymentValidationError("Idempotency key already used with a different collection amount.")
            return existing

        amount_to_collect = (
            collected_amount if collected_amount is not None
            else booking.amount_due
        )

        if amount_to_collect <= Decimal("0.00"):
            raise PaymentValidationError("No balance remains due for driver collection.")

        if amount_to_collect > booking.amount_due:
            raise PaymentValidationError(
                f"Collection amount {amount_to_collect} exceeds booking amount due {booking.amount_due}."
            )

        payment = Payment(
            booking_id=booking.id,
            user_id=booking.customer_id,
            amount=amount_to_collect,
            currency="INR",
            payment_stage=PaymentStage.REMAINING.value,
            payment_gateway=PaymentGateway.OFFLINE_DRIVER.value,
            status=PaymentStatus.SUCCESSFUL.value,
            idempotency_key=idempotency_key,
            gateway_response={"driver_user_id": driver_user_id, "mode": "CASH"}
        )
        self.payment_repo.create_payment(payment)

        # Platform commission receivable accounting
        # Commission is recognized as receivable from the driver partner (ASSET_AR_DRIVER)
        commission_already_accrued = min(booking.platform_fee, booking.amount_collected_by_driver)
        remaining_commission = max(Decimal("0.00"), booking.platform_fee - commission_already_accrued)
        commission_due = min(remaining_commission, amount_to_collect)

        # Update booking projections
        booking.amount_collected_by_driver += amount_to_collect
        FinancialCalculator.refresh_booking_balances(booking)

        if commission_due > Decimal("0.00"):
            tx_data = FinancialTransactionCreate(
                transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
                reference_id=f"DRV_COLL_{payment.id.hex[:12]}",
                description=f"Platform commission receivable from driver for cash collection on booking {booking.id}",
                currency="INR",
                booking_id=booking.id,
                payment_id=payment.id,
                lines=[
                    LedgerLineCreate(
                        account_code="ASSET_AR_DRIVER",
                        party_type=PartyType.DRIVER,
                        party_id=driver_user_id,
                        debit=commission_due,
                        credit=Decimal("0.00"),
                        currency="INR"
                    ),
                    LedgerLineCreate(
                        account_code="REVENUE_PLATFORM_COMMISSION",
                        party_type=PartyType.PLATFORM,
                        debit=Decimal("0.00"),
                        credit=commission_due,
                        currency="INR"
                    )
                ]
            )
            self.ledger_service.post_transaction(tx_data)

        self.db.flush()
        return payment
