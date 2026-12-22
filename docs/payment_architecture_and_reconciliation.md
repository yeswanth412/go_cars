# GoCars Payment Architecture & Provider Integration Guide

## 1. Overview & Architecture

GoCars decouples commercial operations and double-entry accounting from external payment processing via the `PaymentGatewayAdapter` interface. In Milestone 7B, the gateway abstraction is extended to support provider-backed sandbox processing with **Razorpay** (selected for an India-first launch supporting INR and paise precision) alongside the deterministic `MockPaymentGateway` used in automated tests.

### Architectural Invariants:
1. **Server-Authoritative Amounts**: The frontend client never chooses or supplies the payable amount. Authoritative amounts are derived strictly server-side from booking states (`customer_obligation_amount`, `amount_paid`, and `payment_stage`).
2. **Double-Entry General Ledger (GL)**: Every successful payment posts balanced debits and credits atomically within the database transaction (`DR ASSET_CASH_GATEWAY`, `CR LIABILITY_CUSTOMER_HOLD` or `CR LIABILITY_SECURITY_DEPOSIT`).
3. **Idempotency & Replay Protection**:
   - `initiate_online_payment`: Identical requests return cached payment intents; conflicting parameters with the same idempotency key are rejected with `409 Conflict`.
   - `confirm_online_payment`: Repeated confirmation calls for an already successful payment return the payment record idempotently without posting duplicate GL ledger lines.
4. **Cryptographic Authentication**:
   - Checkout confirmations verify HMAC-SHA256 signatures (`order_id|payment_id`).
   - Webhooks verify HMAC-SHA256 signatures computed directly against raw request body bytes.
5. **Zero Live Money**: All integrations operate in test/sandbox mode with mock credentials.

---

## 2. Payment Lifecycle State Diagram

```
                 [Booking Created / Awaiting Payment]
                                   │
                                   ▼
             POST /api/v1/payments/initiate (idempotent)
                                   │
                    ┌──────────────┴──────────────┐
                    │ Derive Server Amount        │
                    │ Create Provider Order       │
                    │ Persist PENDING Payment     │
                    └──────────────┬──────────────┘
                                   │
                                   ▼
                       [Payment Intent: PENDING]
                                   │
        ┌──────────────────────────┼──────────────────────────┐
        │                          │                          │
        ▼                          ▼                          ▼
Client Checkout /          Pending Timeout            Gateway Failure /
Verification              (15m default window)         Signature Mismatch
        │                          │                          │
POST /api/v1/payments/confirm      ▼                          ▼
or Webhook payment.captured   [CANCELLED]                  [FAILED]
        │
┌───────┴────────────────────────┐
│ 1. Cryptographic Sig Check     │
│ 2. Amount & Currency Match     │
│ 3. Row Lock Payment & Booking  │
│ 4. Transition to SUCCESSFUL    │
│ 5. Atomic Double-Entry GL Post │
└───────┬────────────────────────┘
        │
        ▼
   [SUCCESSFUL] (Terminal & Immutable)
```

---

## 3. Adapter Interface & Provider Contract

Defined in [base.py](file:///Users/yeswanth/gocars/backend/app/gateways/base.py):

```python
class PaymentGatewayAdapter(ABC):
    def create_order(amount: Decimal, currency: str, idempotency_key: str, metadata: dict | None = None) -> GatewayOrderResult: ...
    def verify_payment(gateway_payment_id: str, gateway_order_id: str | None = None, expected_amount: Decimal | None = None, signature: str | None = None) -> GatewayPaymentResult: ...
    def verify_webhook_signature(payload_bytes: bytes, signature: str, secret: str | None = None) -> bool: ...
    def fetch_payment_status(gateway_payment_id: str) -> GatewayPaymentResult: ...
    def process_refund(gateway_payment_id: str, amount: Decimal, currency: str, idempotency_key: str, reason: str | None = None) -> GatewayRefundResult: ...
```

### Implementations:
- **`MockPaymentGateway`** ([mock.py](file:///Users/yeswanth/gocars/backend/app/gateways/mock.py)): In-memory deterministic simulator for unit, integration, and staging test suites.
- **`RazorpayGatewayAdapter`** ([razorpay.py](file:///Users/yeswanth/gocars/backend/app/gateways/razorpay.py)): India-first adapter supporting INR paise conversion (`int(amount * 100)`), HMAC-SHA256 signature verification, and sandbox fallback.
- **`get_gateway_adapter(provider)`** ([factory.py](file:///Users/yeswanth/gocars/backend/app/gateways/factory.py)): Resolves configured adapter based on `settings.payment_gateway_provider`.

---

## 4. Configuration & Secret Management

Environment variables defined in `.env.example`:

| Variable | Description | Default | Allowed Values |
|---|---|---|---|
| `PAYMENT_GATEWAY_PROVIDER` | Active gateway adapter | `MOCK` | `MOCK`, `RAZORPAY` |
| `RAZORPAY_KEY_ID` | Razorpay public key ID | `None` | e.g. `rzp_test_...` |
| `RAZORPAY_KEY_SECRET` | Razorpay private secret (Server only) | `None` | Secret string |
| `RAZORPAY_WEBHOOK_SECRET` | Webhook verification secret | `None` | Secret string |

> [!CAUTION]
> Never put `RAZORPAY_KEY_SECRET` or `RAZORPAY_WEBHOOK_SECRET` in frontend code, client bundles, git repositories, or application logs. In production mode, Pydantic settings validator rejects startup if placeholder or empty credentials are used with `RAZORPAY`.

---

## 5. Webhook Security & Local Testing

Endpoint: `POST /api/v1/webhooks/razorpay`

### Verification Protocol:
1. Validates presence of `X-Razorpay-Signature` HTTP header.
2. Reads raw request bytes using `await request.body()`.
3. Computes expected HMAC-SHA256:
   ```python
   hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
   ```
4. Verifies using constant-time comparison `hmac.compare_digest`.
5. Idempotent deduplication using `WebhookService`:
   - Checks `processed_webhook_events` by `(gateway, event_id)`.
   - Executes domain handler inside database savepoint (`db.begin_nested()`).
   - If domain handler raises an exception, the savepoint rolls back and the event remains retryable by the gateway.

### Local Webhook Testing via CLI:
```bash
# Generate sample payload and signature
PAYLOAD='{"id":"evt_test_01","event":"payment.captured","payload":{"payment":{"entity":{"id":"pay_123","order_id":"order_456","amount":500000,"status":"captured"}}}}'
SECRET="rzp_test_webhook_secret"
SIG=$(echo -n "$PAYLOAD" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')

curl -X POST http://localhost:8000/api/v1/webhooks/razorpay \
  -H "Content-Type: application/json" \
  -H "X-Razorpay-Signature: $SIG" \
  -d "$PAYLOAD"
```

---

## 6. Financial Reconciliation & Operational Recovery

Service: `PaymentReconciliationService` ([payment_reconciliation_service.py](file:///Users/yeswanth/gocars/backend/app/services/payment_reconciliation_service.py))

### Discrepancy Types Identified:
1. **`PENDING_BUT_GATEWAY_CAPTURED`**: Gateway reports captured payment, but internal record is PENDING.
   - **Resolution**: `reconcile_payment(payment_id, auto_repair=True)` executes safe server-side confirmation and GL journal entry posting.
2. **`AMOUNT_MISMATCH`**: Gateway captured amount != GoCars internal payment amount.
   - **Resolution**: Flags for `MANUAL_REVIEW_REQUIRED`. Auto-repair is strictly prohibited to prevent fraudulent ledger adjustment.
3. **`CURRENCY_MISMATCH`**: Gateway currency != internal currency.
   - **Resolution**: Flags for `MANUAL_REVIEW_REQUIRED`.
4. **`SUCCESSFUL_BUT_GATEWAY_FAILED_OR_MISSING`**: Internal status is SUCCESSFUL but gateway reports failure.
   - **Resolution**: Flags for `MANUAL_REVIEW_REQUIRED` for administrative audit.

### Admin Endpoints (Require `ADMIN` role):
- `GET /api/v1/payments/reconciliation?limit=50`: Returns list of audited discrepancies.
- `POST /api/v1/payments/reconcile/{payment_id}?auto_repair=true`: Audits and repairs individual payment.

---

## 7. Pre-Production Checklist

Before enabling live payments:
- [ ] Complete KYC verification and merchant account onboarding with Razorpay.
- [ ] Configure production API keys (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`) in secure secret manager.
- [ ] Configure live webhook URL and copy webhook secret into `RAZORPAY_WEBHOOK_SECRET`.
- [ ] Set `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` and `ENVIRONMENT=production`.
- [ ] Verify SSL/TLS certificates on all public API endpoints.
- [ ] Conduct end-to-end sandbox rehearsal with Razorpay test card credentials.
