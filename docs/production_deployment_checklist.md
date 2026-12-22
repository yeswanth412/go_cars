# GoCars Production Deployment & Owner Action Checklist

**Status:** Pre-Launch Readiness Assessment  
**Auditor:** Antigravity AI  
**Target Environment:** Staging & Production Deployment Environments  

---

## 1. Verification Classification Matrix

To ensure total transparency, all pre-launch requirements are explicitly separated into five verification tiers:

```
┌────────────────────────────────────────────────────────────────────────┐
│ 1. Local Verification (Demonstrated on local development host)        │
│ 2. Automated Verification (Demonstrated by test suites)               │
│ 3. Sandbox Verification (Requires authorized Razorpay Test Mode keys)  │
│ 4. Production Deployment (Requires production cloud infrastructure)   │
│ 5. Owner / Business Approval (Commercial policies and legal sign-off)  │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Tier 1: Local & Automated Verification (COMPLETED)

These items have been verified on this repository:

| Verification Area | Category | Evidence / Command | Result |
| :--- | :--- | :--- | :---: |
| **Backend Test Suite** | Automated | `PYTHONPATH=backend pytest backend/tests` | **759 passed**, 0 failed |
| **Payment Gateway Suite** | Automated | `pytest backend/tests/test_payment_*.py` | **23 passed**, 0 failed |
| **Schema Consistency** | Automated | `pytest backend/tests/test_schema_consistency.py` | **11 passed**, 0 failed (`5aab7d9c5e5c`) |
| **Frontend Test Suite** | Automated | `npm test` in `frontend/` | **27 passed**, 0 failed |
| **Frontend Production Build** | Automated | `npm run build` in `frontend/` | **142ms**, 0 errors |
| **Static Code Linter** | Automated | `npx oxlint` in `frontend/` | **0 errors**, 21 warnings |
| **Live FastAPI Server Probe** | Local | `curl http://127.0.0.1:8005/health` | **200 OK** |
| **Database Readiness Probe** | Local | `curl http://127.0.0.1:8005/ready` | **200 OK** (503 on error) |
| **Live Vite Frontend Probe** | Local | `curl http://localhost:5175/` | **200 OK** |
| **Cross-Customer Authorization**| Automated | `test_cross_customer_authorization_barrier...` | **403 Forbidden** enforced |
| **Over-Refund Blocking** | Automated | `test_payment_recovery_and_over_refund_prevention`| **Blocked by RefundService** |
| **Double-Entry GL Balance** | Automated | `test_balanced_general_ledger_postings...` | **Total Debits == Total Credits** |
| **Document Storage Security** | Automated | `test_document_storage_path_traversal_rejection` | **Path traversal blocked** |
| **Sweep Error Isolation** | Automated | `test_operational_sweep_record_level_isolation` | **Single failure isolated** |
| **Secret Bundle Audit** | Automated | Regex audit of `dist/assets/*.js` | **0 secrets leaked** |

---

## 3. Tier 2: Sandbox Verification (PENDING PROJECT OWNER ACTION)

> [!IMPORTANT]
> This tier requires the project owner to provision authorized Razorpay Test Mode keys. It cannot be automated without merchant credentials.

### Owner Action Items:
- [ ] Log in to the [Razorpay Dashboard](https://dashboard.razorpay.com/) and switch the toggle to **Test Mode**.
- [ ] Navigate to **Account & Settings -> API Keys** and generate a Test Key (`Key ID` and `Key Secret`).
- [ ] Navigate to **Account & Settings -> Webhooks** and add an endpoint pointing to your local tunnel (e.g. `https://<tunnel>/api/v1/webhooks/razorpay`) with event `payment.captured`.
- [ ] Place credentials into local `backend/.env` (never commit this file):
  ```ini
  ENVIRONMENT=development
  PAYMENT_GATEWAY_PROVIDER=RAZORPAY
  RAZORPAY_KEY_ID=rzp_test_YourKeyId
  RAZORPAY_KEY_SECRET=YourSecretKey
  RAZORPAY_WEBHOOK_SECRET=YourWebhookSecret
  ```
- [ ] Perform one test checkout for each product type (`SELF_DRIVE`, `DRIVER_ONLY`, `WITH_DRIVER`) using official test card `4111 1111 1111 1111`, expiry `12/30`, OTP `123456`.
- [ ] Follow the step-by-step procedure in [docs/sandbox_operator_guide.md](file:///Users/yeswanth/gocars/docs/sandbox_operator_guide.md).

---

## 4. Tier 3: Production Deployment Infrastructure Gates

Before deploying GoCars to production servers (AWS, GCP, Render, Fly.io, or Kubernetes), the engineering team must satisfy these infrastructure gates:

### 4.1 Production Environment Variables (Names Only)
Ensure the following variables are configured in your secure production secret manager (e.g. AWS Secrets Manager, GCP Secret Manager, Vault):

| Variable Name | Environment | Purpose | Validation Guard |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | Production | Managed PostgreSQL connection string | Must use connection pooling (e.g., PgBouncer / Supabase pooler) |
| `JWT_SECRET_KEY` | Production | HMAC-SHA256 signing key (min 64 hex chars) | Startup validator rejects default fallback development secrets |
| `JWT_ALGORITHM` | Production | `HS256` | Verified |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | Production | Session TTL (e.g. `60`) | Positive integer |
| `ENVIRONMENT` | Production | Must be set to `production` | Enables strict production validators |
| `PAYMENT_GATEWAY_PROVIDER` | Production | Must be set to `RAZORPAY` | In `production`, `MOCK` is strictly rejected |
| `RAZORPAY_KEY_ID` | Production | Live Key ID (`rzp_live_...`) | Required in production |
| `RAZORPAY_KEY_SECRET` | Production | Live Key Secret | Required in production; server-only |
| `RAZORPAY_WEBHOOK_SECRET` | Production | Live Webhook HMAC Secret | Required in production; server-only |
| `CORS_ORIGINS` | Production | JSON array of trusted frontend domains | Wildcards (`*`) strictly rejected |
| `VITE_API_BASE_URL` | Frontend | Public API domain (e.g. `https://api.gocars.com`) | Public client configuration |

### 4.2 KYC Document Storage Migration (Local Filesystem -> Private Cloud Object Storage)
- **Current Architecture:** Files reside in `backend/storage/documents/`.
- **Production Gate:** In autoscaled, multi-container deployments, local storage is ephemeral and cannot be shared across nodes.
- **Required Action:**
  - Create a private bucket in AWS S3, Google Cloud Storage, or Supabase Storage.
  - Enable Server-Side Encryption (SSE-KMS) and block all public access (Private ACL).
  - Update `DocumentStorageService` to upload directly to bucket and generate pre-signed read URLs with short expiration (e.g. 15 minutes) for admin verification views.

### 4.3 Scheduled Operational Maintenance (Cron Runner)
- **Current Architecture:** `backend/scripts/operational_reconcile_and_expire.py` is invoked via local CLI.
- **Production Gate:** Automatic payment expiry (after 15 min timeout) and reconciliation sweeps must occur regularly without human intervention.
- **Required Action:**
  - Configure a managed cron job (AWS EventBridge triggering an ECS Task / Kubernetes CronJob) to run `operational_reconcile_and_expire.py` every 5 or 10 minutes.
  - Route execution failures and `manual_review_count > 0` alerts to PagerDuty or an engineering Slack webhook.

### 4.4 Database Backup, Recovery & Connection Pooling
- **Backup Policy:** Configure automated point-in-time recovery (PITR) with daily full snapshots retained for 30 days.
- **Pre-Migration Snapshot:** Require a database snapshot before running any Alembic schema migration.
- **Connection Pooling:** Use PgBouncer / Supabase connection pooling (port 6543) in transaction mode to prevent database connection exhaustion under web traffic.

### 4.5 HTTPS, TLS & Domain Security
- **TLS Termination:** Enforce TLS 1.3 at load balancer / Cloudflare reverse proxy with automatic HTTP-to-HTTPS redirect.
- **Security Headers:** Enforce `Strict-Transport-Security: max-age=31536000; includeSubDomains; preload`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and strict CSP.

---

## 5. Owner Decision Register

Outstanding decisions and requirements are strictly partitioned into three operational categories:

### Category A: Required Before Sandbox Verification
These items are required to execute the first genuine end-to-end Razorpay Test Mode checkout:
- [ ] **Authorized Razorpay Test Mode Key ID and Key Secret:** Generated from Razorpay Dashboard in Test Mode (`rzp_test_...`).
- [ ] **Webhook Secret:** Configured in Razorpay Webhooks dashboard and matching `backend/.env`.
- [ ] **Working Local Backend and Frontend Configuration:** Configured in `backend/.env` with `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` and local tunneling active.

### Category B: Required Before Accepting Real Customers or Payments
These items are mandatory gates before GoCars can launch to the public or process real money:
- [ ] **Razorpay Merchant Onboarding & Production Credentials:** Formal merchant approval, business KYC, bank account linkage, and live credentials (`rzp_live_...`).
- [ ] **Approved Commercial Policies:** Formal business sign-off on cancellation fee tiers, refund release windows, security deposit amounts, fuel policies, and customer dispute handling.
- [ ] **Private Durable Document Storage:** Migration of KYC storage from local filesystem to private S3 / Cloud Object Storage with short-lived pre-signed URLs.
- [ ] **Reliable Scheduled Operational Runner:** Automated managed cron (AWS EventBridge / Kubernetes CronJob) with failure monitoring and alert routing.
- [ ] **HTTPS, Secrets Management & Database Backups:** Automated daily backups with point-in-time recovery (PITR), TLS 1.3 termination, and production secret storage in a dedicated manager.
- [ ] **Production Database & Deployment Validation:** Validated connection pooling (PgBouncer) and multi-container cluster deployment verification.

### Category C: Recommended Operational Improvements
These items enhance operational resilience and maturity post-launch:
- [ ] **Deployment Rollback Rehearsal:** Dry-run rehearsing container rollback and database snapshot restoration in staging.
- [ ] **Incident Response & Payment Dispute Procedures:** Runbooks for handling chargebacks, disputed driver collections, and gateway downtime.
- [ ] **Monitoring Dashboards & Alert Ownership:** Prometheus / Grafana or Datadog dashboards tracking error rates, 4xx/5xx spikes, and reconciliation job status.
- [ ] **Access Review & Document Retention Policy:** Automated compliance policy for purging expired customer KYC proofs after verification.

---

## 6. Pre-Launch Go / No-Go Decision Gate

| Gate | Requirement | Current Status | Blocker? |
| :--- | :--- | :---: | :---: |
| **G1: Code Integrity** | All automated tests pass; schema consistent | **PASSED** (759 backend, 27 frontend) | No |
| **G2: Local Runtime** | Local API & frontend processes execute cleanly | **PASSED** (Verified on host) | No |
| **G3: Sandbox Checkout** | Razorpay Test Mode checkout in browser verified | **PENDING OWNER TEST KEYS** | **Yes** (Until test checkout run) |
| **G4: Storage Migration** | Private cloud object store deployed | **PENDING INFRASTRUCTURE** | **Yes** (For multi-instance deploy) |
| **G5: Operational Cron** | Managed scheduled sweeper active | **PENDING SCHEDULER SETUP** | No (Can run via cron) |
| **G6: Commercial Sign-off**| Policies approved by business leadership | **PENDING BUSINESS APPROVAL** | **Yes** (Before live billing) |
| **G7: Merchant Live Keys**| Razorpay production account activated | **PENDING RAZORPAY APPROVAL**| **Yes** (Before live launch) |

---

## 7. Recommended Rollback Procedure

If any issue arises during a staging or production release:
1. **Application Rollback:** Revert container image tags to the last verified stable build SHA.
2. **Database Rollback:** If a migration must be reverted, verify backward-compatibility, restore pre-migration snapshot if necessary, or execute `alembic downgrade <previous_revision>`.
3. **Emergency Gateway Isolation:** Set `PAYMENT_GATEWAY_PROVIDER=MOCK` and `ENVIRONMENT=sandbox` in staging for non-financial diagnostic testing.
