from datetime import date, timedelta
import uuid
from decimal import Decimal
from sqlalchemy import select
from app.core.security import hash_password
from app.db.database import engine
from app.models.car import Car
from app.models.user import User
from sqlalchemy.orm import Session


def seed_demo_cars():
    with Session(engine) as session:
        # Check if demo cars already exist
        existing_cars = session.scalars(select(Car)).all()
        if existing_cars:
            print(f"Database already contains {len(existing_cars)} cars. Skipping seed.")
            return

        # Ensure demo owner exists
        owner_email = "demo_owner@gocars.com"
        owner = session.execute(select(User).where(User.email == owner_email)).scalar_one_or_none()
        if not owner:
            owner = User(
                first_name="Rajesh",
                last_name="Kumar",
                email=owner_email,
                phone="+919876543219",
                password_hash=hash_password("DemoOwner123!"),
                role="CAR_OWNER",
                is_active=True,
            )
            session.add(owner)
            session.flush()

        demo_cars = [
            Car(
                owner_id=owner.id,
                make="Hyundai",
                model="Creta SX(O)",
                year=2023,
                category="SUV",
                license_plate="TS09FA1234",
                vin="VINHYUCRETA2023001",
                color="Polar White",
                seating_capacity=5,
                fuel_type="Petrol",
                transmission="Automatic",
                location_city="Hyderabad",
                current_latitude=Decimal("17.443500"),
                current_longitude=Decimal("78.377200"),
                rc_number="RC-TS09-DEMO01",
                rc_expiry=date.today() + timedelta(days=730),
                insurance_policy_number="INS-DEMO-001",
                insurance_expiry=date.today() + timedelta(days=365),
                is_active=True,
                is_available=True,
            ),
            Car(
                owner_id=owner.id,
                make="Tata",
                model="Nexon EV Max",
                year=2024,
                category="SUV",
                license_plate="KA01MJ5678",
                vin="VINTATANEXON202402",
                color="Intensi-Teal",
                seating_capacity=5,
                fuel_type="Electric",
                transmission="Automatic",
                location_city="Bengaluru",
                current_latitude=Decimal("12.971600"),
                current_longitude=Decimal("77.594600"),
                rc_number="RC-KA01-DEMO02",
                rc_expiry=date.today() + timedelta(days=730),
                insurance_policy_number="INS-DEMO-002",
                insurance_expiry=date.today() + timedelta(days=365),
                is_active=True,
                is_available=True,
            ),
            Car(
                owner_id=owner.id,
                make="Toyota",
                model="Innova Crysta ZX",
                year=2023,
                category="PREMIUM_SUV",
                license_plate="MH02CL9012",
                vin="VINTOYINNOVA202303",
                color="Super White",
                seating_capacity=7,
                fuel_type="Diesel",
                transmission="Manual",
                location_city="Mumbai",
                current_latitude=Decimal("19.076000"),
                current_longitude=Decimal("72.877700"),
                rc_number="RC-MH02-DEMO03",
                rc_expiry=date.today() + timedelta(days=730),
                insurance_policy_number="INS-DEMO-003",
                insurance_expiry=date.today() + timedelta(days=365),
                is_active=True,
                is_available=True,
            ),
            Car(
                owner_id=owner.id,
                make="Mahindra",
                model="XUV700 AX7L",
                year=2024,
                category="PREMIUM_SUV",
                license_plate="DL08AB3456",
                vin="VINMAHXUV700202404",
                color="Electric Blue",
                seating_capacity=7,
                fuel_type="Diesel",
                transmission="Automatic",
                location_city="Delhi",
                current_latitude=Decimal("28.613900"),
                current_longitude=Decimal("77.209000"),
                rc_number="RC-DL08-DEMO04",
                rc_expiry=date.today() + timedelta(days=730),
                insurance_policy_number="INS-DEMO-004",
                insurance_expiry=date.today() + timedelta(days=365),
                is_active=True,
                is_available=True,
            ),
            Car(
                owner_id=owner.id,
                make="Kia",
                model="Seltos GTX+",
                year=2023,
                category="SUV",
                license_plate="TS07GL7890",
                vin="VINKIASELTOS202305",
                color="Gravity Grey",
                seating_capacity=5,
                fuel_type="Petrol",
                transmission="Automatic",
                location_city="Hyderabad",
                current_latitude=Decimal("17.437500"),
                current_longitude=Decimal("78.448200"),
                rc_number="RC-TS07-DEMO05",
                rc_expiry=date.today() + timedelta(days=730),
                insurance_policy_number="INS-DEMO-005",
                insurance_expiry=date.today() + timedelta(days=365),
                is_active=True,
                is_available=True,
            ),
            Car(
                owner_id=owner.id,
                make="Honda",
                model="City e:HEV Hybrid",
                year=2024,
                category="SEDAN",
                license_plate="KA05PQ2468",
                vin="VINHNDCITY2024006",
                color="Radiant Red",
                seating_capacity=5,
                fuel_type="Petrol",
                transmission="Automatic",
                location_city="Bengaluru",
                current_latitude=Decimal("12.935200"),
                current_longitude=Decimal("77.624500"),
                rc_number="RC-KA05-DEMO06",
                rc_expiry=date.today() + timedelta(days=730),
                insurance_policy_number="INS-DEMO-006",
                insurance_expiry=date.today() + timedelta(days=365),
                is_active=True,
                is_available=True,
            ),
        ]

        for car in demo_cars:
            session.add(car)
        session.commit()
        print(f"Successfully seeded {len(demo_cars)} demo cars for customer discovery.")

    # Automatically ensure pricing configurations exist for the seeded fleet
    from scripts.seed_pricing_configurations import seed_pricing_configurations
    seed_pricing_configurations()


if __name__ == "__main__":
    seed_demo_cars()
