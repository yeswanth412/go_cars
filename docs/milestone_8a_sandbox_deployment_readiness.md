# GoCars Milestone 8A — Controlled Sandbox Checkout & Production Deployment Preparation Report

**Date:** October 15, 2026  
**Auditor:** Antigravity AI  
**Release Readiness Recommendation:** `READY FOR SANDBOX CHECKOUT`  
*(Conditional upon merchant onboarding and provisioning of authorized Razorpay sandbox keys and webhook secret)*

---

## Executive Summary

GoCars Milestone 8A establishes a reproducible, containerized deployment configuration, hardens development vs. sandbox vs. production environments, provides safe readiness health probes, introduces an operational cron maintenance sweeper for recurring reconciliation, and documents the exact merchant credentials and procedures required for hosted sandbox testing.

All automated verification checks succeeded with **zero regressions**:
- **Backend Test Suite:** **733 passed**, 0 failed (`pytest backend/tests`).
- **Frontend Test Suite:** **27 passed**, 0 failed (`npm test`).
- **Frontend Production Build:** Successful in 143ms (`tsc -b && vite build`).
- **Linter (`oxlint`):** 0 errors across 70 files.
- **Schema & Database Consistency:** 11 passed, 0 failed; Alembic head revision remains locked at `5aab7d9c5e5c`.
- **Database Safety:** Zero live Supabase operations or database writes; zero migrations applied to live Supabase; 100% isolated transactional testing.
- **Financial Safety:** Zero real currency transactions or production orders executed.

---

## 1. Current Repository & Deployment Baseline

| Component | Status | Details |
| :--- | :--- | :--- |
| **Alembic Revision Head** | `5aab7d9c5e5c` | Verified unchanged. No uncommitted migrations. |
| **Backend Framework** | FastAPI 0.110+, SQLAlchemy 2.0.38, Pydantic v2 | Python 3.11 virtual environment. |
| **Frontend Framework** | React 19, Vite 6, TypeScript 5.8 | Single Page Application with React Router. |
| **Containerization Baseline** | Added in Milestone 8A | Multi-stage `backend/Dockerfile`, multi-stage `frontend/Dockerfile`, `frontend/nginx.conf`, and `docker-compose.yml`. |
| **Document Storage** | Local filesystem (`backend/storage/documents/`) | Magic-byte MIME validated; excluded from Git. Defined migration path to private cloud object storage. |
| **Payment Provider Integration** | Dual adapter (`MOCK` and `RAZORPAY`) | Deterministic sandbox adapter and cryptographic HMAC-SHA256 signature verifications verified. |

---

## 2. Deployment Configuration Added & Verified

### 2.1 Backend Containerization (`backend/Dockerfile`)
- **Base Image:** `python:3.11-slim` with system `libpq-dev` for PostgreSQL connectivity.
- **Security:** Non-root execution under dedicated system user (`appuser:appgroup` / UID 10000).
- **Python Optimization:** `PYTHONDONTWRITEBYTECODE=1` and `PYTHONUNBUFFERED=1`.
- **Liveness Probe:** Standard library HTTP probe against `http://localhost:8000/health`.
- **Production Server:** `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2`.

### 2.2 Frontend Containerization (`frontend/Dockerfile` & `nginx.conf`)
- **Build Stage:** `node:20-alpine` runs `npm ci` and `npm run build` with injectable `ARG VITE_API_BASE_URL`.
- **Runtime Stage:** `nginx:alpine` serving static bundle from `/usr/share/nginx/html`.
- **SPA Routing:** Configured `try_files $uri $uri/ /index.html;` to ensure client-side React routes resolve without 404s.
- **Gzip Compression:** Enabled for JavaScript, CSS, JSON, XML, and SVG.
- **Security Headers:** Enforces `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`, `X-XSS-Protection: 1; mode=block`, and strict `Content-Security-Policy`.
- **Liveness Probe:** `/health` returns static 200 OK without hitting backend.

### 2.3 Local Sandbox Stack (`docker-compose.yml`)
- Orchestrates `backend` and `frontend` containers.
- Enforces container health checks and dependencies (`frontend` depends on `backend: service_healthy`).
- Binds runtime storage volume `backend_document_storage:/app/storage/documents` to protect verification documents.

---

## 3. Required Environment Variables & Safe Placement

### 3.1 Backend Environment Variables (Private Server-Side Only)

> [!CAUTION]
> These variables contain secrets or private database credentials and must **never** be exposed to frontend code or bundle artifacts.

| Variable Name | Environment | Example / Format | Purpose |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | All | `postgresql://user:pass@host:5432/dbname` | PostgreSQL / Supabase connection string. |
| `JWT_SECRET_KEY` | All | 64-char hex string | HMAC secret for signing auth tokens. Validated in production against fallback keys. |
| `JWT_ALGORITHM` | All | `HS256` | JWT signing algorithm. |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`| All | `60` | Token validity window. |
| `ENVIRONMENT` | All | `development`, `sandbox`, `production` | Active runtime tier. |
| `PAYMENT_GATEWAY_PROVIDER` | All | `MOCK` (dev), `RAZORPAY` (sandbox/prod) | Active payment gateway adapter. |
| `RAZORPAY_KEY_ID` | Sandbox/Prod | `rzp_test_...` or `rzp_live_...` | Public API key identifier from Razorpay Dashboard. |
| `RAZORPAY_KEY_SECRET` | Sandbox/Prod | 24-char secret string | **Private server key** used for signature verification. |
| `RAZORPAY_WEBHOOK_SECRET` | Sandbox/Prod | 24-char secret string | **Private webhook secret** used for HMAC payload validation. |
| `CORS_ORIGINS` | All | `["https://app.gocars.com"]` | JSON array of trusted frontend origins. Wildcards rejected in production. |
| `PAYMENT_PENDING_TIMEOUT_MINUTES`| All | `15` | Window before unconfirmed pending payments are expired. |

### 3.2 Frontend Environment Variables (Public Client-Side Only)

> [!NOTE]
> Vite embeds `VITE_*` variables into client-side JavaScript bundles. Never place private keys, database passwords, or webhook secrets here.

| Variable Name | Example / Format | Purpose |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | `https://api.gocars.com` | Base URL used by Axios API client. |

---

## 4. Development, Sandbox, and Production Mode Behavior

| Capability / Setting | Local Development | Controlled Sandbox | Production Mode |
| :--- | :--- | :--- | :--- |
| **`ENVIRONMENT`** | `development` | `sandbox` | `production` |
| **Payment Gateway Provider** | `MOCK` (default) | `RAZORPAY` (test mode) | `RAZORPAY` (live mode) |
| **Mock Gateway Allowed?** | Yes | Yes (for unit tests) | **Strictly Prohibited.** `get_gateway_adapter("MOCK")` raises `PaymentGatewayError`. |
| **Razorpay Credentials** | Optional | Required (`rzp_test_...`) | Required (`rzp_live_...`). Placeholders strictly rejected. |
| **Webhook Secret** | Optional | Required | Required. Verified against raw request bytes. |
| **CORS Origins** | `localhost:5173`, `localhost:3000` | Staging domains | Explicit trusted domains. Wildcard `*` strictly rejected. |
| **Database Safety** | Local PostgreSQL or isolated test DB | Disposable test schema / staging DB | Free-tier Supabase (protected). Zero automated migrations. |

---

## 5. Razorpay Sandbox Checkout Status & Merchant Dependencies

### 5.1 Verification Status: **NOT YET VERIFIED AGAINST HOSTED RAZORPAY GATEWAY**

Automated cryptographic tests and deterministic integration adapter tests pass 100%:
- `RazorpayGatewayAdapter.compute_payment_signature`: Conforms to Razorpay's HMAC-SHA256 standard (`order_id|payment_id`).
- `RazorpayGatewayAdapter.verify_webhook_signature`: Validated against raw request bytes using HMAC-SHA256.
- Idempotency and replay protection: Tested against duplicate callbacks.

### 5.2 Outstanding Merchant Credential Dependencies
External checkout against Razorpay's hosted checkout widget (`checkout.razorpay.com`) requires authorized credentials from the project owner:
1. **Razorpay Merchant Account:** Active account with Test Mode access.
2. **`RAZORPAY_KEY_ID`:** Valid test key starting with `rzp_test_`.
3. **`RAZORPAY_KEY_SECRET`:** Corresponding test secret.
4. **`RAZORPAY_WEBHOOK_SECRET`:** Dedicated webhook secret configured in Razorpay Dashboard.
5. **Webhook URL:** Configured to point to `POST /api/v1/webhooks/razorpay` with events:
   - `payment.captured`
   - `payment.failed`
   - `refund.processed`

### 5.3 Step-by-Step Sandbox Verification Procedure (Post-Provisioning)
1. Add sandbox credentials to `backend/.env`.
2. Start stack: `docker compose up --build`.
3. Customer logs in and generates authoritative quote for `SELF_DRIVE`, `DRIVER_ONLY`, or `WITH_DRIVER`.
4. Initiate payment: `POST /api/v1/payments/initiate` receives `gateway_order_id`.
5. Frontend launches Razorpay Modal using `RAZORPAY_KEY_ID`.
6. Complete test checkout using standard Razorpay test instrument (e.g., Success Card: `4012 0000 0000 0002`).
7. Confirm signature on backend: `POST /api/v1/payments/confirm`.
8. Deliver webhook payload from Razorpay Dashboard and verify 200 OK response.
9. Verify booking transitions to `CONFIRMED` and balanced ledger entries are written.

---

## 6. Operational Reconciliation & Expiry Sweeper

### 6.1 Operational Script: `backend/scripts/operational_reconcile_and_expire.py`
A lightweight, idempotent operational maintenance runner was introduced to handle recurring sweeps without requiring Celery or Redis:
- **Payment Expiry Sweep:** Sweeps pending payments exceeding `PAYMENT_PENDING_TIMEOUT_MINUTES` (default 15 mins), marks payments `CANCELLED`, and releases associated bookings.
- **Reconciliation Sweep:** Scans bounded batch (default 50) of internal payments against gateway records.
- **Auto-Repair:** If gateway reports capture but internal record is pending (and amounts match), auto-repairs payment to `SUCCESSFUL` and posts balanced general ledger entries.
- **Structured Logging:** Emits JSON metrics with zero credential, token, or customer PII leakage.

### 6.2 Recommended Cron Scheduling
```cron
# Run payment expiry and reconciliation sweep every 10 minutes
*/10 * * * * cd /app && python backend/scripts/operational_reconcile_and_expire.py --expiry-limit 100 --audit-limit 50 >> /var/log/gocars_sweep.log 2>&1
```

---

## 7. Document Storage Limitations & Migration Plan

### 7.1 Current Local Storage Status
Verification documents (KYC, driving licenses, vehicle RC) are currently stored in `backend/storage/documents/` as opaque UUID binaries (`<uuid>.bin`) with metadata tracked in-memory/JSON.
- Directory is strictly excluded from Git via `.gitignore`.
- Magic-byte MIME headers are validated against disguised executables.
- Storage path traversal (`..`) is blocked.

### 7.2 Pre-Production Cloud Migration Plan
Local filesystem storage is acceptable for single-host sandbox and staging environments, but **unsuitable for multi-instance production clusters**.
**Migration Steps Before Multi-Instance Launch:**
1. Provision private Supabase Storage bucket or AWS S3 bucket `gocars-verification-documents`.
2. Implement `S3DocumentStorageService` conforming to the existing `DocumentStorageService` interface.
3. Generate short-lived pre-signed URLs (15-minute expiry) for administrative document reviews.
4. Set retention policies and server-side encryption (`AES-256`).

---

## 8. Database Migration & Rollback Procedure

> [!IMPORTANT]
> The Supabase database is on a free tier and must remain protected. Never run automated migrations or database resets against live production infrastructure.

### 8.1 Production Migration Execution Steps
1. **Take Backup:** Create logical dump using Supabase Dashboard or `pg_dump`:
   ```bash
   pg_dump "$DATABASE_URL" -F c -b -v -f "gocars_pre_migration_backup_$(date +%Y%m%d_%H%M%S).dump"
   ```
2. **Verify Alembic Revision:**
   ```bash
   alembic current
   ```
   Must report `5aab7d9c5e5c (head)`.
3. **Dry-Run SQL Generation:**
   ```bash
   alembic upgrade head --sql
   ```
   Inspect generated DDL for unexpected table drops or locking constraints.
4. **Execute Migration:**
   ```bash
   alembic upgrade head
   ```
5. **Post-Migration Verification:**
   Call `/ready` endpoint to verify connection health and run schema consistency tests against a disposable staging replica.

### 8.2 Rollback Procedure
If a migration fails or causes application errors:
```bash
alembic downgrade -1
```
If schema corruption occurs, restore the pre-migration dump:
```bash
pg_restore -d "$DATABASE_URL" --clean --if-exists gocars_pre_migration_backup_*.dump
```

---

## 9. Health Checks & Operational Troubleshooting

### 9.1 Endpoint Behavior
- **`GET /health` (Liveness):**
  - Lightweight and independent of database or external services.
  - Returns HTTP 200: `{"status": "success", "message": "GoCars API is running"}`.
  - Used by container orchestrators (Kubernetes / Docker / ECS) for liveness probes.
- **`GET /ready` (Readiness):**
  - Performs active `SELECT 1` ping against PostgreSQL.
  - Returns HTTP 200: `{"status": "ready", "database": "connected", "environment": "production"}` when healthy.
  - Returns HTTP 503: `{"success": false, "message": "Database connectivity unavailable."}` when DB is unreachable.
  - Does **not** leak connection strings, hostnames, passwords, or internal stack traces.

### 9.2 Operator Troubleshooting Guide

| Symptom | Probable Cause | Action / Remediation |
| :--- | :--- | :--- |
| **`/ready` returns 503** | Database pool exhausted, network partition, or invalid `DATABASE_URL`. | Check database connection limits, inspect database server metrics, verify network security group. |
| **Startup fails with `ValueError: In production, JWT_SECRET_KEY cannot use...`** | Fallback secret used in production mode. | Generate 64-char random hex key (`openssl rand -hex 32`) and set `JWT_SECRET_KEY`. |
| **Startup fails with `ValueError: In production with RAZORPAY...`** | Razorpay key, secret, or webhook secret missing or placeholder. | Provision valid credentials from Razorpay Dashboard. |
| **Payment confirmation fails with `PaymentGatewayError`** | Attempting to use `MOCK` gateway in production mode. | Set `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` and provide live keys. |
| **Webhook returns 400 Bad Request** | Tampered payload or mismatched `RAZORPAY_WEBHOOK_SECRET`. | Verify webhook secret matches value in Razorpay Dashboard; confirm reverse proxy does not modify raw request body. |

---

## 10. Commercial Policies & Final Approval Dependencies

1. **Cancellation Fee Schedule:**
   - Technical cancellation releases vehicle reservations and calculates baseline 100% refund on uncommenced bookings.
   - Tiered cancellation fees (e.g., 0-24h before pickup) remain unactivated pending formal stakeholder commercial agreement.
2. **Platform Commission Splits:**
   - Commercial `SPLIT_60_40` and `SPLIT_80_20` models remain unactivated. The platform authoritatively operates under verified contractual `BASELINE` distribution.

---

## 11. Final Status Recommendation

### **Recommendation: READY FOR SANDBOX CHECKOUT**

**Supporting Evidence:**
1. All **733 backend tests** and **27 frontend tests** pass cleanly with zero failures.
2. Complete containerization setup (`backend/Dockerfile`, `frontend/Dockerfile`, `nginx.conf`, `docker-compose.yml`) verified.
3. Production configuration validation strictly prevents silent mock gateway fallbacks, placeholder credentials, and wildcard CORS.
4. Operational sweeper script provides idempotent, bounded cron execution for payment expiry and reconciliation.
5. Zero live Supabase operations, real money transactions, or production gateway orders were performed.

*The codebase is fully prepared for controlled sandbox checkout as soon as authorized test credentials are provided by the project owner.*
