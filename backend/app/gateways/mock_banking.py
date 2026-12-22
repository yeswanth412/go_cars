from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
from typing import Any
import uuid

from app.gateways.payout_base import (
    BankingBatchFile,
    BaseBankingAdapter,
    PayoutTransferRequest,
    PayoutTransferResult,
)


class MockBankingAdapter(BaseBankingAdapter):
    """Deterministic Mock Banking Adapter suitable for payout runs, disbursement simulations,

    failure handling, and batch reconciliation testing.
    """

    def __init__(
        self,
        force_status: str | None = None,
        failure_reason: str = "Simulated bank disbursement error",
        secret: str = "mock_banking_secret_2026",
    ):
        self.force_status = force_status
        self.failure_reason = failure_reason
        self.secret = secret
        self.partner_overrides: dict[int, str] = {}
        self.transfers: dict[str, PayoutTransferResult] = {}
        self.processed_webhook_events: set[str] = set()

    def set_partner_override(self, partner_id: int, status: str) -> None:
        """Override status for a specific partner (e.g. force FAILED or PENDING for one partner)."""
        self.partner_overrides[partner_id] = status

    def disburse_transfer(self, request: PayoutTransferRequest) -> PayoutTransferResult:
        """Simulate single partner payout transfer."""
        target_status = self.partner_overrides.get(request.partner_id) or self.force_status or "SUCCESS"
        banking_ref = f"BANK_REF_{uuid.uuid4().hex[:12].upper()}"

        if target_status == "SUCCESS":
            result = PayoutTransferResult(
                status="SUCCESS",
                banking_reference=banking_ref,
                raw_response={
                    "gateway": "MOCK_BANK",
                    "status": "PROCESSED",
                    "utr": banking_ref,
                    "partner_id": request.partner_id,
                    "amount": str(request.amount),
                },
            )
        elif target_status == "PENDING":
            result = PayoutTransferResult(
                status="PENDING",
                banking_reference=banking_ref,
                raw_response={
                    "gateway": "MOCK_BANK",
                    "status": "SUBMITTED",
                    "utr": banking_ref,
                    "partner_id": request.partner_id,
                    "amount": str(request.amount),
                },
            )
        else:
            result = PayoutTransferResult(
                status="FAILED",
                banking_reference=banking_ref,
                failure_reason=self.failure_reason,
                raw_response={
                    "gateway": "MOCK_BANK",
                    "status": "REJECTED",
                    "error_code": "BENEFICIARY_INVALID_ACCOUNT",
                    "error_message": self.failure_reason,
                    "partner_id": request.partner_id,
                },
            )

        self.transfers[banking_ref] = result
        return result

    def generate_batch_file(
        self,
        batch_reference: str,
        items: list[PayoutTransferRequest],
    ) -> BankingBatchFile:
        """Generate safe, masked banking batch records."""
        records = []
        total_amount = Decimal("0.00")
        for item in items:
            total_amount += item.amount
            records.append({
                "payout_item_id": str(item.payout_item_id),
                "partner_id": item.partner_id,
                "partner_type": item.partner_type,
                "amount": str(item.amount),
                "currency": item.currency,
                "bank_account_mask": item.bank_account_mask or "XXXX-XXXX-0000",
                "bank_ifsc_code": item.bank_ifsc_code or "HDFC0001234",
            })

        return BankingBatchFile(
            batch_reference=batch_reference,
            total_records=len(items),
            total_amount=total_amount,
            currency="INR",
            records=records,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    def verify_webhook_signature(
        self,
        payload_bytes: bytes,
        signature: str,
        secret: str | None = None,
    ) -> bool:
        """Verify HMAC-SHA256 signature."""
        active_secret = secret or self.secret
        computed = hmac.new(
            active_secret.encode("utf-8"),
            payload_bytes,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(computed, signature)

    def parse_confirmation_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Parse webhook confirmation payload."""
        event_id = payload.get("event_id") or str(uuid.uuid4())
        is_duplicate = event_id in self.processed_webhook_events
        if not is_duplicate:
            self.processed_webhook_events.add(event_id)

        return {
            "event_id": event_id,
            "is_duplicate": is_duplicate,
            "banking_reference": payload.get("banking_reference"),
            "status": payload.get("status", "SUCCESS"),
            "amount": Decimal(str(payload.get("amount", "0.00"))),
            "reconciliation_notes": payload.get("notes"),
        }

    def fetch_transfer_status(self, banking_reference: str) -> PayoutTransferResult:
        """Fetch simulated transfer status."""
        if banking_reference in self.transfers:
            return self.transfers[banking_reference]
        return PayoutTransferResult(
            status="FAILED",
            banking_reference=banking_reference,
            failure_reason="Transfer reference not found at bank",
        )
