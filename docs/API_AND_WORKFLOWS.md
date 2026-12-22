# GoCars — API Reference, Roles & Booking Workflows

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs` when the backend is running.

---

## 1. Supported Roles & RBAC Matrix

| Role | Access Scope | Primary Routes |
| :--- | :--- | :--- |
| **`CUSTOMER`** | Browse approved cars, calculate quotes, submit KYC, book (`SELF_DRIVE`, `DRIVER_ONLY`, `WITH_DRIVER`), pay, cancel/refund, view receipts/trips, submit ratings/reviews, manage emergency contacts & support tickets, read notifications | `/api/v1/cars`, `/api/v1/pricing`, `/api/v1/customer/*`, `/api/v1/bookings`, `/api/v1/payments`, `/api/v1/refunds`, `/api/v1/notifications` |
| **`OWNER`** (`CAR_OWNER` normalized to `OWNER`) | Complete owner onboarding, register/update vehicles, upload vehicle photos (max 10) & compliance documents, manage maintenance/availability blocks, view owner bookings, earnings, settlements & payout items | `/api/v1/owner/*`, `/api/v1/partners/me/*`, `/api/v1/documents/*`, `/api/v1/notifications` |
| **`DRIVER`** | Maintain driver profile & license details, inspect unassigned dispatch requests, accept/decline assignments, record vehicle handoff, start/update telemetry/complete trips, record offline cash collection, view earnings & payouts | `/api/v1/drivers/*`, `/api/v1/trips/*`, `/api/v1/partners/me/*`, `/api/v1/notifications` |
| **`ADMIN`** | Approve/reject/suspend customer KYC, owners, vehicles, vehicle documents, and drivers; oversee bookings & dispatch; execute operational sweeps; trigger settlements & payout runs; inspect & retry failed notifications; manage support tickets | `/api/v1/admin/*`, `/api/v1/settlements/*`, `/api/v1/notifications/admin/*` |

Multi-role users can switch active session role via `POST /api/v1/auth/switch-role` (validated strictly against database-derived `allowed_roles`).

---

## 2. Three Booking Products

| Booking Type | Vehicle Required | Driver Required | Financial & Ledger Behavior |
| :--- | :---: | :---: | :--- |
| **`SELF_DRIVE`** | Yes (`car_id`) | No (`driver_id = NULL`) | Owner rental fee + platform commission + refundable security deposit (`LIABILITY_SECURITY_DEPOSIT`). Enforces customer KYC eligibility. |
| **`DRIVER_ONLY`** | No (`car_id = NULL`) | Yes (`driver_id`) | Chauffeur service fee + platform commission; owner entitlement is zero. |
| **`WITH_DRIVER`** | Yes (`car_id`) | Yes (`driver_id`) | Bundled owner rental fee + chauffeur service fee + platform commission + applicable deposit/taxes. |

---

## 3. Core API Route Groups

| Group | Prefix | Key Capabilities |
| :--- | :--- | :--- |
| **Health & Readiness** | `/health`, `/ready` | Liveness probe and safe DB/Alembic/provider readiness diagnostics |
| **Auth** | `/api/v1/auth` | `/register`, `/login` (rate-limited), `/me`, `/switch-role` |
| **Public Catalog** | `/api/v1/cars` | Paginated vehicle search, availability filtering, details, image streaming |
| **Pricing** | `/api/v1/pricing` | Server-authoritative quotes for all 3 booking types (`FULL_100`, `ADVANCE_20`) |
| **Bookings** | `/api/v1/bookings` | Create booking with overlap locking, inspect timeline, cancel with policy calculation |
| **Payments & Webhooks** | `/api/v1/payments`, `/api/v1/webhooks` | Initiate/confirm/simulate payments, idempotent webhook processing, double-entry GL posting |
| **Refunds** | `/api/v1/refunds` | Policy-based refund computation, initiation, and GL reversal |
| **Trips & Dispatch** | `/api/v1/trips`, `/api/v1/drivers` | Dispatch queue, driver claim/assign, handoff verification, telemetry, trip completion, post-trip adjustments |
| **Customer Experience** | `/api/v1/customer` | PostgreSQL KYC submission/status, emergency contacts, trip ratings/reviews, support tickets, receipts |
| **Owner & Fleet** | `/api/v1/owner` | Owner profile onboarding, vehicle registration, photos, compliance docs, availability blocks |
| **Settlements & Payouts** | `/api/v1/settlements`, `/api/v1/partners` | Settlement aggregation, payout batch runs, banking disbursement simulation, UTR reconciliation, partner earnings |
| **Documents** | `/api/v1/documents` | Tenant-isolated upload (5 MB, PDF/PNG/JPEG magic-byte checks), metadata, authorized download |
| **Notifications** | `/api/v1/notifications` | Persistent inbox, unread count, mark read, admin failure visibility & safe retry |
| **Admin Operations** | `/api/v1/admin` | KYC/owner/vehicle/driver review queues, support management, operational sweeper |
