import logging
import uuid
from typing import Any
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    BankingDisbursementError,
    DuplicateSettlementPayoutError,
    FinancialException,
    IdempotencyConflictError,
    IdempotencyInProgressError,
    ImmutableLedgerError,
    InvalidPayoutRunStateError,
    InvalidRefundAllocationError,
    InvalidSettlementStateError,
    PaymentAlreadyProcessedError,
    PaymentGatewayError,
    PaymentValidationError,
    RefundAllocationMismatchError,
    RefundError,
    RefundExceedsPaymentError,
    SettlementAllocationError,
    UnbalancedTransactionError,
)

logger = logging.getLogger("gocars.api")


def get_request_id(request: Request) -> str:
    """Retrieve or generate correlation request ID."""
    req_id = getattr(request.state, "request_id", None)
    if not req_id:
        req_id = request.headers.get("X-Request-ID", f"req_{uuid.uuid4().hex[:8]}")
        request.state.request_id = req_id
    return req_id


def build_error_response(
    status_code: int,
    error_code: str,
    message: str,
    request: Request,
    details: Any = None,
    extra_headers: dict[str, str] | None = None,
) -> JSONResponse:
    req_id = get_request_id(request)
    headers = {"X-Request-ID": req_id}
    if extra_headers:
        headers.update(extra_headers)
    return JSONResponse(
        status_code=status_code,
        content={
            "success": False,
            "error_code": error_code,
            "message": message,
            "details": details,
            "request_id": req_id
        },
        headers=headers
    )


def register_error_handlers(app: FastAPI) -> None:
    """Register all centralized exception handlers on the FastAPI application."""

    # 1. Domain Validation & Payment Errors (400 Bad Request)
    @app.exception_handler(PaymentValidationError)
    async def payment_validation_handler(request: Request, exc: PaymentValidationError):
        logger.warning("[%s] Payment validation failed: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_400_BAD_REQUEST, "PAYMENT_VALIDATION_ERROR", str(exc), request)

    @app.exception_handler(PaymentAlreadyProcessedError)
    async def payment_already_processed_handler(request: Request, exc: PaymentAlreadyProcessedError):
        logger.warning("[%s] Payment already processed: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_400_BAD_REQUEST, "PAYMENT_ALREADY_PROCESSED", str(exc), request)

    @app.exception_handler(InvalidRefundAllocationError)
    async def invalid_refund_allocation_handler(request: Request, exc: InvalidRefundAllocationError):
        logger.warning("[%s] Invalid refund allocation: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_400_BAD_REQUEST, "INVALID_REFUND_ALLOCATION", str(exc), request)

    @app.exception_handler(RefundAllocationMismatchError)
    async def refund_mismatch_handler(request: Request, exc: RefundAllocationMismatchError):
        logger.warning("[%s] Refund allocation mismatch: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_400_BAD_REQUEST, "REFUND_ALLOCATION_MISMATCH", str(exc), request)

    @app.exception_handler(RefundError)
    async def refund_error_handler(request: Request, exc: RefundError):
        logger.warning("[%s] Refund error: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_400_BAD_REQUEST, "REFUND_ERROR", str(exc), request)

    # 2. Unprocessable Entity Errors (422)
    @app.exception_handler(RefundExceedsPaymentError)
    async def refund_exceeds_handler(request: Request, exc: RefundExceedsPaymentError):
        logger.warning("[%s] Refund exceeds payment: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "REFUND_EXCEEDS_PAYMENT", str(exc), request)

    @app.exception_handler(SettlementAllocationError)
    async def settlement_allocation_handler(request: Request, exc: SettlementAllocationError):
        logger.warning("[%s] Settlement allocation error: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "SETTLEMENT_ALLOCATION_ERROR", str(exc), request)

    @app.exception_handler(InvalidSettlementStateError)
    async def settlement_state_handler(request: Request, exc: InvalidSettlementStateError):
        logger.warning("[%s] Invalid settlement state: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_SETTLEMENT_STATE", str(exc), request)

    @app.exception_handler(InvalidPayoutRunStateError)
    async def payout_run_state_handler(request: Request, exc: InvalidPayoutRunStateError):
        logger.warning("[%s] Invalid payout run state: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_PAYOUT_RUN_STATE", str(exc), request)

    @app.exception_handler(DuplicateSettlementPayoutError)
    async def duplicate_settlement_payout_handler(request: Request, exc: DuplicateSettlementPayoutError):
        logger.warning("[%s] Duplicate settlement in payout run: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_409_CONFLICT, "DUPLICATE_SETTLEMENT_PAYOUT", str(exc), request)

    @app.exception_handler(BankingDisbursementError)
    async def banking_disbursement_handler(request: Request, exc: BankingDisbursementError):
        logger.error("[%s] Banking disbursement error: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_502_BAD_GATEWAY, "BANKING_DISBURSEMENT_ERROR", str(exc), request)

    # 3. Idempotency Conflicts (409 Conflict)
    @app.exception_handler(IdempotencyConflictError)
    async def idempotency_conflict_handler(request: Request, exc: IdempotencyConflictError):
        logger.warning("[%s] Idempotency conflict: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_409_CONFLICT, "IDEMPOTENCY_CONFLICT", str(exc), request)

    @app.exception_handler(IdempotencyInProgressError)
    async def idempotency_in_progress_handler(request: Request, exc: IdempotencyInProgressError):
        logger.warning("[%s] Idempotency in progress: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_409_CONFLICT, "IDEMPOTENCY_IN_PROGRESS", str(exc), request)

    # 4. Gateway Errors (502 Bad Gateway)
    @app.exception_handler(PaymentGatewayError)
    async def payment_gateway_handler(request: Request, exc: PaymentGatewayError):
        # Do not log raw gateway responses if they contain sensitive tokens
        logger.error("[%s] Gateway error encountered: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_502_BAD_GATEWAY, "PAYMENT_GATEWAY_ERROR", "Payment gateway operation failed.", request)

    # 5. Ledger Internal Invariant Violations (500 Internal Server Error)
    @app.exception_handler(UnbalancedTransactionError)
    async def unbalanced_tx_handler(request: Request, exc: UnbalancedTransactionError):
        logger.critical("[%s] Ledger invariant violation: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, "LEDGER_INVARIANT_VIOLATION", "Internal accounting invariant violation.", request)

    @app.exception_handler(ImmutableLedgerError)
    async def immutable_ledger_handler(request: Request, exc: ImmutableLedgerError):
        logger.critical("[%s] Attempted ledger modification: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, "IMMUTABLE_LEDGER_ERROR", "Action prohibited by ledger immutability policy.", request)

    # 6. Generic Financial Exception catch-all
    @app.exception_handler(FinancialException)
    async def financial_exception_handler(request: Request, exc: FinancialException):
        logger.warning("[%s] Financial domain error: %s", get_request_id(request), exc)
        return build_error_response(status.HTTP_400_BAD_REQUEST, "FINANCIAL_DOMAIN_ERROR", str(exc), request)

    # 7. Standard HTTP / Auth Exceptions
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        code = "HTTP_ERROR"
        if exc.status_code == 401:
            code = "UNAUTHORIZED"
        elif exc.status_code == 403:
            code = "FORBIDDEN"
        elif exc.status_code == 404:
            code = "NOT_FOUND"
        elif exc.status_code == 429:
            code = "RATE_LIMIT_EXCEEDED"
        logger.info("[%s] HTTP %d: %s", get_request_id(request), exc.status_code, exc.detail)
        return build_error_response(
            exc.status_code,
            code,
            str(exc.detail),
            request,
            extra_headers=dict(exc.headers) if exc.headers else None,
        )

    # 8. Schema Validation Errors (422)
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        req_id = get_request_id(request)
        logger.info("[%s] Request validation failed: %s", req_id, exc.errors())
        # Format errors into clean field path and message
        sanitized_errors = [
            {"loc": list(err["loc"]), "msg": err["msg"], "type": err["type"]}
            for err in exc.errors()
        ]
        return build_error_response(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "VALIDATION_ERROR",
            "Request validation failed.",
            request,
            details=sanitized_errors
        )

    @app.exception_handler(ValidationError)
    async def pydantic_validation_handler(request: Request, exc: ValidationError):
        req_id = get_request_id(request)
        logger.info("[%s] Pydantic validation failed: %s", req_id, exc.errors())
        sanitized_errors = [
            {"loc": list(err["loc"]), "msg": err["msg"], "type": err["type"]}
            for err in exc.errors()
        ]
        return build_error_response(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "VALIDATION_ERROR",
            "Request validation failed.",
            request,
            details=sanitized_errors
        )

    # 9. Database Integrity Failures (409 Conflict)
    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, exc: IntegrityError):
        # Server-side logs full diagnostic SQL details safely
        logger.error("[%s] Database integrity constraint violation: %s", get_request_id(request), exc)
        # Client receives sanitized message with ZERO database internals or SQL fragments
        return build_error_response(
            status.HTTP_409_CONFLICT,
            "DATA_INTEGRITY_CONFLICT",
            "A resource constraint prevented completion of this action.",
            request
        )

    # 10. Unexpected Server Exceptions (500)
    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception):
        logger.exception("[%s] Unexpected server exception: %s", get_request_id(request), exc)
        return build_error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_SERVER_ERROR",
            "An unexpected server error occurred.",
            request
        )
