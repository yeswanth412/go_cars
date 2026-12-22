from decimal import Decimal
from typing import Any
import uuid

from app.core.exceptions import PaymentGatewayError
from app.gateways.base import (
    GatewayOrderResult,
    GatewayPaymentResult,
    GatewayRefundResult,
    PaymentGatewayAdapter
)


class MockPaymentGateway(PaymentGatewayAdapter):
    """Deterministic Mock Payment Gateway suitable for unit, integration, and staging tests."""

    def __init__(self, force_failure: bool = False, failure_reason: str = "Simulated gateway error"):
        self.force_failure = force_failure
        self.failure_reason = failure_reason
        self.created_orders: dict[str, dict[str, Any]] = {}
        self.processed_payments: dict[str, dict[str, Any]] = {}
        self.processed_refunds: dict[str, dict[str, Any]] = {}

    def create_order(
        self,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None
    ) -> GatewayOrderResult:
        if self.force_failure:
            raise PaymentGatewayError(f"Mock Gateway order creation failed: {self.failure_reason}")

        order_id = f"mock_order_{uuid.uuid4().hex[:12]}"
        self.created_orders[order_id] = {
            "amount": amount,
            "currency": currency,
            "idempotency_key": idempotency_key,
            "metadata": metadata or {}
        }
        return GatewayOrderResult(
            order_id=order_id,
            amount=amount,
            currency=currency,
            raw_response={"status": "created", "order_id": order_id, "gateway": "MOCK"}
        )

    def verify_payment(
        self,
        gateway_payment_id: str,
        gateway_order_id: str | None = None,
        expected_amount: Decimal | None = None,
        signature: str | None = None,
    ) -> GatewayPaymentResult:
        if self.force_failure or gateway_payment_id.startswith("fail_"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message=self.failure_reason,
                raw_response={"status": "failed", "error": self.failure_reason}
            )

        if signature in ("invalid_sig", "tampered", "invalid_signature"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message="Invalid mock signature.",
                raw_response={"status": "failed", "error": "Invalid signature"}
            )

        amt = expected_amount if expected_amount is not None else Decimal("1000.00")
        self.processed_payments[gateway_payment_id] = {
            "order_id": gateway_order_id,
            "amount": amt,
            "verified": True,
            "status": "captured",
        }
        return GatewayPaymentResult(
            success=True,
            gateway_payment_id=gateway_payment_id,
            gateway_order_id=gateway_order_id,
            amount=amt,
            currency="INR",
            raw_response={"status": "captured", "gateway_payment_id": gateway_payment_id}
        )

    def verify_webhook_signature(
        self,
        payload_bytes: bytes,
        signature: str,
        secret: str | None = None,
    ) -> bool:
        if signature in ("invalid_sig", "tampered", "invalid_signature") or not signature:
            return False
        return True

    def fetch_payment_status(
        self,
        gateway_payment_id: str,
    ) -> GatewayPaymentResult:
        if self.force_failure or gateway_payment_id.startswith("fail_"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                error_message=self.failure_reason,
                raw_response={"status": "failed", "error": self.failure_reason}
            )

        if gateway_payment_id.startswith("notfound_"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                error_message="Payment not found on gateway.",
                raw_response={"status": "not_found"}
            )

        rec = self.processed_payments.get(gateway_payment_id)
        if rec:
            return GatewayPaymentResult(
                success=True,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=rec.get("order_id"),
                amount=rec.get("amount", Decimal("1000.00")),
                currency="INR",
                raw_response={"status": rec.get("status", "captured"), "gateway_payment_id": gateway_payment_id}
            )

        return GatewayPaymentResult(
            success=True,
            gateway_payment_id=gateway_payment_id,
            amount=Decimal("1000.00"),
            currency="INR",
            raw_response={"status": "captured", "gateway_payment_id": gateway_payment_id}
        )

    def process_refund(
        self,
        gateway_payment_id: str,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        reason: str | None = None
    ) -> GatewayRefundResult:
        if self.force_failure or gateway_payment_id.startswith("fail_refund_"):
            return GatewayRefundResult(
                success=False,
                gateway_refund_id="",
                amount=amount,
                currency=currency,
                error_message=self.failure_reason,
                raw_response={"status": "failed", "error": self.failure_reason}
            )

        refund_id = f"mock_rfnd_{uuid.uuid4().hex[:12]}"
        self.processed_refunds[refund_id] = {
            "payment_id": gateway_payment_id,
            "amount": amount,
            "currency": currency,
            "idempotency_key": idempotency_key,
            "reason": reason
        }
        return GatewayRefundResult(
            success=True,
            gateway_refund_id=refund_id,
            amount=amount,
            currency=currency,
            raw_response={"status": "processed", "gateway_refund_id": refund_id}
        )
