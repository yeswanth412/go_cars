"""
GoCars Operational Reconciliation & Expiry Sweeper
Provides reproducible, idempotent, bounded operational execution for cron and scheduled tasks.
Zero dependencies on external task queues (Celery/Redis).
"""

from datetime import datetime, timezone
import json
import logging
import time
from typing import Any
import uuid

from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.payment_reconciliation_service import PaymentReconciliationService
from app.services.payment_service import PaymentService

logger = logging.getLogger("gocars.operations")


class OperationalSweepResult:
    def __init__(
        self,
        job_id: str,
        start_time: datetime,
        end_time: datetime,
        duration_ms: float,
        expired_payments_count: int,
        discrepancies_audited_count: int,
        auto_repaired_count: int,
        manual_review_count: int,
        status: str,
        details: dict[str, Any] | None = None,
        expired_bookings_count: int = 0,
        expired_offers_count: int = 0,
    ):
        self.job_id = job_id
        self.start_time = start_time
        self.end_time = end_time
        self.duration_ms = duration_ms
        self.expired_payments_count = expired_payments_count
        self.expired_bookings_count = expired_bookings_count
        self.expired_offers_count = expired_offers_count
        self.discrepancies_audited_count = discrepancies_audited_count
        self.auto_repaired_count = auto_repaired_count
        self.manual_review_count = manual_review_count
        self.status = status
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "job_name": "operational_reconciliation_and_expiry_sweep",
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "duration_ms": round(self.duration_ms, 2),
            "expired_payments_count": self.expired_payments_count,
            "expired_bookings_count": self.expired_bookings_count,
            "expired_offers_count": self.expired_offers_count,
            "discrepancies_audited_count": self.discrepancies_audited_count,
            "auto_repaired_count": self.auto_repaired_count,
            "manual_review_count": self.manual_review_count,
            "status": self.status,
            "environment": settings.environment,
        }


class OperationalSweepService:
    """
    Executes bounded, atomic, and safe scheduled maintenance operations:
    1. Sweeps and expires stale pending payments, freeing vehicle availability.
    2. Reconciles gateway payment states and auto-repairs matched captured payments.
    3. Emits structured audit logs with zero credential/PII leakage.
    """

    def __init__(self, db: Session):
        self.db = db
        self.payment_service = PaymentService(db)
        self.reconciliation_service = PaymentReconciliationService(db)

    def execute_sweep(
        self,
        payment_expiry_limit: int = 100,
        reconciliation_audit_limit: int = 50,
        auto_repair: bool = True,
        commit_on_success: bool = True,
    ) -> OperationalSweepResult:
        job_id = f"sweep_{uuid.uuid4().hex[:12]}"
        start_time = datetime.now(timezone.utc)
        start_clock = time.perf_counter()

        expired_payments_count = 0
        expired_bookings_count = 0
        expired_offers_count = 0
        auto_repaired_count = 0
        manual_review_count = 0
        discrepancies_audited_count = 0

        try:
            # 1a. Sweep stale pending payments
            expired_payments = self.payment_service.expire_stale_pending_payments(
                max_age_minutes=settings.payment_pending_timeout_minutes,
                limit=payment_expiry_limit,
            )
            expired_payments_count = len(expired_payments)

            # 1b. Sweep stale pending bookings without payments
            from app.services.booking_service import BookingService
            booking_svc = BookingService(self.db)
            expired_bookings = booking_svc.expire_stale_pending_bookings(
                max_age_minutes=settings.payment_pending_timeout_minutes,
                limit=payment_expiry_limit,
            )
            expired_bookings_count = len(expired_bookings)

            # 1c. Sweep stale pending dispatch offers
            from app.services.dispatch_service import DispatchService
            dispatch_svc = DispatchService(self.db)
            expired_offers_count = dispatch_svc.expire_stale_offers()

            if commit_on_success:
                self.db.commit()
            else:
                self.db.flush()

            # 2. Audit discrepancies with payment gateway
            discrepancies = self.reconciliation_service.audit_discrepancies(
                limit=reconciliation_audit_limit
            )
            discrepancies_audited_count = len(discrepancies)

            # 3. Process actionable discrepancies
            for item in discrepancies:
                action = item.get("requires_action")
                payment_id = item.get("payment_id")

                try:
                    if action == "AUTO_REPAIR_CONFIRM" and auto_repair and payment_id:
                        res = self.reconciliation_service.reconcile_payment(
                            payment_id=uuid.UUID(payment_id),
                            auto_repair=True,
                        )
                        if res.get("reconciled") and res.get("action_taken") == "AUTO_CONFIRMED":
                            auto_repaired_count += 1
                            if commit_on_success:
                                self.db.commit()
                            else:
                                self.db.flush()
                    elif action in ("MANUAL_REVIEW_REQUIRED", "RETRY_LOOKUP"):
                        manual_review_count += 1
                except Exception as item_err:
                    logger.warning(
                        "Operational sweep item processing failed for payment_id %s: %s",
                        payment_id,
                        str(item_err),
                    )
                    manual_review_count += 1
                    if commit_on_success:
                        self.db.rollback()

            status = "SUCCESS"
        except Exception as exc:
            if commit_on_success:
                self.db.rollback()
            else:
                self.db.flush()

            logger.error(
                "Operational sweep encountered unhandled exception: %s",
                str(exc),
                extra={"job_id": job_id}
            )
            status = "ERROR"

        end_time = datetime.now(timezone.utc)
        duration_ms = (time.perf_counter() - start_clock) * 1000.0

        result = OperationalSweepResult(
            job_id=job_id,
            start_time=start_time,
            end_time=end_time,
            duration_ms=duration_ms,
            expired_payments_count=expired_payments_count,
            expired_bookings_count=expired_bookings_count,
            expired_offers_count=expired_offers_count,
            discrepancies_audited_count=discrepancies_audited_count,
            auto_repaired_count=auto_repaired_count,
            manual_review_count=manual_review_count,
            status=status,
        )

        # Structured JSON log output without credentials or tokens
        log_payload = result.to_dict()
        logger.info("OPERATIONAL_SWEEP_COMPLETED: %s", json.dumps(log_payload))

        return result
