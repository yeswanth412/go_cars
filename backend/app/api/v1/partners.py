from typing import Any
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import get_current_partner
from app.models.enums import RecipientType
from app.models.user import User
from app.schemas.financial import (
    PartnerDriverBalanceResponse,
    PartnerOwnerBalanceResponse,
    PartnerSettlementDetailResponse,
    PartnerSettlementSummaryResponse,
)
from app.services.settlement_service import SettlementService

router = APIRouter(prefix="/api/v1/partners", tags=["partners"])


@router.get(
    "/me/balance",
    response_model=PartnerOwnerBalanceResponse | PartnerDriverBalanceResponse,
    summary="Get partner financial balance",
)
def get_partner_balance(
    partner: tuple[User, RecipientType] = Depends(get_current_partner),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve current balance, payables, receivables, and headroom for authenticated partner.
    The partner identity and type are strictly derived from the authenticated token claims.
    Client cannot supply or override recipient_id, user_id, or partner_id.
    """
    current_user, recipient_type = partner
    svc = SettlementService(db)
    return svc.get_partner_balance(
        recipient_id=current_user.id,
        recipient_type=recipient_type
    )


@router.get(
    "/me/settlements",
    response_model=list[PartnerSettlementSummaryResponse],
    summary="Get partner settlement history",
)
def get_partner_settlements(
    partner: tuple[User, RecipientType] = Depends(get_current_partner),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve settlement runs for the authenticated partner, ordered newest first.
    Strictly restricted to the authenticated partner's runs.
    """
    current_user, recipient_type = partner
    svc = SettlementService(db)
    return svc.list_partner_settlements(
        recipient_id=current_user.id,
        recipient_type=recipient_type,
        limit=limit,
        offset=offset
    )


@router.get(
    "/me/settlements/{settlement_id}",
    response_model=PartnerSettlementDetailResponse,
    summary="Get partner settlement detail",
)
def get_partner_settlement_detail(
    settlement_id: uuid.UUID,
    partner: tuple[User, RecipientType] = Depends(get_current_partner),
    db: Session = Depends(get_db),
) -> Any:
    """
    Retrieve detail view of a specific settlement run including partner-safe items and adjustments.
    Returns 404 if settlement not found or belongs to another partner.
    """
    current_user, recipient_type = partner
    svc = SettlementService(db)
    detail = svc.get_partner_settlement_detail(
        settlement_id=settlement_id,
        recipient_id=current_user.id,
        recipient_type=recipient_type
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Settlement '{settlement_id}' not found."
        )
    return detail
