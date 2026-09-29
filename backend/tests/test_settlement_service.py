from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import SettlementAllocationError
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

