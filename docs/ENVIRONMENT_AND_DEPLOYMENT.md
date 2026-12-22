# GoCars — Environment Configuration & Deployment Preparation

---

## 1. Backend Environment Variables (`backend/.env.example`)

| Variable | Default (Dev) | Production Requirement | Purpose |
| :--- | :--- | :--- | :--- |
| `ENVIRONMENT` | `development` | `production` | Enables strict config validation and hardened CORS headers |
| `DATABASE_URL` | Local Postgres DSN | Managed Postgres DSN (TLS) | Authoritative PostgreSQL connection string |
| `JWT_SECRET_KEY` | Dev fallback | >= 32-char random secret | Signs HS256 JWT tokens; fallback/short secrets rejected in production |
| `JWT_ALGORITHM` | `HS256` | `HS256` | JWT signing algorithm |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | `15`–`60` | Access token lifetime |
| `CORS_ORIGINS` | Localhost URLs | Explicit HTTPS origins | JSON array; wildcard `*` and empty lists rejected in production |
| `AUTH_RATE_LIMIT_ENABLED` | `true` | `true` | Enables sliding-window rate limiter on `/login` & `/register` |
| `AUTH_RATE_LIMIT_MAX_REQUESTS` | `20` | `10`–`20` | Max auth attempts per client IP per window |
| `AUTH_RATE_LIMIT_WINDOW_SECONDS` | `60` | `60` | Sliding window duration in seconds |
| `PAYMENT_PENDING_TIMEOUT_MINUTES` | `15` | `15` | Operational sweeper expiry window for unpaid orders |
| `ENFORCE_CUSTOMER_VERIFICATION` | `false` | `true` (recommended) | Require approved KYC before creating `SELF_DRIVE` bookings |
| `PAYMENT_GATEWAY_PROVIDER` | `MOCK` | `RAZORPAY` | `MOCK` is rejected at runtime in `production` mode |
| `RAZORPAY_KEY_ID` / `_SECRET` / `_WEBHOOK_SECRET` | Unset | Required for `RAZORPAY` | Placeholder values are rejected in `production` |
| `BANKING_PROVIDER_MODE` | `MOCK` | `RAZORPAYX` or `BANK_API` | Live modes require `BANKING_API_KEY`, `_SECRET`, `_WEBHOOK_SECRET` |
| `NOTIFICATION_PROVIDER_MODE` | `MOCK` | `SMTP`/`SES`/`TWILIO`/`LIVE` | Must not be `MOCK` when live delivery is enabled |
| `NOTIFICATION_LIVE_DELIVERY_ENABLED` | `false` | `true` (when ready) | Explicit opt-in switch preventing accidental live emails/SMS |
| `DOCUMENT_STORAGE_PROVIDER` | `LOCAL` | `S3` or `GCS` | Cloud providers require `DOCUMENT_STORAGE_BUCKET` |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | `INFO` / `json` | Structured JSON logging with sensitive-data redaction |

---

## 2. Frontend Environment Variables (`frontend/.env.example`)

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | `http://localhost:8000` | Public backend base URL injected at build time |
| `VITE_APP_ENV` | `development` | Public display environment (`development`, `staging`, `production`) |

> **Security Rule:** Every `VITE_*` variable is embedded into client-side JavaScript bundles. Never place JWT secrets, database credentials, webhook secrets, or payment secrets in `frontend/.env`.

---

## 3. Startup Guardrails (`Settings.validate_production_configuration`)

When `ENVIRONMENT=production`, backend startup fails fast if any of the following hold:
1. `JWT_SECRET_KEY` is empty, matches a known development fallback, or is shorter than 32 characters.
2. `CORS_ORIGINS` is empty or contains `"*"`.
3. `PAYMENT_GATEWAY_PROVIDER=RAZORPAY` with missing or placeholder credentials.
4. `BANKING_PROVIDER_MODE` is live (`RAZORPAYX`/`BANK_API`) without `BANKING_API_KEY`, `BANKING_API_SECRET`, and `BANKING_WEBHOOK_SECRET`.
5. `NOTIFICATION_LIVE_DELIVERY_ENABLED=true` while `NOTIFICATION_PROVIDER_MODE=MOCK`.
6. `DOCUMENT_STORAGE_PROVIDER` is `S3` or `GCS` without `DOCUMENT_STORAGE_BUCKET`.

At runtime, `get_gateway_adapter("MOCK")` additionally raises `PaymentGatewayError` whenever `ENVIRONMENT=production`, preventing silent fallback to mock payments.

---

## 4. Container & Reverse Proxy Deployment Preparation

- **Backend Container ([backend/Dockerfile](file:///Users/yeswanth/gocars/backend/Dockerfile)):** Python 3.11-slim, non-root `appuser` (UID 10000), healthcheck on `/health`, Uvicorn with 2 workers.
- **Frontend Container ([frontend/Dockerfile](file:///Users/yeswanth/gocars/frontend/Dockerfile) + [frontend/nginx.conf](file:///Users/yeswanth/gocars/frontend/nginx.conf)):** Multi-stage Node 20 build -> Nginx Alpine with gzip, CSP & security headers, `/health` endpoint, immutable asset caching, and SPA `try_files` fallback.
- **Compose Stack ([docker-compose.yml](file:///Users/yeswanth/gocars/docker-compose.yml)):** `postgres:17-alpine` + `backend` + `frontend`, persistent volumes (`postgres_data`, `backend_document_storage`, `backend_car_media`), and `condition: service_healthy` dependency ordering.
- **Pre-Production TLS Note:** Terminate HTTPS/TLS at your load balancer or ingress reverse proxy (Nginx/Envoy/Cloud ALB), set `X-Forwarded-For` and `X-Forwarded-Proto`, and configure `CORS_ORIGINS` strictly to your HTTPS frontend domain(s).
