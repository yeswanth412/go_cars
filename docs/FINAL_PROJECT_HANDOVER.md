# GoCars — Final Project Handover & Stabilization Guide

**Document Date:** 2026-12-10  
**Release State:** Local Business Workflows Verified (`MOCK` / `LOCAL` providers active)  
**Repository:** `/Users/yeswanth/gocars`  
**Git Branch / Base Commit:** `master` @ `cfcd02141bf875c4d85b312ad257508af9e2b160` (uncommitted local workspace work preserved; no push performed)  
**Active Alembic Head:** `f6a7b8c9d0e1` (`task10_1_car_image_review_status`)

---

## A. Project Overview

**GoCars** is a complete car rental and chauffeur-booking platform implemented as a FastAPI + React modular monolith backed by PostgreSQL. It supports four distinct operational roles (**Customer**, **Car Owner**, **Driver**, **Administrator**) and three mobility booking models (**`SELF_DRIVE`**, **`DRIVER_ONLY`**, and **`WITH_DRIVER`**) under a single unified domain model.

Key platform guarantees:
- **Platform-Controlled Pricing:** Commercial rates, taxes, platform fees, and security deposits are calculated authoritatively on the server via `PricingService` and `pricing_configurations`; vehicle owners cannot independently set platform rental prices.
- **Double-Entry Financial Integrity:** Payments, cancellations, refunds, settlements, and partner payout runs record atomic, immutable, balanced General Ledger entries (`∑ Debits = ∑ Credits`) across a 10-account Chart of Accounts.
- **Concurrency & Idempotency:** Overlapping bookings, payment confirmations, KYC reviews, and payout disbursements are protected by PostgreSQL row-level locking (`SELECT ... FOR UPDATE`), savepoints, and idempotency keys.

---

## B. Architecture

### 1. Backend Modular Monolith (`backend/app/`)
- **Runtime:** Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0, `psycopg`, Alembic, Uvicorn.
- **Layered Request Flow:**
  1. **HTTP Middleware (`app/main.py`):** Correlation `X-Request-ID`, security response headers, production-hardened `CORSMiddleware`, structured JSON request error logging.
  2. **API Routes (`app/api/routes/*`, `app/api/v1/*`):** Thin FastAPI routers validating Pydantic v2 schemas and delegating to domain services.
  3. **Dependencies & RBAC (`app/dependencies/`):** JWT Bearer authentication, active role enforcement (`CUSTOMER`, `OWNER`/`CAR_OWNER`, `DRIVER`, `ADMIN`), sliding-window auth rate limiting (`app/core/rate_limit.py`), and database transaction savepoint management (`get_db_transaction`).
  4. **Domain Services (`app/services/`):** Encapsulate business rules for bookings, pricing, payments, refunds, dispatch, trips/handoff/telemetry, verification/KYC, owner fleet, settlements, payout runs, support tickets, notifications, document storage, and operational sweeps.
  5. **Repositories & Adapters (`app/repositories/`, `app/gateways/`):** SQLAlchemy 2.0 data access and clean provider interfaces for payments (`PaymentGatewayAdapter`), banking disbursements (`BaseBankingAdapter`), notifications (`EmailProviderAdapter`, `SMSProviderAdapter`), and document/media storage.

### 2. Frontend Application (`frontend/src/`)
- **Runtime:** React 19, TypeScript, Vite 8, React Router DOM, Axios, `oxlint`.
- **Architecture:** Centralized `AuthContext` consuming authoritative backend onboarding/role state (`/api/v1/auth/me`), Axios interceptors injecting `Authorization: Bearer <token>` and `X-Request-ID`, role-guarded routes (`AppRoutes.tsx`), and dedicated interfaces for Customer, Owner, Driver, and Admin portals.

### 3. Database Architecture (`PostgreSQL`)
- **Schema:** PostgreSQL application schema managed exclusively by 14 linear Alembic revisions (`5d9e628bc084` → `f6a7b8c9d0e1`).
- **Integrity:** Foreign keys, check constraints, partial unique indexes (e.g., `uq_car_images_primary_per_car`), integer IDs for `users`/`driver_profiles`, and application-generated UUID primary keys for transactional domain entities.

### 4. Authentication, Authorization & Integrations
- Argon2id password hashing (`argon2-cffi`) and HS256 JWT tokens (`pyjwt`) with database-verified role switching (`/api/v1/auth/switch-role`).
- All external integrations (payments, banking disbursements, email, SMS, storage) sit behind adapter boundaries and default to **`MOCK` / `LOCAL`** mode locally.

---

## C. Implemented Functionality

### 1. Customer Workflows
- Registration, password login, Email OTP login, email verification & password reset via `/dev/emails`, profile management, and emergency contacts.
- Public vehicle catalog discovery with price (`max_daily_rate`) and specification filtering, Three.js hero entrance, and isolated vehicle photo galleries.
- Verified chauffeur discovery for `DRIVER_ONLY` bookings.
- Authoritative quotes (hourly/daily/weekly tiers, included km, extra-km rate, add-ons, tax, deposit) and booking creation for `SELF_DRIVE`, `DRIVER_ONLY`, and `WITH_DRIVER` (`FULL_100` and `ADVANCE_20` payment options).
- Demo Gateway checkout supporting `SUCCESS`, `FAILED`, `CANCELLED`, and `PENDING` outcomes, safe retry to single confirmation, and receipt history.
- Tiered cancellation policy preview, booking cancellation, **Process Demo Refund**, persisted refund receipts (`GET /api/v1/refunds/booking/{booking_id}`), and ledger fee recognition.
- PostgreSQL-backed customer driving license/identity KYC submission and status tracking (`customer_verifications`).
- Active trip tracking, trip ratings/reviews, customer support tickets & message threads, and persistent notification inbox.

### 2. Car Owner Workflows
- Owner business profile onboarding and verification submission.
- Vehicle registration, specification editing, up to 10 vehicle photographs with primary cover selection, and compliance document uploads (RC, insurance, PUC, permit).
- Vehicle availability toggles and maintenance/unavailability block scheduling.
- Owner booking oversight, aggregated earnings, settlement visibility, and payout item history.

### 3. Driver Workflows
- Driver profile and license onboarding with admin verification gate.
- Availability toggling, dispatch queue inspection, ride claiming/acceptance/decline.
- Pre-trip vehicle handoff inspection, trip start, in-trip odometer/GPS telemetry pings, post-trip return inspection, damage/extra-charge reporting, and trip completion.
- Offline cash collection recording and driver earnings/settlement/payout ledger views.

### 4. Administrator Workflows
- Verification review queues with self-approval blocking for Customer KYC, Owners, Vehicles, Vehicle Documents, and Drivers.
- Platform-wide booking oversight, dispatch controls, and customer support ticket triage/replies.
- Operational sweeper execution (stale pending payment expiry and payment-vs-booking discrepancy reconciliation).
- Settlement calculation, Payout Run batch creation, simulated banking disbursement, UTR reconciliation, and failed payout item retry.
- Failed notification visibility (`GET /api/v1/notifications/admin/failed`) and safe idempotent retry (`POST /api/v1/notifications/admin/{id}/retry`).

---

## D. Database

- **Technology:** PostgreSQL 15+ (Supabase-compatible PostgreSQL; Docker Compose uses `postgres:17-alpine`).
- **Active Alembic Head:** `f6a7b8c9d0e1` (`task10_1_car_image_review_status`) — single linear chain of 14 revisions from `5d9e628bc084`.
- **Preserved Local Databases:**
  - `gocars` (local development DB) — verified at `f6a7b8c9d0e1 (head)`.
  - `gocars_restore_test_20261110` (isolated local test DB) — verified at `f6a7b8c9d0e1 (head)`.

### Migration Commands
```bash
.venv/bin/alembic -c backend/alembic.ini heads
.venv/bin/alembic -c backend/alembic.ini history
.venv/bin/alembic -c backend/alembic.ini current
.venv/bin/alembic -c backend/alembic.ini upgrade head
```

### Legacy KYC JSON-to-PostgreSQL Local Importer (Optional / Idempotent)
```bash
PYTHONPATH=backend .venv/bin/python scripts/migration/import_kyc_json_to_db.py --dry-run
PYTHONPATH=backend .venv/bin/python scripts/migration/import_kyc_json_to_db.py
```

### Backup & Restore Commands
```bash
# Backup (custom format)
mkdir -p backups
pg_dump --format=custom --no-owner --no-privileges \
  --file="backups/gocars_$(date +%Y%m%d_%H%M%S).dump" "$DATABASE_URL"

# Restore into a fresh isolated database
createdb gocars_restore_verification
pg_restore --no-owner --no-privileges --exit-on-error \
  --dbname="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_verification" \
  backups/gocars_YYYYMMDD_HHMMSS.dump
```

### Database Safety Requirements
- Never run `pytest` against a production or live development database; always point `DATABASE_URL` to an isolated local test database.
- Never rewrite or delete existing Alembic revision files.
- Never restore a dump directly over an active database without taking and verifying a pre-restore snapshot first.
- Keep Stage 3B remote Supabase cutover/rollback strictly separate and unexecuted until explicit human approval.

---

## E. Local Execution (macOS)

### 1. Backend Environment Setup
```bash
cd /Users/yeswanth/gocars
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
# Configure local DATABASE_URL in backend/.env
.venv/bin/alembic -c backend/alembic.ini upgrade head
```

### 2. Backend Startup
```bash
.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```
- Liveness: `http://127.0.0.1:8000/health`
- Readiness: `http://127.0.0.1:8000/ready`
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

### 3. Frontend Dependency Installation & Startup
```bash
cd /Users/yeswanth/gocars/frontend
npm install
cp .env.example .env
npm run dev -- --host 127.0.0.1 --port 5173
```
- Application UI: `http://127.0.0.1:5173`

### 4. Docker Compose Startup & Shutdown (3-Service Stack)
```bash
cd /Users/yeswanth/gocars
docker compose config --quiet
docker compose up --build -d
docker compose exec backend alembic -c /app/alembic.ini upgrade head
docker compose ps
# Shutdown (preserving PostgreSQL and storage volumes)
docker compose down
```

### 5. Test Execution Commands
```bash
# Full backend pytest suite (isolated local test DB)
DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_test_20261110" \
  PYTHONPATH=backend .venv/bin/pytest backend/tests/

# Frontend unit & contract tests
npm --prefix frontend test

# Frontend lint & production build
npm --prefix frontend run lint
npm --prefix frontend run build

# Live Chrome E2E suites (requires local backend :8000, frontend :5173, headless Chrome CDP :9222)
node frontend/test/e2e_task12_closure.mjs
node frontend/test/e2e_task11_walkthrough.mjs
node frontend/test/e2e_task10_complete.mjs
node frontend/test/e2e_task9_complete_verification.mjs
node frontend/test/e2e_browser_runner.mjs
```

### 6. Local Role Access & Seeding (Without Hardcoded Production Secrets)
- **Customer / Owner / Driver Onboarding:** Register accounts in the UI at `/register`, inspect verification/OTP messages at `http://127.0.0.1:5173/dev/emails`, and use the header role selector if multiple roles are enabled.
- **Admin Access:** For local evaluation, promote a registered local test user to `role='ADMIN'` in local PostgreSQL (`users` table) rather than embedding admin passwords in documentation.
- **Showcase Fleet & Pricing Seeds:** Optionally run `PYTHONPATH=backend .venv/bin/python backend/scripts/seed_demo_cars.py` and `PYTHONPATH=backend .venv/bin/python backend/scripts/seed_pricing_configurations.py` against a clean local dev DB.

---

## E2. Final Demonstration Checklist

Use a live local session (`http://127.0.0.1:5173` + `http://127.0.0.1:8000`) with `MOCK`/`LOCAL` providers:

1. **`SELF_DRIVE` Journey:** Register/log in as verified Customer (approved KYC) → `/cars` → select approved car & future pickup/return window → **Get Instant Pricing Quote** → **Confirm Booking & Proceed** → Demo Checkout **`SUCCESS`** → open `/bookings/:id` → **Start Trip** (enter start odometer & fuel handoff) → **Complete Trip** (enter return odometer, fuel, condition) → verify `COMPLETED` status for Customer and in Owner `/owner/dashboard` Bookings modal.
2. **`DRIVER_ONLY` Journey:** Log in as Customer → `/drivers` → **Hire Chauffeur** → choose pickup/return window → **Get Instant Pricing Quote** → **Confirm Driver Booking** → Demo Checkout **`SUCCESS`** → Admin assigns verified driver on `/admin/bookings` → Driver opens `/driver/trips/:id` (confirms no car handoff required) → **Start Trip Now** → **Transmit Ping** → **Mark Trip Completed** → confirm `COMPLETED` for Customer, Driver, and Admin (`0` Owner rental earnings).
3. **`WITH_DRIVER` Journey:** Log in as Customer → `/cars/:id` → switch mode to **With Driver** → request quote (verifies vehicle tariff + chauffeur charge itemized) → confirm & pay **`SUCCESS`** → Admin assigns verified driver on `/admin/bookings` → Driver opens `/driver/trips/:id` → **Record Handoff Inspection** → **Start Trip Now** → **Transmit Ping** → **Save Return Inspection** → **Mark Trip Completed** → verify consistent `COMPLETED` state across Customer, Owner, Driver, and Admin.
4. **Failed Payment Followed by Successful Retry:** During Demo Checkout (`Confirm Booking`), click **Proceed to Demo Gateway Authorization** → pick **FAILED (Declined)** → **Submit Demo Outcome** (verify `DEMO STATUS: FAILED` and booking stays unconfirmed) → click **Retry with New Demo Attempt** → choose **SUCCESS (Confirm & Pay)** → submit → open `/bookings/:id` and confirm booking is `CONFIRMED` once with both payment attempts listed.
5. **Booking Cancellation & Demo Refund:** Create and pay (`SUCCESS`) a `DRIVER_ONLY` booking starting within `<6h` (triggers cancellation fee tier) → open `/bookings/:id` → **Cancel Reservation** → confirm reason → verify **Cancellation Fee** and **Eligible Refund** banner → click **Process Demo Refund** → verify **`Refunded (Processed via Mock Gateway)`**, persisted **Refund Records (1)** on reload, and matching payment/refund entries on Admin `/admin/operations` (`Payments & Refunds`).
6. **Owner & Driver Earnings:** Log in as Owner → `/owner/earnings` (verifies completed vehicle rentals only; `CANCELLED`, unpaid, and `DRIVER_ONLY` bookings excluded from gross/net totals) and check Payout History; log in as Driver → `/driver/earnings` (verifies `DRIVER_ONLY` + `WITH_DRIVER` chauffeur charges only; zero `SELF_DRIVE` leakage).
7. **Admin Settlement & Payout Reconciliation:** Log in as Admin → `/admin/settlements` → **Inspect & Settle** → **Post Settlement to Ledger** for completed bookings → open `/admin/payouts` → **Create Payout Run** → **Generate Payout Batch** (auto-materializes settled ledger payables into `DRAFT` settlements) → **Approve Batch** → **Process Disbursement** (Mock Banking) → **Reconcile Bank** (`matched_count` confirmed, status `SETTLED`).

---

## F. Verified Testing Results (Exact Collected Counts)

| Verification Suite | Command / Target | Collected | Passed | Failed | Skipped | Details |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Backend Pytest (Isolated DB)** | `pytest backend/tests/` on `gocars_restore_test_20261110` | **903** | **903** | **0** | **0** | Full regression incl. Task 12 ledger/payout/RBAC tests |
| **Repaired Ledger Isolation Tests (Dev DB)** | `test_direct_driver_cash_collection` & `test_17_driver_collection_no_phantom_owner_payable` on `gocars` | **2** | **2** | **0** | **0** | Verified transaction-level ledger deltas against shared dev DB |
| **Frontend Unit & Contract** | `npm --prefix frontend test` | **69** | **69** | **0** | **0** | 13 suites |
| **Frontend Production Build** | `npm --prefix frontend run build` (`tsc -b && vite build`) | — | **0 errors** | **0** | — | Vite 8 production bundle |
| **Frontend Linter** | `npm --prefix frontend run lint` (`oxlint`) | **112 files** | **0 errors** | **0** | — | 57 non-blocking warnings |
| **Chrome Browser E2E Suites** | `e2e_task12_closure`, `e2e_task11_walkthrough`, `e2e_task10_complete`, `e2e_task9_complete_verification`, `e2e_browser_runner` | **43** | **43** | **0** | **0** | `0` console errors, `0` page errors, `0` HTTP 5xx |
| **Alembic Verification** | `alembic heads` & `alembic current` (`gocars` & `gocars_restore_test_20261110`) | **14 revisions** | **14 applied** | **0** | — | Single head `f6a7b8c9d0e1` |

---

## G. Security

- **Authentication:** Argon2id password hashing (`backend/app/core/security.py`), signed HS256 JWT tokens, production fail-fast rejection of empty, fallback, or `< 32`-character `JWT_SECRET_KEY`.
- **Authorization (RBAC):** Explicit role dependencies across every non-public route; public registration cannot assign `ADMIN`; role switching validates strictly against database-derived `allowed_roles`.
- **KYC Protection:** Customer KYC persisted in PostgreSQL `customer_verifications` with `SELECT ... FOR UPDATE` row locking, version tracking, expired license rejection, and blocked admin self-approval/self-rejection.
- **Document Access Controls:** `DocumentStorageService` enforces 5 MB size cap, extension whitelist, binary magic-byte inspection (`PDF`, `PNG`, `JPEG`), UUID filenames outside web root, path-traversal rejection, and strict owner/admin tenant isolation (`403` for unauthorized users).
- **Rate Limiting:** Sliding-window rate limiter (`backend/app/core/rate_limit.py`) protects `POST /api/v1/auth/login` and `POST /api/v1/auth/register` with `429 Too Many Requests` (`RATE_LIMIT_EXCEEDED`) and `Retry-After` headers.
- **Sensitive-Data Masking:** `SensitiveDataMaskingFilter` and `JsonLogFormatter` (`backend/app/core/logging_config.py`) scrub Bearer/JWT tokens, passwords, secrets, API keys, PostgreSQL DSN passwords, bank account numbers, and PAN identifiers from logs.
- **Security Response Headers & CORS:** All API responses include `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and `Cache-Control: no-store` on `/api/v1/auth/*` and `/api/v1/payments/*`. Production rejects empty or wildcard (`*`) `CORS_ORIGINS`.

---

## H. Integrations (Current MOCK/LOCAL Status & Activation Path)

| Integration | Current Local Mode | Production Activation Requirements |
| :--- | :--- | :--- |
| **Razorpay Payments** | `PAYMENT_GATEWAY_PROVIDER=MOCK` (blocked at runtime in `production`) | Set `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` with live `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`; register HTTPS `/api/v1/webhooks/razorpay`. |
| **Banking / Partner Payouts** | `BANKING_PROVIDER_MODE=MOCK` (`MockBankingAdapter`) | Implement concrete `BaseBankingAdapter` for RazorpayX/bank API; set `BANKING_PROVIDER_MODE=RAZORPAYX\|BANK_API` and live `BANKING_API_KEY`, `_SECRET`, `_WEBHOOK_SECRET`. |
| **Email Notifications** | `NOTIFICATION_PROVIDER_MODE=MOCK`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=false` | Implement concrete `EmailProviderAdapter` (SMTP/AWS SES); set `NOTIFICATION_PROVIDER_MODE=SMTP\|SES`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=true`, and mail credentials. |
| **SMS Notifications** | `NOTIFICATION_PROVIDER_MODE=MOCK`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=false` | Implement concrete `SMSProviderAdapter` (Twilio/MSG91 + DLT templates); set `NOTIFICATION_PROVIDER_MODE=TWILIO\|LIVE`, `NOTIFICATION_LIVE_DELIVERY_ENABLED=true`, and API key. |
| **Document & Car Media Storage** | `DOCUMENT_STORAGE_PROVIDER=LOCAL` (`backend/storage/`) | Set `DOCUMENT_STORAGE_PROVIDER=S3\|GCS` and `DOCUMENT_STORAGE_BUCKET`; migrate binary storage adapter to private encrypted bucket (KYC) and CDN-backed bucket (car photos). |

Detailed adapter contracts, webhook signatures, and retry procedures are documented in [docs/INTEGRATIONS_GUIDE.md](INTEGRATIONS_GUIDE.md).

---

## I. Known Limitations

1. **Live Razorpay integration is not activated** (operates in local `MOCK` mode).
2. **Live banking disbursement is not activated** (operates via deterministic `MockBankingAdapter`).
3. **Live email and SMS delivery is not activated** (notifications persist in PostgreSQL via `MockEmailAdapter` / `MockSMSAdapter` with fail-closed live guards).
4. **Cloud object storage is not activated** (KYC/compliance files and car photos persist on local disk).
5. **Multi-worker rate limiting requires Redis or an edge gateway** (current sliding-window rate limiter is in-memory per process).
6. **Native iOS/Android applications are not included** (responsive web SPA only).
7. **Live WebSocket GPS streaming is not included** (trip telemetry uses REST ping endpoints).

---

## J. Production Launch Requirements

Before deploying GoCars to a production environment, operators must complete the following steps with explicit human review and approval:
1. **Managed Database & Backups:** Provision managed PostgreSQL with TLS, automated daily backups + PITR, and run `alembic upgrade head` (verified at `f6a7b8c9d0e1`).
2. **Secrets & Environment Hardening:** Provision a secret manager with a 32+ char `JWT_SECRET_KEY`, `ENVIRONMENT=production`, explicit HTTPS `CORS_ORIGINS`, and real provider credentials.
3. **TLS & Edge Protection:** Terminate HTTPS/TLS at ingress/load balancer, forward `X-Forwarded-For` / `X-Forwarded-Proto`, and configure edge or Redis-backed rate limiting.
4. **Live Provider Activation & Compliance:** Activate and sandbox-verify Razorpay, Banking/Payouts, Email/SMS (with DLT registration where applicable), and encrypted S3/GCS storage.
5. **Monitoring & Operational Jobs:** Wire `/health` and `/ready` into container orchestration probes, ship structured JSON logs to centralized observability/alerting, and schedule `OperationalSweepService` plus restore drills.
6. **Explicit Human Sign-Off:** Obtain written operational approval prior to production deployment or any separate Stage 3B remote migration activity.

---

## K. Final Status

- **Locally completed application:** COMPLETE (all business workflows verified locally with `MOCK` / `LOCAL` adapters; ready for demonstration).
- **Production preparation:** COMPLETE (hardened config validation, Docker Compose 3-service stack, security headers, masked JSON logging, auth rate limiting, `/ready` diagnostics, and operational runbooks).
- **Production deployment:** NOT PERFORMED (strictly local-only handover; external payment, banking, SMTP/SMS, and S3/GCS integrations remain intentionally in `MOCK` / `LOCAL` mode).
- **Remote Stage 3B migration:** NOT EXECUTED (remains a separate, gated process requiring explicit human authorization).
