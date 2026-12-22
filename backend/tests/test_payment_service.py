from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import PaymentGatewayError, PaymentValidationError
from app.gateways.mock import MockPaymentGateway
from app.models.enums import PaymentGateway, PaymentStage, PaymentStatus
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService


def test_online_payment_lifecycle(db_session: Session, test_booking, customer_user):
    mock_gw = MockPaymentGateway()
    service = PaymentService(db_session, gateway_adapter=mock_gw)

    idemp_key = f"pay_key_{uuid.uuid4().hex}"
    
    # 1. Initiate ADVANCE_20 payment (20% of 4000+1500-500+1000 = 6000 * 0.20 = 1200.00)
    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key
    )

    assert payment.id is not None
    assert payment.amount == Decimal("1200.00")
    assert payment.status == PaymentStatus.PENDING.value
    assert payment.gateway_order_id is not None

    # Idempotent replay of initiation returns same payment
    replay = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key
    )
    assert replay.id == payment.id

    # 2. Confirm payment capture
    gw_pay_id = f"mock_pay_{uuid.uuid4().hex[:8]}"
    confirmed = service.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=gw_pay_id
    )

    assert confirmed.status == PaymentStatus.SUCCESSFUL.value
    assert confirmed.gateway_payment_id == gw_pay_id

    # Check booking projection updates
    assert test_booking.amount_collected_by_gocars == Decimal("1200.00")
    assert test_booking.amount_paid == Decimal("1200.00")
    assert test_booking.amount_due == Decimal("6800.00")  # 8000 - 1200
    assert test_booking.payment_stage == "PARTIALLY_PAID"

    # Check General Ledger entries
    ledger = LedgerService(db_session)
    cash_bal = ledger.get_account_balance("ASSET_CASH_GATEWAY")
    hold_bal = ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id)
    assert cash_bal >= Decimal("1200.00")
    assert hold_bal >= Decimal("1200.00")


def test_payment_gateway_failure(db_session: Session, test_booking, customer_user):
    mock_gw = MockPaymentGateway()
    service = PaymentService(db_session, gateway_adapter=mock_gw)

    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_fail_{uuid.uuid4().hex}"
    )

    # Simulate failing gateway verification
    with pytest.raises(PaymentGatewayError):
        service.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id="fail_card_declined"
        )

    assert payment.status == PaymentStatus.FAILED.value
    # Booking amounts must not have changed
    assert test_booking.amount_paid == Decimal("0.00")


def test_direct_driver_cash_collection(db_session: Session, test_booking, driver_user):
    service = PaymentService(db_session)

    idemp_key = f"drv_cash_{uuid.uuid4().hex}"
    collection_amount = Decimal("3000.00")

    initial_obligation = test_booking.customer_obligation_amount
    ledger = LedgerService(db_session)
    initial_platform_rev = ledger.get_account_balance("REVENUE_PLATFORM_COMMISSION")

    # Driver collects 3000 in cash
    payment = service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=idemp_key,
        collected_amount=collection_amount
    )

    assert payment.status == PaymentStatus.SUCCESSFUL.value
    assert payment.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value

    # Verify Approved Rules:
    # 1. Customer obligation remains unchanged
    assert test_booking.customer_obligation_amount == initial_obligation
    # 2. Driver collected increases
    assert test_booking.amount_collected_by_driver == Decimal("3000.00")
    # 3. GoCars collected remains 0
    assert test_booking.amount_collected_by_gocars == Decimal("0.00")
    # 4. Total paid increases and due decreases
    assert test_booking.amount_paid == Decimal("3000.00")
    assert test_booking.amount_due == Decimal("5000.00")  # 8000 - 3000

    # 5. Commission receivable from driver is posted to ASSET_AR_DRIVER
    driver_ar_bal = ledger.get_account_balance("ASSET_AR_DRIVER", party_id=driver_user.id)
    # Booking platform fee was 1000.00
    assert driver_ar_bal == Decimal("1000.00")

    platform_rev_delta = ledger.get_account_balance("REVENUE_PLATFORM_COMMISSION") - initial_platform_rev
    assert platform_rev_delta == Decimal("1000.00")
