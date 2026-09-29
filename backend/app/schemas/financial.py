import uuid
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
    RecipientType,
    RefundStatus,
    SettlementItemType,
    SettlementStatus,
    AdjustmentType,
    PayoutEffect
)


class LedgerLineCreate(BaseModel):
    account_code: str
    party_type: PartyType | None = None
    party_id: int | None = None
    debit: Decimal = Field(default=Decimal("0.00"), ge=0)
    credit: Decimal = Field(default=Decimal("0.00"), ge=0)
    currency: str = "INR"

    model_config = ConfigDict(from_attributes=True)


class FinancialTransactionCreate(BaseModel):
    transaction_type: FinancialTransactionType
    reference_id: str
    description: str
    currency: str = "INR"
    booking_id: uuid.UUID | None = None
    payment_id: uuid.UUID | None = None
    refund_id: uuid.UUID | None = None
    lines: list[LedgerLineCreate]

    model_config = ConfigDict(from_attributes=True)


class PaymentCreate(BaseModel):
    booking_id: uuid.UUID
    user_id: int
    amount: Decimal = Field(gt=0)
    currency: str = "INR"
    payment_stage: PaymentStage
    payment_gateway: PaymentGateway
    idempotency_key: str
    gateway_order_id: str | None = None
    gateway_payment_id: str | None = None
    gateway_response: dict[str, Any] | None = None

    model_config = ConfigDict(from_attributes=True)


class RefundAllocationCreate(BaseModel):
    payment_id: uuid.UUID
    allocated_amount: Decimal = Field(gt=0)

    model_config = ConfigDict(from_attributes=True)


class RefundCreate(BaseModel):
    booking_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    reason: str
    currency: str = "INR"
    idempotency_key: str
    allocations: list[RefundAllocationCreate]

    model_config = ConfigDict(from_attributes=True)


class SettlementItemCreate(BaseModel):
    obligation_line_id: uuid.UUID
    booking_id: uuid.UUID
    item_type: SettlementItemType
    allocated_amount: Decimal = Field(gt=0)

    model_config = ConfigDict(from_attributes=True)


class SettlementAdjustmentCreate(BaseModel):
    recipient_id: int
    recipient_type: RecipientType
    adjustment_type: AdjustmentType
    amount: Decimal = Field(gt=0)
    payout_effect: PayoutEffect
    reason: str
    reference_id: str | None = None
    settlement_id: uuid.UUID | None = None
    financial_transaction_id: uuid.UUID | None = None

    model_config = ConfigDict(from_attributes=True)
