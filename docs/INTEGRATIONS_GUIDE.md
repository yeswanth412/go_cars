# GoCars — Production Integration Readiness Guide

All external provider integrations are isolated behind clean adapter interfaces and remain strictly in **`MOCK`** mode for local development and testing. No live payments, bank transfers, emails, or SMS messages are sent in default local mode.

---

## 1. Payment Gateway (Razorpay)

- **Codebase Location:** `backend/app/gateways/base.py`, `backend/app/gateways/mock.py`, `backend/app/gateways/razorpay.py`, `backend/app/gateways/factory.py`
- **Webhook Route:** `POST /api/v1/webhooks/razorpay`
- **Mock Mode (Default):** `PAYMENT_GATEWAY_PROVIDER=MOCK` uses deterministic `MockPaymentGateway` with zero external calls. Blocked at runtime when `ENVIRONMENT=production`.
- **Required Production Credentials:**
  - `PAYMENT_GATEWAY_PROVIDER=RAZORPAY`
  - `RAZORPAY_KEY_ID` (live key, non-placeholder)
  - `RAZORPAY_KEY_SECRET`
  - `RAZORPAY_WEBHOOK_SECRET`
- **Signature Verification & Replay Safety:**
  - Checkout verification validates HMAC-SHA256 of `"{order_id}|{payment_id}"` using `RAZORPAY_KEY_SECRET`.
  - Webhook verification validates `X-Razorpay-Signature` over raw request bytes using `RAZORPAY_WEBHOOK_SECRET` and constant-time comparison.
  - Replay protection is enforced via `payment_webhook_events` uniqueness + idempotency keys + `SELECT ... FOR UPDATE` row locks.
- **Retries & Reconciliation:** `OperationalSweepService` (`backend/app/services/operational_runner.py`) expires stale pending payments and audits/auto-repairs payment-vs-booking discrepancies with record-level isolation.
- **Activation Steps:** Configure live Razorpay keys in secret manager -> register HTTPS webhook URL `https://<api-domain>/api/v1/webhooks/razorpay` for `payment.captured`, `payment.failed`, `refund.processed` -> set `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` -> verify `/ready` reports `providers.payment = "RAZORPAY"`.

---

## 2. Banking & Partner Payout Disbursements

- **Codebase Location:** `backend/app/gateways/payout_base.py`, `backend/app/gateways/mock_banking.py`, `backend/app/services/payout_service.py`
- **Mock Mode (Default):** `BANKING_PROVIDER_MODE=MOCK` uses `MockBankingAdapter` to generate deterministic UTRs (`BANK_REF_*`), simulate `SUCCESS`/`PENDING`/`FAILED` outcomes, generate batch files, and verify HMAC webhook payloads.
- **Required Production Credentials:**
  - `BANKING_PROVIDER_MODE=RAZORPAYX` or `BANK_API`
  - `BANKING_API_KEY`, `BANKING_API_SECRET`, `BANKING_WEBHOOK_SECRET`
- **Idempotency & Retries:**
  - Each `PayoutRun` and `PayoutRunItem` carries deterministic idempotency keys preventing duplicate settlement inclusion (`DuplicateSettlementPayoutError`).
  - Failed transfer items stay isolated inside the payout batch and can be retried safely without re-disbursing already succeeded items or duplicating GL journal lines.
- **Activation Steps:** Implement concrete `BaseBankingAdapter` subclass for target bank/RazorpayX API -> store beneficiary IFSC/account validation keys in secret manager -> configure disbursement status webhook with HMAC verification -> switch `BANKING_PROVIDER_MODE` -> verify balanced GL posting on staging sandbox before production cutover.

---

## 3. Email Delivery Adapter

- **Codebase Location:** `backend/app/gateways/notification_adapters.py` (`EmailProviderAdapter`, `MockEmailAdapter`, `LiveEmailAdapterGuard`), `backend/app/services/notification_service.py`
- **Mock Mode (Default):** `NOTIFICATION_PROVIDER_MODE=MOCK`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=false`. Every dispatched notification is persisted in PostgreSQL (`notifications` table) with provider status `SENT`/`FAILED`.
- **Fail-Closed Guard:** If `NOTIFICATION_PROVIDER_MODE != MOCK` while `NOTIFICATION_LIVE_DELIVERY_ENABLED=false`, `LiveEmailAdapterGuard` refuses external transmission and records an actionable failure message.
- **Required Production Credentials:** `NOTIFICATION_PROVIDER_MODE=SMTP` or `SES`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=true`, `NOTIFICATION_SENDER_EMAIL`, `NOTIFICATION_SMTP_HOST` (plus SMTP/SES auth secrets in vault).
- **Idempotency & Retries:** Enforced via unique `idempotency_key` on `notifications` and admin retry endpoint `POST /api/v1/notifications/admin/{notification_id}/retry`.

---

## 4. SMS Delivery Adapter

- **Codebase Location:** `backend/app/gateways/notification_adapters.py` (`SMSProviderAdapter`, `MockSMSAdapter`, `LiveSMSAdapterGuard`)
- **Mock Mode (Default):** `NOTIFICATION_PROVIDER_MODE=MOCK`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=false`.
- **Required Production Credentials:** `NOTIFICATION_PROVIDER_MODE=TWILIO` or `LIVE`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=true`, `NOTIFICATION_SENDER_SMS_ID`, `NOTIFICATION_SMS_API_KEY` (and DLT template IDs for Indian SMS compliance).
- **Retries:** Failed SMS rows remain visible in `GET /api/v1/notifications/admin/failed` with `retry_count` and `last_error`, and support safe manual/scheduled retry.

---

## 5. Document & Vehicle Media Object Storage

- **Codebase Location:** `backend/app/services/document_storage_service.py`, `backend/app/services/car_image_service.py`
- **Local Mode (Default):** `DOCUMENT_STORAGE_PROVIDER=LOCAL` stores private KYC/vehicle compliance documents in `backend/storage/documents/` and public vehicle photos in `backend/storage/cars/` outside any web root, with UUID filenames, 5 MB cap, magic-byte validation (`PDF`, `PNG`, `JPEG`, `WebP`), path-traversal rejection, and owner/admin tenant isolation.
- **Production Cloud Storage Path:**
  - Set `DOCUMENT_STORAGE_PROVIDER=S3` or `GCS` and `DOCUMENT_STORAGE_BUCKET=<private-bucket-name>`.
  - Attach IAM role/workload identity (avoid static access keys where possible), enable bucket encryption (SSE-KMS/CMEK) and versioning, keep KYC documents in a strictly private bucket served via short-lived authenticated streaming or signed URLs, and front public car images with CDN caching.
