from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from pydantic import ValidationError

from app.models.enums import (
    AdjustmentType,
    PayoutEffect,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.schemas.financial import (
    AdminSettlementAdjustmentRequest,
    AdminSettlementCreateRequest,
    AdminSettlementDetailResponse,
    AdminSettlementItemAllocateRequest,
    AdminSettlementTransitionRequest,
    PartnerBalanceResponse,
    PartnerDriverBalanceResponse,
    PartnerOwnerBalanceResponse,
    PartnerSettlementAdjustmentResponse,
    PartnerSettlementDetailResponse,
    PartnerSettlementItemResponse,
    PartnerSettlementSummaryResponse,
)


# ==============================================================================
# 1. Partner Owner & Driver Balance DTO Tests
# ==============================================================================


def test_valid_partner_owner_balance_response():
    """Verify owner balance DTO contains required fields, quantizes decimals, and strips internal fields."""
    res = PartnerOwnerBalanceResponse(
        recipient_id=101,
        recipient_type=RecipientType.OWNER,
        ledger_partner_payable=Decimal("5000.555"),
        outstanding_partner_payable=Decimal("3500.00"),
        settled_amount=Decimal("1500.00"),
        pending_settlement_amount=Decimal("2000.00"),
        available_settlement_headroom=Decimal("1500.00"),
        owner_receivable=Decimal("0.00"),
        currency="INR"
    )
    assert res.recipient_id == 101
    assert res.recipient_type == RecipientType.OWNER
    assert res.ledger_partner_payable == Decimal("5000.56")
    assert res.outstanding_partner_payable == Decimal("3500.00")
    assert res.settled_amount == Decimal("1500.00")
    assert res.pending_settlement_amount == Decimal("2000.00")
    assert res.available_settlement_headroom == Decimal("1500.00")
    assert res.owner_receivable == Decimal("0.00")
    assert res.currency == "INR"

    # Verify no leaked fields
    model_dict = res.model_dump()
    assert "obligation_line_id" not in model_dict
    assert "financial_transaction_id" not in model_dict
    assert "account_code" not in model_dict
    assert "customer_id" not in model_dict


def test_valid_partner_driver_balance_response():
    """Verify driver balance DTO contains required fields, driver_receivable, and quantizes decimals."""
    res = PartnerDriverBalanceResponse(
        recipient_id=202,
        recipient_type=RecipientType.DRIVER,
        ledger_partner_payable=Decimal("1200.00"),
        outstanding_partner_payable=Decimal("800.00"),
        settled_amount=Decimal("400.00"),
        pending_settlement_amount=Decimal("500.00"),
        available_settlement_headroom=Decimal("300.00"),
        driver_receivable=Decimal("150.25"),
        currency="INR"
    )
    assert res.recipient_id == 202
    assert res.recipient_type == RecipientType.DRIVER
    assert res.ledger_partner_payable == Decimal("1200.00")
    assert res.driver_receivable == Decimal("150.25")
    assert res.currency == "INR"

    # Unified wrapper support
    unified = PartnerBalanceResponse(
        recipient_id=202,
        recipient_type=RecipientType.DRIVER,
        ledger_partner_payable=Decimal("1200.00"),
        outstanding_partner_payable=Decimal("800.00"),
        settled_amount=Decimal("400.00"),
        pending_settlement_amount=Decimal("500.00"),
        available_settlement_headroom=Decimal("300.00"),
        driver_receivable=Decimal("150.25"),
        currency="INR"
    )
    assert unified.recipient_id == 202
    assert unified.driver_receivable == Decimal("150.25")
    assert unified.owner_receivable is None


# ==============================================================================
# 2. Partner Settlement Summary & Detail Tests
# ==============================================================================


def test_valid_partner_settlement_summary():
    """Verify partner settlement summary includes partner-safe fields and quantizes amounts."""
    now = datetime.now(timezone.utc)
    settlement_id = uuid.uuid4()
    summary = PartnerSettlementSummaryResponse(
        id=settlement_id,
        period_start=now - timedelta(days=7),
        period_end=now,
        gross_amount=Decimal("4000.001"),
        deductions_amount=Decimal("500.00"),
        net_amount=Decimal("3500.00"),
        currency="INR",
        status=SettlementStatus.SETTLED,
        payout_reference="PAY_REF_12345",
        created_at=now
    )
    assert summary.id == settlement_id
    assert summary.gross_amount == Decimal("4000.00")
    assert summary.deductions_amount == Decimal("500.00")
    assert summary.net_amount == Decimal("3500.00")
    assert summary.status == SettlementStatus.SETTLED
    assert summary.payout_reference == "PAY_REF_12345"


def test_valid_partner_settlement_detail_with_empty_lists():
    """Verify settlement detail response defaults empty item and adjustment lists."""
    now = datetime.now(timezone.utc)
    detail = PartnerSettlementDetailResponse(
        id=uuid.uuid4(),
        period_start=now - timedelta(days=7),
        period_end=now,
        gross_amount=Decimal("0.00"),
        deductions_amount=Decimal("0.00"),
        net_amount=Decimal("0.00"),
        currency="INR",
        status=SettlementStatus.DRAFT,
        created_at=now
    )
    assert detail.items == []
    assert detail.adjustments == []


def test_partner_settlement_detail_with_items_and_adjustments():
    """Verify settlement detail with populated items and adjustments strips internal ledger references."""
    now = datetime.now(timezone.utc)
    item = PartnerSettlementItemResponse(
        id=uuid.uuid4(),
        booking_id=uuid.uuid4(),
        item_type=SettlementItemType.TRIP_EARNING,
        allocated_amount=Decimal("1500.00"),
        created_at=now
    )
    adj = PartnerSettlementAdjustmentResponse(
        id=uuid.uuid4(),
        adjustment_type=AdjustmentType.CHALLAN_PENALTY,
        amount=Decimal("200.00"),
        payout_effect=PayoutEffect.REDUCE,
        reason="Traffic fine",
        created_at=now
    )
    detail = PartnerSettlementDetailResponse(
        id=uuid.uuid4(),
        period_start=now - timedelta(days=7),
        period_end=now,
        gross_amount=Decimal("1500.00"),
        deductions_amount=Decimal("200.00"),
        net_amount=Decimal("1300.00"),
        currency="INR",
        status=SettlementStatus.DRAFT,
        created_at=now,
        items=[item],
        adjustments=[adj]
    )
    assert len(detail.items) == 1
    assert len(detail.adjustments) == 1
    assert detail.items[0].allocated_amount == Decimal("1500.00")
    assert detail.adjustments[0].payout_effect == PayoutEffect.REDUCE


# ==============================================================================
# 3. Privacy & Sensitive Field Verification
# ==============================================================================


def test_internal_financial_identifiers_not_in_partner_response_dtos():
    """Verify partner-facing response DTOs do not contain internal financial identifiers."""
    item_fields = PartnerSettlementItemResponse.model_fields.keys()
    assert "obligation_line_id" not in item_fields
    assert "financial_transaction_id" not in item_fields
    assert "account_code" not in item_fields

    adj_fields = PartnerSettlementAdjustmentResponse.model_fields.keys()
    assert "financial_transaction_id" not in adj_fields

    summary_fields = PartnerSettlementSummaryResponse.model_fields.keys()
    assert "recipient_id" not in summary_fields


# ==============================================================================
# 4. Admin Settlement Request DTO Validation & Extra Fields Rejection
# ==============================================================================


def test_extra_fields_rejected_on_admin_create_request():
    """Verify extra='forbid' rejects extra fields and currency on AdminSettlementCreateRequest."""
    now = datetime.now(timezone.utc)
    # Extra unexpected field
    with pytest.raises(ValidationError) as exc:
        AdminSettlementCreateRequest(
            recipient_id=1,
            recipient_type=RecipientType.OWNER,
            period_start=now,
            period_end=now + timedelta(days=7),
            idempotency_key="ik_create_12345",
            extra_field="malicious_payload"  # type: ignore
        )
    assert "extra_forbidden" in str(exc.value)

    # Currency supplied by client must be rejected
    with pytest.raises(ValidationError) as exc:
        AdminSettlementCreateRequest(
            recipient_id=1,
            recipient_type=RecipientType.OWNER,
            period_start=now,
            period_end=now + timedelta(days=7),
            idempotency_key="ik_create_12345",
            currency="USD"  # type: ignore
        )
    assert "extra_forbidden" in str(exc.value)


def test_extra_fields_rejected_on_admin_item_allocate_request():
    """Verify extra='forbid' on AdminSettlementItemAllocateRequest."""
    with pytest.raises(ValidationError) as exc:
        AdminSettlementItemAllocateRequest(
            obligation_line_id=uuid.uuid4(),
            booking_id=uuid.uuid4(),
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("100.00"),
            idempotency_key="ik_alloc_12345",
            extra_field="bad"  # type: ignore
        )
    assert "extra_forbidden" in str(exc.value)


def test_extra_fields_rejected_on_admin_adjustment_request():
    """Verify extra='forbid' on AdminSettlementAdjustmentRequest."""
    with pytest.raises(ValidationError) as exc:
        AdminSettlementAdjustmentRequest(
            adjustment_type=AdjustmentType.PROMOTIONAL_CREDIT,
            amount=Decimal("50.00"),
            payout_effect=PayoutEffect.INCREASE,
            reason="Good conduct",
            idempotency_key="ik_adj_12345",
            extra_field="bad"  # type: ignore
        )
    assert "extra_forbidden" in str(exc.value)


def test_extra_fields_rejected_on_admin_transition_request():
    """Verify extra='forbid' on AdminSettlementTransitionRequest."""
    with pytest.raises(ValidationError) as exc:
        AdminSettlementTransitionRequest(
            new_status=SettlementStatus.PROCESSING,
            idempotency_key="ik_trans_12345",
            extra_field="bad"  # type: ignore
        )
    assert "extra_forbidden" in str(exc.value)


# ==============================================================================
# 5. Numerical, Enum & Period Validation
# ==============================================================================


def test_negative_or_zero_allocation_rejected():
    """Verify allocated_amount > 0 constraint."""
    # Zero amount
    with pytest.raises(ValidationError) as exc:
        AdminSettlementItemAllocateRequest(
            obligation_line_id=uuid.uuid4(),
            booking_id=uuid.uuid4(),
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("0.00"),
            idempotency_key="ik_alloc_zero"
        )
    assert "greater than 0" in str(exc.value)

    # Negative amount
    with pytest.raises(ValidationError) as exc:
        AdminSettlementItemAllocateRequest(
            obligation_line_id=uuid.uuid4(),
            booking_id=uuid.uuid4(),
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("-10.00"),
            idempotency_key="ik_alloc_neg"
        )
    assert "greater than 0" in str(exc.value)


def test_negative_or_zero_adjustment_rejected():
    """Verify adjustment amount > 0 constraint."""
    # Zero amount
    with pytest.raises(ValidationError) as exc:
        AdminSettlementAdjustmentRequest(
            adjustment_type=AdjustmentType.CHALLAN_PENALTY,
            amount=Decimal("0.00"),
            payout_effect=PayoutEffect.REDUCE,
            reason="Zero penalty",
            idempotency_key="ik_adj_zero"
        )
    assert "greater than 0" in str(exc.value)

    # Negative amount
    with pytest.raises(ValidationError) as exc:
        AdminSettlementAdjustmentRequest(
            adjustment_type=AdjustmentType.CHALLAN_PENALTY,
            amount=Decimal("-50.00"),
            payout_effect=PayoutEffect.REDUCE,
            reason="Negative penalty",
            idempotency_key="ik_adj_neg"
        )
    assert "greater than 0" in str(exc.value)


def test_invalid_uuid_rejected():
    """Verify invalid UUID formatting is rejected."""
    with pytest.raises(ValidationError) as exc:
        AdminSettlementItemAllocateRequest(
            obligation_line_id="not-a-valid-uuid",  # type: ignore
            booking_id=uuid.uuid4(),
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("100.00"),
            idempotency_key="ik_uuid_test"
        )
    assert "Input should be a valid UUID" in str(exc.value)


def test_invalid_enum_rejected():
    """Verify invalid enums are rejected."""
    with pytest.raises(ValidationError) as exc:
        AdminSettlementTransitionRequest(
            new_status="NON_EXISTENT_STATUS",  # type: ignore
            idempotency_key="ik_enum_test"
        )
    assert "Input should be" in str(exc.value)


def test_invalid_period_rejected():
    """Verify period_start >= period_end is rejected."""
    now = datetime.now(timezone.utc)
    # Start == End
    with pytest.raises(ValidationError) as exc:
        AdminSettlementCreateRequest(
            recipient_id=1,
            recipient_type=RecipientType.OWNER,
            period_start=now,
            period_end=now,
            idempotency_key="ik_period_equal"
        )
    assert "period_start must be strictly before period_end" in str(exc.value)

    # Start > End
    with pytest.raises(ValidationError) as exc:
        AdminSettlementCreateRequest(
            recipient_id=1,
            recipient_type=RecipientType.OWNER,
            period_start=now + timedelta(days=1),
            period_end=now,
            idempotency_key="ik_period_inverted"
        )
    assert "period_start must be strictly before period_end" in str(exc.value)


def test_oversized_idempotency_key_rejected():
    """Verify idempotency key length <= 128 constraint."""
    oversized_key = "k" * 129
    with pytest.raises(ValidationError) as exc:
        AdminSettlementCreateRequest(
            recipient_id=1,
            recipient_type=RecipientType.OWNER,
            period_start=datetime.now(timezone.utc),
            period_end=datetime.now(timezone.utc) + timedelta(days=7),
            idempotency_key=oversized_key
        )
    assert "String should have at most 128 characters" in str(exc.value)


def test_monetary_decimal_precision_follows_project_convention():
    """Verify max 2 decimal places and automatic quantization."""
    # Exceeding 2 decimal places in request input is rejected by max_digits/decimal_places
    with pytest.raises(ValidationError) as exc:
        AdminSettlementItemAllocateRequest(
            obligation_line_id=uuid.uuid4(),
            booking_id=uuid.uuid4(),
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("100.555"),
            idempotency_key="ik_precision_test"
        )
    assert "decimal places" in str(exc.value).lower()

    # Valid 2 decimal places accepted
    req = AdminSettlementItemAllocateRequest(
        obligation_line_id=uuid.uuid4(),
        booking_id=uuid.uuid4(),
        item_type=SettlementItemType.TRIP_EARNING,
        allocated_amount=Decimal("100.55"),
        idempotency_key="ik_precision_test"
    )
    assert req.allocated_amount == Decimal("100.55")


# ==============================================================================
# 6. Admin Settlement Response Extension
# ==============================================================================


def test_admin_settlement_detail_response():
    """Verify admin response extends partner response and adds recipient identifiers and timestamps."""
    now = datetime.now(timezone.utc)
    admin_detail = AdminSettlementDetailResponse(
        id=uuid.uuid4(),
        recipient_id=101,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now,
        gross_amount=Decimal("5000.00"),
        deductions_amount=Decimal("0.00"),
        net_amount=Decimal("5000.00"),
        currency="INR",
        status=SettlementStatus.DRAFT,
        created_at=now,
        updated_at=now
    )
    assert admin_detail.recipient_id == 101
    assert admin_detail.recipient_type == RecipientType.OWNER
    assert admin_detail.updated_at == now
    assert admin_detail.gross_amount == Decimal("5000.00")
    assert admin_detail.items == []
    assert admin_detail.adjustments == []
