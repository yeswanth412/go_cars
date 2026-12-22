from app.core.config import settings
from app.core.exceptions import PaymentGatewayError
from app.gateways.base import PaymentGatewayAdapter
from app.gateways.mock import MockPaymentGateway
from app.gateways.razorpay import RazorpayGatewayAdapter


def get_gateway_adapter(provider: str | None = None) -> PaymentGatewayAdapter:
    """
    Factory function to resolve and instantiate the appropriate PaymentGatewayAdapter.
    Defaults to settings.payment_gateway_provider if provider is not explicitly passed.
    """
    selected_provider = (provider or settings.payment_gateway_provider).upper()

    if selected_provider == "MOCK":
        if settings.environment.lower() == "production":
            raise PaymentGatewayError(
                "Mock payment gateway cannot be used in production mode. "
                "Configure a valid payment gateway provider."
            )
        return MockPaymentGateway()

    if selected_provider == "RAZORPAY":
        return RazorpayGatewayAdapter(
            key_id=settings.razorpay_key_id,
            key_secret=settings.razorpay_key_secret,
            webhook_secret=settings.razorpay_webhook_secret,
            sandbox_mode=(settings.environment.lower() != "production"),
        )

    raise PaymentGatewayError(f"Unsupported payment gateway provider: '{selected_provider}'.")
