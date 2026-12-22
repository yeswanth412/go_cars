# GoCars — Testing, Operational Monitoring & Known Limitations

---

## 1. Automated Test & Build Commands

Always run backend tests against an isolated local test database (never production):

```bash
# 1. Full Backend Test Suite (isolated local test DB)
DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_test_20261110" \
  PYTHONPATH=backend .venv/bin/pytest backend/tests/

# 2. Targeted Production Readiness & KYC DB Persistence Tests
DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_test_20261110" \
  PYTHONPATH=backend .venv/bin/pytest \
  backend/tests/test_customer_kyc_db_persistence.py \
  backend/tests/test_task8_production_readiness.py \
  backend/tests/test_schema_consistency.py -v

# 3. Frontend Unit & Contract Tests
cd frontend && npm test

# 4. Frontend Linter & Production Build
cd frontend && npm run lint && npm run build

# 5. Live Chrome Browser E2E Suite (requires local backend on :8000, frontend on :5173, Chrome CDP on :9222)
node frontend/test/e2e_browser_runner.mjs
```

---

## 2. Operational Monitoring & Diagnostics

### Health & Readiness Probes
- `GET /health` — Lightweight liveness probe (zero DB dependency).
- `GET /ready` — Readiness probe verifying PostgreSQL connectivity, measuring `db_latency_ms`, returning active `alembic_revision`, `environment`, and active provider modes (`payment`, `banking`, `notifications`, `storage`). Never leaks DSNs, credentials, or stack traces. Returns `503 Service Unavailable` if PostgreSQL is unreachable.

### Structured Logging & Sensitive Data Masking
- Configured in `backend/app/core/logging_config.py`.
- Emits structured JSON logs (`timestamp`, `level`, `logger`, `message`, `environment`, `request_id`, `method`, `path`, `status_code`, `latency_ms`).
- `SensitiveDataMaskingFilter` automatically redacts Bearer/JWT tokens, passwords, secrets, API keys, PostgreSQL DSN passwords, bank account numbers, and PAN numbers before log emission.

### Security Middleware & Auth Protection
- Security headers attached on all responses: `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`.
- `Cache-Control: no-store` applied automatically on `/api/v1/auth/*` and `/api/v1/payments/*`.
- Sliding-window rate limiting (`backend/app/core/rate_limit.py`) protects `POST /api/v1/auth/login` and `POST /api/v1/auth/register` with `429 Too Many Requests` and `Retry-After`.

---

## 3. Failure Visibility & Safe Retry Runbooks

| Subsystem | Visibility Endpoint / Tool | Safe Retry / Recovery Mechanism |
| :--- | :--- | :--- |
| **Notifications (Email / SMS)** | `GET /api/v1/notifications/admin/failed` | `POST /api/v1/notifications/admin/{id}/retry` (respects idempotency, increments `retry_count`, never duplicates delivered messages) |
| **Payments & Webhooks** | `payment_webhook_events` + `OperationalSweepService` | Re-run operational sweep (`POST /api/v1/admin/operations/sweep` or scheduled worker); idempotent & record-isolated |
| **Payout Disbursements** | `GET /api/v1/settlements/payout-runs/{run_id}` | Retry failed `PayoutRunItem` entries only; succeeded items and GL transactions remain immutable |

---

## 4. Known Limitations & Recommended Future Improvements

### Current Known Limitations (Transparent Handover)
1. **External Providers Default to Mock Mode:** Payment (`MOCK`), banking disbursements (`MOCK`), and email/SMS notifications (`MOCK`) require production credentials and live adapter activation before serving real customers.
2. **Local Filesystem Storage for Documents & Car Photos:** KYC/compliance files (`backend/storage/documents/`) and vehicle images (`backend/storage/cars/`) currently persist on local disk (with `documents.json` metadata index for uploaded files). Multi-instance production deployments should migrate binary storage to S3/GCS and document metadata into PostgreSQL.
3. **In-Memory Auth Rate Limiter:** The sliding-window rate limiter in `backend/app/core/rate_limit.py` operates per process; multi-replica production deployments should share counters in Redis or enforce edge rate limiting at the API gateway/ingress.
4. **Web SPA Only:** Native iOS/Android apps and WebSocket real-time GPS streaming are not part of the current release.

### Recommended Future Improvements
- Implement concrete S3/GCS `DocumentStorageService` and `CarImageService` adapters plus PostgreSQL metadata table for general uploaded documents.
- Add Redis-backed distributed rate limiting and background task queue (e.g., Celery/ARQ) for asynchronous notification delivery and scheduled operational sweeps.
- Implement concrete SMTP/SES, Twilio/MSG91, and RazorpayX banking adapters behind the existing adapter interfaces.
- Add real-time WebSocket trip telemetry streaming and automated CI/CD deployment pipeline (build, migrate, smoke-test, blue/green rollout).
