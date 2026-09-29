from decimal import Decimal, ROUND_HALF_UP

from app.models.booking import Booking
from app.models.enums import PaymentStage


class FinancialCalculator:
    """
    Authoritative domain calculation helper for GoCars financial math.
    Ensures calculations are performed server-side with strict 2-decimal rounding.
    """

    TWO_PLACES = Decimal("0.01")

    @classmethod
    def round_currency(cls, amount: Decimal) -> Decimal:
        return amount.quantize(cls.TWO_PLACES, rounding=ROUND_HALF_UP)

    @classmethod
    def calculate_customer_obligation(
        cls,
        base_rental_amount: Decimal,
        driver_charge: Decimal,
        promotional_discount: Decimal,
        platform_fee: Decimal,
        security_deposit_amount: Decimal,
    ) -> Decimal:
        """
        Total amount the customer is obligated to pay for the booking:
        base_rental + driver_charge - promo_discount + platform_fee + security_deposit
        """
        raw = (
            base_rental_amount
            + driver_charge
            - promotional_discount
            + platform_fee
            + security_deposit_amount
        )
        return cls.round_currency(max(Decimal("0.00"), raw))

    @classmethod
    def calculate_payment_amount_for_stage(
        cls,
        booking: Booking,
        stage: PaymentStage
    ) -> Decimal:
        """
        Derive the exact required payment amount from the booking's authoritative financial state.
        Never trust client-supplied payment amounts.
        """
        trip_subtotal = (
            booking.base_rental_amount
            + booking.driver_charge
            - booking.promotional_discount
            + booking.platform_fee
        )

        if stage == PaymentStage.ADVANCE_20:
            # 20% advance payment of trip components
            return cls.round_currency(trip_subtotal * Decimal("0.20"))

        elif stage == PaymentStage.FULL_100:
            # Full 100% obligation payment remaining
            return cls.round_currency(booking.customer_obligation_amount - booking.amount_paid)

        elif stage == PaymentStage.REMAINING:
            # The remaining balance due before trip start
            return cls.round_currency(booking.amount_due)

        elif stage == PaymentStage.SECURITY_DEPOSIT:
            # Security deposit component only
            return cls.round_currency(booking.security_deposit_amount)

        else:
            raise ValueError(f"Unsupported payment stage for amount derivation: {stage}")

    @classmethod
    def refresh_booking_balances(cls, booking: Booking) -> None:
        """Recalculate operational projections on a booking model instance."""
        booking.amount_paid = cls.round_currency(
            booking.amount_collected_by_gocars + booking.amount_collected_by_driver
        )
        booking.amount_due = cls.round_currency(
            max(Decimal("0.00"), booking.customer_obligation_amount - booking.amount_paid)
        )
        booking.net_paid = cls.round_currency(
            max(Decimal("0.00"), booking.amount_paid - booking.amount_refunded)
        )

        # Update payment_stage projection
        if booking.amount_paid == Decimal("0.00"):
            booking.payment_stage = "UNPAID"
        elif booking.amount_refunded >= booking.amount_paid and booking.amount_paid > 0:
            booking.payment_stage = "REFUNDED"
        elif booking.amount_refunded > 0:
            booking.payment_stage = "PARTIALLY_REFUNDED"
        elif booking.amount_paid >= booking.customer_obligation_amount:
            booking.payment_stage = "FULLY_PAID"
        else:
            booking.payment_stage = "PARTIALLY_PAID"
