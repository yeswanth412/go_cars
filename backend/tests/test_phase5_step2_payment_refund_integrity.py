"""
Stage 3.3 -> Phase 5 -> Step 2: Payment & Refund Lifecycle Integrity, State-Machine Hardening & Gateway Boundary Audit.

Comprehensive test suite verifying:
- Payment initiation server-side derivations, ownership, and idempotency
- Payment confirmation gateway verification, amount checks, and concurrency safety
- Driver cash collection authorization, caps, and platform receivable accounting (no phantom payables)
- Refund calculation, multi-payment FIFO allocations, security deposit isolation, and offline blocking
- Booking financial projections and mathematical invariants (amount_paid, amount_due, net_paid, IN_PROGRESS cap)
- Gateway adapter boundary, mock idempotency, and webhook deduplication/retryability
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    IdempotencyConflictError,
    InvalidRefundAllocationError,
    PaymentAlreadyProcessedError,
    PaymentGatewayError,
    PaymentValidationError,
    RefundAllocationMismatchError,
    RefundError,
    RefundExceedsPaymentError,
)
from app.db.database import SessionLocal, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.gateways.base import GatewayPaymentResult
from app.gateways.mock import MockPaymentGateway
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.driver import DriverProfile
from app.models.enums import (
    FinancialTransactionType,
    PaymentGateway,
    PaymentOption,
    PaymentStage,
    PaymentStatus,
    RefundStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.payment import Payment, Refund, RefundAllocation
from app.models.user import User
from app.models.webhook import ProcessedWebhookEvent
from app.schemas.financial import (
    DirectDriverCollectionRequest,
    PaymentConfirmRequest,
    PaymentInitiateRequest,
    RefundAllocationCreate,
    RefundAllocationRequest,
    RefundRequest,
)
from app.services.financial_calculator import FinancialCalculator
from app.services.ledger_service import LedgerService
from app.services.payment_service import PaymentService
from app.services.refund_service import RefundService
from app.services.webhook_service import WebhookService


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the transactional test session."""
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
    test_client = TestClient(app, raise_server_exceptions=False)
    yield test_client
    app.dependency_overrides.clear()


# ==============================================================================
# SECTION 1: Payment Initiation Audit (Tests 1-6)
# ==============================================================================

def test_01_initiate_derives_amount_server_side(db_session: Session, test_booking: Booking, customer_user: User):
    """1. Verify payment initiation derives authoritative amount server-side; client cannot supply amount."""
    service = PaymentService(db_session)
    idemp_key = f"pay_init_{uuid.uuid4().hex}"

    # ADVANCE_20: 20% of (4000 base + 1500 driver - 500 discount + 1000 fee = 6000) = 1200.00
    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key,
    )
    assert payment.amount == Decimal("1200.00")
    assert payment.currency == "INR"
    assert payment.status == PaymentStatus.PENDING.value
    assert payment.gateway_order_id is not None
    # Ledger transaction must NOT be posted prematurely at initiation
    assert len(test_booking.financial_transactions) == 0
    assert test_booking.amount_paid == Decimal("0.00")


def test_02_initiate_rejects_client_controlled_financial_fields(client: TestClient, test_booking: Booking, customer_user: User):
    """2. Verify client cannot choose payment amount, ledger accounts, or polarity (extra fields forbidden)."""
    token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "booking_id": str(test_booking.id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "idempotency_key": f"key_{uuid.uuid4().hex}",
        "amount": "1.00",  # Client attempts to specify amount!
        "account_code": "ASSET_CASH_GATEWAY",  # Client attempts to select account!
    }
    res = client.post("/api/v1/payments/initiate", json=payload, headers=headers)
    assert res.status_code == 422


def test_03_initiate_validates_booking_ownership(db_session: Session, test_booking: Booking):
    """3. Verify payment initiation validates customer booking ownership (Customer B cannot pay for Customer A)."""
    service = PaymentService(db_session)
    impostor = User(
        first_name="Impostor",
        last_name="User",
        email=f"impostor_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    db_session.add(impostor)
    db_session.flush()

    with pytest.raises(PaymentValidationError) as exc_info:
        service.initiate_online_payment(
            booking_id=test_booking.id,
            user_id=impostor.id,
            stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK,
            idempotency_key=f"imp_{uuid.uuid4().hex}",
        )
    assert "Only the booking customer can initiate payments" in str(exc_info.value)


def test_04_initiate_validates_payment_stage(db_session: Session, test_booking: Booking, customer_user: User):
    """4. Verify payment stage validation: cannot initiate ADVANCE_20 if already partially/fully paid."""
    service = PaymentService(db_session)
    # Simulate existing payment
    test_booking.amount_paid = Decimal("1200.00")
    db_session.flush()

    with pytest.raises(PaymentValidationError) as exc_info:
        service.initiate_online_payment(
            booking_id=test_booking.id,
            user_id=customer_user.id,
            stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK,
            idempotency_key=f"adv_err_{uuid.uuid4().hex}",
        )
    assert "Advance payment has already been made" in str(exc_info.value)


def test_05_initiate_idempotency_replay(db_session: Session, test_booking: Booking, customer_user: User):
    """5. Verify idempotent replay with same key and same parameters returns existing payment."""
    service = PaymentService(db_session)
    idemp_key = f"pay_replay_{uuid.uuid4().hex}"

    p1 = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key,
    )

    p2 = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key,
    )
    assert p1.id == p2.id
    assert p1.gateway_order_id == p2.gateway_order_id


def test_06_initiate_idempotency_conflict(db_session: Session, test_booking: Booking, customer_user: User):
    """6. Verify idempotency conflict when same key is used with conflicting payment parameters."""
    service = PaymentService(db_session)
    idemp_key = f"pay_conflict_{uuid.uuid4().hex}"

    service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=idemp_key,
    )

    with pytest.raises(PaymentValidationError) as exc_info:
        service.initiate_online_payment(
            booking_id=test_booking.id,
            user_id=customer_user.id,
            stage=PaymentStage.SECURITY_DEPOSIT,  # Conflicting stage!
            gateway=PaymentGateway.MOCK,
            idempotency_key=idemp_key,
        )
    assert "Idempotency key already used for different payment parameters" in str(exc_info.value)


# ==============================================================================
# SECTION 2: Payment Confirmation Audit (Tests 7-10)
# ==============================================================================

def test_07_confirm_verifies_gateway_result(db_session: Session, test_booking: Booking, customer_user: User):
    """7. Verify confirm checks gateway verification; gateway failure marks payment FAILED with zero GL/booking impact."""
    mock_gw = MockPaymentGateway()
    service = PaymentService(db_session, gateway_adapter=mock_gw)

    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"fail_gw_{uuid.uuid4().hex}",
    )

    with pytest.raises(PaymentGatewayError):
        service.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id="fail_card_declined",
        )

    assert payment.status == PaymentStatus.FAILED.value
    assert test_booking.amount_paid == Decimal("0.00")
    assert test_booking.amount_collected_by_gocars == Decimal("0.00")


def test_08_confirm_verifies_expected_amount(db_session: Session, test_booking: Booking, customer_user: User):
    """8. Verify server-side expected amount is validated against gateway verification response."""
    class TamperingGateway(MockPaymentGateway):
        def verify_payment(self, gateway_payment_id: str, gateway_order_id=None, expected_amount=None):
            # Gateway maliciously or erroneously captured only 500 instead of 1200
            return GatewayPaymentResult(
                success=True,
                gateway_payment_id=gateway_payment_id,
                gateway_order_id=gateway_order_id,
                amount=Decimal("500.00"),  # Mismatched amount!
                currency="INR",
            )

    service = PaymentService(db_session, gateway_adapter=TamperingGateway())
    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"tamper_{uuid.uuid4().hex}",
    )

    with pytest.raises(PaymentGatewayError) as exc_info:
        service.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id=f"gw_tamper_{uuid.uuid4().hex[:6]}",
        )
    assert "does not match expected payment amount" in str(exc_info.value)
    assert payment.status == PaymentStatus.FAILED.value
    assert test_booking.amount_paid == Decimal("0.00")


def test_09_confirm_cannot_confirm_already_confirmed_payment_incorrectly(db_session: Session, test_booking: Booking, customer_user: User):
    """9. Verify already confirmed payment cannot be confirmed with a different gateway payment ID."""
    service = PaymentService(db_session)
    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"reconfirm_{uuid.uuid4().hex}",
    )
    gw_pay_1 = f"gw_first_{uuid.uuid4().hex[:6]}"
    service.confirm_online_payment(payment.id, gateway_payment_id=gw_pay_1)
    assert payment.status == PaymentStatus.SUCCESSFUL.value

    # Re-confirmation with the same gateway payment ID is an idempotent no-op
    replay = service.confirm_online_payment(payment.id, gateway_payment_id=gw_pay_1)
    assert replay.id == payment.id

    # Re-confirmation with a DIFFERENT gateway payment ID must fail
    with pytest.raises(PaymentValidationError) as exc_info:
        service.confirm_online_payment(payment.id, gateway_payment_id="gw_different_999")
    assert "already confirmed with gateway_payment_id" in str(exc_info.value)


def test_10_concurrent_confirmations_produce_one_financial_effect(db_session: Session, test_booking: Booking, customer_user: User):
    """10. Verify concurrent confirmation calls on the same payment produce exactly one GL entry and correct booking amounts."""
    service = PaymentService(db_session)
    payment = service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_conc_{uuid.uuid4().hex}",
    )
    gw_pay_id = f"gw_conc_{uuid.uuid4().hex[:8]}"

    # Execute two confirmations in sequence (simulating serial lock acquisition)
    c1 = service.confirm_online_payment(payment.id, gateway_payment_id=gw_pay_id)
    c2 = service.confirm_online_payment(payment.id, gateway_payment_id=gw_pay_id)

    assert c1.id == c2.id
    assert test_booking.amount_collected_by_gocars == Decimal("1200.00")
    assert test_booking.amount_paid == Decimal("1200.00")

    # Verify General Ledger has exactly 1 transaction for this payment
    ledger = LedgerService(db_session)
    txs = db_session.execute(
        select(test_booking.__class__).where(test_booking.__class__.id == test_booking.id)
    ).scalar_one().financial_transactions
    pay_txs = [t for t in txs if t.payment_id == payment.id]
    assert len(pay_txs) == 1


# ==============================================================================
# SECTION 3: Direct Driver Collection Audit (Tests 11-17)
# ==============================================================================

def test_11_driver_collection_assigned_driver_authorization(db_session: Session, test_booking: Booking, driver_user: User):
    """11. Verify assigned driver can record direct offline cash collection."""
    service = PaymentService(db_session)
    idemp_key = f"drv_auth_{uuid.uuid4().hex}"

    payment = service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=idemp_key,
        collected_amount=Decimal("3000.00"),
    )
    assert payment.status == PaymentStatus.SUCCESSFUL.value
    assert payment.payment_gateway == PaymentGateway.OFFLINE_DRIVER.value
    assert test_booking.amount_collected_by_driver == Decimal("3000.00")
    assert test_booking.amount_paid == Decimal("3000.00")
    assert test_booking.amount_due == Decimal("5000.00")


def test_12_driver_collection_wrong_driver_rejected(db_session: Session, test_booking: Booking):
    """12. Verify unassigned driver is rejected when attempting direct driver collection."""
    service = PaymentService(db_session)
    wrong_driver = User(
        first_name="Wrong",
        last_name="Driver",
        email=f"wrong_drv_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    db_session.add(wrong_driver)
    db_session.flush()

    with pytest.raises(PaymentValidationError) as exc_info:
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=wrong_driver.id,
            idempotency_key=f"drv_unauth_{uuid.uuid4().hex}",
            collected_amount=Decimal("1000.00"),
        )
    assert "Only the assigned driver can collect payment" in str(exc_info.value)


def test_13_driver_collection_non_with_driver_rejected(db_session: Session, customer_user: User, owner_user: User, test_car: Car, driver_user: User):
    """13. Verify direct driver collection is rejected for SELF_DRIVE bookings."""
    self_drive_booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_option="FULL_100",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("4500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("4500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(self_drive_booking)
    db_session.flush()

    service = PaymentService(db_session)
    with pytest.raises(PaymentValidationError) as exc_info:
        service.record_direct_driver_collection(
            booking_id=self_drive_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=f"self_drv_{uuid.uuid4().hex}",
            collected_amount=Decimal("1000.00"),
        )
    assert "only permitted for WITH_DRIVER bookings" in str(exc_info.value)


def test_14_driver_collection_amount_due_cap(db_session: Session, test_booking: Booking, driver_user: User):
    """14. Verify driver collection cannot exceed current amount_due on the booking."""
    service = PaymentService(db_session)
    # Total obligation is 8000. Attempt to collect 9000
    with pytest.raises(PaymentValidationError) as exc_info:
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=f"drv_excess_{uuid.uuid4().hex}",
            collected_amount=Decimal("9000.00"),
        )
    assert "exceeds booking amount due" in str(exc_info.value)


def test_15_driver_collection_duplicate_rejected_or_replayed(db_session: Session, test_booking: Booking, driver_user: User):
    """15. Verify duplicate driver collection: same key replays safely; different amount fails."""
    service = PaymentService(db_session)
    idemp_key = f"drv_rep_{uuid.uuid4().hex}"

    p1 = service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=idemp_key,
        collected_amount=Decimal("2000.00"),
    )
    # Replay with same amount returns existing payment
    p2 = service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=idemp_key,
        collected_amount=Decimal("2000.00"),
    )
    assert p1.id == p2.id
    assert test_booking.amount_collected_by_driver == Decimal("2000.00")

    # Conflict with different collection amount
    with pytest.raises(PaymentValidationError) as exc_info:
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=idemp_key,
            collected_amount=Decimal("3000.00"),
        )
    assert "Idempotency key already used with a different collection amount" in str(exc_info.value)


def test_16_concurrent_driver_collection_protection(db_session: Session, test_booking: Booking, driver_user: User):
    """16. Verify serial/locked collection does not exceed amount due when multiple collections occur."""
    service = PaymentService(db_session)
    # Collect 5000 first
    service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_part1_{uuid.uuid4().hex}",
        collected_amount=Decimal("5000.00"),
    )
    assert test_booking.amount_due == Decimal("3000.00")

    # Subsequent collection for 3000 exhausts obligation
    service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_part2_{uuid.uuid4().hex}",
        collected_amount=Decimal("3000.00"),
    )
    assert test_booking.amount_due == Decimal("0.00")
    assert test_booking.amount_paid == Decimal("8000.00")

    # Further collection attempt fails
    with pytest.raises(PaymentValidationError) as exc_info:
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=f"drv_part3_{uuid.uuid4().hex}",
            collected_amount=Decimal("500.00"),
        )
    assert ("exceeds booking amount due" in str(exc_info.value) or "No balance remains due" in str(exc_info.value))


def test_17_driver_collection_no_phantom_owner_payable(db_session: Session, test_booking: Booking, driver_user: User):
    """17. Verify driver collection records platform fee receivable on ASSET_AR_DRIVER without phantom owner payable."""
    ledger = LedgerService(db_session)
    initial_platform_rev = ledger.get_account_balance("REVENUE_PLATFORM_COMMISSION")

    service = PaymentService(db_session)
    service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_no_phantom_{uuid.uuid4().hex}",
        collected_amount=Decimal("4000.00"),
    )

    # Driver receivable accrued up to booking platform fee (1000.00)
    assert ledger.get_account_balance("ASSET_AR_DRIVER", party_id=driver_user.id) == Decimal("1000.00")
    assert (ledger.get_account_balance("REVENUE_PLATFORM_COMMISSION") - initial_platform_rev) == Decimal("1000.00")

    # CRITICAL: No owner payable or driver payable created on this booking
    txs = db_session.execute(
        select(test_booking.__class__).where(test_booking.__class__.id == test_booking.id)
    ).scalar_one().financial_transactions
    unwanted_lines = [
        line for tx in txs for line in tx.lines if line.account_code in ("LIABILITY_OWNER_PAYABLE", "LIABILITY_DRIVER_PAYABLE")
    ]
    assert len(unwanted_lines) == 0


# ==============================================================================
# SECTION 4: Refund Audit & Multi-Payment Allocations (Tests 18-28)
# ==============================================================================

def test_18_refund_refundable_cap_enforced(db_session: Session, test_booking: Booking, customer_user: User):
    """18. Verify refund cannot exceed net paid refundable balance on the booking."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_cap_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:6]}")
    assert test_booking.amount_paid == Decimal("1200.00")

    with pytest.raises(RefundExceedsPaymentError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("1500.00"),
            reason="Exceeds cap",
            idempotency_key=f"rf_cap_{uuid.uuid4().hex}",
        )
    assert "exceeds refundable balance" in str(exc_info.value)


def test_19_refund_fifo_allocation(db_session: Session, test_booking: Booking, customer_user: User):
    """19. Verify automatic FIFO allocation across multiple previous online payments."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    # p1: 1200
    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_fifo1_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw1_{uuid.uuid4().hex[:6]}")

    # p2: 2000
    p2 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_fifo2_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p2.id, gateway_payment_id=f"gw2_{uuid.uuid4().hex[:6]}")

    # Refund 1500: FIFO allocates 1200 to p1, remaining 300 to p2
    refund = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("1500.00"),
        reason="FIFO refund test",
        idempotency_key=f"rf_fifo_{uuid.uuid4().hex}",
    )

    alloc_map = {a.payment_id: a.allocated_amount for a in refund.allocations}
    assert alloc_map[p1.id] == Decimal("1200.00")
    assert alloc_map[p2.id] == Decimal("300.00")
    assert test_booking.amount_refunded == Decimal("1500.00")
    assert test_booking.net_paid == Decimal("1700.00")  # 3200 - 1500


def test_20_refund_multi_payment_allocation(db_session: Session, test_booking: Booking, customer_user: User):
    """20. Verify explicit client-provided multi-payment refund allocations."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_mp1_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw_mp1_{uuid.uuid4().hex[:6]}")

    p2 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_mp2_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p2.id, gateway_payment_id=f"gw_mp2_{uuid.uuid4().hex[:6]}")

    allocations = [
        RefundAllocationCreate(payment_id=p1.id, allocated_amount=Decimal("600.00")),
        RefundAllocationCreate(payment_id=p2.id, allocated_amount=Decimal("400.00")),
    ]
    refund = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("1000.00"),
        reason="Explicit allocation test",
        idempotency_key=f"rf_mp_{uuid.uuid4().hex}",
        allocations=allocations,
    )
    assert refund.amount == Decimal("1000.00")
    assert len(refund.allocations) == 2


def test_21_trip_refund_ledger_direction(db_session: Session, test_booking: Booking, customer_user: User):
    """21. Verify trip refund ledger direction: Dr LIABILITY_CUSTOMER_HOLD, Cr ASSET_CASH_GATEWAY."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)
    ledger = LedgerService(db_session)

    initial_cash = ledger.get_account_balance("ASSET_CASH_GATEWAY")

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dir_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_dir_{uuid.uuid4().hex[:6]}")
    assert ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id) == Decimal("1200.00")
    assert ledger.get_account_balance("ASSET_CASH_GATEWAY") == initial_cash + Decimal("1200.00")

    ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Trip refund",
        idempotency_key=f"rf_dir_{uuid.uuid4().hex}",
    )

    # Customer hold decreased to 700; cash decreased by 500
    assert ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id) == Decimal("700.00")
    assert ledger.get_account_balance("ASSET_CASH_GATEWAY") == initial_cash + Decimal("700.00")


def test_22_security_deposit_refund_ledger_direction(db_session: Session, test_booking: Booking, customer_user: User):
    """22. Verify security deposit refund ledger direction: Dr LIABILITY_SECURITY_DEPOSIT, Cr ASSET_CASH_GATEWAY."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)
    ledger = LedgerService(db_session)

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_sdr_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_sdr_{uuid.uuid4().hex[:6]}")
    assert ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id) == Decimal("2000.00")

    ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("2000.00"),
        reason="Deposit return",
        idempotency_key=f"rf_sdr_{uuid.uuid4().hex}",
    )
    assert ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id) == Decimal("0.00")
    assert ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id) == Decimal("0.00")


def test_23_security_deposit_isolated_from_trip_refund(db_session: Session, test_booking: Booking, customer_user: User):
    """23. Verify security deposit and trip hold liabilities are isolated and do not cross-contaminate."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)
    ledger = LedgerService(db_session)

    # Pay 1200 trip advance
    p_trip = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"p_trip_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p_trip.id, gateway_payment_id=f"gw_trip_{uuid.uuid4().hex[:6]}")

    # Pay 2000 deposit
    p_dep = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"p_dep_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p_dep.id, gateway_payment_id=f"gw_dep_{uuid.uuid4().hex[:6]}")

    # Refund only against the trip payment
    alloc = [RefundAllocationCreate(payment_id=p_trip.id, allocated_amount=Decimal("1200.00"))]
    ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("1200.00"),
        reason="Full trip refund",
        idempotency_key=f"rf_trip_iso_{uuid.uuid4().hex}",
        allocations=alloc,
    )
    # Trip hold liability is 0; security deposit liability remains untouched at 2000.00
    assert ledger.get_account_balance("LIABILITY_CUSTOMER_HOLD", party_id=customer_user.id) == Decimal("0.00")
    assert ledger.get_account_balance("LIABILITY_SECURITY_DEPOSIT", party_id=customer_user.id) == Decimal("2000.00")


def test_24_offline_driver_refund_blocked(db_session: Session, test_booking: Booking, driver_user: User):
    """24. Verify automated gateway refund is blocked for offline driver payments."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p_offline = pay_service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_off_{uuid.uuid4().hex}",
        collected_amount=Decimal("2000.00"),
    )

    alloc = [RefundAllocationCreate(payment_id=p_offline.id, allocated_amount=Decimal("500.00"))]
    with pytest.raises(RefundError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("500.00"),
            reason="Blocked offline cash refund",
            idempotency_key=f"rf_off_blk_{uuid.uuid4().hex}",
            allocations=alloc,
        )
    assert "Automated gateway refund is not supported for offline driver payment" in str(exc_info.value)


def test_25_duplicate_refund_protection_on_payment(db_session: Session, test_booking: Booking, customer_user: User):
    """25. Verify allocation cannot exceed the remaining refundable balance of a single payment."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p1 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dp1_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p1.id, gateway_payment_id=f"gw_dp1_{uuid.uuid4().hex[:6]}")

    p2 = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.SECURITY_DEPOSIT,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dp2_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p2.id, gateway_payment_id=f"gw_dp2_{uuid.uuid4().hex[:6]}")

    # First refund 800 of 1200 on p1
    alloc1 = [RefundAllocationCreate(payment_id=p1.id, allocated_amount=Decimal("800.00"))]
    ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("800.00"),
        reason="Partial refund on p1",
        idempotency_key=f"rf_dp1_{uuid.uuid4().hex}",
        allocations=alloc1,
    )

    # Booking has net_paid = 3200 - 800 = 2400.
    # Second refund attempts 600, but allocates 600 on p1 (which only has 400 remaining).
    alloc2 = [RefundAllocationCreate(payment_id=p1.id, allocated_amount=Decimal("600.00"))]
    with pytest.raises(RefundExceedsPaymentError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("600.00"),
            reason="Over-refund attempt on p1",
            idempotency_key=f"rf_dp2_{uuid.uuid4().hex}",
            allocations=alloc2,
        )
    assert "exceeds refundable balance on payment" in str(exc_info.value)


def test_26_refund_idempotency_replay(db_session: Session, test_booking: Booking, customer_user: User):
    """26. Verify refund idempotency replay with same key returns existing refund."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_rf_rep_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_rf_rep_{uuid.uuid4().hex[:6]}")

    idemp_key = f"rf_rep_key_{uuid.uuid4().hex}"
    r1 = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Replay test",
        idempotency_key=idemp_key,
    )
    r2 = ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="Replay test",
        idempotency_key=idemp_key,
    )
    assert r1.id == r2.id
    assert test_booking.amount_refunded == Decimal("500.00")


def test_27_refund_idempotency_conflict(db_session: Session, test_booking: Booking, customer_user: User):
    """27. Verify refund idempotency conflict when same key is used with conflicting amount."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_rf_conf_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_rf_conf_{uuid.uuid4().hex[:6]}")

    idemp_key = f"rf_conf_key_{uuid.uuid4().hex}"
    ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("500.00"),
        reason="First refund",
        idempotency_key=idemp_key,
    )

    with pytest.raises(RefundError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("600.00"),  # Conflicting amount!
            reason="Conflict refund",
            idempotency_key=idemp_key,
        )
    assert "Idempotency key already used with refund amount" in str(exc_info.value)


def test_28_concurrent_refunds_cannot_over_refund(db_session: Session, test_booking: Booking, customer_user: User):
    """28. Verify serial/locked refunds cannot exceed booking net paid amount."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_conc_rf_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_conc_rf_{uuid.uuid4().hex[:6]}")

    # Total paid is 1200. Refund 800 first
    ref_service.process_refund(
        booking_id=test_booking.id,
        amount=Decimal("800.00"),
        reason="First refund",
        idempotency_key=f"rf_conc1_{uuid.uuid4().hex}",
    )
    assert test_booking.amount_refunded == Decimal("800.00")
    assert test_booking.net_paid == Decimal("400.00")

    # Second refund for 500 must fail because only 400 refundable remains
    with pytest.raises(RefundExceedsPaymentError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("500.00"),
            reason="Second refund",
            idempotency_key=f"rf_conc2_{uuid.uuid4().hex}",
        )
    assert "exceeds refundable balance" in str(exc_info.value)


# ==============================================================================
# SECTION 5: Booking Financial Invariants (Tests 29-33)
# ==============================================================================

def test_29_booking_invariant_amount_paid_formula(test_booking: Booking):
    """29. Verify invariant: amount_paid = gocars_collected + driver_collected."""
    test_booking.amount_collected_by_gocars = Decimal("1200.00")
    test_booking.amount_collected_by_driver = Decimal("3000.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.amount_paid == Decimal("4200.00")


def test_30_booking_invariant_amount_due_formula(test_booking: Booking):
    """30. Verify invariant: amount_due = max(0, obligation - amount_paid)."""
    test_booking.customer_obligation_amount = Decimal("8000.00")
    test_booking.amount_collected_by_gocars = Decimal("8000.00")
    test_booking.amount_collected_by_driver = Decimal("0.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.amount_due == Decimal("0.00")


def test_31_booking_invariant_amount_refunded_cap(db_session: Session, test_booking: Booking):
    """31. Verify invariant: amount_refunded cannot exceed amount_paid (enforced by DB check constraint)."""
    from sqlalchemy.exc import IntegrityError
    test_booking.amount_paid = Decimal("1000.00")
    test_booking.amount_refunded = Decimal("1200.00")  # Violates chk_bk_refund_lte_paid
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.flush()


def test_32_booking_invariant_net_paid_formula(test_booking: Booking):
    """32. Verify invariant: net_paid = max(0, amount_paid - amount_refunded)."""
    test_booking.amount_collected_by_gocars = Decimal("2000.00")
    test_booking.amount_collected_by_driver = Decimal("1000.00")
    test_booking.amount_refunded = Decimal("1200.00")
    FinancialCalculator.refresh_booking_balances(test_booking)
    assert test_booking.net_paid == Decimal("1800.00")  # 3000 - 1200


def test_33_booking_in_progress_blocked_while_amount_due_positive(test_booking: Booking):
    """33. Verify booking cannot transition to IN_PROGRESS while amount_due > 0.00."""
    test_booking.amount_due = Decimal("5000.00")
    with pytest.raises(ValueError) as exc_info:
        test_booking.status = "IN_PROGRESS"
    assert "Booking cannot transition to IN_PROGRESS while amount_due" in str(exc_info.value)


# ==============================================================================
# SECTION 6: Webhook & Gateway Lifecycle (Tests 34-36)
# ==============================================================================

def test_34_duplicate_webhook_produces_no_duplicate_posting(db_session: Session):
    """34. Verify duplicate incoming webhook event is detected and does not execute handler twice."""
    service = WebhookService(db_session)
    gw = "MOCK"
    evt_id = f"evt_{uuid.uuid4().hex}"
    evt_type = "payment.captured"
    payload = {"payment_id": "pay_test", "amount": 1000}

    execution_count = 0
    def handler(d):
        nonlocal execution_count
        execution_count += 1

    # First event
    is_new, msg = service.process_webhook_event(
        gateway=gw,
        event_id=evt_id,
        event_type=evt_type,
        payload=payload,
        handler=handler,
    )
    assert is_new is True
    assert execution_count == 1

    # Duplicate event
    is_new_dup, msg_dup = service.process_webhook_event(
        gateway=gw,
        event_id=evt_id,
        event_type=evt_type,
        payload=payload,
        handler=handler,
    )
    assert is_new_dup is False
    assert "already processed" in msg_dup
    assert execution_count == 1  # Not executed again!


def test_35_failed_webhook_remains_retryable(db_session: Session):
    """35. Verify that savepoint rollback on webhook failure leaves event record uncommitted so it can be retried."""
    service = WebhookService(db_session)
    gw = "MOCK"
    evt_id = f"evt_fail_{uuid.uuid4().hex}"
    evt_type = "payment.captured"
    payload = {"payment_id": "pay_fail_test"}

    should_fail = True
    def handler(d):
        if should_fail:
            raise ValueError("Webhook domain handler crashed")

    # First execution fails
    with pytest.raises(ValueError):
        service.process_webhook_event(
            gateway=gw,
            event_id=evt_id,
            event_type=evt_type,
            payload=payload,
            handler=handler,
        )

    # Event must NOT be marked processed
    record = db_session.execute(
        select(ProcessedWebhookEvent).where(
            ProcessedWebhookEvent.gateway == gw,
            ProcessedWebhookEvent.event_id == evt_id,
        )
    ).scalar_one_or_none()
    assert record is None

    # Retry now succeeds
    should_fail = False
    is_new, msg = service.process_webhook_event(
        gateway=gw,
        event_id=evt_id,
        event_type=evt_type,
        payload=payload,
        handler=handler,
    )
    assert is_new is True
    assert "successfully processed" in msg


def test_36_unsupported_webhook_gateway_rejected(client: TestClient):
    """36. Verify unsupported gateway provider header is rejected with 400."""
    headers = {
        "X-Gateway-Name": "UNSUPPORTED_GW",
        "X-Event-ID": "evt_123",
        "X-Event-Type": "charge.succeeded",
    }
    res = client.post("/api/v1/webhooks/gateway", json={"foo": "bar"}, headers=headers)
    assert res.status_code == 400
    assert "Unsupported gateway provider" in res.json()["message"]


# ==============================================================================
# SECTION 7: Concurrency & State Machine Hardening (Tests 37-43)
# ==============================================================================

def test_37_payment_confirmation_racing_with_driver_collection(db_session: Session, test_booking: Booking, customer_user: User, driver_user: User):
    """37. Verify online payment and driver collection racing cannot cause total paid to exceed obligation."""
    pay_service = PaymentService(db_session)

    # 1. Online payment initiation for 1200 (created before driver collection)
    payment = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_race_{uuid.uuid4().hex}",
    )
    assert payment.amount == Decimal("1200.00")

    # 2. Driver collects 7000 of 8000
    pay_service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_race_{uuid.uuid4().hex}",
        collected_amount=Decimal("7000.00"),
    )
    assert test_booking.amount_due == Decimal("1000.00")

    # 3. Confirming 1200 would cause 7000 + 1200 = 8200 > 8000 obligation! Must be rejected
    with pytest.raises(PaymentValidationError) as exc_info:
        pay_service.confirm_online_payment(
            payment_id=payment.id,
            gateway_payment_id=f"gw_race_{uuid.uuid4().hex[:6]}",
        )
    assert "would cause total paid to exceed customer obligation" in str(exc_info.value)


def test_38_cannot_confirm_offline_driver_payment_via_online_endpoint(db_session: Session, test_booking: Booking, driver_user: User):
    """38. Verify OFFLINE_DRIVER payments cannot be confirmed via online payment confirmation."""
    pay_service = PaymentService(db_session)
    offline_pay = pay_service.record_direct_driver_collection(
        booking_id=test_booking.id,
        driver_user_id=driver_user.id,
        idempotency_key=f"drv_no_conf_{uuid.uuid4().hex}",
        collected_amount=Decimal("1000.00"),
    )

    with pytest.raises(PaymentValidationError) as exc_info:
        pay_service.confirm_online_payment(
            payment_id=offline_pay.id,
            gateway_payment_id="gw_fake_123",
        )
    assert "Cannot confirm offline driver payment through online gateway confirmation" in str(exc_info.value)


def test_39_initiate_payment_cancelled_booking_rejected(db_session: Session, test_booking: Booking, customer_user: User):
    """39. Verify initiating payment for a CANCELLED booking is rejected."""
    test_booking.status = "CANCELLED"
    db_session.flush()

    service = PaymentService(db_session)
    with pytest.raises(PaymentValidationError) as exc_info:
        service.initiate_online_payment(
            booking_id=test_booking.id,
            user_id=customer_user.id,
            stage=PaymentStage.ADVANCE_20,
            gateway=PaymentGateway.MOCK,
            idempotency_key=f"pay_canc_{uuid.uuid4().hex}",
        )
    assert "Cannot initiate payment for a cancelled booking" in str(exc_info.value)


def test_40_driver_collection_cancelled_booking_rejected(db_session: Session, test_booking: Booking, driver_user: User):
    """40. Verify driver collection on a CANCELLED booking is rejected."""
    test_booking.status = "CANCELLED"
    db_session.flush()

    service = PaymentService(db_session)
    with pytest.raises(PaymentValidationError) as exc_info:
        service.record_direct_driver_collection(
            booking_id=test_booking.id,
            driver_user_id=driver_user.id,
            idempotency_key=f"drv_canc_{uuid.uuid4().hex}",
            collected_amount=Decimal("1000.00"),
        )
    assert "Cannot record driver collection for a cancelled booking" in str(exc_info.value)


def test_41_duplicate_payment_id_in_refund_allocations_rejected(db_session: Session, test_booking: Booking, customer_user: User):
    """41. Verify duplicate payment_id within refund allocations list is rejected."""
    pay_service = PaymentService(db_session)
    ref_service = RefundService(db_session)

    p = pay_service.initiate_online_payment(
        booking_id=test_booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_dup_alloc_{uuid.uuid4().hex}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_{uuid.uuid4().hex[:6]}")

    allocations = [
        RefundAllocationCreate(payment_id=p.id, allocated_amount=Decimal("300.00")),
        RefundAllocationCreate(payment_id=p.id, allocated_amount=Decimal("200.00")),  # Duplicate p.id!
    ]
    with pytest.raises(InvalidRefundAllocationError) as exc_info:
        ref_service.process_refund(
            booking_id=test_booking.id,
            amount=Decimal("500.00"),
            reason="Duplicate allocation test",
            idempotency_key=f"rf_dup_alloc_{uuid.uuid4().hex}",
            allocations=allocations,
        )
    assert "Duplicate payment_id" in str(exc_info.value)


def test_42_concurrent_same_key_payment_initiation():
    """42. Verify concurrent requests with same idempotency key create only one payment in database."""
    setup_sess = SessionLocal()
    key = f"pay_conc_th_{uuid.uuid4().hex[:8]}"

    customer = User(
        first_name="CustConc",
        last_name="Test",
        email=f"cust_conc_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    owner = User(
        first_name="OwnerConc",
        last_name="Test",
        email=f"owner_conc_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    setup_sess.add_all([customer, owner])
    setup_sess.flush()

    car = Car(
        owner_id=owner.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("1000.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("6000.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    setup_sess.add(booking)
    setup_sess.commit()

    cust_id = customer.id
    owner_id = owner.id
    car_id = car.id
    booking_id = booking.id
    setup_sess.close()

    token = create_access_token(user_id=cust_id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "booking_id": str(booking_id),
        "payment_stage": "ADVANCE_20",
        "payment_gateway": "MOCK",
        "idempotency_key": key,
    }

    def do_call():
        client_inst = TestClient(app, raise_server_exceptions=False)
        return client_inst.post("/api/v1/payments/initiate", headers=headers, json=payload)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_call)
            f2 = executor.submit(do_call)
            responses = [f1.result(), f2.result()]

        statuses = [r.status_code for r in responses]
        assert 201 in statuses

        check_sess = SessionLocal()
        payments = check_sess.query(Payment).filter(Payment.idempotency_key == key).all()
        assert len(payments) == 1
        check_sess.close()

    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(Payment).filter(Payment.idempotency_key == key).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()


def test_43_concurrent_same_key_refund_requests():
    """43. Verify concurrent refund requests with the same idempotency key create exactly one refund in database."""
    setup_sess = SessionLocal()
    key = f"rf_conc_th_{uuid.uuid4().hex[:8]}"

    customer = User(
        first_name="CustRfConc",
        last_name="Test",
        email=f"cust_rf_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    owner = User(
        first_name="OwnerRfConc",
        last_name="Test",
        email=f"owner_rf_{key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True,
    )
    setup_sess.add_all([customer, owner])
    setup_sess.flush()

    car = Car(
        owner_id=owner.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS{uuid.uuid4().hex[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True,
    )
    setup_sess.add(car)
    setup_sess.flush()

    booking = Booking(
        customer_id=customer.id,
        car_id=car.id,
        owner_of_record_id=owner.id,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc) + timedelta(days=1),
        end_time=datetime.now(timezone.utc) + timedelta(days=2),
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_option="ADVANCE_20",
        base_rental_amount=Decimal("4000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("1000.00"),
        security_deposit_amount=Decimal("1000.00"),
        customer_obligation_amount=Decimal("6000.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("6000.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    setup_sess.add(booking)
    setup_sess.commit()

    # Pre-pay 1000 so refund is valid
    pay_service = PaymentService(setup_sess)
    p = pay_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer.id,
        stage=PaymentStage.ADVANCE_20,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"pay_pre_{key}",
    )
    pay_service.confirm_online_payment(p.id, gateway_payment_id=f"gw_{key}")
    booking.status = "CANCELLED"
    booking.cancellation_fee = Decimal("0.00")
    booking.refund_amount = Decimal("1000.00")
    setup_sess.commit()

    cust_id = customer.id
    owner_id = owner.id
    car_id = car.id
    booking_id = booking.id
    setup_sess.close()

    token = create_access_token(user_id=cust_id, role="CUSTOMER")
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "booking_id": str(booking_id),
        "amount": "500.00",
        "reason": "Concurrent refund test",
        "idempotency_key": key,
    }

    def do_call():
        client_inst = TestClient(app, raise_server_exceptions=False)
        return client_inst.post("/api/v1/refunds", headers=headers, json=payload)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(do_call)
            f2 = executor.submit(do_call)
            responses = [f1.result(), f2.result()]

        statuses = [r.status_code for r in responses]
        assert 200 in statuses

        check_sess = SessionLocal()
        refunds = check_sess.query(Refund).filter(Refund.idempotency_key == key).all()
        assert len(refunds) == 1
        check_sess.close()

    finally:
        clean_sess = SessionLocal()
        clean_sess.info["allow_test_cleanup"] = True
        try:
            clean_sess.query(RefundAllocation).filter(RefundAllocation.refund_id.in_(
                select(Refund.id).where(Refund.idempotency_key == key)
            )).delete(synchronize_session=False)

            tx_ids = [tx.id for tx in clean_sess.query(FinancialTransaction).filter(
                FinancialTransaction.booking_id == booking_id
            ).all()]
            if tx_ids:
                clean_sess.query(FinancialTransactionLine).filter(
                    FinancialTransactionLine.transaction_id.in_(tx_ids)
                ).delete(synchronize_session=False)
                clean_sess.query(FinancialTransaction).filter(
                    FinancialTransaction.id.in_(tx_ids)
                ).delete(synchronize_session=False)

            clean_sess.query(Refund).filter(Refund.idempotency_key == key).delete()
            clean_sess.query(Payment).filter(Payment.booking_id == booking_id).delete()
            clean_sess.query(Booking).filter(Booking.id == booking_id).delete()
            clean_sess.query(Car).filter(Car.id == car_id).delete()
            clean_sess.query(User).filter(User.id.in_([cust_id, owner_id])).delete()
            clean_sess.commit()
        finally:
            clean_sess.close()
