from datetime import datetime, timezone, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import PaymentGatewayError, RefundError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.factory import get_gateway_adapter
from app.gateways.mock import MockPaymentGateway
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import BookingStatus, BookingType, PaymentGateway, PaymentStage, PaymentStatus
from app.models.pricing import PricingConfiguration
from app.models.user import User
from app.services.financial_calculator import FinancialCalculator
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService


@pytest.fixture
def api_client(db_session: Session):
    def override_get_db():
        yield db_session

    def override_get_db_transaction():
        savepoint = db_session.begin_nested()
        try:
            yield db_session
            savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_transaction] = override_get_db_transaction
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def test_pricing_config(db_session: Session) -> PricingConfiguration:
    config = db_session.query(PricingConfiguration).filter_by(booking_type="SELF_DRIVE").first()
    if not config:
        config = PricingConfiguration(
            booking_type="SELF_DRIVE",
            base_hourly_rate=Decimal("150.00"),
            daily_rate=Decimal("2000.00"),
            weekly_discount_percentage=Decimal("10.00"),
            weekend_multiplier=Decimal("1.25"),
            platform_fee_percentage=Decimal("10.00"),
            security_deposit=Decimal("3000.00"),
            driver_daily_allowance=Decimal("0.00"),
        )
        db_session.add(config)
        db_session.flush()
    return config


def test_health_liveness_works_independently_of_database(api_client: TestClient):
    """Confirm /health works without querying database and returns 200 OK."""
    resp = api_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "message" in data


def test_ready_database_probe_success_and_failure(db_session: Session):
    """Confirm /ready returns 200 when database connected, and 503 when disconnected."""
    # 1. Healthy database probe
    def healthy_get_db():
        yield db_session

    app.dependency_overrides[get_db] = healthy_get_db
    client = TestClient(app)
    resp = client.get("/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"

    # 2. Disconnected database probe (simulating DB query failure in readiness probe)
    def broken_get_db():
        mock_session = MagicMock()
        mock_session.execute.side_effect = Exception("Database connection failure")
        yield mock_session

    app.dependency_overrides[get_db] = broken_get_db
    failed_resp = client.get("/ready")
    assert failed_resp.status_code == 503
    failed_data = failed_resp.json()
    assert "Database connectivity unavailable" in failed_data["message"]
    app.dependency_overrides.clear()


def test_unauthenticated_requests_handled_safely(api_client: TestClient):
    """Confirm unauthenticated endpoints return clean 401s without leaking internals."""
    # Unauthenticated user endpoint
    resp = api_client.get("/api/v1/users/me")
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "UNAUTHORIZED"

    # Unauthenticated payment initiation
    pay_resp = api_client.post(
        "/api/v1/payments/initiate",
        json={
            "booking_id": str(uuid.uuid4()),
            "stage": "FULL_100",
            "gateway": "MOCK",
            "idempotency_key": str(uuid.uuid4()),
        },
    )
    assert pay_resp.status_code == 401
    assert pay_resp.json()["error_code"] == "UNAUTHORIZED"


def test_cross_customer_payment_authorization_barrier(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
    api_client: TestClient,
):
    """Confirm Customer A cannot initiate or confirm payment on Customer B's booking."""
    # Customer B (attacker or separate customer)
    customer_b = User(
        first_name="CustomerB",
        last_name="Separate",
        email=f"customer_b_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        is_active=True,
    )
    db_session.add(customer_b)
    db_session.flush()

    # Booking belongs to customer_user (Customer A)
    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=2),
        end_time=datetime.now(timezone.utc) + timedelta(days=4),
        pickup_location="Airport Terminal 2",
        dropoff_location="Hitec City",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("400.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("6400.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("6400.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    # Authenticate as Customer B
    token_b = create_access_token(user_id=customer_b.id, role="CUSTOMER")
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Attempt to initiate payment on Customer A's booking
    resp = api_client.post(
        "/api/v1/payments/initiate",
        headers=headers_b,
        json={
            "booking_id": str(booking.id),
            "stage": "FULL_100",
            "gateway": "MOCK",
            "idempotency_key": f"pay_b_{uuid.uuid4().hex[:8]}",
        },
    )
    # Must reject with 403 Forbidden
    assert resp.status_code == 403
    assert "access forbidden" in resp.json()["message"].lower()


def test_environment_configuration_validation_rules():
    """Verify production settings validator enforces security constraints without leaking secrets."""
    # 1. Production with fallback secret must fail
    with pytest.raises(ValueError, match="cannot use the default development fallback secret"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/db",
            environment="production",
            jwt_secret_key="gocars-secret-key-change-in-production",
        )

    # 2. Production with wildcard CORS must fail
    with pytest.raises(ValueError, match="cannot contain wildcard"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/db",
            environment="production",
            jwt_secret_key="a" * 64,
            cors_origins=["*"],
        )

    # 3. Production with RAZORPAY provider and missing credentials must fail
    with pytest.raises(ValueError, match="RAZORPAY_KEY_ID must be set"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/db",
            environment="production",
            jwt_secret_key="a" * 64,
            payment_gateway_provider="RAZORPAY",
            cors_origins=["https://gocars.com"],
        )

    # 4. Production with MOCK gateway resolution must fail in factory
    with patch("app.gateways.factory.settings") as mock_settings:
        mock_settings.environment = "production"
        mock_settings.payment_gateway_provider = "MOCK"
        with pytest.raises(PaymentGatewayError, match="Mock payment gateway cannot be used in production"):
            get_gateway_adapter("MOCK")


def test_three_booking_products_runtime_verification(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    driver_user: User,
    test_car: Car,
):
    """
    Verify server-authoritative financial calculation and entitlement posting across:
    1. SELF_DRIVE (Car required, driver entitlement = 0)
    2. DRIVER_ONLY (Car omitted, owner entitlement = 0)
    3. WITH_DRIVER (Car and driver required, separate entitlements)
    """
    payment_service = PaymentService(db_session, gateway_adapter=MockPaymentGateway())

    # 1. SELF_DRIVE
    b_self = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=5),
        end_time=datetime.now(timezone.utc) + timedelta(days=7),
        pickup_location="Hub 1",
        dropoff_location="Hub 1",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3500.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("350.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("5850.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("5850.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(b_self)
    db_session.flush()

    assert b_self.driver_id is None
    assert b_self.driver_charge == Decimal("0.00")
    settle_self = FinancialCalculator.calculate_booking_settlement(b_self)
    assert settle_self.owner_entitlement == Decimal("3500.00")
    assert settle_self.driver_entitlement == Decimal("0.00")

    pay_self = payment_service.initiate_online_payment(
        booking_id=b_self.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_self_{uuid.uuid4().hex[:8]}",
    )
    payment_service.confirm_online_payment(
        payment_id=pay_self.id,
        gateway_payment_id=f"gw_{uuid.uuid4().hex[:8]}",
        gateway_order_id=pay_self.gateway_order_id,
    )
    db_session.flush()
    assert b_self.status == "CONFIRMED"

    # 2. DRIVER_ONLY
    b_driver = Booking(
        customer_id=customer_user.id,
        car_id=None,
        driver_id=driver_user.id,
        owner_of_record_id=None,
        booking_type="DRIVER_ONLY",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=8),
        end_time=datetime.now(timezone.utc) + timedelta(days=10),
        pickup_location="Home",
        dropoff_location="Office",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("0.00"),
        driver_charge=Decimal("2400.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("240.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("2640.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("2640.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(b_driver)
    db_session.flush()

    assert b_driver.car_id is None
    assert b_driver.base_rental_amount == Decimal("0.00")
    assert b_driver.security_deposit_amount == Decimal("0.00")
    assert b_driver.driver_charge > Decimal("0.00")

    settle_driver = FinancialCalculator.calculate_booking_settlement(b_driver)
    assert settle_driver.owner_entitlement == Decimal("0.00")
    assert settle_driver.driver_entitlement == Decimal("2400.00")

    pay_driv = payment_service.initiate_online_payment(
        booking_id=b_driver.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_driv_{uuid.uuid4().hex[:8]}",
    )
    payment_service.confirm_online_payment(
        payment_id=pay_driv.id,
        gateway_payment_id=f"gw_{uuid.uuid4().hex[:8]}",
        gateway_order_id=pay_driv.gateway_order_id,
    )
    db_session.flush()
    assert b_driver.status == "CONFIRMED"

    # 3. WITH_DRIVER
    car_2 = Car(
        owner_id=owner_user.id,
        make="Toyota",
        model="Innova",
        year=2024,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Silver",
        seating_capacity=7,
        fuel_type="DIESEL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    db_session.add(car_2)
    db_session.flush()

    b_with = Booking(
        customer_id=customer_user.id,
        car_id=car_2.id,
        driver_id=driver_user.id,
        owner_of_record_id=owner_user.id,
        booking_type="WITH_DRIVER",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=12),
        end_time=datetime.now(timezone.utc) + timedelta(days=14),
        pickup_location="Hotel",
        dropoff_location="Airport",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("2000.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("700.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("9700.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("9700.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(b_with)
    db_session.flush()

    assert b_with.base_rental_amount > Decimal("0.00")
    assert b_with.driver_charge > Decimal("0.00")
    settle_with = FinancialCalculator.calculate_booking_settlement(b_with)
    assert settle_with.owner_entitlement == Decimal("5000.00")
    assert settle_with.driver_entitlement == Decimal("2000.00")

    pay_with = payment_service.initiate_online_payment(
        booking_id=b_with.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_with_{uuid.uuid4().hex[:8]}",
    )
    payment_service.confirm_online_payment(
        payment_id=pay_with.id,
        gateway_payment_id=f"gw_{uuid.uuid4().hex[:8]}",
        gateway_order_id=pay_with.gateway_order_id,
    )
    db_session.flush()
    assert b_with.status == "CONFIRMED"


def test_payment_recovery_and_over_refund_prevention(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    """Verify refund service prevents refunds exceeding captured payment amount."""
    payment_service = PaymentService(db_session, gateway_adapter=MockPaymentGateway())

    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=20),
        end_time=datetime.now(timezone.utc) + timedelta(days=22),
        pickup_location="Hub A",
        dropoff_location="Hub B",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("300.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("5300.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("5300.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    payment = payment_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"ref_pay_{uuid.uuid4().hex[:8]}",
    )
    payment_service.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=f"gw_ref_{uuid.uuid4().hex[:8]}",
        gateway_order_id=payment.gateway_order_id,
    )
    db_session.flush()

    captured_amt = payment.amount
    refund_svc = RefundService(db_session, gateway_adapter=MockPaymentGateway())

    # Excessive refund attempt: captured + 1000
    excess_amt = captured_amt + Decimal("1000.00")
    with pytest.raises(RefundError, match="exceeds refundable balance"):
        refund_svc.process_refund(
            booking_id=booking.id,
            amount=excess_amt,
            reason="Excessive refund attempt",
            idempotency_key=f"ex_ref_{uuid.uuid4().hex[:8]}",
        )
