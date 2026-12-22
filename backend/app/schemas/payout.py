from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field


class PayoutRunCreateRequest(BaseModel):
    period_start: datetime = Field(..., description="Start timestamp of the payout period (UTC)")
    period_end: datetime = Field(..., description="End timestamp of the payout period (UTC)")
    currency: str = Field(default="INR", max_length=3)
    partner_type: str | None = Field(default=None, description="Optional partner filter: OWNER or DRIVER")
    settlement_ids: list[uuid.UUID] | None = Field(default=None, description="Optional explicit settlement IDs to include")


class PayoutItemResponse(BaseModel):
    id: uuid.UUID
    payout_run_id: uuid.UUID
    partner_id: int
    partner_type: str
    settlement_id: uuid.UUID | None = None
    gross_amount: Decimal
    deductions_amount: Decimal
    net_amount: Decimal
    currency: str
    status: str
    bank_account_mask: str | None = None
    bank_ifsc_code: str | None = None
    banking_reference: str | None = None
    reconciliation_status: str
    failure_reason: str | None = None
    disbursed_at: datetime | None = None
    financial_transaction_id: uuid.UUID | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PayoutRunResponse(BaseModel):
    id: uuid.UUID
    batch_reference: str
    period_start: datetime
    period_end: datetime
    total_partners: int
    total_gross_amount: Decimal
    total_deductions_amount: Decimal
    total_net_amount: Decimal
    currency: str
    status: str
    created_by_user_id: int
    approved_by_user_id: int | None = None
    processed_at: datetime | None = None
    settled_at: datetime | None = None
    failure_reason: str | None = None
    items_count: int = 0
    items: list[PayoutItemResponse] | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PayoutReconcileItemRequest(BaseModel):
    banking_reference: str
    status: str = Field(default="SUCCESS", description="SUCCESS or FAILED")
    amount: Decimal
    notes: str | None = None


class PayoutReconciliationRequest(BaseModel):
    confirmations: list[PayoutReconcileItemRequest]


class PayoutReconciliationResponse(BaseModel):
    payout_run_id: uuid.UUID
    total_processed: int
    matched_count: int
    mismatch_count: int
    unknown_count: int
    details: list[dict[str, Any]]


class PartnerPendingPayableResponse(BaseModel):
    partner_id: int
    partner_type: str
    currency: str = "INR"
    ledger_partner_payable: Decimal
    settled_amount: Decimal
    pending_settlement_amount: Decimal
    outstanding_payable: Decimal
    available_headroom: Decimal
