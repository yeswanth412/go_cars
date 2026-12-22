from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import PaymentValidationError
from app.gateways.base import PaymentGatewayAdapter
from app.gateways.factory import get_gateway_adapter
from app.models.enums import PaymentGateway, PaymentStatus
from app.models.payment import Payment
from app.repositories.payment_repo import PaymentRepository
from app.services.payment_service import PaymentService


class PaymentReconciliationService:
    """
    Service for auditing payment discrepancies between internal records and external payment gateways.
    Enforces deterministic, idempotent, and auditable reconciliation without silent ledger adjustments.
    """

    def __init__(
        self,
        db: Session,
        gateway_adapter: PaymentGatewayAdapter | None = None,
    ):
        self.db = db
        self.payment_repo = PaymentRepository(db)
        self.payment_service = PaymentService(db, gateway_adapter=gateway_adapter)
        self.gateway_adapter = gateway_adapter or get_gateway_adapter()

    def audit_discrepancies(self, limit: int = 50) -> list[dict[str, Any]]:
        """
        Scan a bounded batch of payments to identify discrepancies against payment gateway records.
        Identifies:
        - Captured on gateway but still PENDING internally
        - Amount or currency mismatches
        - Expired pending payments without capture
        - Payments requiring manual administrative review
        """
        discrepancies: list[dict[str, Any]] = []

        # Find pending payments older than 2 minutes to avoid race conditions with in-flight checkouts
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=2)
        stmt = (
            select(Payment)
            .where(
                Payment.payment_gateway != PaymentGateway.OFFLINE_DRIVER.value,
                Payment.created_at < cutoff,
            )
            .order_by(Payment.created_at.desc())
            .limit(limit)
        )
        payments = self.db.execute(stmt).scalars().all()

        for payment in payments:
            lookup_id = payment.gateway_payment_id or payment.gateway_order_id
            if not lookup_id:
                if payment.status == PaymentStatus.PENDING.value and self.payment_service.is_payment_expired(payment):
                    discrepancies.append({
                        "payment_id": str(payment.id),
                        "booking_id": str(payment.booking_id),
                        "discrepancy_type": "EXPIRED_WITHOUT_GATEWAY_REFERENCE",
                        "internal_status": payment.status,
                        "gateway_status": None,
                        "amount": str(payment.amount),
                        "currency": payment.currency,
                        "requires_action": "EXPIRE_PENDING",
                    })
                continue

            try:
                gw_status = self.gateway_adapter.fetch_payment_status(lookup_id)
            except Exception as exc:
                discrepancies.append({
                    "payment_id": str(payment.id),
                    "booking_id": str(payment.booking_id),
                    "discrepancy_type": "GATEWAY_LOOKUP_ERROR",
                    "internal_status": payment.status,
                    "gateway_status": None,
                    "error": str(exc),
                    "requires_action": "RETRY_LOOKUP",
                })
                continue

            if gw_status.success:
                # Gateway reports successful capture
                if payment.status == PaymentStatus.PENDING.value:
                    # Amount and currency checks
                    if gw_status.amount is not None and gw_status.amount != payment.amount:
                        discrepancies.append({
                            "payment_id": str(payment.id),
                            "booking_id": str(payment.booking_id),
                            "discrepancy_type": "AMOUNT_MISMATCH",
                            "internal_status": payment.status,
                            "internal_amount": str(payment.amount),
                            "gateway_amount": str(gw_status.amount),
                            "requires_action": "MANUAL_REVIEW_REQUIRED",
                        })
                    elif gw_status.currency != payment.currency:
                        discrepancies.append({
                            "payment_id": str(payment.id),
                            "booking_id": str(payment.booking_id),
                            "discrepancy_type": "CURRENCY_MISMATCH",
                            "internal_status": payment.status,
                            "internal_currency": payment.currency,
                            "gateway_currency": gw_status.currency,
                            "requires_action": "MANUAL_REVIEW_REQUIRED",
                        })
                    else:
                        discrepancies.append({
                            "payment_id": str(payment.id),
                            "booking_id": str(payment.booking_id),
                            "discrepancy_type": "PENDING_BUT_GATEWAY_CAPTURED",
                            "internal_status": payment.status,
                            "gateway_status": "captured",
                            "amount": str(payment.amount),
                            "currency": payment.currency,
                            "requires_action": "AUTO_REPAIR_CONFIRM",
                        })
            else:
                # Gateway reports payment not found or failed
                if payment.status == PaymentStatus.SUCCESSFUL.value:
                    discrepancies.append({
                        "payment_id": str(payment.id),
                        "booking_id": str(payment.booking_id),
                        "discrepancy_type": "SUCCESSFUL_BUT_GATEWAY_FAILED_OR_MISSING",
                        "internal_status": payment.status,
                        "gateway_status": "failed_or_missing",
                        "requires_action": "MANUAL_REVIEW_REQUIRED",
                    })

        return discrepancies

    def reconcile_payment(
        self,
        payment_id: uuid.UUID,
        auto_repair: bool = True,
    ) -> dict[str, Any]:
        """
        Perform targeted reconciliation for a single payment.
        If provider captured but internal status is pending, and amounts match,
        auto_repair will safely confirm the payment and post GL entries atomically.
        If unsafe discrepancy is detected, flags for manual administrative review.
        """
        payment = self.payment_repo.get_payment_by_id(payment_id, for_update=False)
        if not payment:
            raise PaymentValidationError(f"Payment '{payment_id}' not found.")

        lookup_id = payment.gateway_payment_id or payment.gateway_order_id
        if not lookup_id:
            return {
                "payment_id": str(payment_id),
                "reconciled": False,
                "action_taken": "NONE",
                "message": "Payment has no gateway order or payment identifier.",
            }

        gw_status = self.gateway_adapter.fetch_payment_status(lookup_id)

        # Case 1: Gateway captured, but internal payment is PENDING
        if gw_status.success and payment.status == PaymentStatus.PENDING.value:
            # Check amounts and currency
            if gw_status.amount is not None and gw_status.amount != payment.amount:
                return {
                    "payment_id": str(payment_id),
                    "reconciled": False,
                    "action_taken": "MANUAL_REVIEW_REQUIRED",
                    "reason": f"Amount mismatch: internal={payment.amount}, gateway={gw_status.amount}",
                }
            if gw_status.currency != payment.currency:
                return {
                    "payment_id": str(payment_id),
                    "reconciled": False,
                    "action_taken": "MANUAL_REVIEW_REQUIRED",
                    "reason": f"Currency mismatch: internal={payment.currency}, gateway={gw_status.currency}",
                }

            if auto_repair:
                confirmed_payment = self.payment_service.confirm_online_payment(
                    payment_id=payment.id,
                    gateway_payment_id=gw_status.gateway_payment_id,
                    gateway_order_id=gw_status.gateway_order_id or payment.gateway_order_id,
                )
                return {
                    "payment_id": str(payment_id),
                    "reconciled": True,
                    "action_taken": "AUTO_CONFIRMED",
                    "current_status": confirmed_payment.status,
                    "message": "Payment synchronized with gateway capture and posted to General Ledger.",
                }
            return {
                "payment_id": str(payment_id),
                "reconciled": False,
                "action_taken": "REPAIR_AVAILABLE",
                "message": "Gateway reported capture. Auto-repair is available.",
            }

        # Case 2: Already matched and successful
        if gw_status.success and payment.status == PaymentStatus.SUCCESSFUL.value:
            return {
                "payment_id": str(payment_id),
                "reconciled": True,
                "action_taken": "VERIFIED_MATCH",
                "current_status": payment.status,
                "message": "Internal payment and gateway status are consistent.",
            }

        # Case 3: Gateway failed or missing while marked successful internally
        if not gw_status.success and payment.status == PaymentStatus.SUCCESSFUL.value:
            return {
                "payment_id": str(payment_id),
                "reconciled": False,
                "action_taken": "MANUAL_REVIEW_REQUIRED",
                "reason": "Internal status is SUCCESSFUL but gateway reports failure or missing record.",
            }

        # Case 4: Both failed or cancelled
        return {
            "payment_id": str(payment_id),
            "reconciled": True,
            "action_taken": "VERIFIED_TERMINAL",
            "current_status": payment.status,
            "message": "Consistent terminal state between gateway and internal records.",
        }
