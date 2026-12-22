from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
import uuid
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.models.enums import (
    AdjustmentType,
    FinancialTransactionType,
    IdempotencyStatus,
    PartyType,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
    PayoutEffect,
    RecipientType,
    RefundStatus,
    SettlementItemType,
    SettlementStatus,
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


# ==============================================================================
# Phase 2 — Financial Request DTOs (Strict Input Validation)
# ==============================================================================


ALLOWED_PAYMENT_METHODS = frozenset({
    "DEMO_CARD",
    "DEMO_UPI",
    "DEMO_WALLET",
    "CARD",
    "UPI",
    "NETBANKING",
})


def _normalize_payment_method(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip().upper()
    if cleaned not in ALLOWED_PAYMENT_METHODS:
        raise ValueError(
            f"Unsupported payment method '{v}'. Allowed: {sorted(ALLOWED_PAYMENT_METHODS)}."
        )
    return cleaned


class PaymentInitiateRequest(BaseModel):
    """
    Request DTO for initiating an online payment.
    Amount is derived authoritative server-side from booking; client cannot supply amount.
    """
    booking_id: uuid.UUID
    stage: PaymentStage = Field(..., alias="payment_stage")
    gateway: PaymentGateway = Field(..., alias="payment_gateway")
    payment_method: str | None = Field(default=None, max_length=30)
    idempotency_key: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
    )

    @field_validator("payment_method", mode="after")
    @classmethod
    def validate_payment_method(cls, v: str | None) -> str | None:
        return _normalize_payment_method(v)

    @field_validator("gateway", mode="after")
    @classmethod
    def validate_online_gateway(cls, v: PaymentGateway) -> PaymentGateway:
        if v == PaymentGateway.OFFLINE_DRIVER:
            raise ValueError("OFFLINE_DRIVER gateway is not valid for online payment initiation.")
        return v

    @field_validator("stage", mode="after")
    @classmethod
    def validate_payment_stage(cls, v: PaymentStage) -> PaymentStage:
        if v not in (
            PaymentStage.ADVANCE_20,
            PaymentStage.FULL_100,
            PaymentStage.REMAINING,
            PaymentStage.SECURITY_DEPOSIT,
            PaymentStage.POST_TRIP,
        ):
            raise ValueError(f"Unsupported payment stage for online initiation: {v.value}.")
        return v


class PaymentConfirmRequest(BaseModel):
    """
    Request DTO for confirming captured gateway payment.
    """
    payment_id: uuid.UUID
    gateway_payment_id: str = Field(..., min_length=1, max_length=100)
    gateway_order_id: str | None = Field(default=None, max_length=100)
    gateway_signature: str | None = Field(default=None, max_length=256)

    model_config = ConfigDict(extra="forbid")


class DemoPaymentOutcomeRequest(BaseModel):
    """
    Authoritative Demo Checkout simulation request for MOCK gateway only.
    Never accepts monetary amounts.
    """
    outcome: Literal["SUCCESS", "FAILED", "CANCELLED", "PENDING"]
    payment_method: str | None = Field(default=None, max_length=30)
    failure_reason: str | None = Field(default=None, max_length=255)
    idempotency_key: str | None = Field(default=None, max_length=128)

    model_config = ConfigDict(extra="forbid")

    @field_validator("payment_method", mode="after")
    @classmethod
    def validate_method(cls, v: str | None) -> str | None:
        return _normalize_payment_method(v)


class PaymentGatewayConfigResponse(BaseModel):
    """
    Safe public payment gateway configuration for client-side checkout initialization.
    Never exposes server secrets or webhook keys.
    """
    provider: str
    key_id: str | None = None
    currency: str = "INR"
    sandbox_mode: bool = True


class DirectDriverCollectionRequest(BaseModel):
    """
    Request DTO for recording offline direct cash collection by a driver.
    """
    booking_id: uuid.UUID
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    collected_amount: Decimal | None = Field(
        default=None,
        gt=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("collected_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal | None) -> Decimal | None:
        if v is not None:
            return v.quantize(Decimal("0.01"))
        return v


class RefundAllocationRequest(BaseModel):
    """
    Client-specified allocation line for a refund across previous payments.
    """
    payment_id: uuid.UUID
    allocated_amount: Decimal = Field(
        ...,
        gt=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("allocated_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class RefundRequest(BaseModel):
    """
    Request DTO for initiating a customer refund on a booking.
    """
    booking_id: uuid.UUID
    amount: Decimal = Field(
        ...,
        gt=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
    )
    reason: str = Field(..., min_length=1, max_length=255)
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    allocations: list[RefundAllocationRequest] | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))

    @model_validator(mode="after")
    def validate_allocations_sum(self) -> "RefundRequest":
        if self.allocations is not None and len(self.allocations) > 0:
            total = sum(a.allocated_amount for a in self.allocations)
            if total != self.amount:
                raise ValueError(
                    f"Sum of allocations ({total}) does not equal total refund amount ({self.amount})."
                )
        return self


# ==============================================================================
# Phase 2 — Financial Response DTOs & Privacy Boundaries
# ==============================================================================


class CustomerPaymentResponse(BaseModel):
    """
    Customer-facing payment view.
    Does NOT leak gateway credentials, internal gateway responses, or ledger accounts.
    """
    id: uuid.UUID
    booking_id: uuid.UUID
    amount: Decimal
    currency: str = "INR"
    payment_stage: PaymentStage
    payment_gateway: PaymentGateway
    payment_method: str | None = None
    status: PaymentStatus
    failure_reason: str | None = None
    gateway_order_id: str | None = None
    gateway_payment_id: str | None = None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class CustomerRefundAllocationResponse(BaseModel):
    """
    Customer-facing refund allocation item.
    """
    payment_id: uuid.UUID
    allocated_amount: Decimal

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("allocated_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class CustomerRefundResponse(BaseModel):
    """
    Customer-facing refund view.
    Does NOT leak internal gateway logs, general ledger accounts, or settlement details.
    """
    id: uuid.UUID
    booking_id: uuid.UUID
    amount: Decimal
    currency: str = "INR"
    reason: str
    status: RefundStatus
    created_at: datetime
    allocations: list[CustomerRefundAllocationResponse] = []

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class DriverCollectionResponse(BaseModel):
    """
    Driver-facing confirmation view for cash collections.
    Does NOT expose owner settlement, platform fee calculations, or customer card details.
    """
    payment_id: uuid.UUID
    booking_id: uuid.UUID
    amount: Decimal
    currency: str = "INR"
    status: PaymentStatus
    collected_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def map_orm_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {
                "payment_id": getattr(data, "payment_id", getattr(data, "id", None)),
                "booking_id": getattr(data, "booking_id", None),
                "amount": getattr(data, "amount", None),
                "currency": getattr(data, "currency", "INR"),
                "status": getattr(data, "status", PaymentStatus.SUCCESSFUL),
                "collected_at": getattr(data, "collected_at", getattr(data, "created_at", None)),
            }
        return data

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class OwnerFinancialSummaryResponse(BaseModel):
    """
    Owner-facing booking financial view.
    Exposes vehicle rental tariff and booking status.

    IMPORTANT: `base_rental_amount` represents the gross rental tariff agreed upon
    for vehicle usage in the booking contract. It is strictly distinguished from:
    - Net owner settlement earnings (unresolved commercial split, e.g. 60/40 deferred);
    - Owner payable (pending Phase 4 settlement engine);
    - Platform commission;
    - Customer total obligation / total paid;
    - Driver charges.

    Strips customer obligation breakdown, promotional discounts, driver charges, and platform commission.
    """
    booking_id: uuid.UUID
    car_id: uuid.UUID
    base_rental_amount: Decimal = Field(
        ...,
        description=(
            "Gross vehicle rental tariff from the booking contract. "
            "Distinguished from net owner earnings, owner payable, platform commission, "
            "customer total obligation, customer payment, and driver charges. "
            "Net owner settlement calculation remains deferred to Phase 4."
        ),
    )
    payment_stage: str
    booking_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def map_orm_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {
                "booking_id": getattr(data, "booking_id", getattr(data, "id", None)),
                "car_id": getattr(data, "car_id", None),
                "base_rental_amount": getattr(data, "base_rental_amount", None),
                "payment_stage": getattr(data, "payment_stage", None),
                "booking_status": getattr(data, "booking_status", getattr(data, "status", None)),
                "created_at": getattr(data, "created_at", None),
            }
        return data

    @field_validator("base_rental_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class AdminPaymentResponse(BaseModel):
    """
    Admin-facing full payment inspection view.
    Does NOT leak payment gateway API secrets or card PANs.
    """
    id: uuid.UUID
    booking_id: uuid.UUID
    user_id: int
    amount: Decimal
    currency: str = "INR"
    payment_stage: PaymentStage
    payment_gateway: PaymentGateway
    status: PaymentStatus
    gateway_order_id: str | None = None
    gateway_payment_id: str | None = None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class AdminRefundResponse(BaseModel):
    """
    Admin-facing full refund inspection view.
    """
    id: uuid.UUID
    booking_id: uuid.UUID
    amount: Decimal
    currency: str = "INR"
    reason: str
    status: RefundStatus
    gateway_refund_id: str | None = None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime
    allocations: list[CustomerRefundAllocationResponse] = []

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class IdempotencyResultResponse(BaseModel):
    """
    Safe wrapper for returning cached idempotency response payloads.
    """
    idempotency_key: str
    status: IdempotencyStatus
    result: dict[str, Any] | None = None

    model_config = ConfigDict(from_attributes=True, extra="ignore")


# ==============================================================================
# Phase 4 — Partner Balance & Settlement DTOs (Strict Input / Output Validation)
# ==============================================================================


class PartnerOwnerBalanceResponse(BaseModel):
    """
    Partner-facing balance view for vehicle owners.
    Exposes settleable payables, settled amounts, pending runs, headroom, and receivables.
    Strips internal ledger account codes, transaction IDs, customer details, and gateway identifiers.
    """
    recipient_id: int
    recipient_type: RecipientType = RecipientType.OWNER
    ledger_partner_payable: Decimal
    outstanding_partner_payable: Decimal
    settled_amount: Decimal
    pending_settlement_amount: Decimal
    available_settlement_headroom: Decimal
    owner_receivable: Decimal
    currency: str = "INR"

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator(
        "ledger_partner_payable",
        "outstanding_partner_payable",
        "settled_amount",
        "pending_settlement_amount",
        "available_settlement_headroom",
        "owner_receivable",
        mode="after",
    )
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class PartnerDriverBalanceResponse(BaseModel):
    """
    Partner-facing balance view for drivers.
    Exposes settleable payables, settled amounts, pending runs, headroom, and receivables.
    Strips internal ledger account codes, transaction IDs, customer details, and gateway identifiers.
    """
    recipient_id: int
    recipient_type: RecipientType = RecipientType.DRIVER
    ledger_partner_payable: Decimal
    outstanding_partner_payable: Decimal
    settled_amount: Decimal
    pending_settlement_amount: Decimal
    available_settlement_headroom: Decimal
    driver_receivable: Decimal
    currency: str = "INR"

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator(
        "ledger_partner_payable",
        "outstanding_partner_payable",
        "settled_amount",
        "pending_settlement_amount",
        "available_settlement_headroom",
        "driver_receivable",
        mode="after",
    )
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class PartnerBalanceResponse(BaseModel):
    """
    Unified partner balance response supporting both Owner and Driver views.
    """
    recipient_id: int
    recipient_type: RecipientType
    ledger_partner_payable: Decimal
    outstanding_partner_payable: Decimal
    settled_amount: Decimal
    pending_settlement_amount: Decimal
    available_settlement_headroom: Decimal
    owner_receivable: Decimal | None = None
    driver_receivable: Decimal | None = None
    currency: str = "INR"

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator(
        "ledger_partner_payable",
        "outstanding_partner_payable",
        "settled_amount",
        "pending_settlement_amount",
        "available_settlement_headroom",
        mode="after",
    )
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))

    @field_validator("owner_receivable", "driver_receivable", mode="after")
    @classmethod
    def quantize_optional_amount(cls, v: Decimal | None) -> Decimal | None:
        if v is not None:
            return v.quantize(Decimal("0.01"))
        return v


# ------------------------------------------------------------------------------
# Partner Settlement Response DTOs
# ------------------------------------------------------------------------------


class PartnerSettlementSummaryResponse(BaseModel):
    """
    Partner-safe summary view of a settlement run.
    Exposes date boundaries, monetary totals, status, and payout reference.
    """
    id: uuid.UUID
    period_start: datetime
    period_end: datetime
    gross_amount: Decimal
    deductions_amount: Decimal
    net_amount: Decimal
    currency: str = "INR"
    status: SettlementStatus
    payout_reference: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("gross_amount", "deductions_amount", "net_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class PartnerSettlementItemResponse(BaseModel):
    """
    Partner-safe settlement line item view.
    Exposes booking reference, item categorization, and allocated amount.
    Strictly excludes obligation_line_id, financial_transaction_id, and internal ledger accounts.
    """
    id: uuid.UUID
    booking_id: uuid.UUID
    item_type: SettlementItemType
    allocated_amount: Decimal
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("allocated_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class PartnerSettlementAdjustmentResponse(BaseModel):
    """
    Partner-safe adjustment view.
    Exposes adjustment type, amount, directional payout effect, and human-readable reason.
    Strictly excludes financial_transaction_id.
    """
    id: uuid.UUID
    adjustment_type: AdjustmentType
    amount: Decimal
    payout_effect: PayoutEffect
    reason: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class PartnerSettlementDetailResponse(PartnerSettlementSummaryResponse):
    """
    Partner-safe comprehensive settlement run view combining summary, line items, and adjustments.
    """
    items: list[PartnerSettlementItemResponse] = Field(default_factory=list)
    adjustments: list[PartnerSettlementAdjustmentResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True, extra="ignore")


# ------------------------------------------------------------------------------
# Admin Settlement Request DTOs
# ------------------------------------------------------------------------------


class AdminSettlementCreateRequest(BaseModel):
    """
    Admin request DTO for initializing a settlement run.
    Currency is server-derived ('INR') and cannot be client-supplied.
    """
    recipient_id: int
    recipient_type: RecipientType
    period_start: datetime
    period_end: datetime
    idempotency_key: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_period(self) -> "AdminSettlementCreateRequest":
        if self.period_start >= self.period_end:
            raise ValueError("period_start must be strictly before period_end.")
        return self


class AdminSettlementItemAllocateRequest(BaseModel):
    """
    Admin request DTO for allocating an obligation line to an existing settlement run.
    """
    obligation_line_id: uuid.UUID
    booking_id: uuid.UUID
    item_type: SettlementItemType
    allocated_amount: Decimal = Field(
        ...,
        gt=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
    )
    idempotency_key: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(extra="forbid")

    @field_validator("allocated_amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class AdminSettlementAdjustmentRequest(BaseModel):
    """
    Admin request DTO for attaching a manual or dispute adjustment to a settlement run.
    """
    adjustment_type: AdjustmentType
    amount: Decimal = Field(
        ...,
        gt=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
    )
    payout_effect: PayoutEffect
    reason: str = Field(..., min_length=1, max_length=255)
    reference_id: str | None = Field(default=None, max_length=100)
    financial_transaction_id: uuid.UUID | None = None
    idempotency_key: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(extra="forbid")

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))


class AdminSettlementTransitionRequest(BaseModel):
    """
    Admin request DTO for executing a lifecycle transition on a settlement run.
    """
    new_status: SettlementStatus
    payout_reference: str | None = Field(default=None, max_length=100)
    idempotency_key: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------------
# Admin Settlement Response DTOs
# ------------------------------------------------------------------------------


class AdminSettlementDetailResponse(PartnerSettlementDetailResponse):
    """
    Admin-facing full settlement inspection view.
    Adds recipient identifiers and audit timestamps while preserving partner-safe item definitions.
    """
    recipient_id: int
    recipient_type: RecipientType
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class AdminSettlementSummaryResponse(PartnerSettlementSummaryResponse):
    """
    Admin-facing summary view of a settlement run including recipient identity.
    """
    recipient_id: int
    recipient_type: RecipientType
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True, extra="ignore")


# ------------------------------------------------------------------------------
# Milestone 6: Booking Settlement Breakdown & Earnings DTOs
# ------------------------------------------------------------------------------


class BookingSettlementBreakdown(BaseModel):
    """
    Pure calculation settlement breakdown for a booking.
    Reconciles gross payments, partner entitlements, platform commissions,
    and release of customer-held liability without writing to the database.
    """
    booking_id: uuid.UUID
    booking_type: str
    booking_status: str
    payment_stage: str
    currency: str = "INR"

    # Gross financial snapshot
    customer_obligation_amount: Decimal
    gross_amount_paid: Decimal
    amount_collected_by_gocars: Decimal
    amount_collected_by_driver: Decimal
    security_deposit_amount: Decimal
    promotional_discount: Decimal
    amount_refunded: Decimal
    net_paid: Decimal

    # Tariff components
    base_rental_amount: Decimal
    driver_charge: Decimal
    platform_fee: Decimal

    # Entitlement distribution (Baseline Contract)
    owner_id: int | None = None
    owner_entitlement: Decimal = Field(default=Decimal("0.00"))
    driver_id: int | None = None
    driver_entitlement: Decimal = Field(default=Decimal("0.00"))
    platform_fee_entitlement: Decimal = Field(default=Decimal("0.00"))

    # Direct offline collection offsets
    driver_cash_collected: Decimal = Field(default=Decimal("0.00"))
    direct_commission_accrued: Decimal = Field(default=Decimal("0.00"))

    # Net payable from GoCars platform
    net_owner_payable: Decimal = Field(default=Decimal("0.00"))
    net_driver_payable: Decimal = Field(default=Decimal("0.00"))
    platform_commission_to_recognize: Decimal = Field(default=Decimal("0.00"))
    tax_liability_to_recognize: Decimal = Field(default=Decimal("0.00"))
    customer_hold_released: Decimal = Field(default=Decimal("0.00"))

    # Settlement status & Audit
    is_settled: bool = False
    settlement_transaction_id: uuid.UUID | None = None
    settled_at: datetime | None = None
    is_eligible: bool = False
    ineligibility_reason: str | None = None
    policy_note: str = (
        "Baseline contract distribution: Owner receives 100% of vehicle rental tariff, "
        "Driver receives 100% of driver charge, Platform receives configured platform fee. "
        "Commercial 60/40 and 80/20 splits remain deferred pending business rule agreement."
    )

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class OwnerBookingEarningsItem(BaseModel):
    """Owner booking-level earnings and settlement history item."""
    booking_id: uuid.UUID
    booking_type: str
    car_id: uuid.UUID | None = None
    car_name: str | None = None
    gross_rental_amount: Decimal
    platform_deduction: Decimal = Field(default=Decimal("0.00"))
    net_owner_entitlement: Decimal
    settled_amount: Decimal
    remaining_payable: Decimal
    settlement_status: str  # "SETTLED", "PENDING_SETTLEMENT", "NOT_ELIGIBLE"
    booking_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class OwnerEarningsSummaryResponse(BaseModel):
    """Owner aggregated earnings summary and booking breakdown."""
    total_bookings: int
    gross_rental_earnings: Decimal
    platform_deductions: Decimal
    net_owner_entitlement: Decimal
    settled_amount: Decimal
    remaining_payable_amount: Decimal
    items: list[OwnerBookingEarningsItem]

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class DriverBookingEarningsItem(BaseModel):
    """Driver booking-level earnings and settlement history item."""
    booking_id: uuid.UUID
    booking_type: str
    driver_charge_gross: Decimal
    cash_collected_by_driver: Decimal
    net_driver_entitlement: Decimal
    settled_amount: Decimal
    remaining_payable: Decimal
    settlement_status: str  # "SETTLED", "PENDING_SETTLEMENT", "NOT_ELIGIBLE"
    booking_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class DriverEarningsSummaryResponse(BaseModel):
    """Driver aggregated earnings summary and booking breakdown."""
    total_bookings: int
    total_driver_charges: Decimal
    total_cash_collected: Decimal
    net_driver_entitlement: Decimal
    settled_amount: Decimal
    remaining_payable_amount: Decimal
    items: list[DriverBookingEarningsItem]

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class UnsettledBookingItem(BaseModel):
    """Admin view of completed unsettled bookings."""
    booking_id: uuid.UUID
    booking_type: str
    customer_id: int
    owner_id: int | None = None
    driver_id: int | None = None
    trip_status: str
    payment_stage: str
    start_time: datetime
    end_time: datetime
    total_paid: Decimal
    owner_entitlement: Decimal
    driver_entitlement: Decimal
    platform_fee: Decimal
    is_eligible: bool
    eligibility_reason: str | None = None

    model_config = ConfigDict(from_attributes=True, extra="ignore")


class AdminPostSettlementResponse(BaseModel):
    """Admin response for posting a booking settlement obligation to the General Ledger."""
    booking_id: uuid.UUID
    financial_transaction_id: uuid.UUID
    reference_id: str
    status: str = "SETTLED"
    customer_hold_debited: Decimal
    owner_payable_recorded: Decimal
    driver_payable_recorded: Decimal
    platform_revenue_recorded: Decimal
    tax_payable_recorded: Decimal = Decimal("0.00")
    promotional_subsidy_debited: Decimal
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")




