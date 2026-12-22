import threading
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.models.booking import Booking
from app.models.car import Car
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.settlement import Settlement, SettlementItem
from app.models.user import User


from app.core.exceptions import (
    InvalidSettlementStateError,
    SettlementAllocationError,
    SettlementError,
)
from app.models.enums import (
    AdjustmentType,
    FinancialTransactionType,
    PartyType,
    PayoutEffect,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementAdjustmentCreate,
    SettlementItemCreate,
)
from app.services.ledger_service import LedgerService
from app.services.settlement_service import SettlementService


def test_settlement_direction_neutral_allocation(
    db_session: Session,
    test_booking,
    owner_user,
    driver_user
):
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    # 1. Post two owner payable obligations:
    # Trip 1: Credit LIABILITY_OWNER_PAYABLE = 4000.00
    tx1 = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV_OWNER1_{uuid.uuid4().hex[:8]}",
        description="Earned owner trip rental 1",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("4000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("4000.00")
            )
        ]
    ))
    owner_payable_line1 = tx1.lines[1]

    # Trip 2: Credit LIABILITY_OWNER_PAYABLE = 1500.00
    tx2 = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV_OWNER2_{uuid.uuid4().hex[:8]}",
        description="Earned owner trip rental 2",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1500.00")
            )
        ]
    ))
    owner_payable_line2 = tx2.lines[1]

    # 2. Post a driver receivable obligation: Debit ASSET_AR_DRIVER = 1000.00
    tx3 = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
        reference_id=f"DRV_RECV_{uuid.uuid4().hex[:8]}",
        description="Driver commission receivable",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_AR_DRIVER",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="REVENUE_PLATFORM_COMMISSION",
                party_type=PartyType.PLATFORM,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))
    driver_recv_line = tx3.lines[0]

    # 3. Create Owner Settlement Run (Monthly)
    settlement = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=30),
        period_end=datetime.now(timezone.utc)
    )

    # 4. Allocate Trip 1 (TRIP_EARNING): 2500 of 4000
    item1 = settlement_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_payable_line1.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2500.00")
        )
    )
    assert settlement.gross_amount == Decimal("2500.00")
    assert settlement.net_amount == Decimal("2500.00")

    # 5. Allocate Trip 2 with COMMISSION_DEDUCTION: 500 of 1500 reduces partner payable
    item2 = settlement_svc.allocate_obligation_item(
        settlement_id=settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_payable_line2.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.COMMISSION_DEDUCTION,
            allocated_amount=Decimal("500.00")
        )
    )
    assert settlement.deductions_amount == Decimal("500.00")
    assert settlement.net_amount == Decimal("2000.00")  # 2500 - 500

    # 6. Add Challan / Penalty Adjustment: Reduce by 200
    adj = settlement_svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.CHALLAN_PENALTY,
        amount=Decimal("200.00"),
        payout_effect=PayoutEffect.REDUCE,
        reason="Traffic challan deduction",
        settlement_id=settlement.id
    ))
    assert settlement.net_amount == Decimal("1800.00")  # 2000 - 200

    # 7. Headroom rule test across runs:
    # Run 1 already allocated 2500 on owner_payable_line1 (Cap: 4000). Remaining headroom = 1500.
    # Run 2: create a subsequent settlement run and attempt to allocate 2000 (exceeds 1500 cap!)
    settlement2 = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=60),
        period_end=datetime.now(timezone.utc) - timedelta(days=30)
    )
    with pytest.raises(SettlementAllocationError):
        settlement_svc.allocate_obligation_item(
            settlement_id=settlement2.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_payable_line1.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("2000.00")  # 2500 + 2000 = 4500 > 4000
            )
        )

    # Allocating within remaining headroom (1500) succeeds:
    settlement_svc.allocate_obligation_item(
        settlement_id=settlement2.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_payable_line1.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1500.00")  # 2500 + 1500 = 4000 == 4000 exactly
        )
    )
    assert settlement2.gross_amount == Decimal("1500.00")

    # 8. Driver Weekly Settlement Run allocating ASSET_AR_DRIVER (Debit-based obligation)
    driver_settlement = settlement_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    drv_item = settlement_svc.allocate_obligation_item(
        settlement_id=driver_settlement.id,
        item_data=SettlementItemCreate(
            obligation_line_id=driver_recv_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.OFFLINE_COLLECTION_OFFSET,
            allocated_amount=Decimal("1000.00")
        )
    )
    assert driver_settlement.deductions_amount == Decimal("1000.00")

    # 9. Lifecycle Transitions: DRAFT -> PROCESSING -> SETTLED
    settlement_svc.transition_status(settlement.id, SettlementStatus.PROCESSING)
    assert settlement.status == SettlementStatus.PROCESSING.value

    settlement_svc.transition_status(
        settlement.id,
        SettlementStatus.SETTLED,
        payout_reference="BANK_TXN_987654"
    )
    assert settlement.status == SettlementStatus.SETTLED.value
    assert settlement.payout_reference == "BANK_TXN_987654"


def test_security_deposit_cannot_be_allocated_to_partner_settlement(
    db_session: Session,
    test_booking,
    owner_user,
    customer_user
):
    """Verify that LIABILITY_SECURITY_DEPOSIT lines are strictly barred from partner settlement allocation."""
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    # Post a security deposit capture
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.CUSTOMER_PAYMENT,
        reference_id=f"DEP_PAY_{uuid.uuid4().hex[:8]}",
        description="Security deposit customer payment",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("3000.00"),
                credit=Decimal("0.00"),
                currency="INR"
            ),
            LedgerLineCreate(
                account_code="LIABILITY_SECURITY_DEPOSIT",
                party_type=PartyType.CUSTOMER,
                party_id=customer_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("3000.00"),
                currency="INR"
            )
        ]
    ))
    deposit_line = tx.lines[1]

    settlement = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    with pytest.raises(SettlementAllocationError) as exc_info:
        settlement_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=deposit_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("3000.00")
            )
        )

    assert "LIABILITY_SECURITY_DEPOSIT" in str(exc_info.value)
    assert "not an approved partner settlement obligation account" in str(exc_info.value)


def test_cross_partner_obligation_allocation_rejected(
    db_session: Session,
    test_booking,
    owner_user,
    driver_user
):
    """Verify that an obligation line belonging to Partner A cannot be allocated to Partner B's settlement."""
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    # Post an owner payable obligation
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV_OWNER_{uuid.uuid4().hex[:8]}",
        description="Owner earnings",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    # Create a Driver settlement run
    driver_settlement = settlement_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    # Attempt to allocate Owner's payable to Driver's settlement
    with pytest.raises(SettlementAllocationError) as exc_info:
        settlement_svc.allocate_obligation_item(
            settlement_id=driver_settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("1000.00")
            )
        )
    assert "not settlement recipient" in str(exc_info.value)


def test_mismatched_booking_id_allocation_rejected(
    db_session: Session,
    test_booking,
    owner_user
):
    """Verify that supplying an unrelated booking_id for an obligation line raises SettlementAllocationError."""
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV_OWNER_{uuid.uuid4().hex[:8]}",
        description="Owner earnings",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    settlement = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    unrelated_booking_id = uuid.uuid4()
    with pytest.raises(SettlementAllocationError) as exc_info:
        settlement_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_line.id,
                booking_id=unrelated_booking_id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("500.00")
            )
        )
    assert "does not match obligation parent transaction booking_id" in str(exc_info.value)


def test_non_draft_allocation_rejected(
    db_session: Session,
    test_booking,
    owner_user
):
    """Verify that attempting to allocate to a settlement in non-DRAFT status is rejected."""
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV_OWNER_{uuid.uuid4().hex[:8]}",
        description="Owner earnings",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    settlement = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    # Transition to PROCESSING
    settlement_svc.transition_status(settlement.id, SettlementStatus.PROCESSING)

    with pytest.raises(InvalidSettlementStateError) as exc_info:
        settlement_svc.allocate_obligation_item(
            settlement_id=settlement.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("500.00")
            )
        )
    assert "must be DRAFT" in str(exc_info.value)


def test_failed_settlement_allocations_do_not_consume_headroom(
    db_session: Session,
    test_booking,
    owner_user
):
    """Verify that allocations belonging to FAILED settlements do not consume obligation headroom."""
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    # Post 2000.00 obligation
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"REV_OWNER_{uuid.uuid4().hex[:8]}",
        description="Owner earnings",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("2000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00")
            )
        ]
    ))
    owner_line = tx.lines[1]

    # Run 1: Allocate full 2000.00
    s1 = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=14),
        period_end=datetime.now(timezone.utc) - timedelta(days=7)
    )
    settlement_svc.allocate_obligation_item(
        settlement_id=s1.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )

    # Run 2: While s1 is active, attempting another allocation must fail (headroom exhausted)
    s2 = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    with pytest.raises(SettlementAllocationError):
        settlement_svc.allocate_obligation_item(
            settlement_id=s2.id,
            item_data=SettlementItemCreate(
                obligation_line_id=owner_line.id,
                booking_id=test_booking.id,
                item_type=SettlementItemType.TRIP_EARNING,
                allocated_amount=Decimal("2000.00")
            )
        )

    # Now transition s1 to FAILED
    settlement_svc.transition_status(s1.id, SettlementStatus.FAILED)

    # Headroom is now released! Allocating on s2 must succeed:
    item = settlement_svc.allocate_obligation_item(
        settlement_id=s2.id,
        item_data=SettlementItemCreate(
            obligation_line_id=owner_line.id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("2000.00")
        )
    )
    assert item is not None
    assert s2.gross_amount == Decimal("2000.00")


def test_adjustment_on_non_draft_rejected(
    db_session: Session,
    owner_user
):
    """Verify that adjustments cannot be added to settlements in non-DRAFT status."""
    settlement_svc = SettlementService(db_session)

    settlement = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settlement_svc.transition_status(settlement.id, SettlementStatus.PROCESSING)

    with pytest.raises(InvalidSettlementStateError) as exc_info:
        settlement_svc.add_adjustment(SettlementAdjustmentCreate(
            recipient_id=owner_user.id,
            recipient_type=RecipientType.OWNER,
            adjustment_type=AdjustmentType.CHALLAN_PENALTY,
            amount=Decimal("150.00"),
            payout_effect=PayoutEffect.REDUCE,
            reason="Traffic violation",
            settlement_id=settlement.id
        ))
    assert "must be DRAFT" in str(exc_info.value)


def test_adjustment_financial_transaction_validation(
    db_session: Session,
    test_booking,
    owner_user,
    driver_user
):
    """Verify validation of financial_transaction_id in adjustments."""
    ledger = LedgerService(db_session)
    settlement_svc = SettlementService(db_session)

    settlement = settlement_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )

    # 1. Non-existent financial_transaction_id
    with pytest.raises(SettlementError) as exc_info:
        settlement_svc.add_adjustment(SettlementAdjustmentCreate(
            recipient_id=owner_user.id,
            recipient_type=RecipientType.OWNER,
            adjustment_type=AdjustmentType.CHALLAN_PENALTY,
            amount=Decimal("100.00"),
            payout_effect=PayoutEffect.REDUCE,
            reason="Non-existent tx",
            settlement_id=settlement.id,
            financial_transaction_id=uuid.uuid4()
        ))
    assert "not found" in str(exc_info.value)

    # 2. Existing transaction with lines for a DIFFERENT recipient (driver instead of owner)
    tx_driver = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
        reference_id=f"DRV_COMM_{uuid.uuid4().hex[:8]}",
        description="Driver commission",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_AR_DRIVER",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("300.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="REVENUE_PLATFORM_COMMISSION",
                party_type=PartyType.PLATFORM,
                debit=Decimal("0.00"),
                credit=Decimal("300.00")
            )
        ]
    ))
    with pytest.raises(SettlementError) as exc_info:
        settlement_svc.add_adjustment(SettlementAdjustmentCreate(
            recipient_id=owner_user.id,
            recipient_type=RecipientType.OWNER,
            adjustment_type=AdjustmentType.CHALLAN_PENALTY,
            amount=Decimal("300.00"),
            payout_effect=PayoutEffect.REDUCE,
            reason="Unrelated driver tx",
            settlement_id=settlement.id,
            financial_transaction_id=tx_driver.id
        ))
    assert "no lines associated with recipient" in str(exc_info.value)

    # 3. Recipient mismatch between adjustment payload and settlement
    with pytest.raises(SettlementError) as exc_info:
        settlement_svc.add_adjustment(SettlementAdjustmentCreate(
            recipient_id=driver_user.id,
            recipient_type=RecipientType.DRIVER,
            adjustment_type=AdjustmentType.PROMOTIONAL_CREDIT,
            amount=Decimal("100.00"),
            payout_effect=PayoutEffect.INCREASE,
            reason="Driver promo on owner settlement",
            settlement_id=settlement.id
        ))
    assert "does not match settlement recipient" in str(exc_info.value)

    # 4. Valid transaction associated with owner succeeds
    tx_owner = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWNER_RECOG_{uuid.uuid4().hex[:8]}",
        description="Owner recognition",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    ))
    adj = settlement_svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.PROMOTIONAL_CREDIT,
        amount=Decimal("250.00"),
        payout_effect=PayoutEffect.INCREASE,
        reason="Owner loyalty bonus",
        settlement_id=settlement.id,
        financial_transaction_id=tx_owner.id
    ))
    assert adj.id is not None
    assert settlement.net_amount == Decimal("250.00")


def test_concurrent_allocations_cannot_exceed_headroom():
    """Verify that concurrent threads allocating against the same obligation line

    are serialized by SELECT ... FOR UPDATE and cannot exceed the settleable headroom.
    """
    setup_session = SessionLocal()
    unique_key = uuid.uuid4().hex[:8]
    test_user = User(
        first_name="Conc",
        last_name="Owner",
        email=f"conc_{unique_key}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="pw",
        is_active=True
    )
    setup_session.add(test_user)
    setup_session.flush()

    car = Car(
        owner_id=test_user.id,
        make="Hyundai",
        model="Creta",
        year=2023,
        license_plate=f"TS{unique_key[:6].upper()}",
        vin=f"VIN{uuid.uuid4().hex[:12].upper()}",
        color="Polar White",
        seating_capacity=5,
        fuel_type="PETROL",
        transmission="AUTOMATIC",
        location_city="Hyderabad",
        is_active=True,
        is_available=True
    )
    setup_session.add(car)
    setup_session.flush()

    booking = Booking(
        customer_id=test_user.id,
        car_id=car.id,
        owner_of_record_id=test_user.id,
        booking_type="WITHOUT_DRIVER",
        status="CONFIRMED",
        start_time=datetime.now(timezone.utc),
        end_time=datetime.now(timezone.utc) + timedelta(days=1),
        pickup_location="Loc A",
        dropoff_location="Loc B",
        payment_stage="UNPAID",
        payment_option="FULL",
        base_rental_amount=Decimal("2000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("0.00"),
        security_deposit_amount=Decimal("0.00"),
        customer_obligation_amount=Decimal("2000.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("2000.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00")
    )
    setup_session.add(booking)
    setup_session.flush()

    ledger = LedgerService(setup_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"CONC_TX_{unique_key}",
        description="Concurrent test transaction",
        booking_id=booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_user.id,
                debit=Decimal("2000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=test_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00")
            )
        ]
    ))
    obligation_line_id = tx.lines[1].id
    tx_id = tx.id
    booking_id = booking.id
    user_id = test_user.id
    car_id = car.id

    settle_svc = SettlementService(setup_session)
    set1 = settle_svc.create_settlement_run(
        recipient_id=user_id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    set2 = settle_svc.create_settlement_run(
        recipient_id=user_id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    set1_id = set1.id
    set2_id = set2.id

    setup_session.commit()
    setup_session.close()

    results = []

    def allocate_worker(settlement_id, amount):
        sess = SessionLocal()
        svc = SettlementService(sess)
        try:
            with sess.begin():
                svc.allocate_obligation_item(
                    settlement_id=settlement_id,
                    item_data=SettlementItemCreate(
                        obligation_line_id=obligation_line_id,
                        booking_id=booking_id,
                        item_type=SettlementItemType.TRIP_EARNING,
                        allocated_amount=Decimal(str(amount))
                    )
                )
            results.append("SUCCESS")
        except Exception as e:
            results.append(f"ERROR: {type(e).__name__}: {e}")
        finally:
            sess.close()

    try:
        # Both threads attempt to allocate 1500 from a line with total headroom 2000.
        # Headroom is 2000. 1500 + 1500 = 3000 > 2000. Exactly one must succeed and one must fail.
        t1 = threading.Thread(target=allocate_worker, args=(set1_id, 1500))
        t2 = threading.Thread(target=allocate_worker, args=(set2_id, 1500))

        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert len(results) == 2
        successes = [r for r in results if r == "SUCCESS"]
        failures = [r for r in results if "SettlementAllocationError" in r]

        assert len(successes) == 1, f"Expected 1 success, got {results}"
        assert len(failures) == 1, f"Expected 1 failure, got {results}"
        assert "exceeds available obligation headroom" in failures[0]

    finally:
        # Clean up database records
        cleanup_session = SessionLocal()
        cleanup_session.info["allow_test_cleanup"] = True
        try:
            cleanup_session.query(SettlementItem).filter(
                SettlementItem.settlement_id.in_([set1_id, set2_id])
            ).delete()
            cleanup_session.query(Settlement).filter(
                Settlement.id.in_([set1_id, set2_id])
            ).delete()
            cleanup_session.query(FinancialTransactionLine).filter(
                FinancialTransactionLine.transaction_id == tx_id
            ).delete()
            cleanup_session.query(FinancialTransaction).filter(
                FinancialTransaction.id == tx_id
            ).delete()
            cleanup_session.query(Booking).filter(Booking.id == booking_id).delete()
            cleanup_session.query(Car).filter(Car.id == car_id).delete()
            cleanup_session.query(User).filter(User.id == user_id).delete()
            cleanup_session.commit()
        finally:
            cleanup_session.close()



