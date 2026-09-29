from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
import uuid


@dataclass(frozen=True)
class GatewayOrderResult:
    order_id: str
    amount: Decimal
    currency: str
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GatewayPaymentResult:
    success: bool
    gateway_payment_id: str
    gateway_order_id: str | None = None
    amount: Decimal = Decimal("0.00")
    currency: str = "INR"
    raw_response: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None


@dataclass(frozen=True)
class GatewayRefundResult:
    success: bool
    gateway_refund_id: str
    amount: Decimal
    currency: str = "INR"
    raw_response: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None


class PaymentGatewayAdapter(ABC):
    """Abstract interface decoupling business services from payment gateways."""

    @abstractmethod
    def create_order(
        self,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None
    ) -> GatewayOrderResult:
        """Create a payment intent/order with the payment gateway."""
        pass

    @abstractmethod
    def verify_payment(
        self,
        gateway_payment_id: str,
        gateway_order_id: str | None = None,
        expected_amount: Decimal | None = None
    ) -> GatewayPaymentResult:
        """Verify the payment with the gateway."""
        pass

    @abstractmethod
    def process_refund(
        self,
        gateway_payment_id: str,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        reason: str | None = None
    ) -> GatewayRefundResult:
        """Issue a refund against a previous captured gateway payment."""
        pass
