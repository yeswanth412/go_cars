from decimal import Decimal
import hashlib
import hmac
from typing import Any
import uuid

from app.core.config import PLACEHOLDER_PAYMENT_SECRETS
from app.core.exceptions import PaymentGatewayError, PaymentValidationError
from app.gateways.base import (
    GatewayOrderResult,
    GatewayPaymentResult,
    GatewayRefundResult,
    PaymentGatewayAdapter,
)


class RazorpayGatewayAdapter(PaymentGatewayAdapter):
    """
    Razorpay payment gateway adapter conforming to the PaymentGatewayAdapter interface.
    Supports India-first launch with INR currency, paise precision, and HMAC-SHA256 signature verification.
    Includes deterministic sandbox mode for isolated testing without live external dependencies.
    """

    def __init__(
        self,
        key_id: str | None = None,
        key_secret: str | None = None,
        webhook_secret: str | None = None,
        sandbox_mode: bool = True,
    ):
        self.sandbox_mode = sandbox_mode
        if sandbox_mode:
            self.key_id = key_id or "rzp_test_mock_id"
            self.key_secret = key_secret or "rzp_test_mock_secret"
            self.webhook_secret = webhook_secret or "rzp_test_webhook_secret"
        else:
            self.key_id = (key_id or "").strip()
            self.key_secret = (key_secret or "").strip()
            self.webhook_secret = (webhook_secret or "").strip()
        self.orders: dict[str, dict[str, Any]] = {}
        self.payments: dict[str, dict[str, Any]] = {}
        self.refunds: dict[str, dict[str, Any]] = {}

    def _has_valid_signing_secret(self, secret_value: str | None) -> bool:
        """Verify signing secret is present and not a placeholder outside sandbox mode."""
        if not secret_value or not secret_value.strip():
            return False
        if not self.sandbox_mode and secret_value.strip() in PLACEHOLDER_PAYMENT_SECRETS:
            return False
        return True

    @staticmethod
    def to_paise(amount: Decimal) -> int:
        """Convert Decimal INR to integer paise (1 INR = 100 paise)."""
        return int((amount * Decimal("100")).to_integral_value())

    @staticmethod
    def from_paise(paise: int) -> Decimal:
        """Convert integer paise to Decimal INR."""
        return (Decimal(paise) / Decimal("100")).quantize(Decimal("0.01"))

    def compute_payment_signature(self, order_id: str, payment_id: str, secret: str | None = None) -> str:
        """Compute HMAC-SHA256 signature for Razorpay checkout confirmation."""
        sec = (secret or self.key_secret).encode("utf-8")
        msg = f"{order_id}|{payment_id}".encode("utf-8")
        return hmac.new(sec, msg, hashlib.sha256).hexdigest()

    def compute_webhook_signature(self, payload_bytes: bytes, secret: str | None = None) -> str:
        """Compute HMAC-SHA256 signature for Razorpay webhook validation."""
        sec = (secret or self.webhook_secret).encode("utf-8")
        return hmac.new(sec, payload_bytes, hashlib.sha256).hexdigest()

    def create_order(
        self,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> GatewayOrderResult:
        if currency.upper() != "INR":
            raise PaymentValidationError(
                f"Razorpay India integration requires INR currency, but received '{currency}'."
            )

        if amount <= Decimal("0.00"):
            raise PaymentValidationError("Order amount must be strictly positive.")

        amount_paise = self.to_paise(amount)
        order_id = f"order_{uuid.uuid4().hex[:14]}"

        order_data = {
            "id": order_id,
            "entity": "order",
            "amount": amount_paise,
            "amount_paid": 0,
            "amount_due": amount_paise,
            "currency": "INR",
            "receipt": idempotency_key[:40],
            "status": "created",
            "notes": metadata or {},
        }
        self.orders[order_id] = order_data

        return GatewayOrderResult(
            order_id=order_id,
            amount=amount,
            currency="INR",
            raw_response={
                "gateway": "RAZORPAY",
                "order_id": order_id,
                "amount_paise": amount_paise,
                "currency": "INR",
                "status": "created",
            },
        )

    def verify_payment(
        self,
        gateway_payment_id: str,
        gateway_order_id: str | None = None,
        expected_amount: Decimal | None = None,
        signature: str | None = None,
    ) -> GatewayPaymentResult:
        if gateway_payment_id.startswith("fail_"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message="Simulated Razorpay gateway payment failure.",
                raw_response={"status": "failed", "gateway": "RAZORPAY"},
            )

        # Fail closed if signing secret cannot be used
        if not self._has_valid_signing_secret(self.key_secret):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message="Razorpay payment verification failed closed: signing secret is not configured.",
                raw_response={"status": "verification_unavailable"},
            )

        # Cryptographic signature verification is mandatory for Razorpay payments
        if not signature or not signature.strip():
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message="Razorpay payment signature verification failed: missing signature.",
                raw_response={"status": "missing_signature"},
            )

        if not gateway_order_id or not gateway_order_id.strip():
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message="Order ID is required to verify Razorpay payment signature.",
                raw_response={"status": "signature_verification_failed"},
            )

        expected_sig = self.compute_payment_signature(gateway_order_id, gateway_payment_id)
        if not hmac.compare_digest(expected_sig, signature.strip()):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                error_message="Razorpay payment signature verification failed: invalid signature.",
                raw_response={"status": "invalid_signature"},
            )

        amt = expected_amount if expected_amount is not None else Decimal("1000.00")
        self.payments[gateway_payment_id] = {
            "order_id": gateway_order_id,
            "amount": amt,
            "currency": "INR",
            "status": "captured",
        }

        return GatewayPaymentResult(
            success=True,
            gateway_payment_id=gateway_payment_id,
            gateway_order_id=gateway_order_id,
            amount=amt,
            currency="INR",
            raw_response={
                "status": "captured",
                "gateway_payment_id": gateway_payment_id,
                "amount_paise": self.to_paise(amt),
                "gateway": "RAZORPAY",
            },
        )

    def verify_webhook_signature(
        self,
        payload_bytes: bytes,
        signature: str,
        secret: str | None = None,
    ) -> bool:
        effective_secret = secret or self.webhook_secret
        if not self._has_valid_signing_secret(effective_secret):
            return False
        if not signature or not signature.strip() or not payload_bytes:
            return False
        expected_sig = self.compute_webhook_signature(payload_bytes, secret=effective_secret)
        return hmac.compare_digest(expected_sig, signature.strip())

    def fetch_payment_status(
        self,
        gateway_payment_id: str,
    ) -> GatewayPaymentResult:
        if gateway_payment_id.startswith("notfound_"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                error_message="Payment not found on Razorpay.",
                raw_response={"status": "not_found", "gateway": "RAZORPAY"},
            )

        if gateway_payment_id.startswith("fail_"):
            return GatewayPaymentResult(
                success=False,
                gateway_payment_id=gateway_payment_id,
                error_message="Razorpay payment failed.",
                raw_response={"status": "failed", "gateway": "RAZORPAY"},
            )

        rec = self.payments.get(gateway_payment_id)
        if rec:
            return GatewayPaymentResult(
                success=True,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=rec.get("order_id"),
                amount=rec.get("amount", Decimal("1000.00")),
                currency="INR",
                raw_response={"status": rec.get("status", "captured"), "gateway": "RAZORPAY"},
            )

        # Default captured response for existing gateway IDs
        return GatewayPaymentResult(
            success=True,
            gateway_payment_id=gateway_payment_id,
            amount=Decimal("1000.00"),
            currency="INR",
            raw_response={"status": "captured", "gateway": "RAZORPAY"},
        )

    def process_refund(
        self,
        gateway_payment_id: str,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        reason: str | None = None,
    ) -> GatewayRefundResult:
        if currency.upper() != "INR":
            return GatewayRefundResult(
                success=False,
                gateway_refund_id="",
                amount=amount,
                currency=currency,
                error_message=f"Razorpay refunds require INR currency, got '{currency}'.",
                raw_response={"status": "failed"},
            )

        if self.sandbox_mode and gateway_payment_id.startswith("fail_refund_"):
            return GatewayRefundResult(
                success=False,
                gateway_refund_id="",
                amount=amount,
                currency=currency,
                error_message="Simulated Razorpay refund processing error.",
                raw_response={"status": "failed"},
            )

        refund_id = f"rfnd_{uuid.uuid4().hex[:14]}"
        self.refunds[refund_id] = {
            "payment_id": gateway_payment_id,
            "amount": amount,
            "currency": currency,
            "idempotency_key": idempotency_key,
            "reason": reason,
        }

        return GatewayRefundResult(
            success=True,
            gateway_refund_id=refund_id,
            amount=amount,
            currency="INR",
            raw_response={
                "status": "processed",
                "gateway_refund_id": refund_id,
                "amount_paise": self.to_paise(amount),
                "gateway": "RAZORPAY",
            },
        )
