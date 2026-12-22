# GoCars Razorpay Sandbox Setup & Operator Execution Guide

> [!NOTE]
> **Portfolio / Demo Mode Status:** For Python Developer fresher interview demonstrations and local evaluation, GoCars defaults to built-in simulated payments (`PAYMENT_GATEWAY_PROVIDER=MOCK`). Razorpay credentials, webhook setup, and tunneling are **not required** to run or evaluate the full application. This document is retained as reference for future production gateway onboarding.

**Audience:** Project Owner & Operations Lead  
**Objective:** Operational reference for Razorpay Test Mode checkout verification if external gateway evaluation is desired.

---

## 1. Creating Razorpay Test Mode Credentials

1. **Log in to Razorpay:**
   - Go to [https://dashboard.razorpay.com](https://dashboard.razorpay.com) and log in.
2. **Switch to Test Mode:**
   - In the top-right or sidebar header, ensure the toggle is set to **Test Mode** (indicated by an orange/amber badge). *Never generate or use Live Mode keys for sandbox testing.*
3. **Generate API Key:**
   - Navigate to **Account & Settings** -> **API Keys** (under the "Website and app settings" section).
   - Click **Generate Key** (or **Regenerate Key** if previous test keys were discarded).
   - Copy the two generated values:
     - **Key ID:** Starts with `rzp_test_...` (e.g. `rzp_test_AbCd1234EfGh56`)
     - **Key Secret:** A 24-character secret string.
4. **Generate Webhook Secret:**
   - Choose a strong random string (e.g. `whsec_gocars_test_2026_xyz`) to use as your webhook verification secret.

---

## 2. Configuring the Backend Locally (Zero Secret Exposure)

Open your local `backend/.env` file. If it does not exist, copy `backend/.env.example` to `backend/.env`.

Add or update the following variables:

```ini
# Database Connection (use local PostgreSQL, do NOT point to live Supabase during sandbox verification)
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/gocars_local

# Security & Tokens
JWT_SECRET_KEY=dev-local-jwt-secret-do-not-use-in-production-only-testing-1234
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60
PAYMENT_PENDING_TIMEOUT_MINUTES=15

# Environment Setting: Must be 'development' or 'sandbox'
ENVIRONMENT=development

# Payment Gateway Selection: Switch from MOCK to RAZORPAY
PAYMENT_GATEWAY_PROVIDER=RAZORPAY

# Authorized Razorpay Test Mode Credentials
RAZORPAY_KEY_ID=rzp_test_YourKeyIdHere
RAZORPAY_KEY_SECRET=YourKeySecretHere
RAZORPAY_WEBHOOK_SECRET=YourWebhookSecretHere

# CORS Allowed Origins
CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:3000"]
```

> [!CAUTION]
> - Never commit `backend/.env` to Git (it is ignored via `.gitignore`).
> - Never paste your `RAZORPAY_KEY_SECRET` or `RAZORPAY_WEBHOOK_SECRET` into chat, terminal outputs, documentation, or frontend files.
> - `frontend/.env` must only contain `VITE_API_BASE_URL=http://localhost:8000`.

---

## 3. Starting Backend and Frontend

Open two terminal windows:

### Terminal 1 — Start Backend
```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
*Expected log output:*
```
INFO:     Application startup complete.
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
```

### Terminal 2 — Start Frontend
```bash
cd frontend
npm run dev
```
*Expected log output:*
```
  VITE v8.3.3  ready in 180 ms

  ➜  Local:   http://localhost:5173/
```

---

## 4. Verifying Public Payment Configuration

In a separate terminal, call the public payment configuration endpoint to verify the backend is serving the Razorpay adapter:

```bash
curl -s http://localhost:8000/api/v1/payments/config
```

**Expected Response (200 OK):**
```json
{
  "provider": "RAZORPAY",
  "key_id": "rzp_test_YourKeyIdHere",
  "currency": "INR",
  "sandbox_mode": true
}
```

**Security Check:**
- Ensure `"key_secret"` and `"webhook_secret"` are **not** present in this response.

---

## 5. Webhook Setup for Local Delivery (Secure Tunneling)

Razorpay webhooks originate from Razorpay's cloud servers and cannot reach `http://localhost:8000` directly. Use an authorized tunneling tool (such as `ngrok` or `cloudflared`):

### Step 5.1: Start Local Tunnel
```bash
# Example using ngrok:
ngrok http 8000
```
Note the generated HTTPS forwarding URL (e.g., `https://abc1-23-45-67.ngrok-free.app`).

### Step 5.2: Configure Webhook in Razorpay Dashboard
1. In Razorpay Dashboard (Test Mode), navigate to **Account & Settings** -> **Webhooks**.
2. Click **+ Add New Webhook**.
3. Set **Webhook URL** to:
   `https://<your-tunnel-subdomain>.ngrok-free.app/api/v1/webhooks/razorpay`
4. Set **Secret** to the exact value of `RAZORPAY_WEBHOOK_SECRET` from your `backend/.env`.
5. Under **Active Events**, check:
   - `payment.captured`
   - `payment.failed`
6. Click **Create Webhook**.

---

## 6. End-to-End Checkout Execution Walkthrough

### Scenario A: Successful Payment Flow
1. Open browser to `http://localhost:5173/`.
2. Log in as a customer (e.g. `customer@example.com` / `Password123!`).
3. Select any booking product:
   - `SELF_DRIVE`
   - `DRIVER_ONLY`
   - `WITH_DRIVER`
4. On the booking confirmation screen, click **Pay Advance** or **Pay Full**.
5. The GoCars Checkout Modal appears showing:
   - Authoritative amount payable derived server-side.
   - Gateway provider: **Razorpay India Payment Adapter**.
6. Click **Proceed to Payment →**.
7. In the Razorpay payment dialog, enter test instrument details:
   - **Card Number:** `4111 1111 1111 1111`
   - **Expiry:** Any future date (e.g. `12/30`)
   - **CVV:** `123`
   - **OTP:** `123456` (Success simulation)
8. After authorization, the frontend automatically posts to `/api/v1/payments/confirm`.
9. The modal displays **Payment Confirmed & Verified**.
10. The booking status transitions to `CONFIRMED`.
11. General Ledger records balanced debit/credit lines:
    - `DEBIT`: `GATEWAY_RECEIVABLE`
    - `CREDIT`: `ESCROW_HOLDING` / `CUSTOMER_PAYABLE`
    - `CREDIT`: `SECURITY_DEPOSIT_LIABILITY` (if applicable)

### Scenario B: Payment Cancellation or Failure Path
1. On another booking, click **Proceed to Payment →**.
2. When the checkout modal opens, click the **Close (X)** button or simulate failure by entering test card `4000 0000 0000 0002` (Razorpay failure simulation card).
3. Verify that:
   - The booking remains in `AWAITING_PAYMENT` (or `PENDING`).
   - The booking is **never** marked as `CONFIRMED`.
   - **Zero** General Ledger revenue or partner earnings transactions are posted.

### Scenario C: Webhook Replay & Idempotency Check
1. Go to Razorpay Dashboard -> **Webhooks** -> click your webhook -> **Deliveries**.
2. Select the recent `payment.captured` event and click **Resend Webhook**.
3. Inspect backend logs:
   - Backend recognizes the duplicate `event_id`.
   - Returns `{"success": true, "status": "duplicate"}`.
   - **Zero** duplicate General Ledger entries are created.

---

## 7. Cleaning Up Test Data Safely

To reset local disposable test data after completing sandbox testing:
```bash
# In backend virtual environment:
cd backend
source .venv/bin/activate

# Reset to default mock provider in backend/.env:
sed -i '' 's/PAYMENT_GATEWAY_PROVIDER=RAZORPAY/PAYMENT_GATEWAY_PROVIDER=MOCK/' .env

# Run automated tests to verify clean baseline:
PYTHONPATH=backend pytest backend/tests
```
