"""Domain exceptions for the GoCars Financial Services Layer."""


class FinancialException(Exception):
    """Base exception for all financial domain errors."""
    pass


# -----------------------------------------------------------------------------
# Ledger Exceptions
# -----------------------------------------------------------------------------
class LedgerError(FinancialException):
    """Base exception for ledger-specific errors."""
    pass


class UnbalancedTransactionError(LedgerError):
    """Raised when debit and credit totals in a transaction do not match."""
    pass


class EmptyTransactionError(LedgerError):
    """Raised when attempting to post a transaction with fewer than two lines."""
    pass


class InvalidAccountCodeError(LedgerError):
    """Raised when referencing an account code not in the Chart of Accounts."""
    pass


class InactiveAccountError(LedgerError):
    """Raised when attempting to post against an inactive account."""
    pass


class PolarityViolationError(LedgerError):
    """Raised when a line has both debit and credit > 0, or both == 0."""
    pass


class InvalidAmountError(LedgerError):
    """Raised when a monetary amount is zero, negative, or invalid."""
    pass


class CurrencyMismatchError(LedgerError):
    """Raised when transaction and line currencies do not match."""
    pass


class ImmutableLedgerError(LedgerError):
    """Raised when attempting to modify or delete a posted transaction or line."""
    pass


# -----------------------------------------------------------------------------
# Idempotency Exceptions
# -----------------------------------------------------------------------------
class IdempotencyError(FinancialException):
    """Base exception for idempotency errors."""
    pass


class IdempotencyInProgressError(IdempotencyError):
    """Raised when a concurrent request with the same idempotency key is executing."""
    pass


class IdempotencyConflictError(IdempotencyError):
    """Raised when an idempotency key is reused with differing request payload/parameters."""
    pass


# -----------------------------------------------------------------------------
# Payment Exceptions
# -----------------------------------------------------------------------------
class PaymentError(FinancialException):
    """Base exception for payment processing errors."""
    pass


class PaymentValidationError(PaymentError):
    """Raised when payment parameters or booking state validation fails."""
    pass


class PaymentGatewayError(PaymentError):
    """Raised when an external or mock payment gateway fails."""
    pass


class PaymentAlreadyProcessedError(PaymentError):
    """Raised when a payment has already reached a terminal state."""
    pass


# -----------------------------------------------------------------------------
# Refund Exceptions
# -----------------------------------------------------------------------------
class RefundError(FinancialException):
    """Base exception for refund processing errors."""
    pass


class RefundExceedsPaymentError(RefundError):
    """Raised when requested refund exceeds refundable amount on the target payment/booking."""
    pass


class RefundAllocationMismatchError(RefundError):
    """Raised when the sum of refund allocations does not equal the refund amount."""
    pass


class InvalidRefundAllocationError(RefundError):
    """Raised when an allocation references an invalid or non-refundable payment."""
    pass


# -----------------------------------------------------------------------------
# Settlement Exceptions
# -----------------------------------------------------------------------------
class SettlementError(FinancialException):
    """Base exception for settlement processing errors."""
    pass


class SettlementAllocationError(SettlementError):
    """Raised when settlement allocation violates headroom or direction-neutral bounds."""
    pass


class InvalidSettlementStateError(SettlementError):
    """Raised when an action is invalid for the settlement current status."""
    pass


# -----------------------------------------------------------------------------
# Webhook Exceptions
# -----------------------------------------------------------------------------
class WebhookError(FinancialException):
    """Base exception for webhook handling errors."""
    pass


class DuplicateWebhookError(WebhookError):
    """Raised when a webhook event has already been processed."""
    pass


# -----------------------------------------------------------------------------
# Payout & Disbursement Exceptions
# -----------------------------------------------------------------------------
class PayoutError(FinancialException):
    """Base exception for payout batch and banking disbursement errors."""
    pass


class InvalidPayoutRunStateError(PayoutError):
    """Raised when an operation is invalid for the payout run current lifecycle state."""
    pass


class DuplicateSettlementPayoutError(PayoutError):
    """Raised when attempting to add a settlement that is already active/settled in a payout run."""
    pass


class BankingDisbursementError(PayoutError):
    """Raised when banking disbursement adapter encounters an unrecoverable failure."""
    pass

