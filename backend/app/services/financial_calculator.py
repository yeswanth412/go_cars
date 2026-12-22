from decimal import Decimal, ROUND_HALF_UP

from app.models.booking import Booking
from app.models.enums import PaymentStage
from app.schemas.financial import BookingSettlementBreakdown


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

        elif stage == PaymentStage.POST_TRIP:
            # Remaining unpaid balance due after post-trip charges
            return cls.round_currency(booking.amount_due)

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

    @classmethod
    def calculate_booking_settlement(
        cls,
        booking: Booking,
        split_policy: str = "BASELINE",
    ) -> BookingSettlementBreakdown:
        """
        Pure, deterministic calculation of booking settlement breakdown.
        Zero database writes. Reconciles:
        - Product types: SELF_DRIVE, DRIVER_ONLY, WITH_DRIVER
        - Baseline contractual entitlements vs platform commission
        - Direct driver collection offsets and remaining commission recognition
        - Releasing customer-held liability (excluding security deposit)
        - Ineligibility reasons (cancelled, incomplete, unpaid, refunded)
        """
        if split_policy != "BASELINE":
            raise ValueError(
                f"Commercial policy '{split_policy}' is unverified and deferred. "
                "Only 'BASELINE' contractual distribution is authorized."
            )

        # Ensure 2-decimal rounded values
        customer_obligation = cls.round_currency(booking.customer_obligation_amount)
        gross_paid = cls.round_currency(booking.amount_paid)
        collected_gocars = cls.round_currency(booking.amount_collected_by_gocars)
        collected_driver = cls.round_currency(booking.amount_collected_by_driver)
        deposit = cls.round_currency(booking.security_deposit_amount)
        promo = cls.round_currency(booking.promotional_discount)
        refunded = cls.round_currency(booking.amount_refunded)
        net_paid = cls.round_currency(booking.net_paid)

        base_rental = cls.round_currency(booking.base_rental_amount)
        driver_charge = cls.round_currency(booking.driver_charge)
        platform_fee = cls.round_currency(booking.platform_fee)
        snapshot_tax = Decimal("0.00")
        if booking.pricing_snapshot and isinstance(booking.pricing_snapshot, dict):
            raw_tax = booking.pricing_snapshot.get("tax_amount")
            if raw_tax is not None:
                try:
                    snapshot_tax = Decimal(str(raw_tax))
                except Exception:
                    snapshot_tax = Decimal("0.00")
        raw_booking_tax = getattr(booking, "tax_amount", None)
        tax_amount = cls.round_currency(
            raw_booking_tax if raw_booking_tax and raw_booking_tax > Decimal("0.00") else snapshot_tax
        )
        tax_amount = min(platform_fee, max(Decimal("0.00"), tax_amount))

        # Baseline entitlement distribution
        owner_entitlement = Decimal("0.00")
        driver_entitlement = Decimal("0.00")
        platform_entitlement = cls.round_currency(max(Decimal("0.00"), platform_fee - tax_amount))

        if booking.booking_type == "SELF_DRIVE":
            owner_entitlement = base_rental
            driver_entitlement = Decimal("0.00")
        elif booking.booking_type == "DRIVER_ONLY":
            owner_entitlement = Decimal("0.00")
            driver_entitlement = driver_charge
        elif booking.booking_type == "WITH_DRIVER":
            owner_entitlement = base_rental
            driver_entitlement = driver_charge
        else:
            raise ValueError(f"Unsupported booking type: {booking.booking_type}")

        # Direct driver collection reconciliation
        # Direct commission accrued was capped by platform_fee in PaymentService:
        direct_commission_accrued = cls.round_currency(min(platform_fee, collected_driver))
        remaining_fee_and_tax = cls.round_currency(
            max(Decimal("0.00"), platform_fee - direct_commission_accrued)
        )
        tax_liability_to_recognize = cls.round_currency(
            min(tax_amount, remaining_fee_and_tax)
        )
        platform_commission_to_recognize = cls.round_currency(
            remaining_fee_and_tax - tax_liability_to_recognize
        )

        # Driver cash retained for charges
        cash_retained_by_driver = cls.round_currency(
            max(Decimal("0.00"), collected_driver - direct_commission_accrued)
        )
        # Net driver payable from GoCars platform
        net_driver_payable = cls.round_currency(
            max(Decimal("0.00"), driver_entitlement - cash_retained_by_driver)
        )
        net_owner_payable = owner_entitlement

        # Online trip component held in LIABILITY_CUSTOMER_HOLD
        # Security deposit is held separately in LIABILITY_SECURITY_DEPOSIT, and any additional
        # POST_TRIP collections are settled independently from base booking revenue recognition.
        initial_obligation = cls.calculate_customer_obligation(
            base_rental_amount=base_rental,
            driver_charge=driver_charge,
            promotional_discount=promo,
            platform_fee=platform_fee,
            security_deposit_amount=deposit,
        )
        post_trip_added = max(Decimal("0.00"), customer_obligation - initial_obligation)
        post_trip_collected = cls.round_currency(
            max(Decimal("0.00"), min(post_trip_added, collected_gocars - initial_obligation))
        )
        held_deposit = getattr(booking, "security_deposit_held_amount", Decimal("0.00")) or Decimal("0.00")
        deposit_in_gocars = held_deposit if held_deposit > Decimal("0.00") else deposit
        trip_collected_online = cls.round_currency(
            max(Decimal("0.00"), collected_gocars - deposit_in_gocars - post_trip_collected)
        )
        customer_hold_released = trip_collected_online

        # Eligibility checks
        is_eligible = True
        ineligibility_reason = None

        if booking.status == "CANCELLED":
            is_eligible = False
            ineligibility_reason = "Booking is CANCELLED."
        elif booking.status != "COMPLETED":
            is_eligible = False
            ineligibility_reason = f"Trip is not completed (current status: {booking.status})."
        elif booking.payment_stage == "REFUNDED" or net_paid <= Decimal("0.00"):
            is_eligible = False
            ineligibility_reason = "Booking funds have been fully refunded."
        elif booking.amount_due > Decimal("0.00"):
            is_eligible = False
            ineligibility_reason = f"Booking has outstanding unpaid amount ({booking.amount_due})."
        elif booking.booking_type in ("SELF_DRIVE", "WITH_DRIVER") and not booking.owner_of_record_id:
            is_eligible = False
            ineligibility_reason = "Vehicle owner of record is missing for car rental booking."
        elif booking.booking_type in ("DRIVER_ONLY", "WITH_DRIVER") and not booking.driver_id:
            is_eligible = False
            ineligibility_reason = "Assigned driver is missing for driver booking."

        policy_note = (
            "Baseline contract distribution: Owner receives 100% of vehicle rental tariff, "
            "Driver receives 100% of driver charge, Platform receives configured platform fee. "
            "Commercial 60/40 and 80/20 splits remain deferred pending business rule agreement."
        )

        return BookingSettlementBreakdown(
            booking_id=booking.id,
            booking_type=booking.booking_type,
            booking_status=booking.status,
            payment_stage=booking.payment_stage,
            currency="INR",
            customer_obligation_amount=customer_obligation,
            gross_amount_paid=gross_paid,
            amount_collected_by_gocars=collected_gocars,
            amount_collected_by_driver=collected_driver,
            security_deposit_amount=deposit,
            promotional_discount=promo,
            amount_refunded=refunded,
            net_paid=net_paid,
            base_rental_amount=base_rental,
            driver_charge=driver_charge,
            platform_fee=platform_fee,
            owner_id=booking.owner_of_record_id,
            owner_entitlement=owner_entitlement,
            driver_id=booking.driver_id,
            driver_entitlement=driver_entitlement,
            platform_fee_entitlement=platform_entitlement,
            driver_cash_collected=collected_driver,
            direct_commission_accrued=direct_commission_accrued,
            net_owner_payable=net_owner_payable,
            net_driver_payable=net_driver_payable,
            platform_commission_to_recognize=platform_commission_to_recognize,
            tax_liability_to_recognize=tax_liability_to_recognize,
            customer_hold_released=customer_hold_released,
            is_settled=False,
            is_eligible=is_eligible,
            ineligibility_reason=ineligibility_reason,
            policy_note=policy_note,
        )
