# GoCars API Integration Matrix — Milestone 6D

This document maps all frontend screens, components, and user actions to their underlying FastAPI backend endpoints, DTOs, authorization requirements, and integration statuses across all four user roles (`CUSTOMER`, `OWNER`, `DRIVER`, `ADMIN`) and all three booking products (`SELF_DRIVE`, `DRIVER_ONLY`, `WITH_DRIVER`).

---

## 1. Authentication & Role Switching

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Registration** (`/register`) | `POST /api/v1/auth/register` | Public (Unauthenticated) | `UserRegister` (`email`, `password`, `phone_number`, `full_name`, `role`) | `UserResponse` (`id`, `email`, `role`, `is_active`, `allowed_roles`) | `201 Created`; `400 Bad Request` (email/phone exists); `422 Unprocessable` (invalid role or password length) | **Verified & Integrated** | Cannot self-register as `ADMIN` (enforced server-side). |
| **Login** (`/login`) | `POST /api/v1/auth/login` | Public (Unauthenticated) | `OAuth2PasswordRequestForm` / JSON (`email`/`username`, `password`) | `Token` (`access_token`, `token_type`, `user`: `UserResponse`) | `200 OK` + JWT token stored in `gocars_token`; `401 Unauthorized` (bad credentials); `403 Forbidden` (inactive user) | **Verified & Integrated** | Clean session token persistence with local storage eviction on 401. |
| **Get Current User** (`AuthContext` reload) | `GET /api/v1/auth/me` | Authenticated (Any active role) | *None (Bearer Token)* | `UserResponse` (`id`, `email`, `role`, `allowed_roles`) | `200 OK` (User info with allowed roles list); `401 Unauthorized` (expired/missing token triggers clean logout) | **Verified & Integrated** | Dynamically reflects active role in JWT token payload. |
| **Switch Active Role** (Navbar switcher) | `POST /api/v1/auth/switch-role` | Authenticated (`target_role` must be in `allowed_roles`) | `SwitchRoleRequest` (`target_role`: `CUSTOMER` \| `OWNER` \| `DRIVER` \| `ADMIN`) | `Token` (`access_token`, `token_type`, `user`: `UserResponse`) | `200 OK` (New token with switched role); `403 Forbidden` (User not verified or permitted for target role) | **Verified & Integrated** (Implemented in 6D) | None. Validates onboarding state (drivers and owners must be registered/verified to switch). |

---

## 2. Booking Discovery, Quoting & Creation

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Car Discovery & Filtering** (`/cars`) | `GET /api/v1/cars/` | Public / Customer | Query params: `city`, `fuel_type`, `transmission`, `seating_capacity`, `limit`, `offset` | `list[CarResponse]` | `200 OK`; empty list if no matches | **Verified & Integrated** | Returns active and approved cars only. |
| **Car Detail & Pricing** (`/cars/:id`) | `GET /api/v1/cars/{car_id}` | Public / Customer | Path: `car_id` (UUID) | `CarDetailResponse` | `200 OK`; `404 Not Found` | **Verified & Integrated** | Validates UUID strictly. |
| **Price Quote** (`PricingQuote.tsx`) | `POST /api/v1/pricing/quote` | Public / Customer | `PricingQuoteRequest` (`booking_type`, `start_time`, `end_time`, `car_id?`, `city?`) | `PricingQuoteResponse` (`base_amount`, `driver_fee`, `insurance_fee`, `tax_amount`, `total_amount`, `currency`) | `200 OK`; `422 Unprocessable` (`start_time >= end_time` or missing `car_id` for vehicle products) | **Verified & Integrated** | Dynamic server-side quote calculation for all 3 products. |
| **Booking Creation — `SELF_DRIVE`** (`/bookings/new`) | `POST /api/v1/bookings/` | `CUSTOMER` (Customer must be verified) | `BookingCreate` (`booking_type: "SELF_DRIVE"`, `car_id: UUID`, `start_time`, `end_time`, `pickup_location`, `dropoff_location`, `idempotency_key`) | `BookingResponse` (`id`, `status: "PENDING_PAYMENT"`, etc.) | `201 Created`; `400 Bad Request` (Self-drive requires approved customer verification); `409 Conflict` (Car schedule overlap); `422` (Invalid times) | **Verified & Integrated** | Unverified customers get clear alert and direct link to `/customer/verify`. |
| **Booking Creation — `DRIVER_ONLY`** (`/bookings/new`) | `POST /api/v1/bookings/` | `CUSTOMER` | `BookingCreate` (`booking_type: "DRIVER_ONLY"`, `car_id: null/omitted`, `start_time`, `end_time`, `pickup_location`, `dropoff_location`, `idempotency_key`) | `BookingResponse` (`id`, `car_id: null`, `status: "PENDING_PAYMENT"`) | `201 Created`; `409 Conflict` (Duplicate idempotency or existing active booking); `422` (validation) | **Verified & Integrated** | Strictly leaves `car_id` null/undefined as required. |
| **Booking Creation — `WITH_DRIVER`** (`/bookings/new`) | `POST /api/v1/bookings/` | `CUSTOMER` | `BookingCreate` (`booking_type: "WITH_DRIVER"`, `car_id: UUID`, `start_time`, `end_time`, `pickup_location`, `dropoff_location`, `idempotency_key`) | `BookingResponse` (`id`, `car_id: UUID`, `driver_id: null` initially, `status: "PENDING_PAYMENT"`) | `201 Created`; `409 Conflict` (Car overlapping schedule); `422` | **Verified & Integrated** | Separates car reservation and subsequent driver assignment lifecycle. |
| **Customer Bookings List** (`/customer/bookings`) | `GET /api/v1/bookings/my` | `CUSTOMER` | Query params: `status?`, `booking_type?`, `limit`, `offset` | `list[BookingResponse]` | `200 OK`; empty state when 0 bookings | **Verified & Integrated** | Filterable by booking status and booking type. |
| **Booking Details** (`/bookings/:id`) | `GET /api/v1/bookings/{booking_id}` | Booking Participant (`CUSTOMER`, assigned `DRIVER`, car `OWNER`, `ADMIN`) | Path: `booking_id` (UUID) | `BookingDetailResponse` | `200 OK`; `403 Forbidden` (unauthorized user); `404 Not Found` | **Verified & Integrated** | Participant authorization isolation strictly enforced. |
| **Cancel Booking** (`BookingDetailsPage.tsx`) | `POST /api/v1/bookings/{booking_id}/cancel` | `CUSTOMER` or `ADMIN` | `CancelBookingRequest` (`reason`, `idempotency_key?`) | `BookingResponse` (`status: "CANCELLED"`) | `200 OK`; `400 Bad Request` (Cannot cancel active/completed trip); `403 Forbidden` | **Verified & Integrated** | Triggers cancellation refund evaluation. |

---

## 3. Payments, Refunds & Ledger Integration

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Initiate Payment** (`/customer/payments/:id`) | `POST /api/v1/payments/initiate` | `CUSTOMER` (Booking owner) | `PaymentInitiateRequest` (`booking_id`, `payment_stage`, `payment_gateway: "MOCK"`, `idempotency_key`) | `PaymentResponse` (`id`, `gateway_order_id`, `status: "PENDING"`, `amount`, `payment_stage`) | `201 Created`; `400 Bad Request` (Booking not in payable state or already paid); `409 Conflict` (Idempotency key replayed with mismatched payload) | **Verified & Integrated** | Supports `FULL_100` and `ADVANCE_20` stages. Mock gateway adapter used safely. |
| **Confirm Payment** (`PaymentPage.tsx`) | `POST /api/v1/payments/confirm` | `CUSTOMER` / Webhook / Admin | `PaymentConfirmRequest` (`payment_id`, `gateway_payment_id`) | `PaymentConfirmResponse` (`status: "SUCCESSFUL"`, `booking_status: "CONFIRMED"`) | `200 OK` (Updates booking to `CONFIRMED` and posts double-entry ledger entries); `400 Bad Request` (Payment not pending or expired) | **Verified & Integrated** | Double-entry journal posting verified; idempotency protected. |
| **List Booking Payments** (`PaymentPage.tsx`) | `GET /api/v1/payments/booking/{booking_id}` | Booking Customer or Admin | Path: `booking_id` (UUID) | `list[PaymentResponse]` | `200 OK`; list of past attempts | **Verified & Integrated** | Distinguishes pending, successful, and failed attempts. |
| **Initiate Refund** (Admin / Cancellation) | `POST /api/v1/refunds/initiate` | `ADMIN` or System | `RefundInitiateRequest` (`payment_id`, `amount`, `reason`, `idempotency_key`) | `RefundResponse` (`id`, `status: "PROCESSED"`, `amount`) | `200 OK`; `400 Bad Request` (Exceeds refundable amount or unconfirmed payment) | **Verified & Integrated** | Immutable reversal ledger transactions posted. |

---

## 4. Trip Lifecycle Integration

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Start Trip — Self-Drive** (`TripTrackingPage.tsx`) | `POST /api/v1/trips/{booking_id}/start` | `CUSTOMER` (for `SELF_DRIVE`) | `StartTripRequest` (`start_odometer_km?`, `fuel_level_percent?`, `notes?`) | `TripResponse` (`status: "IN_PROGRESS"`, `actual_start_time`) | `200 OK`; `400 Bad Request` (Booking must be `CONFIRMED`); `403 Forbidden` | **Verified & Integrated** | Only permitted when booking status is `CONFIRMED`. |
| **Start Trip — Chauffeur** (`DriverBookingsPage.tsx`) | `POST /api/v1/trips/{booking_id}/start` | Assigned `DRIVER` (for `DRIVER_ONLY` / `WITH_DRIVER`) | `StartTripRequest` (`otp_code?`, `start_odometer_km`, `fuel_level_percent`) | `TripResponse` (`status: "IN_PROGRESS"`) | `200 OK`; `403 Forbidden` (Customer cannot start chauffeur trips; unassigned driver rejected) | **Verified & Integrated** | Server-side role enforcement separates self-drive from chauffeur workflows. |
| **Complete Trip** (`TripTrackingPage.tsx` / `DriverBookingsPage.tsx`) | `POST /api/v1/trips/{booking_id}/complete` | Authorized participant (`CUSTOMER` for self-drive, `DRIVER` for chauffeur) | `CompleteTripRequest` (`end_odometer_km?`, `end_fuel_level_percent?`, `notes?`) | `TripResponse` (`status: "COMPLETED"`, `actual_end_time`) | `200 OK` (Transitions booking to `COMPLETED`); `400 Bad Request` (Trip must be `IN_PROGRESS`) | **Verified & Integrated** | Transitions booking to `COMPLETED` and unlocks settlement eligibility. |

---

## 5. Owner Fleet & Financial Management

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **List My Fleet** (`/owner/cars`) | `GET /api/v1/owner/cars` | `OWNER` | None | `list[CarResponse]` | `200 OK`; displays only owner's cars; empty state if 0 cars | **Verified & Integrated** | Strict owner tenant isolation enforced. |
| **Register Vehicle** (`OwnerCarsPage.tsx`) | `POST /api/v1/owner/cars` | `OWNER` | `CarCreate` (`make`, `model`, `year`, `license_plate`, `color`, `fuel_type`, `transmission`, `seating_capacity`, `daily_rate`, `city`) | `CarResponse` (`id`, `verification_status: "PENDING"`, `is_active: true`) | `201 Created`; `400 Bad Request` (license plate collision); `422` (validation) | **Verified & Integrated** | Newly created car enters `PENDING` verification queue. |
| **Update Vehicle Listing** (`OwnerCarsPage.tsx`) | `PUT /api/v1/owner/cars/{car_id}` | `OWNER` (Owner of car) | `CarUpdate` (`daily_rate?`, `is_available?`, `color?`, etc.) | `CarResponse` | `200 OK`; `403 Forbidden` (Cannot update another owner's car); `404 Not Found` | **Verified & Integrated** | Protected fields (`owner_id`, `verification_status`) rejected on client payload. |
| **Upload Vehicle Document** (`OwnerCarsPage.tsx`) | `POST /api/v1/documents/upload` | `OWNER` | `multipart/form-data` (`file`, `doc_type: "VEHICLE_RC" \| "VEHICLE_INSURANCE"`, `reference_id: car_id`) | `DocumentUploadResponse` (`id`, `original_filename`, `status: "UPLOADED"`) | `201 Created`; `400 Bad Request` (disallowed MIME type or exceeds size limit) | **Verified & Integrated** | Secure isolated local storage provider. |
| **Owner Earnings View** (`OwnerCarsPage.tsx`) | `GET /api/v1/owner/earnings` | `OWNER` | None | `OwnerEarningsSummary` (`total_gross_earnings`, `platform_commission`, `net_payable`, `settled_amount`, `pending_settlement`) | `200 OK`; displays breakdown from backend | **Verified & Integrated** | Derived entirely from backend ledger calculations. |

---

## 6. Driver Operations & Opportunity Claiming

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Get Driver Profile** (`/driver/profile`) | `GET /api/v1/drivers/profile` | `DRIVER` | None | `DriverResponse` (`id`, `license_number`, `is_available`, `verification_status`, `years_experience`) | `200 OK`; `404 Not Found` if onboarding incomplete | **Verified & Integrated** | Displays verification status and license expiry warning. |
| **Update Availability** (`DriverProfilePage.tsx`) | `PUT /api/v1/drivers/availability` | `DRIVER` | `DriverAvailabilityUpdate` (`is_available: boolean`) | `DriverResponse` | `200 OK`; `400 Bad Request` if driver unverified | **Verified & Integrated** | Unverified drivers prevented from marking available. |
| **Browse Claimable Opportunities** (`DriverBookingsPage.tsx`) | `GET /api/v1/drivers/available-bookings` | Verified `DRIVER` | Query params: `city?`, `limit`, `offset` | `list[BookingResponse]` | `200 OK`; returns unclaimed confirmed `DRIVER_ONLY` and `WITH_DRIVER` bookings | **Verified & Integrated** | Only approved and active drivers can query. |
| **Claim Opportunity** (`DriverBookingsPage.tsx`) | `POST /api/v1/drivers/claim/{booking_id}` | Verified `DRIVER` | Path: `booking_id` | `BookingResponse` (`driver_id: current_user.id`) | `200 OK`; `409 Conflict` (Already claimed by another driver or overlapping assignment); `400 Bad Request` | **Verified & Integrated** | Race condition safe with optimistic locking. |
| **Driver Assigned Bookings** (`DriverBookingsPage.tsx`) | `GET /api/v1/drivers/my-bookings` | `DRIVER` | Query params: `status?` | `list[BookingResponse]` | `200 OK`; list of assigned bookings | **Verified & Integrated** | Driver manages trip lifecycle directly from this view. |
| **Driver Earnings View** (`DriverProfilePage.tsx`) | `GET /api/v1/drivers/earnings` | `DRIVER` | None | `DriverEarningsSummary` (`total_driver_fee`, `platform_fee`, `net_payout`, `settled_amount`, `pending_amount`) | `200 OK` | **Verified & Integrated** | Real-time authoritative ledger sync. |

---

## 7. Customer Document Verification

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Get Onboarding Status** (`VerificationPage.tsx`) | `GET /api/v1/customer/onboarding-status` | `CUSTOMER` | None | `OnboardingStatus` (`verification_status`, `is_verified`, `is_eligible`, `recommended_destination`) | `200 OK`; displays current review state | **Verified & Integrated** | Guides user dynamically based on verification status. |
| **Submit Verification Data** (`VerificationPage.tsx`) | `POST /api/v1/customer/verification` | `CUSTOMER` | `CustomerVerificationSubmitData` (`legal_name`, `identity_doc_type`, `license_number`, `license_expiry_date`, `document_id`) | `CustomerVerification` (`status: "SUBMITTED"`, `is_eligible: false`) | `201 Created`; `400 Bad Request` (expired license date or missing fields) | **Verified & Integrated** | Validates license expiry date is strictly in the future. |
| **Upload Identity Document** (`VerificationPage.tsx`) | `POST /api/v1/documents/upload` | `CUSTOMER` | `multipart/form-data` (`file`, `doc_type: "CUSTOMER_LICENSE" \| "CUSTOMER_PASSPORT"`) | `DocumentUploadResponse` (`id`, `original_filename`) | `201 Created`; `400 Bad Request` (invalid extension or file too large) | **Verified & Integrated** | Returns document ID to attach to verification request. |

---

## 8. Administrative Oversight & Settlement Operations

| Frontend Screen / Action | Actual Backend Method & Endpoint | Required Role / Perms | Request DTO | Response DTO | Expected Success & Failure States | Current Integration Status | Missing Capability / Gap |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Admin Overview Dashboard** (`/admin/dashboard`) | `GET /api/v1/admin/overview` | `ADMIN` | None | `AdminOverviewStats` (`pending_customer_verifications`, `pending_driver_verifications`, `pending_car_verifications`, `active_bookings`, `total_revenue`) | `200 OK`; `403 Forbidden` (Non-admin) | **Verified & Integrated** | Real-time aggregation of operational queues. |
| **Customer Verification Queue** (`/admin/verifications`) | `GET /api/v1/admin/verifications/customers` | `ADMIN` | Query params: `status?`, `limit`, `offset` | `list[CustomerVerification]` | `200 OK`; `403 Forbidden` | **Verified & Integrated** | Lists submitted KYC applications. |
| **Approve / Reject Customer** (`AdminVerificationsPage.tsx`) | `POST /api/v1/admin/verifications/customers/{user_id}/review` | `ADMIN` | `VerificationReviewAction` (`decision: "APPROVED" \| "REJECTED"`, `rejection_reason?`) | `CustomerVerification` (`status: "APPROVED"`, `reviewed_at`) | `200 OK`; `400 Bad Request` (Cannot review own account); `404 Not Found` | **Verified & Integrated** | Prevents self-approval of administrator accounts. |
| **Vehicle Verification Queue & Review** (`AdminVerificationsPage.tsx`) | `GET /api/v1/admin/verifications/cars` & `POST /api/v1/admin/verifications/cars/{car_id}/review` | `ADMIN` | `CarVerificationReviewAction` (`decision`, `rejection_reason?`) | `CarResponse` (`verification_status: "APPROVED"`) | `200 OK`; `404 Not Found` | **Verified & Integrated** | Approving car makes it discoverable in customer browse flow. |
| **Driver Verification Queue & Review** (`AdminVerificationsPage.tsx`) | `GET /api/v1/admin/verifications/drivers` & `POST /api/v1/admin/verifications/drivers/{driver_id}/review` | `ADMIN` | `DriverVerificationReviewAction` (`decision`, `rejection_reason?`) | `DriverResponse` (`verification_status: "APPROVED"`) | `200 OK`; `404 Not Found` | **Verified & Integrated** | Approving driver unlocks availability toggling and booking claiming. |
| **Settlements Reconciliation** (`AdminSettlementsPage.tsx`) | `GET /api/v1/settlements/reconciliation` | `ADMIN` | None | `SettlementReconciliationResponse` (`ledger_balance`, `bank_balance`, `discrepancies`) | `200 OK` | **Verified & Integrated** | Validates zero financial discrepancies in settled ledger lines. |

---

## 9. Integration Defect & Gap Status

1. **Role Switching Endpoint**: Fully implemented in `backend/app/api/routes/auth.py` (`POST /api/v1/auth/switch-role`) and wired up to frontend navigation navbar and context.
2. **Axios Response Interception**: Centralized in `frontend/src/api/client.ts` using `ApiError` class, retaining HTTP status codes and serializing FastAPI 422 validation error arrays cleanly.
3. **Self-Drive Eligibility Blocking**: Clear alert and direct routing to `/customer/verify` integrated on `BookingCreateForm.tsx` for unverified customers.
4. **Driver-Only Booking DTO**: Strictly omits `car_id` (leaving as `undefined`), validated in both frontend unit tests and backend contract tests.
5. **Multi-Host Local Storage Caveat**: Local storage for documents remains local filesystem backed (documented constraint per section 11).
