# GoCars — Mobility & Car Rental Platform

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB.svg?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15+-4169E1.svg?style=flat&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0+-D71F00.svg?style=flat&logo=sqlalchemy&logoColor=white)](https://www.sqlalchemy.org/)
[![Alembic](https://img.shields.io/badge/Alembic-f6a7b8c9d0e1-red.svg?style=flat)](https://alembic.sqlalchemy.org/)
[![React](https://img.shields.io/badge/React-19-61DAFB.svg?style=flat&logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0+-3178C6.svg?style=flat&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Backend Tests](https://img.shields.io/badge/Backend%20Tests-903%20Passed-brightgreen.svg)]()
[![Frontend Tests](https://img.shields.io/badge/Frontend%20Tests-69%20Passed-brightgreen.svg)]()
[![Browser E2E](https://img.shields.io/badge/Chrome%20E2E-43%20Scenarios%20Passed-brightgreen.svg)]()

> **Local Demonstration & Mock Provider Notice:** GoCars is verified for local development and demonstration across Customer, Owner, Driver, and Admin workflows. All external providers (Payments, Banking Disbursements, Email/SMTP delivery, SMS, and Object Storage) default strictly to safe local **`MOCK` / `LOCAL`** modes (`NOTIFICATION_LIVE_DELIVERY_ENABLED=false`). No live charges, bank transfers, external emails, SMS messages, or remote database connections occur in the local setup.

---

## Documentation Index

- **[Final Project Handover](docs/FINAL_PROJECT_HANDOVER.md)** — Complete local stabilization & handover guide covering architecture, verified workflow & test metrics, run commands, and the 7-journey demonstration checklist.
- **[Setup & Execution Guide](docs/SETUP_AND_EXECUTION.md)** — Local macOS setup, backend/frontend startup, and Docker Compose stack.
- **[Database, Migrations & Backup/Restore Guide](docs/DATABASE_AND_MIGRATIONS.md)** — PostgreSQL schema, linear Alembic chain (`f6a7b8c9d0e1`), KYC importer, and `pg_dump` / `pg_restore`.
- **[Environment & Deployment Preparation](docs/ENVIRONMENT_AND_DEPLOYMENT.md)** — Backend/frontend environment variables, production fail-fast guards, Docker, and Nginx.
- **[API Reference, Roles & Booking Workflows](docs/API_AND_WORKFLOWS.md)** — Route groups, RBAC across all 4 roles, and all 3 booking models.
- **[Production Integration Readiness Guide](docs/INTEGRATIONS_GUIDE.md)** — Razorpay, Banking/Payouts, Email, SMS, and Cloud Object Storage adapter configuration and activation steps.
- **[Testing, Operations & Known Limitations](docs/TESTING_AND_OPERATIONS.md)** — Test suites, `/health` & `/ready` probes, JSON log masking, rate limiting, and failure retry runbooks.
- **[Architecture Documentation](docs/ARCHITECTURE.md)** — Detailed domain architecture, state machines, and double-entry financial ledger design.

---

## 1. What GoCars Is

**GoCars** is a full-stack car rental and chauffeur-booking platform implemented as a modular monolith (**FastAPI + SQLAlchemy 2.0 + PostgreSQL + Alembic** backend paired with a **React 19 + TypeScript + Vite** frontend). It enforces server-authoritative platform-controlled pricing, row-level booking concurrency control, balanced double-entry accounting (`∑ Debits = ∑ Credits`), and strict role-based access control.

---

## 2. Main Application Features

- **Authentication, Email Verification & OTP:** Argon2id password hashing, JWT issuance, email verification, forgot/reset password links, passwordless Email OTP login, local `/dev/emails` inspection outbox, multi-role switching (`/api/v1/auth/switch-role`), and sliding-window rate limiting on auth routes.
- **Customer KYC:** Driving license and identity submission stored authoritatively in PostgreSQL (`customer_verifications`) with row-level locking, admin approval/rejection, and `SELF_DRIVE` eligibility checks.
- **Landing 3D Showcase & Fleet Discovery:** Three.js / React Three Fiber 3D vehicle showcase (`HeroCarShowcase3D` with WebGL fallback & reduced-motion support), vehicle-specific verified photo galleries (`car_image_review_status`), paginated public catalog filtering (city, make, category, max daily rate, fuel, transmission, seating), and verified chauffeur discovery.
- **Booking, Dynamic Pricing & Demo Checkout:** Server-authoritative multi-tier quotes (`pricing_configurations`: hourly/daily/weekly rates, mileage allowance, extra-km tariffs, add-ons, taxes, security deposit), interval conflict locking, simulated Demo Payment Gateway supporting `SUCCESS`, `FAILED`, `CANCELLED`, and `PENDING` outcomes + retries (`FULL_100` & `ADVANCE_20`), tiered cancellation fees, self-service **Process Demo Refund**, and persisted refund receipts (`GET /api/v1/refunds/booking/{id}`).
- **Dispatch, Handoff & Trip Execution:** Driver dispatch queue, assignment/acceptance, pre- and post-trip vehicle handoff verification (customer/driver for `SELF_DRIVE`/`WITH_DRIVER`, omitted cleanly on `DRIVER_ONLY`), odometer & GPS telemetry events, damage/additional charges, and offline cash reconciliation.
- **Settlements, Payouts & Double-Entry Ledger:** Immutable General Ledger, completed-only owner/driver earnings summaries, automatic settlement batching into Payout Runs, simulated banking disbursements, and bank reference reconciliation.
- **Customer Support, Notifications & Admin Operations:** Support ticket threads & triage, persistent email/SMS notification inbox with failed-delivery inspection & retry, operational payment/reconciliation sweeper, and full admin review queues.

---

## 3. User Roles & Supported Booking Models

### Supported Roles
1. **Customer (`CUSTOMER`)** — Discovery, KYC, bookings, payments, cancellations/refunds, trip receipts & reviews, emergency contacts, support tickets, notifications.
2. **Car Owner (`OWNER`, normalizing legacy `CAR_OWNER`)** — Onboarding, vehicle listings, photos & compliance docs, availability blocks, booking visibility, earnings & payouts.
3. **Driver (`DRIVER`)** — Profile & license onboarding, dispatch claiming, trip handoff/telemetry/completion, offline cash recording, earnings & payouts.
4. **Administrator (`ADMIN`)** — KYC/owner/vehicle/driver approvals, booking/support oversight, operational sweeps, settlements & payout runs, failed notification retries.

### Core Booking Models (Platform-Controlled Pricing)
Pricing is strictly platform-controlled via `pricing_configurations` and `PricingService`; vehicle owners cannot independently set platform rental prices.

| Booking Type | Vehicle (`car_id`) | Driver (`driver_id`) | Summary |
| :--- | :---: | :---: | :--- |
| **`SELF_DRIVE`** | Required | `null` | Customer rents and drives a car; enforces customer KYC eligibility and tracks refundable security deposit (`LIABILITY_SECURITY_DEPOSIT`). |
| **`DRIVER_ONLY`** | `null` | Required | Customer hires a verified chauffeur for their own vehicle; owner entitlement is zero. |
| **`WITH_DRIVER`** | Required | Required | Bundled vehicle + chauffeur booking splitting owner rental fee, chauffeur fee, platform commission, and taxes. |

---

## 4. Technology Stack & Architecture

- **Backend:** Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic (head `f6a7b8c9d0e1`, 14 revisions), `psycopg` / `psycopg2-binary`, Argon2id (`argon2-cffi`), JWT (`pyjwt`), Uvicorn.
- **Database:** PostgreSQL 15+ (Supabase-compatible PostgreSQL; Docker uses `postgres:17-alpine`).
- **Frontend:** React 19, TypeScript 6, Vite 8, React Router DOM, Three.js (`three` / `@types/three`), Axios (`X-Request-ID` & Bearer JWT interceptors), `oxlint`.

```
React 19 + TypeScript SPA (Vite / Nginx)
        │ Axios (JWT Bearer + X-Request-ID)
        ▼
FastAPI Modular Monolith (Security Headers, CORS, Rate Limiter, Structured JSON Logs)
        │
        ├── API Routes & RBAC Dependencies (/api/v1/*, /health, /ready)
        ├── Domain Services (Booking, Pricing, Payment, Refund, Dispatch, Trip,
        │                    Verification, Owner, Settlement, Payout, Support, Notification)
        ├── Repositories & Adapter Gateways (Razorpay/Mock, Banking/Mock, Email/SMS/Mock, Storage)
        └── SQLAlchemy 2.0 ORM ──▶ PostgreSQL (32 tables, SELECT FOR UPDATE, Balanced GL)
```

---

## 5. Repository Structure

```text
gocars/
├── backend/
│   ├── alembic/versions/     # 14 linear Alembic migrations (head: f6a7b8c9d0e1)
│   ├── app/
│   │   ├── api/              # FastAPI routers (routes/* and v1/*)
│   │   ├── core/             # config, security, logging_config, rate_limit, error_handlers
│   │   ├── db/               # SQLAlchemy engine, Base, SessionLocal
│   │   ├── dependencies/     # JWT auth, RBAC guards, transaction savepoint dependency
│   │   ├── gateways/         # Payment, banking, and notification adapter interfaces & mocks
│   │   ├── models/           # 32 SQLAlchemy 2.0 ORM models
│   │   ├── repositories/     # Booking, payment, and settlement repositories
│   │   ├── schemas/          # Pydantic v2 request/response DTOs
│   │   └── services/         # Modular domain services
│   ├── tests/                # 903 automated pytest tests
│   ├── scripts/              # Local demo data & pricing seed scripts (`seed_demo_cars.py`, `seed_pricing_configurations.py`)
│   ├── Dockerfile            # Non-root Python 3.11-slim backend image
│   └── .env.example          # Complete documented backend environment template
├── frontend/
│   ├── src/                  # React 19 pages, layouts, components, context, routes, api, types
│   ├── test/                 # 69 unit/contract tests + Chrome E2E suites (e2e_task12_closure.mjs, e2e_task11_walkthrough.mjs, e2e_task10_complete.mjs, e2e_task9_complete_verification.mjs, e2e_browser_runner.mjs)
│   ├── Dockerfile            # Multi-stage Node 20 -> Nginx Alpine frontend image
│   ├── nginx.conf            # SPA routing, gzip, security headers, /health probe
│   └── .env.example          # Public VITE_* variables only (zero secrets)
├── docs/                     # Handover, architecture, setup, DB, deployment, integrations & ops guides
├── scripts/migration/        # KYC JSON-to-DB importer + Stage 3B runbooks (local only; not executed)
└── docker-compose.yml        # Reproducible 3-service stack: postgres, backend, frontend
```

---

## 6. Local Setup, Configuration & Startup (macOS)

### Environment Configuration
```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```
- **`backend/.env`**: Set your local PostgreSQL `DATABASE_URL` (URL-encode special password characters). External providers default safely to `MOCK` / `LOCAL`. Production mode enforces fail-fast validation via `Settings.validate_production_configuration()` (see [docs/ENVIRONMENT_AND_DEPLOYMENT.md](docs/ENVIRONMENT_AND_DEPLOYMENT.md)).
- **`frontend/.env`**: Contains only public `VITE_*` variables (`VITE_API_BASE_URL=http://localhost:8000`, `VITE_APP_ENV=development`). Never place secrets in `frontend/.env`.

### PostgreSQL & Alembic Migrations
```bash
# Create local database (skip if already created)
createdb gocars

# Inspect single head and linear migration history
.venv/bin/alembic -c backend/alembic.ini heads
.venv/bin/alembic -c backend/alembic.ini history

# Check applied revision and upgrade to head (f6a7b8c9d0e1)
.venv/bin/alembic -c backend/alembic.ini current
.venv/bin/alembic -c backend/alembic.ini upgrade head

# Optional: seed local showcase fleet & pricing configurations (local dev DB only)
PYTHONPATH=backend .venv/bin/python backend/scripts/seed_demo_cars.py
PYTHONPATH=backend .venv/bin/python backend/scripts/seed_pricing_configurations.py
```

### Backend Setup & Startup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```
- API root: `http://127.0.0.1:8000`
- Health & Readiness: `http://127.0.0.1:8000/health`, `http://127.0.0.1:8000/ready`
- **API Documentation:** Swagger UI at `http://127.0.0.1:8000/docs` | ReDoc at `http://127.0.0.1:8000/redoc`

### Accessing Roles & Using Demo Payment Flow Locally
- **Customer / Owner / Driver:** Register fresh local accounts through `/register` (selecting Customer, **Attach my car** for Owner, or **Drive with GoCars** for Driver), or inspect local verification/OTP emails at `http://127.0.0.1:5173/dev/emails`. Multi-role accounts can switch active portals via the top navbar role selector (`CUSTOMER` / `OWNER` / `DRIVER`).
- **Administrator:** Promote an existing local user's `role` to `'ADMIN'` directly in local PostgreSQL for admin dashboard evaluation (`/admin/dashboard`, `/admin/owners`, `/admin/cars`, `/admin/drivers`, `/admin/customers`, `/admin/bookings`, `/admin/settlements`, `/admin/payouts`, `/admin/operations`, `/admin/support`), never committing credentials to the repo.
- **Demo Payment Flow:** When checking out (`SELF_DRIVE`, `DRIVER_ONLY`, or `WITH_DRIVER`), click **Confirm Booking** → **Proceed to Demo Gateway Authorization**, choose a demo method (Demo Card / UPI / Wallet), select `SUCCESS`, `FAILED`, `CANCELLED`, or `PENDING`, and submit. Only `SUCCESS` captures funds and transitions the booking to `CONFIRMED`.
- **Optional SMTP/OTP Env Overrides (`backend/app/core/config.py`):** In local mode, verification/reset/OTP emails record to `dev_email_outbox` automatically without setting `SMTP_*`; configuring real `SMTP_HOST`/`SMTP_PORT` is only needed for external mail relay testing.

### Frontend Setup & Startup
In a second terminal:
```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```
- Web UI: `http://127.0.0.1:5173`

### Docker Compose Stack (3 Services: PostgreSQL + Backend + Frontend)
```bash
docker compose config --quiet
docker compose up --build -d
docker compose exec backend alembic -c /app/alembic.ini upgrade head
docker compose ps
docker compose down
```
See [docs/SETUP_AND_EXECUTION.md](docs/SETUP_AND_EXECUTION.md) for complete setup details.

---

## 7. Test Execution & Verified Results

Always run backend tests against an isolated local test database (never production):

```bash
# Backend full suite (isolated local test DB)
DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_test_20261110" \
  PYTHONPATH=backend .venv/bin/pytest backend/tests/

# Frontend unit & contract tests, lint, and production build
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build

# Live Chrome E2E suites (requires local backend :8000, frontend :5173, headless Chrome CDP :9222)
node frontend/test/e2e_task12_closure.mjs
node frontend/test/e2e_task11_walkthrough.mjs
node frontend/test/e2e_task10_complete.mjs
node frontend/test/e2e_task9_complete_verification.mjs
node frontend/test/e2e_browser_runner.mjs
```

| Verification Check | Collected | Passed | Failed | Skipped | Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Backend Pytest Suite** | 903 | 903 | 0 | 0 | Isolated local DB `gocars_restore_test_20261110` |
| **Frontend Unit & Contract Tests** | 69 | 69 | 0 | 0 | 13 suites via Node native test runner |
| **Frontend Linter (`oxlint`)** | 112 files | 0 errors | 0 | — | 57 non-blocking warnings |
| **Frontend Production Build** | — | 0 errors | 0 | — | `tsc -b && vite build` (`267 ms`) |
| **Chrome Task 12 Closure Suite** | 7 | 7 | 0 | 0 | All 3 products, 4 outcomes, refund, payouts & RBAC |
| **Chrome Task 11 Walkthrough** | 6 | 6 | 0 | 0 | Full multi-role walkthrough + price filter |
| **Chrome Task 10 E2E Suite** | 7 | 7 | 0 | 0 | 3D landing, galleries, dynamic pricing, demo checkout, OTP |
| **Chrome Task 9 E2E Suite** | 7 | 7 | 0 | 0 | Responsive drawer, dispatch, trips, admin sweeps |
| **Chrome Baseline E2E Suite** | 16 | 16 | 0 | 0 | Cross-role journeys, KYC, support & notifications |

See [`docs/FINAL_PROJECT_HANDOVER.md`](docs/FINAL_PROJECT_HANDOVER.md) for the step-by-step **7-Journey Final Demonstration Checklist**.

---

## 8. Backup & Restore Procedures

```bash
# Logical backup (custom format)
pg_dump --format=custom --no-owner --no-privileges \
  --file="backups/gocars_$(date +%Y%m%d_%H%M%S).dump" "$DATABASE_URL"

# Restore into a clean isolated target database
createdb gocars_restore_verification
pg_restore --no-owner --no-privileges --exit-on-error \
  --dbname="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_verification" \
  backups/gocars_YYYYMMDD_HHMMSS.dump
```
Full database, backup, and KYC JSON-to-PostgreSQL migration instructions are in [docs/DATABASE_AND_MIGRATIONS.md](docs/DATABASE_AND_MIGRATIONS.md).

---

## 9. Production Integration Requirements & Known Limitations

### Production Integration Requirements
Before serving live traffic, configure real credentials and activate production adapters documented in [docs/INTEGRATIONS_GUIDE.md](docs/INTEGRATIONS_GUIDE.md):
- **Payments:** Razorpay live keys (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) and HTTPS webhook registration.
- **Payout Disbursements:** Live banking/RazorpayX adapter (`BANKING_PROVIDER_MODE=RAZORPAYX|BANK_API`) with HMAC webhook verification.
- **Notifications:** SMTP/AWS SES for Email and Twilio/MSG91 (with DLT templates) for SMS (`NOTIFICATION_LIVE_DELIVERY_ENABLED=true`).
- **Storage:** S3/GCS private bucket for KYC/compliance documents and CDN-backed storage for vehicle photos.

### Known Limitations
1. Live Razorpay payment processing is not activated (runs in `MOCK` mode locally).
2. Live banking payout disbursement is not activated (runs in `MOCK` mode locally).
3. Live email and SMS transmission is not activated (persisted in DB with `MOCK` adapters locally).
4. Cloud object storage (S3/GCS) is not activated (documents and vehicle images use `LOCAL` disk storage).
5. Auth rate limiting uses an in-memory sliding window per worker; multi-replica production deployments require Redis or edge gateway rate limiting.
6. Native iOS and Android applications are not included (responsive web SPA only).
7. Live WebSocket GPS coordinate streaming is not included (uses HTTP telemetry ping endpoints).

---

## Author

- **Name:** UGGGINA YESWANTH NARASAYYA NAIDU
- **Role:** Python Developer
- **GitHub:** [https://github.com/yeswanth412](https://github.com/yeswanth412)
- **LinkedIn:** [https://www.linkedin.com/in/yeswanth-uggina/](https://www.linkedin.com/in/yeswanth-uggina/)
