import time

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db

router = APIRouter()


@router.get("/health")
def health_check():
    """Lightweight liveness probe running independently of external dependencies."""
    return {
        "status": "success",
        "message": "GoCars API is running",
    }


@router.get("/ready")
def readiness_check(db: Session = Depends(get_db)):
    """
    Readiness probe verifying operational database connectivity and safe runtime posture.
    Never leaks connection strings, credentials, or internal exception traces.
    """
    started = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        db_latency_ms = round((time.perf_counter() - started) * 1000, 2)

        alembic_revision = None
        try:
            rev_row = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).first()
            if rev_row is not None:
                alembic_revision = str(rev_row[0])
        except Exception:
            alembic_revision = None

        return {
            "status": "ready",
            "database": "connected",
            "db_latency_ms": db_latency_ms,
            "alembic_revision": alembic_revision,
            "environment": settings.environment,
            "providers": {
                "payment": settings.payment_gateway_provider.upper(),
                "banking": settings.banking_provider_mode.upper(),
                "notifications": settings.notification_provider_mode.upper(),
                "storage": settings.document_storage_provider.upper(),
            },
        }
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connectivity unavailable.",
        )
