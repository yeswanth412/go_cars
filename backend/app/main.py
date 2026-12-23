import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.admin import router as admin_router
from app.api.routes.auth import router as auth_router
from app.api.routes.bookings import router as bookings_router
from app.api.routes.cars import router as cars_router
from app.api.routes.customer import router as customer_router
from app.api.routes.documents import router as documents_router
from app.api.routes.drivers import router as drivers_router
from app.api.routes.health import router as health_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.owner import router as owner_router
from app.api.routes.payments import router as payments_router
from app.api.routes.pricing import router as pricing_router
from app.api.routes.refunds import router as refunds_router
from app.api.routes.trips import router as trips_router
from app.api.routes.users import router as users_router
from app.api.routes.webhooks import router as webhooks_router
from app.api.v1.partners import router as partners_router
from app.api.v1.settlements import router as settlements_admin_router
from app.core.config import settings
from app.core.error_handlers import register_error_handlers
from app.core.logging_config import configure_logging

configure_logging()
http_logger = logging.getLogger("gocars.http")

app = FastAPI(
    title="GoCars API",
    description="Mobility and car rental platform",
    version="1.0.0",
)

# Production-safe CORS middleware
_is_prod = settings.environment.lower() == "production"
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"] if _is_prod else ["*"],
    allow_headers=(
        ["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key", "X-Razorpay-Signature"]
        if _is_prod
        else ["*"]
    ),
    expose_headers=["X-Request-ID", "Retry-After"],
)


@app.middleware("http")
async def request_id_and_security_headers_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID", f"req_{uuid.uuid4().hex[:8]}")
    request.state.request_id = req_id
    started = time.perf_counter()

    response = await call_next(request)

    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["X-Request-ID"] = req_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")

    path = request.url.path
    if path.startswith("/api/v1/auth") or path.startswith("/api/v1/payments"):
        response.headers.setdefault("Cache-Control", "no-store")

    if response.status_code >= 500:
        http_logger.error(
            "Request failed with HTTP %d",
            response.status_code,
            extra={
                "request_id": req_id,
                "method": request.method,
                "path": path,
                "status_code": response.status_code,
                "latency_ms": latency_ms,
            },
        )
    elif response.status_code >= 400:
        http_logger.warning(
            "Request rejected with HTTP %d",
            response.status_code,
            extra={
                "request_id": req_id,
                "method": request.method,
                "path": path,
                "status_code": response.status_code,
                "latency_ms": latency_ms,
            },
        )

    return response


# Register centralized exception handlers
register_error_handlers(app)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(customer_router)
app.include_router(documents_router)
app.include_router(bookings_router)
app.include_router(trips_router)
app.include_router(pricing_router)
app.include_router(cars_router)
app.include_router(users_router)
app.include_router(payments_router)
app.include_router(refunds_router)
app.include_router(webhooks_router)
app.include_router(partners_router)
app.include_router(settlements_admin_router)
app.include_router(owner_router)
app.include_router(drivers_router)
app.include_router(admin_router)
app.include_router(notifications_router)


@app.get("/")
def root():
    return {"message": "Welcome to GoCars API"}
