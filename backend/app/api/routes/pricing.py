from typing import Any
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.pricing import (
    ADDON_CATALOG,
    PricingAddonCatalogItem,
    PricingQuoteRequest,
    PricingQuoteResponse,
)
from app.services.pricing_service import PricingService

router = APIRouter(prefix="/api/v1/pricing", tags=["pricing"])


@router.get(
    "/addons",
    response_model=list[PricingAddonCatalogItem],
    status_code=status.HTTP_200_OK,
    summary="List platform add-on catalog",
)
def list_pricing_addons() -> Any:
    """Return authoritative add-on codes, labels, and per-day pricing."""
    return [PricingAddonCatalogItem(**item) for item in ADDON_CATALOG.values()]


@router.post(
    "/estimate",
    response_model=PricingQuoteResponse,
    status_code=status.HTTP_200_OK,
    summary="Public read-only quote estimate for browsing visitors",
)
def estimate_pricing_quote(
    request: PricingQuoteRequest,
    db: Session = Depends(get_db),
) -> Any:
    """Read-only server-derived pricing estimate before sign-in."""
    service = PricingService(db)
    return service.calculate_quote(
        car_id=request.car_id,
        booking_type=request.booking_type,
        start_time=request.start_time,
        end_time=request.end_time,
        add_ons=request.add_ons,
        payment_option=request.payment_option,
    )


@router.post(
    "/quote",
    response_model=PricingQuoteResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate customer pricing quote",
)
def get_pricing_quote(
    request: PricingQuoteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """
    Generate an authoritative, server-derived pricing quote for a vehicle rental.
    
    Security & Architecture Rules:
    - Authenticated customer access only.
    - Customer cannot supply rates, fees, or calculated obligation amounts.
    - Server derives all commercial pricing inputs via PricingService and FinancialCalculator.
    - Informational only: does NOT create a Booking, Payment, or Financial Ledger entry.
    """
    service = PricingService(db)
    return service.calculate_quote(
        car_id=request.car_id,
        booking_type=request.booking_type,
        start_time=request.start_time,
        end_time=request.end_time,
        add_ons=request.add_ons,
        payment_option=request.payment_option,
    )
