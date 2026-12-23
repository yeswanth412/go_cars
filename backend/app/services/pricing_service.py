from datetime import datetime, timezone
from decimal import Decimal
import math
import uuid
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.car import Car
from app.models.enums import BookingType, PaymentOption, PaymentStage
from app.models.pricing import PricingConfiguration
from app.schemas.pricing import (
    ADDON_CATALOG,
    PricingAddonItem,
    PricingBreakdown,
    PricingQuoteResponse,
)
from app.services.car_service import CarService, is_start_time_in_past
from app.services.financial_calculator import FinancialCalculator


class PricingService:
    """
    Authoritative server-side pricing engine for GoCars.
    Derives commercial rental inputs deterministically without trusting client-submitted prices.
    
    Architecture boundary:
    Vehicle/Category Pricing Configuration -> PricingService -> Booking snapshot -> FinancialCalculator -> Ledger/Payment
    """

    def __init__(self, db: Session):
        self.db = db

    def resolve_pricing_configuration(
        self,
        car_id: uuid.UUID | None = None,
        category: str | None = None,
    ) -> tuple[PricingConfiguration, str]:
        """
        Resolve authoritative pricing configuration and report tier source:
        1. Car-specific active configuration (car_id = target car) -> 'CAR_SPECIFIC'
        2. Category-tier active configuration (car_id IS NULL, category = car.category) -> 'CATEGORY_DEFAULT'
        3. Global default active configuration (car_id IS NULL, category IS NULL) -> 'GLOBAL_DEFAULT'

        Raises HTTP 422 if no active configuration exists.
        """
        resolved_category = category.strip().upper() if category else None

        if car_id is not None:
            car_config = self.db.execute(
                select(PricingConfiguration).where(
                    PricingConfiguration.car_id == car_id,
                    PricingConfiguration.is_active.is_(True),
                )
            ).scalar_one_or_none()
            if car_config:
                return car_config, "CAR_SPECIFIC"

            if not resolved_category:
                car = self.db.get(Car, car_id)
                if car and car.category:
                    resolved_category = car.category.strip().upper()

        if resolved_category:
            category_config = self.db.execute(
                select(PricingConfiguration).where(
                    PricingConfiguration.car_id.is_(None),
                    PricingConfiguration.category == resolved_category,
                    PricingConfiguration.is_active.is_(True),
                )
            ).scalar_one_or_none()
            if category_config:
                return category_config, "CATEGORY_DEFAULT"

        global_config = self.db.execute(
            select(PricingConfiguration).where(
                PricingConfiguration.car_id.is_(None),
                PricingConfiguration.category.is_(None),
                PricingConfiguration.is_active.is_(True),
            )
        ).scalar_one_or_none()

        if global_config:
            return global_config, "GLOBAL_DEFAULT"

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"No active pricing configuration found for car '{car_id}'"
                if car_id
                else "No active global pricing configuration found."
            ),
        )

    def get_pricing_configuration(self, car_id: uuid.UUID) -> PricingConfiguration:
        """Backward-compatible wrapper returning only PricingConfiguration."""
        config, _ = self.resolve_pricing_configuration(car_id=car_id)
        return config

    def get_pricing_preview_for_car(self, car: Car) -> dict[str, object] | None:
        """
        Return safe read-only pricing schedule metadata for catalog cards/details.
        Returns None without failing if no active pricing configuration is present.
        """
        try:
            config, tier_source = self.resolve_pricing_configuration(
                car_id=car.id,
                category=car.category,
            )
        except HTTPException:
            return None

        return {
            "category": (car.category or "SEDAN").upper(),
            "tier_source": tier_source,
            "hourly_rate": config.hourly_rate,
            "daily_rate": config.daily_rate,
            "weekly_rate": config.weekly_rate,
            "driver_hourly_rate": config.driver_hourly_rate,
            "driver_daily_rate": config.driver_daily_rate,
            "security_deposit": config.security_deposit,
            "platform_fee_percentage": config.platform_fee_percentage,
            "tax_percentage": config.tax_percentage,
            "included_km_per_day": config.included_km_per_day,
            "included_km_per_hour": config.included_km_per_hour,
            "extra_km_rate": config.extra_km_rate,
        }

    def calculate_quote(
        self,
        booking_type: BookingType,
        start_time: datetime,
        end_time: datetime,
        car_id: uuid.UUID | None = None,
        add_ons: list[str] | None = None,
        payment_option: PaymentOption = PaymentOption.FULL_100,
    ) -> PricingQuoteResponse:
        """
        Generate an authoritative, server-derived pricing quote.
        
        This method is purely informational:
        - Does NOT create a Booking record
        - Does NOT create Payment or Ledger records
        - Does NOT lock inventory or alter availability
        """
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)

        if start_time >= end_time:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_time must be strictly before end_time.",
            )

        if is_start_time_in_past(start_time):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_time cannot be in the past.",
            )

        normalized_add_ons: list[str] = []
        seen_addons: set[str] = set()
        for raw in add_ons or []:
            code = raw.strip().upper()
            if code not in ADDON_CATALOG:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Unsupported add-on code '{raw}'.",
                )
            if code not in seen_addons:
                seen_addons.add(code)
                normalized_add_ons.append(code)

        vehicle_category: str | None = None
        if booking_type in (BookingType.SELF_DRIVE, BookingType.WITH_DRIVER):
            if car_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"car_id is required for {booking_type.value} quotes.",
                )
            car = self.db.execute(
                select(Car).where(Car.id == car_id, Car.is_active.is_(True))
            ).scalar_one_or_none()

            if not car:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Car '{car_id}' not found or inactive.",
                )

            car_service = CarService(self.db)
            avail_check = car_service.check_availability(
                car_id=car.id,
                start_time=start_time,
                end_time=end_time,
            )
            is_available = avail_check.is_available
            vehicle_category = (car.category or "SEDAN").upper()
            config, pricing_tier_source = self.resolve_pricing_configuration(
                car_id=car.id,
                category=vehicle_category,
            )
            target_car_id = car.id
        elif booking_type == BookingType.DRIVER_ONLY:
            if car_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="car_id must not be provided for DRIVER_ONLY quotes.",
                )
            if normalized_add_ons:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Vehicle add-ons are not applicable for DRIVER_ONLY bookings.",
                )
            target_car_id = None
            is_available = True
            config, pricing_tier_source = self.resolve_pricing_configuration(car_id=None, category=None)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported booking type '{booking_type}'.",
            )

        # --- DURATION CONVERSION ---
        delta_seconds = (end_time - start_time).total_seconds()
        billable_hours = max(1, math.ceil(delta_seconds / 3600))
        full_days = billable_hours // 24
        remainder_hours = billable_hours % 24
        billable_days_for_addons = max(1, full_days + (1 if remainder_hours > 0 else 0))

        # --- 1. VEHICLE BASE RENTAL + WEEKLY/MULTI-DAY DISCOUNT + ADD-ONS ---
        selected_addon_items: list[PricingAddonItem] = []
        add_ons_amount = Decimal("0.00")
        multi_day_discount_amount = Decimal("0.00")
        vehicle_rate_subtotal = Decimal("0.00")

        if booking_type == BookingType.DRIVER_ONLY:
            base_rental_amount = Decimal("0.00")
            included_km = 0
            extra_km_rate = Decimal("0.00")
        else:
            remainder_rental = min(
                Decimal(remainder_hours) * config.hourly_rate,
                config.daily_rate,
            )
            standard_vehicle_amount = FinancialCalculator.round_currency(
                (Decimal(full_days) * config.daily_rate) + remainder_rental
            )
            vehicle_rate_subtotal = standard_vehicle_amount

            weeks = full_days // 7
            remaining_days = full_days % 7
            if weeks > 0 and config.weekly_rate is not None:
                weekly_vehicle_amount = FinancialCalculator.round_currency(
                    (Decimal(weeks) * config.weekly_rate)
                    + (Decimal(remaining_days) * config.daily_rate)
                    + remainder_rental
                )
                effective_vehicle_amount = min(standard_vehicle_amount, weekly_vehicle_amount)
                multi_day_discount_amount = FinancialCalculator.round_currency(
                    max(Decimal("0.00"), standard_vehicle_amount - effective_vehicle_amount)
                )
            else:
                effective_vehicle_amount = standard_vehicle_amount

            for code in normalized_add_ons:
                addon_def = ADDON_CATALOG[code]
                daily_addon_rate = Decimal(str(addon_def["daily_rate"]))
                addon_total = FinancialCalculator.round_currency(
                    daily_addon_rate * Decimal(billable_days_for_addons)
                )
                add_ons_amount = FinancialCalculator.round_currency(add_ons_amount + addon_total)
                selected_addon_items.append(
                    PricingAddonItem(
                        code=str(addon_def["code"]),
                        label=str(addon_def["label"]),
                        daily_rate=daily_addon_rate,
                        billable_days=billable_days_for_addons,
                        total_amount=addon_total,
                    )
                )

            base_rental_amount = FinancialCalculator.round_currency(
                effective_vehicle_amount + add_ons_amount
            )
            included_km = (
                (full_days * config.included_km_per_day)
                + min(remainder_hours * config.included_km_per_hour, config.included_km_per_day)
            )
            extra_km_rate = FinancialCalculator.round_currency(config.extra_km_rate)

        # --- 2. DRIVER CHARGE ---
        if booking_type in (BookingType.WITH_DRIVER, BookingType.DRIVER_ONLY):
            remainder_driver = min(
                Decimal(remainder_hours) * config.driver_hourly_rate,
                config.driver_daily_rate,
            )
            driver_charge = FinancialCalculator.round_currency(
                (Decimal(full_days) * config.driver_daily_rate) + remainder_driver
            )
        else:
            driver_charge = Decimal("0.00")

        # --- 3. PLATFORM FEE & TAX ---
        subtotal = base_rental_amount + driver_charge
        platform_service_fee = FinancialCalculator.round_currency(
            subtotal * (config.platform_fee_percentage / Decimal("100.00"))
        )
        tax_percentage = FinancialCalculator.round_currency(config.tax_percentage)
        tax_amount = FinancialCalculator.round_currency(
            subtotal * (tax_percentage / Decimal("100.00"))
        )
        platform_fee = FinancialCalculator.round_currency(platform_service_fee + tax_amount)

        # --- 4. SECURITY DEPOSIT ---
        if booking_type == BookingType.DRIVER_ONLY:
            security_deposit_amount = Decimal("0.00")
        else:
            security_deposit_amount = FinancialCalculator.round_currency(config.security_deposit)

        # --- 5. PROMOTIONAL DISCOUNT ---
        promotional_discount = Decimal("0.00")

        # --- 6. CUSTOMER OBLIGATION AMOUNT ---
        customer_obligation_amount = FinancialCalculator.calculate_customer_obligation(
            base_rental_amount=base_rental_amount,
            driver_charge=driver_charge,
            promotional_discount=promotional_discount,
            platform_fee=platform_fee,
            security_deposit_amount=security_deposit_amount,
        )

        # Compute split preview for ADVANCE_20 vs FULL_100
        trip_subtotal = base_rental_amount + driver_charge - promotional_discount + platform_fee
        if payment_option == PaymentOption.ADVANCE_20:
            advance_payable = FinancialCalculator.round_currency(trip_subtotal * Decimal("0.20"))
            remaining_payable = FinancialCalculator.round_currency(
                max(Decimal("0.00"), customer_obligation_amount - advance_payable)
            )
        else:
            advance_payable = customer_obligation_amount
            remaining_payable = Decimal("0.00")

        breakdown = PricingBreakdown(
            hourly_rate=Decimal("0.00") if booking_type == BookingType.DRIVER_ONLY else config.hourly_rate,
            daily_rate=Decimal("0.00") if booking_type == BookingType.DRIVER_ONLY else config.daily_rate,
            weekly_rate=None if booking_type == BookingType.DRIVER_ONLY else config.weekly_rate,
            driver_hourly_rate=config.driver_hourly_rate,
            driver_daily_rate=config.driver_daily_rate,
            platform_fee_percentage=config.platform_fee_percentage,
            tax_percentage=tax_percentage,
            included_km_per_day=0 if booking_type == BookingType.DRIVER_ONLY else config.included_km_per_day,
            included_km_per_hour=0 if booking_type == BookingType.DRIVER_ONLY else config.included_km_per_hour,
            extra_km_rate=Decimal("0.00") if booking_type == BookingType.DRIVER_ONLY else extra_km_rate,
            pricing_tier_source=pricing_tier_source,
            vehicle_category=vehicle_category,
        )

        return PricingQuoteResponse(
            car_id=target_car_id,
            vehicle_category=vehicle_category,
            pricing_tier_source=pricing_tier_source,
            booking_type=booking_type,
            start_time=start_time,
            end_time=end_time,
            billable_hours=billable_hours,
            full_days=full_days,
            remainder_hours=remainder_hours,
            vehicle_rate_subtotal=vehicle_rate_subtotal,
            multi_day_discount_amount=multi_day_discount_amount,
            add_ons_amount=add_ons_amount,
            selected_add_ons=selected_addon_items,
            base_rental_amount=base_rental_amount,
            driver_charge=driver_charge,
            platform_service_fee=platform_service_fee,
            tax_amount=tax_amount,
            tax_percentage=tax_percentage,
            platform_fee=platform_fee,
            security_deposit_amount=security_deposit_amount,
            promotional_discount=promotional_discount,
            customer_obligation_amount=customer_obligation_amount,
            advance_payable_amount=advance_payable,
            remaining_payable_amount=remaining_payable,
            included_km=included_km,
            extra_km_rate=extra_km_rate,
            currency="INR",
            payment_option=payment_option.value,
            is_available=is_available,
            breakdown=breakdown,
        )
