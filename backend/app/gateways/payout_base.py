from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
import uuid


@dataclass(frozen=True)
class PayoutTransferRequest:
    payout_item_id: uuid.UUID
    partner_id: int
    partner_type: str
    amount: Decimal
    currency: str = "INR"
    bank_account_mask: str | None = None
    bank_ifsc_code: str | None = None
    batch_reference: str | None = None


@dataclass(frozen=True)
class PayoutTransferResult:
    status: str  # "SUCCESS", "FAILED", "PENDING"
    banking_reference: str
    failure_reason: str | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BankingBatchFile:
    batch_reference: str
    total_records: int
    total_amount: Decimal
    currency: str
    records: list[dict[str, Any]]
    generated_at: str


class BaseBankingAdapter(ABC):
    """Abstract interface decoupling business logic from external banking and disbursement rails."""

    @abstractmethod
    def disburse_transfer(self, request: PayoutTransferRequest) -> PayoutTransferResult:
        """Disburse a single partner payout transfer."""
        pass

    @abstractmethod
    def generate_batch_file(
        self,
        batch_reference: str,
        items: list[PayoutTransferRequest],
    ) -> BankingBatchFile:
        """Generate a structured, safe banking batch export file."""
        pass

    @abstractmethod
    def verify_webhook_signature(
        self,
        payload_bytes: bytes,
        signature: str,
        secret: str | None = None,
    ) -> bool:
        """Verify authenticity of webhook payload against banking partner signature."""
        pass

    @abstractmethod
    def parse_confirmation_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Extract standardized banking confirmation data from raw provider webhook payload."""
        pass

    @abstractmethod
    def fetch_transfer_status(self, banking_reference: str) -> PayoutTransferResult:
        """Fetch current disbursement status from external banking rail."""
        pass
