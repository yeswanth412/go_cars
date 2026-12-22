# GoCars — System Architecture & Technical Specifications

This document outlines the architecture, domain models, financial ledger design, and engineering decisions implemented in the **GoCars** mobility and vehicle rental platform.

---

## Table of Contents
1. [High-Level System Architecture](#1-high-level-system-architecture)
2. [Booking Lifecycle & Product Workflows](#2-booking-lifecycle--product-workflows)
3. [Financial Ledger & Settlement Architecture](#3-financial-ledger--settlement-architecture)
4. [Vehicle Image Management Subsystem](#4-vehicle-image-management-subsystem)
5. [Core Architectural Concepts & Request Lifecycle](#5-core-architectural-concepts--request-lifecycle)
6. [Engineering Decisions & Technical Limitations](#6-engineering-decisions--technical-limitations)

---

## 1. High-Level System Architecture

GoCars is structured as a decoupled single-page application (SPA) communicating with an asynchronous REST API backend backed by an ACID-compliant relational database.

```mermaid
flowchart TD
    subgraph ClientLayer ["Client Layer (Frontend SPA)"]
        UI["React 19 + TypeScript (Vite)"]
        AxiosClient["Axios HTTP Client\n(X-Request-ID, Bearer JWT)"]
        UI --> AxiosClient
    end

    subgraph APILayer ["FastAPI Application (Port 8000)"]
        Middleware["Middleware Pipeline\n(RequestID, CORS)"]
        Router["API Routers\n(/cars, /bookings, /payments, /owner, /drivers, /admin)"]
        Security["Auth & Dependencies\n(JWT Verification, RequireRole, Session/Tx Savepoints)"]
        
        AxiosClient -->|HTTP / JSON| Middleware
        Middleware --> Router
        Router --> Security
    end

    subgraph ServiceLayer ["Domain Service Layer"]
        CarSvc["CarService & CarImageService"]
        BookingSvc["BookingService & TripService"]
        PricingSvc["PricingService & FinancialCalculator"]
        PaymentSvc["PaymentService & RefundService"]
        SettlementSvc["SettlementService"]
        IdempotencySvc["IdempotencyService"]

        Security --> CarSvc
        Security --> BookingSvc
        Security --> PricingSvc
        Security --> PaymentSvc
        Security --> SettlementSvc
        Security --> IdempotencySvc
    end

    subgraph DataAccessLayer ["Data Access & Storage"]
        Repos["Repositories\n(BookingRepo, PaymentRepo, SettlementRepo)"]
        ORM["SQLAlchemy 2.0 ORM\n(Mapped Entities, selectinload)"]
        DiskStorage[("Local File Storage\nbackend/storage/cars/")]
        DB[("PostgreSQL 15+\n(18 Tables, Indexes, Constraints)")]

        CarSvc --> DiskStorage
        CarSvc --> ORM
        BookingSvc --> Repos
        PaymentSvc --> Repos
        SettlementSvc --> Repos
        PricingSvc --> ORM
        IdempotencySvc --> ORM
        
        Repos --> ORM
        ORM -->|psycopg2 / SQL| DB
    end
```

### Architectural Tiers:
1. **Frontend Client**: React 19 single-page application built with TypeScript and Vite. All HTTP calls pass through an Axios interceptor attaching request tracing headers (`X-Request-ID`) and Bearer JWT tokens.
2. **FastAPI Application**: Exposes versioned JSON endpoints (`/api/v1/*`). Enforces input validation using Pydantic v2 schemas and maps exceptions to structured error responses.
3. **Authentication & Authorization**: Decodes signed JWT tokens and validates user roles (`CUSTOMER`, `OWNER`, `DRIVER`, `ADMIN`) using FastAPI dependency injection (`RequireRole`). The canonical vehicle owner role is `OWNER`. For backward compatibility with earlier schemas and test fixtures, the legacy role `CAR_OWNER` is supported via transparent normalization at the authentication and dependency boundary.
4. **Domain Service Layer**: Encapsulates all business rules, pricing algorithms, state machine transitions, and financial ledger calculations.
5. **Data Access & Storage**: Employs SQLAlchemy 2.0 with explicit transactions and savepoints. Relational data resides in PostgreSQL; uploaded image binaries reside on the filesystem.

---

## 2. Booking Lifecycle & Product Workflows

GoCars models three distinct mobility products within a unified state machine:
- **`SELF_DRIVE`**: Customer rents and operates the vehicle directly.
- **`DRIVER_ONLY`**: Customer hires a verified chauffeur; vehicle ownership entitlement is zero.
- **`WITH_DRIVER`**: Bundled package combining vehicle rental and chauffeur service.

```mermaid
stateDiagram-v2
    [*] --> PENDING: Customer creates reservation\n(Initial status; interval locked)

    PENDING --> CONFIRMED: Payment Confirmed (Standard Flow)\n(Atomic Ledger Journal Entry Posted)
    PENDING --> AWAITING_PAYMENT: Payment Order Created\n(Supported intermediate state)
    PENDING --> CANCELLED: Customer cancels / Payment window expires

    AWAITING_PAYMENT --> CONFIRMED: Payment Confirmed\n(Atomic Ledger Journal Entry Posted)
    AWAITING_PAYMENT --> CANCELLED: Customer cancels / Payment window expires

    state CONFIRMED {
        [*] --> ReadyToStart: SELF_DRIVE (No driver required)
        [*] --> Unassigned: WITH_DRIVER / DRIVER_ONLY
        Unassigned --> Claimed: Driver claims booking\n(/api/v1/drivers/me/bookings/{id}/claim)
        Claimed --> ReadyToStart
    }

    CONFIRMED --> IN_PROGRESS: Trip Started (amount_due == 0)\n(Customer starts SELF_DRIVE;\nAssigned driver starts chauffeur trips)
    CONFIRMED --> CANCELLED: Customer/Admin cancels before trip\n(RefundService calculates return & reverses hold)

    IN_PROGRESS --> COMPLETED: Destination Reached\n(Customer completes SELF_DRIVE;\nAssigned driver completes chauffeur trips)
    
    COMPLETED --> [*]
    CANCELLED --> [*]

    note right of IN_PROGRESS
        Mid-trip cancellation is not supported
        (IN_PROGRESS cannot transition to CANCELLED)
    end note
```

### Resource Requirements Matrix

| Booking Product | `car_id` at Creation | `driver_id` at Creation | `driver_id` at Trip Start | Financial Allocations |
| :--- | :---: | :---: | :---: | :--- |
| **`SELF_DRIVE`** | **Required** (UUID) | Strictly `null` | Strictly `null` | Vehicle owner rental income, platform commission, refundable security deposit escrow hold. |
| **`DRIVER_ONLY`** | Strictly `null` | Initialized `null` | **Required** (Assigned via claim) | Chauffeur trip earnings, platform commission. Zero vehicle owner entitlement. |
| **`WITH_DRIVER`** | **Required** (UUID) | Initialized `null` | **Required** (Assigned via claim) | Vehicle owner rental fee, chauffeur service fee, platform commission, applicable taxes. |

### Availability & Overlap Protection
Vehicle and driver availability is enforced by interval conflict queries (`CarService.check_availability`, `BookingService.create_booking`, and `DriverService.claim_booking`). A car or driver is blocked if any overlapping booking exists in blocking states:
- `PENDING`
- `AWAITING_PAYMENT`
- `CONFIRMED`
- `IN_PROGRESS`

Terminal states (`CANCELLED`, `COMPLETED`) immediately release availability for future reservations.

### State Transition Matrix

| Origin Status | Allowed Next Statuses | Disallowed Next Statuses | Notes & Invariants |
| :--- | :--- | :--- | :--- |
| **`PENDING`** | `CONFIRMED`, `AWAITING_PAYMENT`, `CANCELLED` | `IN_PROGRESS`, `COMPLETED` | Initial state. Can transition directly to `CONFIRMED` upon payment, or `CANCELLED` on customer request or sweep timeout. |
| **`AWAITING_PAYMENT`** | `CONFIRMED`, `CANCELLED` | `IN_PROGRESS`, `COMPLETED` | Supported pre-confirmation state. Transitions to `CONFIRMED` on payment or `CANCELLED` on expiration/customer cancel. |
| **`CONFIRMED`** | `IN_PROGRESS`, `CANCELLED` | `PENDING`, `AWAITING_PAYMENT`, `COMPLETED` | Chauffeur products must be claimed by a verified driver before starting. Cannot jump directly to `COMPLETED`. |
| **`IN_PROGRESS`** | `COMPLETED` | `PENDING`, `AWAITING_PAYMENT`, `CONFIRMED`, `CANCELLED` | Requires `amount_due == 0.00`. Mid-trip cancellation is explicitly disallowed. |
| **`COMPLETED`** | *None (Terminal)* | All | Terminal state. Cannot be reopened, cancelled, or modified. |
| **`CANCELLED`** | *None (Terminal)* | All | Terminal state. Cannot be resurrected. |

---

## 3. Financial Ledger & Settlement Architecture

Financial integrity is governed by an immutable **double-entry general ledger**. Every financial event (payment, fee split, refund, payout) is recorded as a balanced transaction where total debits equal total credits.

```mermaid
erDiagram
    ChartOfAccounts ||--o{ FinancialTransactionLine : "categorizes"
    FinancialTransaction ||--|{ FinancialTransactionLine : "contains (sum debit == sum credit)"
    Booking ||--o{ FinancialTransaction : "records"
    Booking ||--o{ Payment : "receives"
    Booking ||--o{ Refund : "issues"
    Payment ||--o{ RefundAllocation : "funded by"
    Refund ||--|{ RefundAllocation : "allocated across"
    Payment ||--o| FinancialTransaction : "generates"
    Refund ||--o| FinancialTransaction : "generates"
    
    Settlement ||--|{ SettlementItem : "bundles"
    Settlement ||--o{ SettlementAdjustment : "applies"
    FinancialTransactionLine ||--o| SettlementItem : "settled via"
    
    IdempotencyRecord ||--o| Payment : "protects"
    ProcessedWebhookEvent ||--o| Payment : "verifies"

    ChartOfAccounts {
        string account_code PK
        string name
        string account_type
        string normal_balance
    }

    FinancialTransaction {
        uuid id PK
        uuid booking_id FK
        uuid payment_id FK
        uuid refund_id FK
        string transaction_type
        string reference_id
    }

    FinancialTransactionLine {
        uuid id PK
        uuid transaction_id FK
        string account_code FK
        decimal debit_amount
        decimal credit_amount
        string party_type
        int party_id
    }

    Settlement {
        uuid id PK
        int recipient_id FK
        string recipient_type
        decimal gross_amount
        decimal deductions_amount
        decimal net_amount
        string status
    }
```

### The 10 Authoritative Accounts
The platform operates on an immutable Chart of Accounts (COA):

| Account Code | Type | Normal Balance | Purpose |
| :--- | :--- | :---: | :--- |
| `ASSET_CASH_GATEWAY` | Asset | Debit | Funds received and held in payment gateway accounts. |
| `ASSET_AR_DRIVER` | Asset | Debit | Receivables owed by drivers (e.g. offline cash collections). |
| `ASSET_AR_OWNER` | Asset | Debit | Receivables owed by vehicle owners. |
| `LIABILITY_CUSTOMER_HOLD` | Liability | Credit | Unearned customer funds held in escrow prior to trip execution. |
| `LIABILITY_SECURITY_DEPOSIT` | Liability | Credit | Customer security deposit held in trust; strictly isolated from revenue. |
| `LIABILITY_TAX_PAYABLE` | Liability | Credit | Accrued GST/taxes owed to tax authorities. |
| `LIABILITY_OWNER_PAYABLE` | Liability | Credit | Cleared funds payable to vehicle owners. |
| `LIABILITY_DRIVER_PAYABLE` | Liability | Credit | Cleared funds payable to chauffeurs. |
| `REVENUE_PLATFORM_COMMISSION`| Revenue | Credit | Recognized platform commission fees. |
| `EXPENSE_PROMOTIONAL_SUBSIDY`| Expense | Debit | Platform-funded discounts and promotional subsidies. |

### The Double-Entry Balance Invariant
Every transaction posted by `LedgerService` executes an atomic validation check:
$$\sum \text{Debit Amounts} = \sum \text{Credit Amounts}$$
If an unbalanced transaction is attempted, database constraints or application validation reject the transaction with an `ImmutableLedgerError`.

### Payment Gateway Abstraction & Demo Status
```
                    ┌─────────────────────────┐
                    │  PaymentGatewayAdapter  │
                    │   (Abstract Interface)  │
                    └────────────┬────────────┘
                                 │
                 ┌───────────────┴───────────────┐
                 ▼                               ▼
    ┌─────────────────────────┐     ┌─────────────────────────┐
    │   MockPaymentGateway    │     │  RazorpayGatewayAdapter │
    │   (Active Demo Mode)    │     │  (Inactive / Reference) │
    └─────────────────────────┘     └─────────────────────────┘
```
- **Active Demo Gateway (`MockPaymentGateway`)**: Resolved by `get_gateway_adapter()` when `settings.payment_gateway_provider == "MOCK"`. Operates strictly in-memory with simulated order generation, instant payment confirmation, and simulated decline flows (`fail_card_declined`).
- **Inactive Production Adapter (`RazorpayGatewayAdapter`)**: Retained in `backend/app/gateways/razorpay.py` implementing `PaymentGatewayAdapter`. It remains inactive and unconfigured in the local demo environment (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` are not set).
- **No Real Transactions**: The GoCars demo setup processes no real financial transactions, contacts no external banking networks, and requires no merchant onboarding credentials. All customer payments, fees, and refunds are simulated within the local database ledger.

---

## 4. Vehicle Image Management Subsystem

The vehicle media subsystem provides authenticated photo management for owners and cached public image delivery for customers.

```mermaid
sequenceDiagram
    autonumber
    actor Owner as Vehicle Owner
    participant UI as React Frontend
    participant API as FastAPI (/api/v1)
    participant Svc as CarImageService
    participant Disk as Local Storage (backend/storage/cars/)
    participant DB as PostgreSQL (car_images)
    actor Customer as Public Visitor

    Owner->>UI: Select vehicle photos (JPEG, PNG, WebP)
    UI->>UI: Preview selected files, validate size (<=5MB)
    Owner->>UI: Submit upload
    UI->>API: POST /api/v1/owner/cars/{car_id}/images (Multipart, Bearer JWT)
    
    API->>Svc: Validate ownership & quota (max 10 photos)
    Svc->>Svc: Validate magic signatures (\xff\xd8\xff, \x89PNG, RIFF..WEBP)
    
    loop For each validated file
        Svc->>Disk: Write binary to backend/storage/cars/{car_id}/{image_id}.ext
        Svc->>DB: Insert CarImage metadata (is_primary enforced by partial index)
    end
    
    DB-->>API: Commit transaction & return image metadata
    API-->>UI: 201 Created (CarImageResponse list)
    
    Customer->>UI: Browse /cars or view /cars/{car_id}
    UI->>API: GET /api/v1/cars/{car_id}/images/{image_id}
    API->>Disk: Read binary from disk
    API-->>UI: 200 OK FileResponse (Cache-Control: public, max-age=86400)
    UI-->>Customer: Render cover photo on card & gallery thumbnails on details
```

### Primary Image Invariant
At the database level, a PostgreSQL partial unique index ensures only one primary image per vehicle:
```sql
CREATE UNIQUE INDEX uq_car_images_primary_per_car 
ON car_images (car_id) 
WHERE is_primary = TRUE;
```
If an owner deletes the current primary image, `CarImageService` automatically identifies and promotes the next available photo.

---

## 5. Core Architectural Concepts & Request Lifecycle

### Request Lifecycle
1. **Tracing**: `request_id_middleware` assigns an `X-Request-ID` (or adopts the client's header) to `request.state`.
2. **Authentication**: `RequireRole` extracts the Bearer token, verifies its signature against `JWT_SECRET_KEY`, loads the `User` from PostgreSQL, and confirms that the user's role satisfies access requirements.
3. **Transaction Scope**: 
   - Read-only endpoints use `db: Session = Depends(get_db)`.
   - Modifying endpoints use `db: Session = Depends(get_db_transaction)`, which wraps the request in a nested transaction savepoint (`begin_nested()`) and commits upon exit or rolls back upon unhandled exception.
4. **Error Handling**: Centralized exception handlers catch domain exceptions (`ImmutableLedgerError`, `InsufficientFundsError`, `ValidationError`) and format them into consistent JSON:
   ```json
   {
     "success": false,
     "error_code": "RESOURCE_CONFLICT",
     "message": "Car is already booked for this interval",
     "details": null,
     "request_id": "req_82c995db"
   }
   ```

### Role Model, Canonical Naming & Backward-Compatible Normalization
The GoCars platform defines four authoritative user roles:
- **`CUSTOMER`**: Default role for reserving vehicles, hiring drivers, and completing checkout payments.
- **`OWNER`**: **Canonical role** for vehicle owners listing cars, managing fleets, and uploading photographs.
- **`DRIVER`**: Role for verified chauffeurs claiming eligible trips and executing routes.
- **`ADMIN`**: Platform operators managing partner approvals, driver verification, and settlements.

#### Legacy `CAR_OWNER` Identifier & Normalization Architecture
In earlier database iterations and legacy test fixtures, the vehicle owner role was named `CAR_OWNER`. To maintain strict backward compatibility without database migration breaks, GoCars implements transparent normalization across the authentication boundary:
- **Token Creation (`create_access_token` in `app/dependencies/auth.py`)**: If `role == "CAR_OWNER"`, it is normalized to `"OWNER"` prior to signing JWT claims.
- **Token Decoding (`get_current_user` in `app/dependencies/auth.py`)**: Extracts the subject's role claim (falling back to `user.role`); if `"CAR_OWNER"`, it normalizes to `"OWNER"` on `user.current_role`.
- **Role Enforcement (`RequireRole` in `app/dependencies/auth.py`)**: Treats `"OWNER"` and `"CAR_OWNER"` as interchangeable aliases. Specifying `RequireRole(["OWNER"])` automatically permits users presenting `"CAR_OWNER"`.
- **Partner Access (`get_current_partner` in `app/dependencies/auth.py`)**: Maps both `"CAR_OWNER"` and `"OWNER"` to `RecipientType.OWNER`.
- **Auth Routes (`app/api/routes/auth.py`)**: Functions `get_allowed_roles()`, `/login`, and `/me` normalize `CAR_OWNER` to `OWNER` in allowed role calculations and serialized `UserResponse` DTOs.

### Concurrency Protection & Row-Level Locking
In high-concurrency environments, two users may attempt to confirm payments or claim the same driver simultaneously. 

GoCars prevents race conditions using PostgreSQL row-level locks:
```python
# Payment processing row lock example
booking = db.query(Booking).filter(Booking.id == booking_id).with_for_update().first()
```
*Why this matters:* When a database transaction executes `SELECT ... FOR UPDATE`, PostgreSQL locks that specific row. Any concurrent transaction attempting to read or modify that booking is forced to wait until the first transaction commits or rolls back. This prevents double-claiming and duplicate payment posting.

### Idempotency Protection
The `IdempotencyService` protects critical endpoints (`/payments`, `/refunds`, `/settlements`) against network retries:
1. When a request arrives with an `Idempotency-Key` header, the service computes a SHA-256 hash of the request payload and checks `idempotency_records`.
2. If a committed record exists with the identical hash, the backend returns the cached response code and body without re-executing business logic.
3. If an in-progress (`STARTED`) transaction exists, concurrent requests are rejected (`409 Conflict`).

---

## 6. Engineering Decisions & Technical Limitations

| Decision / Area | Implemented Behavior | Rationale & Practical Trade-off |
| :--- | :--- | :--- |
| **Server-Authoritative Pricing** | The client passes booking parameters (`car_id`, `start_time`, `end_time`), never money amounts. `FinancialCalculator` determines base rates, taxes, and deposits. | Prevents client-side price tampering. The client cannot forge payment values. |
| **Frozen Price Snapshots** | When a `Booking` is created, calculated fee components (`base_rental_amount`, `driver_charge`, `security_deposit_amount`) are copied into immutable columns. | Protects historical reservations against future tariff or commission configuration updates. |
| **Double-Entry Ledger** | Financial lines are immutable. Corrections require compensatory debit/credit offset transactions rather than `UPDATE` or `DELETE` statements. | Guarantees auditability and mathematical reconciliation across all balance sheets. |
| **Simulated Payment Gateway** | An in-memory `MockPaymentGateway` simulates payment confirmations and card declines. | Allows complete evaluation and automated testing without external merchant credentials or webhooks. |
| **Local Disk Storage for Images** | Binaries are saved to `backend/storage/cars/` with paths recorded in PostgreSQL. | Eliminates external S3 dependencies for local demonstration. *Limitation: Multi-instance production deployment requires shared object storage (S3/GCS).* |
| **Synchronous HTTP Operations** | Photo uploads and ledger entries execute within standard HTTP request cycles. | Simplifies local architecture. *Limitation: High-volume production systems would delegate thumbnail resizing and report generation to background task workers (e.g., Celery/Redis).* |

---

*Note: This architecture document describes the verified local implementation of GoCars for portfolio review and technical evaluation.*

