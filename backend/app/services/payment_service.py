from decimal import Decimal
import uuid
from typing import Any
from sqlalchemy.orm import Session

from app.core.exceptions import (
    PaymentAlreadyProcessedError,
    PaymentGatewayError,
    PaymentValidationError,
)
from app.gateways.base import PaymentGatewayAdapter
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
        self.gateway_adapter = gateway_adapter or MockPaymentGateway()

    def initiate_online_payment(
        self,
        booking_id: uuid.UUID,
        user_id: int,
        stage: PaymentStage,
        gateway: PaymentGateway,
        idempotency_key: str
    ) -> Payment:
        """
        Step 1: Initiate an online payment intent with the external gateway.
        Calculates authoritative amount from booking state; never trusts client amount.
        """
        booking = self.booking_repo.get_by_id(booking_id, for_update=True)
        if not booking:
            raise PaymentValidationError(f"Booking '{booking_id}' not found.")

        if booking.customer_id != user_id:
            raise PaymentValidationError("Only the booking customer can initiate payments.")

        # Check existing payment by idempotency key
        existing_payment = self.payment_repo.get_payment_by_idempotency_key(idempotency_key)
        if existing_payment:
            return existing_payment

        # Derive amount server-side
        required_amount = FinancialCalculator.calculate_payment_amount_for_stage(booking, stage)
        if required_amount <= Decimal("0.00"):
            raise PaymentValidationError(f"No payment amount due for stage {stage.value}.")

        # Create gateway order outside database transaction boundary
        gateway_res = self.gateway_adapter.create_order(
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
            status=PaymentStatus.PENDING.value,
            gateway_order_id=gateway_res.order_id,
            idempotency_key=idempotency_key,
            gateway_response=gateway_res.raw_response
        )
        return self.payment_repo.create_payment(payment)

    def confirm_online_payment(
        self,
        payment_id: uuid.UUID,
        gateway_payment_id: str
    ) -> Payment:
        """
        Step 2: Verify gateway capture and atomically post to General Ledger & update Booking.
        """
        payment = self.payment_repo.get_payment_by_id(payment_id, for_update=True)
        if not payment:
            raise PaymentValidationError(f"Payment '{payment_id}' not found.")

        if payment.status == PaymentStatus.SUCCESSFUL.value:
            return payment
        if payment.status in (PaymentStatus.FAILED.value, PaymentStatus.CANCELLED.value):
            raise PaymentAlreadyProcessedError(f"Payment is already in terminal state: {payment.status}.")

        # Verify gateway execution
        verify_res = self.gateway_adapter.verify_payment(
            gateway_payment_id=gateway_payment_id,
            gateway_order_id=payment.gateway_order_id,
            expected_amount=payment.amount
        )

        if not verify_res.success:
            payment.status = PaymentStatus.FAILED.value
            payment.gateway_payment_id = gateway_payment_id
            payment.gateway_response = verify_res.raw_response
            self.db.flush()
            raise PaymentGatewayError(verify_res.error_message or "Gateway verification failed.")

        # Mark payment successful
        payment.status = PaymentStatus.SUCCESSFUL.value
        payment.gateway_payment_id = gateway_payment_id
        payment.gateway_response = verify_res.raw_response

        # Update booking projections
        booking = self.booking_repo.get_by_id(payment.booking_id, for_update=True)
        if not booking:
            raise PaymentValidationError(f"Associated booking '{payment.booking_id}' not found.")

        booking.amount_collected_by_gocars += payment.amount
        FinancialCalculator.refresh_booking_balances(booking)

        # Target account based on payment stage
        credit_account = (
            "LIABILITY_SECURITY_DEPOSIT"
            if payment.payment_stage == PaymentStage.SECURITY_DEPOSIT.value
            else "LIABILITY_CUSTOMER_HOLD"
        )

        # Atomically post to General Ledger
        tx_data = FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
            reference_id=f"PAY_{payment.id.hex[:12]}",
            description=f"Online customer payment capture for booking {booking.id}",
            currency=payment.currency,
            booking_id=booking.id,
            payment_id=payment.id,
            lines=[
                LedgerLineCreate(
                    account_code="ASSET_CASH_GATEWAY",
                    party_type=PartyType.GATEWAY,
                    debit=payment.amount,
                    credit=Decimal("0.00"),
                    currency=payment.currency
                ),
                LedgerLineCreate(
                    account_code=credit_account,
                    party_type=PartyType.CUSTOMER,
                    party_id=payment.user_id,
                    debit=Decimal("0.00"),
                    credit=payment.amount,
                    currency=payment.currency
                )
            ]
        )
        self.ledger_service.post_transaction(tx_data)
        self.db.flush()
        return payment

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

        existing = self.payment_repo.get_payment_by_idempotency_key(idempotency_key)
        if existing:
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

        # Update booking projections
        booking.amount_collected_by_driver += amount_to_collect
        FinancialCalculator.refresh_booking_balances(booking)

        # Platform commission receivable accounting
        # Commission is recognized as receivable from the driver partner (ASSET_AR_DRIVER)
        commission_due = min(booking.platform_fee, amount_to_collect)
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
