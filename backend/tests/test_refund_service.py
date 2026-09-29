from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import (
    RefundAllocationMismatchError,
    RefundError,
    RefundExceedsPaymentError,
)
from app.gateways.mock import MockPaymentGateway
from app.models.enums import PaymentGateway, PaymentStage, RefundStatus
from app.schemas.financial import RefundAllocationCreate
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService


def test_single_payment_refund(db_session: Session, test_booking, customer_user):
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    # 1. Pay 1200
    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_{uuid.uuid4().hex}"
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:6]}")

    # 2. Refund 500
    idemp_key = f"rfnd_{uuid.uuid4().hex}"
    refund = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Customer cancellation within free window",
        idempotency_key=idemp_key
    )

    assert refund.id is not None
    assert refund.amount == Decimal("500.00")
    assert refund.status == RefundStatus.PROCESSED.value
    # Confirm NO payment_id on refund model
    assert not hasattr(refund, "payment_id") or getattr(refund, "payment_id", None) is None

    # Check booking projections
    assert test_booking.amount_refunded == Decimal("500.00")
    assert test_booking.net_paid == Decimal("700.00")  # 1200 - 500

    # Check allocations
    assert len(refund.allocations) == 1
    assert refund.allocations[0].payment_id == p1.id
    assert refund.allocations[0].allocated_amount == Decimal("500.00")

    # Check ledger
    ledger = LedgerService(db_session)
    hold_bal = ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id)
    assert hold_bal == Decimal("700.00")  # 1200 - 500


def test_multi_payment_refund(db_session: Session, test_booking, customer_user):
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    # 1. Pay Advance: 1200
    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay1_{uuid.uuid4().hex}"
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw1_{uuid.uuid4().hex[:6]}")

    # 2. Pay Security Deposit: 2000
    p2 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay2_{uuid.uuid4().hex}"
    )
    pay_service.confirm_online_payment(p2.id, gateway_payment_id=f"gw2_{uuid.uuid4().hex[:6]}")

    assert test_booking.amount_paid == Decimal("3200.00")

    # 3. Multi-payment refund spanning both payments: 1800 (1200 from p1, 600 from p2)
    allocations = [
        RefundAllocationCreate(payment_id=p1.id, allocated_amount=Decimal("1200.00")),
        RefundAllocationCreate(payment_id=p2.id, allocated_amount=Decimal("600.00")),
    ]

    refund = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("1800.00"),
        reason="Trip cancellation partial refund",
        idempotency_key=f"rfnd_multi_{uuid.uuid4().hex}",
        allocations=allocations
    )

    assert refund.amount == Decimal("1800.00")
    assert len(refund.allocations) == 2
    assert test_booking.amount_refunded == Decimal("1800.00")
    assert test_booking.net_paid == Decimal("1400.00")  # 3200 - 1800

    # Verify ledger lines and isolation:
    # LIABILITY_CUSTOMER_HOLD reversed 1200 (balance 0)
    # LIABILITY_SECURITY_DEPOSIT reversed 600 (balance 1400)
    ledger = LedgerService(db_session)
    hold_bal = ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id)
    dep_bal = ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id)
    assert hold_bal == Decimal("0.00")
    assert dep_bal == Decimal("1400.00")


def test_security_deposit_refund_isolation(db_session: Session, test_booking, customer_user):
    """Verify security deposit refund directly reverses LIABILITY_SECURITY_DEPOSIT without touching hold."""
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)
    ledger = LedgerService(db_session)

    # 1. Capture pure security deposit: 2000
    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dep_{uuid.uuid4().hex}"
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_dep_{uuid.uuid4().hex[:6]}")

    assert ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id) == Decimal("2000.00")
    assert ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id) == Decimal("0.00")

    # 2. Refund the security deposit: 2000
    refund = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("2000.00"),
        reason="Post-trip inspection passed - full deposit refund",
        idempotency_key=f"rfnd_dep_{uuid.uuid4().hex}"
    )

    assert refund.status == RefundStatus.PROCESSED.value
    # Deposit liability must be exactly 0; customer hold must remain 0 (untouched)
    assert ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id) == Decimal("0.00")
    assert ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id) == Decimal("0.00")


def test_offline_driver_refund_blocked(db_session: Session, test_booking, driver_user):
    """Verify automated gateway refunds cannot be issued against offline driver cash collections."""
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    # Driver collects remaining cash 2000
    p_offline = pay_service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_col_{uuid.uuid4().hex}",
        collected_amount=Decimal("2000.00")
    )

    # Attempt automated gateway refund against this offline payment
    allocations = [
        RefundAllocationCreate(payment_id=p_offline.id, allocated_amount=Decimal("500.00"))
    ]

    with pytest.raises(RefundError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("500.00"),
            reason="Customer dispute over cash payment",
            idempotency_key=f"rfnd_off_{uuid.uuid4().hex}",
            allocations=allocations
        )

    assert "Automated gateway refund is not supported for offline driver payment" in str(exc_info.value)
    assert "not received through the gateway" in str(exc_info.value)


def test_refund_exceeds_paid_amount_fails(db_session: Session, test_booking, customer_user):
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_{uuid.uuid4().hex}"
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:6]}")

    # Paid is 1200; attempt to refund 1500
    with pytest.raises(RefundExceedsPaymentError):
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("1500.00"),
            reason="Exceeding refund",
            idempotency_key=f"rfnd_exc_{uuid.uuid4().hex}"
        )


def test_allocation_sum_mismatch_fails(db_session: Session, test_booking, customer_user):
    mock_gw = MockPaymentGateway()
    pay_service = PaymentService(db_session, gateway_adapter=mock_gw)
    ref_service = RefundService(db_session, gateway_adapter=mock_gw)

    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_{uuid.uuid4().hex}"
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:6]}")

    allocations = [
        RefundAllocationCreate(payment_id=p1.id, allocated_amount=Decimal("300.00")),
    ]

    # Amount is 500, but allocation sum is 300
    with pytest.raises(RefundAllocationMismatchError):
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("500.00"),
            reason="Mismatched allocation",
            idempotency_key=f"rfnd_mis_{uuid.uuid4().hex}",
            allocations=allocations
        )
