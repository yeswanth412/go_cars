# GoCars Sandbox Operator & Troubleshooting Guide

> [!NOTE]
> **Portfolio / Demo Mode Status:** By default, GoCars operates in **Simulated Mock Mode** (`PAYMENT_GATEWAY_PROVIDER=MOCK`). No Razorpay credentials, webhook setup, or external tunnels are needed to run, test, or demonstrate the application. Razorpay instructions below are retained as technical reference for future production releases.

**Target Audience:** GoCars QA Engineers, DevOps Engineers, and Project Owners.  
**Purpose:** Authoritative operational guide for running GoCars locally, understanding payment simulation, and troubleshooting runtime defects.

---

## 1. Prerequisites and Supported Runtime Options

### Supported Runtime Options
1. **Local Virtual Environment (Recommended on systems without container runtimes):**
   - Python 3.11+ with `venv`
   - Node.js 20+ with `npm`
   - PostgreSQL 15+ (local disposable instance)
2. **Containerized Stack (Docker / Podman):**
   - Requires Docker Engine with Docker Compose v2 (or Podman Compose)
   - *Note for current host:* Container CLI (`docker`, `podman`) is not installed on this workstation; instructions below cover both standard container commands and verified local virtualenv commands.

---

## 2. Environment Configuration

### 2.1 Backend Configuration (`backend/.env`)

Create or update `backend/.env` with local or sandbox parameters. **Never commit this file to git.**

```ini
# Database Connection (use local disposable PostgreSQL; never point to live Supabase during sandbox verification)
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/gocars_local

# Security & Tokens
JWT_SECRET_KEY=dev-local-jwt-secret-do-not-use-in-production-only-testing-1234
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60
PAYMENT_PENDING_TIMEOUT_MINUTES=15

# Environment Mode: 'development' or 'sandbox'
# Note: 'production' enforces strict non-placeholder secrets and non-wildcard CORS
ENVIRONMENT=development

# Payment Gateway Selection: 'MOCK' or 'RAZORPAY'
PAYMENT_GATEWAY_PROVIDER=MOCK

# Razorpay Test Mode Credentials (Required ONLY when PAYMENT_GATEWAY_PROVIDER=RAZORPAY)
# Obtain these from your Razorpay Dashboard in Test Mode:
RAZORPAY_KEY_ID=rzp_test_YourKeyIdHere
RAZORPAY_KEY_SECRET=YourSecretKeyHere
RAZORPAY_WEBHOOK_SECRET=YourWebhookSecretHere

# CORS Allowed Origins
CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:3000"]
```

### 2.2 Frontend Configuration (`frontend/.env`)

```ini
# Base URL for Backend API
VITE_API_BASE_URL=http://localhost:8000
```

> [!CAUTION]
> Vite embeds all `VITE_*` variables directly into public browser JavaScript bundles. **Never** put `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, or `DATABASE_URL` into any `frontend/.env*` file.

---

## 3. Starting and Stopping the Local Stack

### 3.1 Backend Service (FastAPI)

#### Start Backend:
```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

#### Stop Backend:
Press `Ctrl+C` in the terminal, or send `SIGTERM` to the uvicorn process.

### 3.2 Frontend Service (Vite + React)

#### Start Frontend:
```bash
cd frontend
npm run dev
# Server will listen on http://localhost:5173
```

#### Stop Frontend:
Press `Ctrl+C` in the terminal.

---

## 4. Validating Health and Readiness

Once the backend is running, verify probes using `curl`:

### 4.1 Liveness Probe (`/health`)
Does not query the database; checks application process availability:
```bash
curl -i http://localhost:8000/health
```
**Expected Response (200 OK):**
```json
{"status":"success","message":"GoCars API is running"}
```

### 4.2 Readiness Probe (`/ready`)
Executes `SELECT 1` on the active database session:
```bash
curl -i http://localhost:8000/ready
```
**Expected Response (200 OK):**
```json
{"status":"ready","database":"connected","environment":"development"}
```
*If database connectivity fails, it returns `503 Service Unavailable` with `{"message":"Database connectivity unavailable."}` without leaking credentials.*

---

## 5. Payment Gateway Inspection & Verification

### 5.1 Confirm Selected Gateway Without Exposing Secrets
Call the public config endpoint:
```bash
curl -s http://localhost:8000/api/v1/payments/config
```
**Sample Output:**
```json
{"provider":"MOCK","key_id":null,"currency":"INR","sandbox_mode":true}
```
*Notice that `key_secret` and `webhook_secret` are never exposed.*

### 5.2 Distinguishing Mock vs. Razorpay Sandbox Payments
| Metric | Mock Payment (`PAYMENT_GATEWAY_PROVIDER=MOCK`) | Razorpay Test Mode (`PAYMENT_GATEWAY_PROVIDER=RAZORPAY`) |
| :--- | :--- | :--- |
| **Gateway Order ID** | `mock_order_<uuid>` | `order_<14-char alphanumeric>` from Razorpay API |
| **Gateway Payment ID** | `mock_gw_<uuid>` or `pay_sim_<uuid>` | `pay_<14-char alphanumeric>` from Razorpay |
| **Checkout UI** | In-app modal simulator | Hosted Razorpay Modal / Standard Checkout iframe |
| **Signature Format** | `mock_sig_<uuid>` | Cryptographic HMAC-SHA256 of `order_id|payment_id` |
| **Webhook Delivery** | Sent to `/api/v1/webhooks/gateway` or simulated | Real HTTPS webhook signed with `X-Razorpay-Signature` to `/api/v1/webhooks/razorpay` |

---

## 6. Step-by-Step Manual Razorpay Sandbox Procedure

When authorized Razorpay Test Mode credentials are ready:

### Step 1: Update Configuration
In `backend/.env`:
```ini
PAYMENT_GATEWAY_PROVIDER=RAZORPAY
RAZORPAY_KEY_ID=rzp_test_...
RAZORPAY_KEY_SECRET=...
RAZORPAY_WEBHOOK_SECRET=...
```
Restart FastAPI (`uvicorn app.main:app --port 8000`).

### Step 2: Customer Authentication
Register or log in a test customer:
```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"customer@example.com","password":"Password123!"}'
# Copy access_token from response
```

### Step 3: Create Booking & Verify Server-Authoritative Quote
Create a booking for `SELF_DRIVE`, `DRIVER_ONLY`, or `WITH_DRIVER` via frontend or API. Verify that:
- Customer obligation amount is generated server-side.
- Client cannot supply custom rates.

### Step 4: Initiate Payment
Call `POST /api/v1/payments/initiate`:
```bash
curl -X POST http://localhost:8000/api/v1/payments/initiate \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "booking_id": "<BOOKING_UUID>",
    "stage": "FULL_100",
    "gateway": "RAZORPAY",
    "idempotency_key": "pay_test_001"
  }'
```
Response contains `gateway_order_id` (e.g. `order_M0d9Jkl...`).

### Step 5: Complete Checkout with Test Instruments
Open frontend checkout modal. Razorpay Test Mode checkout opens. Use official Razorpay Test Instruments:
- **Card:** `4111 1111 1111 1111`
- **Expiry:** Any future date (e.g. `12/30`)
- **CVV:** `123`
- **OTP:** `123456` (Success simulation)

### Step 6: Payment Confirmation & Signature Check
The frontend automatically invokes `POST /api/v1/payments/confirm` passing `gateway_payment_id`, `gateway_order_id`, and `gateway_signature`.
The backend validates HMAC-SHA256 signature and posts double-entry GL ledger transactions.

### Step 7: Webhook Delivery Testing
Razorpay webhooks can be forwarded to your local environment using secure tunnels (e.g. `ngrok http 8000` or Razorpay CLI webhook forwarder):
```bash
# Webhook URL configured in Razorpay Dashboard:
https://<your-subdomain>.ngrok-free.app/api/v1/webhooks/razorpay
```
- Delivered event: `payment.captured`
- Replay test: Resend the webhook from Razorpay Dashboard.
- Verify backend logs output: `{"status": "already_processed"}` or `status: duplicate` with **zero duplicate General Ledger rows**.

---

## 7. Common Errors and Troubleshooting

### 7.1 "PaymentGatewayError: Mock payment gateway cannot be used in production"
- **Cause:** `ENVIRONMENT=production` while `PAYMENT_GATEWAY_PROVIDER=MOCK`.
- **Fix:** In `backend/.env`, set `ENVIRONMENT=development` for local testing, or provide valid Razorpay production credentials if deploying to production.

### 7.2 "ValueError: In production, RAZORPAY_KEY_ID must be set"
- **Cause:** `ENVIRONMENT=production` and `PAYMENT_GATEWAY_PROVIDER=RAZORPAY`, but `RAZORPAY_KEY_ID` is empty or a placeholder (`rzp_test_placeholder_id`).
- **Fix:** Set non-placeholder production credentials in your production secret store, or set `ENVIRONMENT=development` for testing.

### 7.3 "Invalid Razorpay webhook signature" (HTTP 400)
- **Cause:** The `X-Razorpay-Signature` header does not match the HMAC-SHA256 of raw body bytes using `RAZORPAY_WEBHOOK_SECRET`.
- **Fix:** Verify that `RAZORPAY_WEBHOOK_SECRET` in `backend/.env` matches the secret entered in the Razorpay Webhooks dashboard. Ensure your reverse proxy does not modify the raw payload body.

### 7.4 "Access forbidden: you are not the customer for this booking" (HTTP 403)
- **Cause:** Authenticated user ID does not match `booking.customer_id`.
- **Fix:** Authenticate as the customer who placed the booking. Cross-customer payment attempts are strictly blocked by design.

### 7.5 "Requested refund ... exceeds refundable balance" (HTTP 400)
- **Cause:** Attempting to refund an amount higher than `payment.amount - payment.amount_refunded`.
- **Fix:** Cumulative refunds cannot exceed the net captured payment balance.

### 7.6 CORS Blocking on Frontend (`Access to XMLHttpRequest ... blocked by CORS policy`)
- **Cause:** Frontend port/domain is not listed in `backend/app/core/config.py` `cors_origins`.
- **Fix:** In `backend/.env`, configure `CORS_ORIGINS=["http://localhost:5173", "http://127.0.0.1:5173"]`.

---

## 8. Scheduled Sweeper & Maintenance Run

To run the operational reconciliation and pending-payment expiry sweeper:
```bash
cd backend
source .venv/bin/activate
python scripts/operational_reconcile_and_expire.py --batch-size 50
```
This script sweeps expired pending payments past the 15-minute timeout window, reconciles gateway transactions, and outputs JSON metrics without printing sensitive customer data.

---

## 9. Restoring Normal Local Development Settings

To revert from Razorpay Test Mode back to default Mock Mode:
1. In `backend/.env`:
   ```ini
   ENVIRONMENT=development
   PAYMENT_GATEWAY_PROVIDER=MOCK
   ```
2. Restart the backend service (`uvicorn app.main:app`).
3. Run the automated verification suite to confirm baseline stability:
   ```bash
   PYTHONPATH=backend pytest backend/tests
   ```
