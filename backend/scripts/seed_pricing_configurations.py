from decimal import Decimal
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import engine
from app.models.car import Car
from app.models.pricing import PricingConfiguration


CATEGORY_PRICING_DEFAULTS: dict[str, dict[str, Decimal | int]] = {
    "HATCHBACK": {
        "hourly_rate": Decimal("175.00"),
        "daily_rate": Decimal("1900.00"),
        "weekly_rate": Decimal("11400.00"),
        "driver_hourly_rate": Decimal("140.00"),
        "driver_daily_rate": Decimal("1100.00"),
        "security_deposit": Decimal("1500.00"),
        "platform_fee_percentage": Decimal("10.00"),
        "tax_percentage": Decimal("5.00"),
        "included_km_per_day": 220,
        "included_km_per_hour": 18,
        "extra_km_rate": Decimal("12.00"),
    },
    "SEDAN": {
        "hourly_rate": Decimal("200.00"),
        "daily_rate": Decimal("2500.00"),
        "weekly_rate": Decimal("14800.00"),
        "driver_hourly_rate": Decimal("150.00"),
        "driver_daily_rate": Decimal("1200.00"),
        "security_deposit": Decimal("2000.00"),
        "platform_fee_percentage": Decimal("10.00"),
        "tax_percentage": Decimal("5.00"),
        "included_km_per_day": 250,
        "included_km_per_hour": 20,
        "extra_km_rate": Decimal("15.00"),
    },
    "SUV": {
        "hourly_rate": Decimal("280.00"),
        "daily_rate": Decimal("3100.00"),
        "weekly_rate": Decimal("18500.00"),
        "driver_hourly_rate": Decimal("175.00"),
        "driver_daily_rate": Decimal("1400.00"),
        "security_deposit": Decimal("2500.00"),
        "platform_fee_percentage": Decimal("10.00"),
        "tax_percentage": Decimal("5.00"),
        "included_km_per_day": 280,
        "included_km_per_hour": 22,
        "extra_km_rate": Decimal("18.00"),
    },
    "PREMIUM_SUV": {
        "hourly_rate": Decimal("350.00"),
        "daily_rate": Decimal("3900.00"),
        "weekly_rate": Decimal("23000.00"),
        "driver_hourly_rate": Decimal("200.00"),
        "driver_daily_rate": Decimal("1600.00"),
        "security_deposit": Decimal("3500.00"),
        "platform_fee_percentage": Decimal("10.00"),
        "tax_percentage": Decimal("5.00"),
        "included_km_per_day": 300,
        "included_km_per_hour": 25,
        "extra_km_rate": Decimal("20.00"),
    },
    "LUXURY": {
        "hourly_rate": Decimal("550.00"),
        "daily_rate": Decimal("6200.00"),
        "weekly_rate": Decimal("36500.00"),
        "driver_hourly_rate": Decimal("250.00"),
        "driver_daily_rate": Decimal("2000.00"),
        "security_deposit": Decimal("5000.00"),
        "platform_fee_percentage": Decimal("10.00"),
        "tax_percentage": Decimal("5.00"),
        "included_km_per_day": 300,
        "included_km_per_hour": 25,
        "extra_km_rate": Decimal("28.00"),
    },
}


def _infer_vehicle_category_and_rates(car: Car) -> tuple[str, dict[str, Decimal | int]]:
    model_upper = (car.model or "").upper()
    if "INNOVA" in model_upper or "XUV700" in model_upper or "FORTUNER" in model_upper:
        cat = "PREMIUM_SUV"
    elif "CRETA" in model_upper or "SELTOS" in model_upper or "NEXON" in model_upper or "CURVV" in model_upper or "THAR" in model_upper or "SCORPIO" in model_upper:
        cat = "SUV"
    elif "SWIFT" in model_upper or "I20" in model_upper or "BALENO" in model_upper or "ALTROZ" in model_upper:
        cat = "HATCHBACK"
    elif "BMW" in model_upper or "MERCEDES" in model_upper or "AUDI" in model_upper or "CAMRY" in model_upper:
        cat = "LUXURY"
    else:
        cat = (car.category or "SEDAN").upper()

    base = dict(CATEGORY_PRICING_DEFAULTS.get(cat, CATEGORY_PRICING_DEFAULTS["SEDAN"]))
    # Subtle vehicle-specific differentiation within categories
    if "CURVV" in model_upper:
        base["hourly_rate"] = Decimal("300.00")
        base["daily_rate"] = Decimal("3300.00")
        base["weekly_rate"] = Decimal("19600.00")
    elif "NEXON EV" in model_upper:
        base["hourly_rate"] = Decimal("260.00")
        base["daily_rate"] = Decimal("2850.00")
        base["weekly_rate"] = Decimal("16900.00")
    elif "CRETA" in model_upper:
        base["hourly_rate"] = Decimal("275.00")
        base["daily_rate"] = Decimal("3000.00")
        base["weekly_rate"] = Decimal("17800.00")
    elif "SELTOS" in model_upper:
        base["hourly_rate"] = Decimal("270.00")
        base["daily_rate"] = Decimal("2950.00")
        base["weekly_rate"] = Decimal("17500.00")
    elif "XUV700" in model_upper:
        base["hourly_rate"] = Decimal("360.00")
        base["daily_rate"] = Decimal("4100.00")
        base["weekly_rate"] = Decimal("24200.00")
    elif "INNOVA" in model_upper:
        base["hourly_rate"] = Decimal("340.00")
        base["daily_rate"] = Decimal("3800.00")
        base["weekly_rate"] = Decimal("22500.00")
    elif "CITY" in model_upper:
        base["hourly_rate"] = Decimal("240.00")
        base["daily_rate"] = Decimal("2650.00")
        base["weekly_rate"] = Decimal("15700.00")
    return cat, base


def seed_pricing_configurations():
    """
    Seed authoritative global, category-tier, and car-specific dynamic pricing configurations.
    Includes weekly rates, included km allowance, extra km rates, and GST tax rates.
    """
    with Session(engine) as session:
        # 1. Global Default Configuration (car_id=None, category=None)
        global_config = session.execute(
            select(PricingConfiguration).where(
                PricingConfiguration.car_id.is_(None),
                PricingConfiguration.category.is_(None),
                PricingConfiguration.is_active.is_(True),
            )
        ).scalar_one_or_none()

        if not global_config:
            global_config = PricingConfiguration(
                id=uuid.uuid4(),
                car_id=None,
                category=None,
                hourly_rate=Decimal("200.00"),
                daily_rate=Decimal("2500.00"),
                weekly_rate=Decimal("14800.00"),
                included_km_per_day=250,
                included_km_per_hour=20,
                extra_km_rate=Decimal("15.00"),
                tax_percentage=Decimal("5.00"),
                driver_hourly_rate=Decimal("150.00"),
                driver_daily_rate=Decimal("1200.00"),
                security_deposit=Decimal("2000.00"),
                platform_fee_percentage=Decimal("10.00"),
                is_active=True,
            )
            session.add(global_config)
        else:
            global_config.weekly_rate = Decimal("14800.00")
            global_config.included_km_per_day = 250
            global_config.included_km_per_hour = 20
            global_config.extra_km_rate = Decimal("15.00")
            global_config.tax_percentage = Decimal("5.00")

        # 2. Category-tier default configurations (car_id=None, category=<CAT>)
        for cat, cfg_vals in CATEGORY_PRICING_DEFAULTS.items():
            cat_cfg = session.execute(
                select(PricingConfiguration).where(
                    PricingConfiguration.car_id.is_(None),
                    PricingConfiguration.category == cat,
                    PricingConfiguration.is_active.is_(True),
                )
            ).scalar_one_or_none()
            if not cat_cfg:
                cat_cfg = PricingConfiguration(
                    id=uuid.uuid4(),
                    car_id=None,
                    category=cat,
                    is_active=True,
                    **cfg_vals,
                )
                session.add(cat_cfg)
            else:
                for k, v in cfg_vals.items():
                    setattr(cat_cfg, k, v)

        # 3. Assign proper categories + car-specific pricing schedules for active showcase vehicles
        cars = session.scalars(select(Car).where(Car.is_active.is_(True))).all()
        for car in cars:
            cat, cfg_vals = _infer_vehicle_category_and_rates(car)
            car.category = cat

            car_cfg = session.execute(
                select(PricingConfiguration).where(
                    PricingConfiguration.car_id == car.id,
                    PricingConfiguration.is_active.is_(True),
                )
            ).scalar_one_or_none()

            if not car_cfg:
                car_cfg = PricingConfiguration(
                    id=uuid.uuid4(),
                    car_id=car.id,
                    category=cat,
                    is_active=True,
                    **cfg_vals,
                )
                session.add(car_cfg)
            else:
                car_cfg.category = cat
                for k, v in cfg_vals.items():
                    setattr(car_cfg, k, v)

        session.commit()
        print("Dynamic category & vehicle pricing configurations seeded successfully.")


if __name__ == "__main__":
    seed_pricing_configurations()
