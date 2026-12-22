# GoCars — Local Setup & Execution Guide (macOS)

This guide documents reproducible local setup and startup for the GoCars FastAPI backend, React 19 + Vite frontend, PostgreSQL database, and optional Docker Compose stack.

---

## 1. Prerequisites

| Component | Recommended Version | Notes |
| :--- | :--- | :--- |
| **Python** | 3.11+ | Managed with `.venv` in repository root |
| **Node.js & npm** | Node 20+ (tested on Node 26) | Used for Vite frontend & native Node test runner |
| **PostgreSQL** | 15+ (Docker uses 17-alpine) | Local PostgreSQL instance on `localhost:5432` |
| **Docker & Compose** | Optional | Reproducible containerized stack (`postgres`, `backend`, `frontend`) |

---

## 2. Clone & Environment Preparation

```bash
git clone <repository-url> gocars
cd gocars
```

Create local environment files from the checked-in templates (never commit `.env` files):

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

Edit `backend/.env` and set your local PostgreSQL credentials in `DATABASE_URL` (URL-encode special characters in passwords, e.g., `@` -> `%40`):

```ini
DATABASE_URL=postgresql://postgres:YOUR_LOCAL_PASSWORD@localhost:5432/gocars
ENVIRONMENT=development
PAYMENT_GATEWAY_PROVIDER=MOCK
BANKING_PROVIDER_MODE=MOCK
NOTIFICATION_PROVIDER_MODE=MOCK
NOTIFICATION_LIVE_DELIVERY_ENABLED=false
DOCUMENT_STORAGE_PROVIDER=LOCAL
```

Verify `frontend/.env` contains only public `VITE_*` variables:

```ini
VITE_API_BASE_URL=http://localhost:8000
VITE_APP_ENV=development
```

---

## 3. Backend Setup & Startup

```bash
# 1. Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install Python dependencies
pip install -r backend/requirements.txt

# 3. Create local PostgreSQL database (if not already present)
createdb gocars

# 4. Apply all Alembic migrations to current head (d4e5f6a7b8c9)
.venv/bin/alembic -c backend/alembic.ini upgrade head

# 5. Start the FastAPI server
.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

Verify backend liveness and readiness:

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/ready
```

Interactive OpenAPI documentation:
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

---

## 4. Frontend Setup & Startup

In a second terminal:

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173` in a browser.

To build the production frontend bundle locally:

```bash
cd frontend
npm run build
```

---

## 5. Reproducible Docker Compose Stack (Local / Staging Prep)

The root `docker-compose.yml` defines three services with persistent named volumes and dependency healthchecks:
- `postgres` (`postgres:17-alpine`, volume `postgres_data`, `pg_isready` healthcheck)
- `backend` (FastAPI + Uvicorn non-root container, waits for `postgres` healthy, `/ready` healthcheck)
- `frontend` (Multi-stage Node 20 build -> Nginx Alpine SPA server, waits for `backend` healthy, `/health` healthcheck)

```bash
# Validate Compose configuration
docker compose config --quiet

# Build and start all services locally (MOCK providers by default)
docker compose up --build -d

# Run Alembic migrations inside the backend container
docker compose exec backend alembic -c /app/alembic.ini upgrade head

# Inspect service health and logs
docker compose ps
docker compose logs -f backend

# Stop services (preserving PostgreSQL & media volumes)
docker compose down
```
