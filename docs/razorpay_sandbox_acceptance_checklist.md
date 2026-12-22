# GoCars Razorpay Sandbox Acceptance Checklist

**Owner / Operator Execution Form**  
**Purpose:** Evidence-based acceptance checklist for the project owner to validate the GoCars payment gateway integration under Razorpay Test Mode without modifying source code.

---

## 1. Test Tier Key

Each acceptance scenario indicates whether it is validated through automated tests or requires an interactive browser session with Razorpay Test Mode:
- `[AUTOMATED]` — Formally covered by existing pytest and vitest regression suites.
- `[MANUAL SANDBOX]` — Requires the project owner to execute with authorized Razorpay Test Mode keys in the browser.

---

## 2. Prerequisites & Environment Setup

- [ ] **[MANUAL SANDBOX]** Razorpay Dashboard is toggled to **Test Mode** (orange badge).
- [ ] **[MANUAL SANDBOX]** Test Key ID (`rzp_test_...`) and Secret are generated from **Account & Settings -> API Keys**.
- [ ] **[MANUAL SANDBOX]** Webhook Secret is generated and configured in **Account & Settings -> Webhooks**.
- [ ] **[MANUAL SANDBOX]** Local `backend/.env` has `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` and the test keys configured.
- [ ] **[AUTOMATED]** Automated check: `curl -s http://localhost:8000/api/v1/payments/config` returns `"provider": "RAZORPAY"` and `"sandbox_mode": true`.
- [ ] **[AUTOMATED]** Automated check: Zero private keys (`RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) appear in public API response.

---

## 3. Acceptance Scenarios & Criteria

### Scenario 1: Successful Payment Authorization & Capture
- **Tier:** `[MANUAL SANDBOX]`
- **Action:**
  1. Log in to frontend as a customer (`http://localhost:5173`).
  2. Create a booking (`SELF_DRIVE`, `DRIVER_ONLY`, or `WITH_DRIVER`).
  3. Click **Proceed to Payment →** in the checkout modal.
  4. Use Razorpay Test Card `4111 1111 1111 1111`, any future expiry (e.g. `12/30`), CVV `123`, and OTP `123456`.
- **Pass Criteria:**
  - [ ] Razorpay modal displays "Payment Successful".
  - [ ] Frontend transitions to "Payment Confirmed & Verified" screen.
  - [ ] Booking status transitions to `CONFIRMED`.
  - [ ] Backend terminal logs show `CONFIRM_ONLINE_PAYMENT_SUCCESS` with status `SUCCESSFUL`.
- **Evidence to Record:**
  - Booking ID: `______________________________________`
  - Gateway Order ID (e.g. `order_...`): `______________________________________`
  - Gateway Payment ID (e.g. `pay_...`): `______________________________________`
  - Status observed: `CONFIRMED`

---

### Scenario 2: Failed or Cancelled Payment Handling
- **Tier:** `[MANUAL SANDBOX]`
- **Action:**
  1. Initiate checkout for a new booking.
  2. When the payment modal opens, either close the window (simulate cancellation) OR enter Razorpay failing test card `4000 0000 0000 0002` with OTP `123456`.
- **Pass Criteria:**
  - [ ] Razorpay modal reports payment failure/cancellation.
  - [ ] Booking status remains in `AWAITING_PAYMENT` or `PENDING`.
  - [ ] Booking is **never** marked as `CONFIRMED`.
  - [ ] No General Ledger earnings or platform fee entries are created.
- **Evidence to Record:**
  - Booking ID: `______________________________________`
  - Observed Booking Status: `AWAITING_PAYMENT`

---

### Scenario 3: Cryptographic Signature Tampering Rejection
- **Tier:** `[AUTOMATED]` (Covered in `test_razorpay_signature_validation_and_tamper_rejection`)
- **Criteria:**
  - [ ] Tampered signature strings are rejected by `RazorpayGatewayAdapter.verify_payment`.
  - [ ] Backend returns `signature verification failed` error without posting ledger entries.

---

### Scenario 4: Webhook Signature Verification & Delivery
- **Tier:** `[MANUAL SANDBOX]` (via tunnel) & `[AUTOMATED]` (via `test_razorpay_webhook_signature_rejection`)
- **Action:**
  1. Trigger a successful payment in Razorpay Test Mode.
  2. Razorpay delivers `payment.captured` webhook to `/api/v1/webhooks/razorpay`.
- **Pass Criteria:**
  - [ ] Webhook handler verifies HMAC-SHA256 signature using `RAZORPAY_WEBHOOK_SECRET` against raw request bytes.
  - [ ] HTTP response is `200 OK` with `{"success": true, "status": "processed"}`.
  - [ ] Tampered webhook payloads return `400 Bad Request`.

---

### Scenario 5: Webhook Event Deduplication & Replay Protection
- **Tier:** `[MANUAL SANDBOX]` & `[AUTOMATED]` (Covered in `test_webhook_deduplication_does_not_duplicate_financials`)
- **Action:**
  1. In Razorpay Dashboard -> Webhooks -> Deliveries, click **Resend Webhook** on a delivered `payment.captured` event.
- **Pass Criteria:**
  - [ ] Backend detects duplicate `event_id`.
  - [ ] Returns `200 OK` with `{"success": true, "status": "duplicate"}`.
  - [ ] **Zero** duplicate General Ledger transactions are generated.

---

### Scenario 6: Operational Reconciliation Sweep
- **Tier:** `[AUTOMATED]` (Covered in `test_operational_sweep_record_level_isolation`)
- **Action:**
  1. Run operational sweeper script:
     ```bash
     python backend/scripts/operational_reconcile_and_expire.py --expiry-limit 50 --audit-limit 50
     ```
- **Pass Criteria:**
  - [ ] Script executes bounded sweep and outputs structured JSON audit report.
  - [ ] Expired pending payments (>15 min) are safely expired.
  - [ ] Isolated errors on individual records do not abort the sweep.
  - [ ] Zero secret leakage in CLI output or logs.

---

### Scenario 7: Cross-Customer Authorization Barrier
- **Tier:** `[AUTOMATED]` (Covered in `test_cross_customer_authorization_barrier_on_booking_and_payment`)
- **Criteria:**
  - [ ] Customer B attempting to initiate payment on Customer A's booking returns `403 Forbidden` (`Access forbidden: you are not the customer for this booking`).
  - [ ] Customer B attempting to view Customer A's booking returns `403 Forbidden` or `404 Not Found`.

---

### Scenario 8: General Ledger Double-Entry Balance
- **Tier:** `[AUTOMATED]` (Covered in `test_balanced_general_ledger_postings_with_security_deposit`)
- **Criteria:**
  - [ ] For every completed transaction, `sum(debit) == sum(credit)`.
  - [ ] Debits posted to `GATEWAY_RECEIVABLE` balance exactly with credits to `ESCROW_HOLDING` and `CUSTOMER_PAYABLE`.

---

### Scenario 9: Security Deposit Liability Isolation
- **Tier:** `[AUTOMATED]` (Covered in `test_security_deposit_isolated_from_revenue_and_earnings`)
- **Criteria:**
  - [ ] Security deposits are credited to `LIABILITY_CUSTOMER_HOLD` / Escrow.
  - [ ] Security deposits are never posted to Platform Revenue or Owner/Driver Earnings.

---

## 4. Overall Sandbox Acceptance Outcome

Upon completing the manual scenarios above, select the final outcome:

- [ ] **ACCEPTED:** All manual and automated checks passed. Test Mode order IDs, payment IDs, and signatures match authoritative backend records.
- [ ] **DEFECT IDENTIFIED:** A specific defect occurred (record exact error, request ID, and steps below).

**Acceptance Sign-Off:**  
- **Tester Name:** `______________________________________`  
- **Date:** `____________________`  
- **Outcome:** `[  ] ACCEPTED   [  ] BLOCKED`
