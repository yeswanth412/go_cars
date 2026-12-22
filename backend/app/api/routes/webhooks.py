import json
from typing import Any
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import PaymentGatewayError, PaymentValidationError
from app.dependencies.transaction import get_db_transaction
from app.gateways.factory import get_gateway_adapter
from app.gateways.razorpay import RazorpayGatewayAdapter
from app.models.enums import PaymentGateway, PaymentStatus
from app.repositories.payment_repo import PaymentRepository
from app.services.payment_service import PaymentService
from app.services.webhook_service import WebhookService

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


@router.post(
    "/razorpay",
    status_code=status.HTTP_200_OK,
    summary="Process incoming Razorpay cryptographically verified webhook",
)
async def handle_razorpay_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(None, alias="X-Razorpay-Signature"),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Cryptographically authenticated Razorpay webhook endpoint.
    Verifies raw body bytes using HMAC-SHA256 signature verification.
    Processes captured payments, failures, and refunds with strict idempotency and deduplication.
    """
    if not x_razorpay_signature:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required X-Razorpay-Signature header.",
        )

    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty webhook request body.",
        )

    adapter = get_gateway_adapter("RAZORPAY")
    if not adapter.verify_webhook_signature(raw_body, x_razorpay_signature):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Razorpay webhook signature.",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed JSON in webhook request body.",
        )

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a JSON object.",
        )

    event_id = payload.get("id") or payload.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing event identifier in webhook payload.",
        )
    event_id = event_id.strip()

    event_type = payload.get("event") or payload.get("event_type")
    if not isinstance(event_type, str) or not event_type.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing event type in webhook payload.",
        )
    event_type = event_type.strip()

    def razorpay_domain_handler(data: dict[str, Any]) -> None:
        event_payload = data.get("payload")
        if event_type == "payment.captured":
            if not isinstance(event_payload, dict):
                raise PaymentValidationError("Malformed payment.captured webhook payload: missing payload object.")
            payment_wrapper = event_payload.get("payment")
            payment_entity = payment_wrapper.get("entity") if isinstance(payment_wrapper, dict) else None
            if not isinstance(payment_entity, dict):
                raise PaymentValidationError("Malformed payment.captured webhook payload: missing payment entity.")

            gw_payment_id = payment_entity.get("id")
            gw_order_id = payment_entity.get("order_id")
            entity_status = payment_entity.get("status")
            if entity_status is not None and (not isinstance(entity_status, str) or entity_status.strip().lower() != "captured"):
                raise PaymentValidationError(
                    f"Invalid payment status '{entity_status}' for payment.captured webhook."
                )

            entity_currency = payment_entity.get("currency")
            if not isinstance(entity_currency, str) or entity_currency.strip().upper() != "INR":
                raise PaymentValidationError(
                    f"Invalid webhook payment currency '{entity_currency}'. Expected 'INR'."
                )

            entity_amount_paise = payment_entity.get("amount")
            if (
                isinstance(entity_amount_paise, bool)
                or not isinstance(entity_amount_paise, int)
                or entity_amount_paise <= 0
            ):
                raise PaymentValidationError(
                    "Invalid or missing positive integer paise amount in payment.captured webhook."
                )

            captured_amount_inr = RazorpayGatewayAdapter.from_paise(entity_amount_paise)

            if gw_payment_id or gw_order_id:
                repo = PaymentRepository(db)
                payment_rec = None
                if gw_payment_id:
                    payment_rec = repo.get_payment_by_gateway_payment_id(gw_payment_id)
                if not payment_rec and gw_order_id:
                    payment_rec = repo.get_payment_by_gateway_order_id(gw_order_id)

                if payment_rec:
                    if entity_currency.strip().upper() != payment_rec.currency.upper():
                        raise PaymentValidationError(
                            f"Webhook currency '{entity_currency}' does not match payment currency '{payment_rec.currency}'."
                        )
                    if captured_amount_inr != payment_rec.amount:
                        raise PaymentValidationError(
                            f"Webhook captured amount {captured_amount_inr} INR ({entity_amount_paise} paise) "
                            f"does not match expected payment amount {payment_rec.amount} {payment_rec.currency}."
                        )
                    if gw_order_id and payment_rec.gateway_order_id and gw_order_id != payment_rec.gateway_order_id:
                        raise PaymentValidationError(
                            f"Webhook order ID '{gw_order_id}' does not match payment order ID '{payment_rec.gateway_order_id}'."
                        )
                    if payment_rec.status == PaymentStatus.PENDING.value:
                        payment_svc = PaymentService(db, gateway_adapter=adapter)
                        payment_svc.confirm_online_payment(
                            payment_id=payment_rec.id,
                            gateway_payment_id=gw_payment_id or f"pay_wh_{event_id[:12]}",
                            gateway_order_id=gw_order_id,
                            verified_by_webhook=True,
                        )
        elif event_type == "payment.failed":
            if not isinstance(event_payload, dict):
                raise PaymentValidationError("Malformed payment.failed webhook payload: missing payload object.")
            payment_wrapper = event_payload.get("payment")
            payment_entity = payment_wrapper.get("entity") if isinstance(payment_wrapper, dict) else None
            if not isinstance(payment_entity, dict):
                raise PaymentValidationError("Malformed payment.failed webhook payload: missing payment entity.")
            gw_order_id = payment_entity.get("order_id")
            gw_payment_id = payment_entity.get("id")
            repo = PaymentRepository(db)
            payment_rec = None
            if gw_payment_id:
                payment_rec = repo.get_payment_by_gateway_payment_id(gw_payment_id)
            if not payment_rec and gw_order_id:
                payment_rec = repo.get_payment_by_gateway_order_id(gw_order_id)
            if payment_rec and payment_rec.status == PaymentStatus.PENDING.value:
                payment_rec.status = PaymentStatus.FAILED.value
                payment_rec.failure_reason = str(
                    payment_entity.get("error_description")
                    or payment_entity.get("error_reason")
                    or "Razorpay webhook reported payment.failed."
                )[:255]
                payment_rec.gateway_response = payment_entity
                db.flush()

    service = WebhookService(db)
    is_new, msg = service.process_webhook_event(
        gateway="RAZORPAY",
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        handler=razorpay_domain_handler,
    )

    if not is_new:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "success": True,
                "status": "duplicate",
                "message": msg,
            },
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "success": True,
            "status": "processed",
            "message": msg,
        },
    )


@router.post(
    "/gateway",
    status_code=status.HTTP_200_OK,
    summary="Process incoming gateway webhook",
)
def handle_gateway_webhook(
    payload: dict[str, Any],
    x_gateway_name: str | None = Header(None, alias="X-Gateway-Name"),
    x_event_id: str | None = Header(None, alias="X-Event-ID"),
    x_event_type: str | None = Header(None, alias="X-Event-Type"),
    db: Session = Depends(get_db_transaction),
) -> Any:
    """
    Public gateway webhook endpoint (Development/Testing Infrastructure ONLY).
    Disabled in staging and production environments.
    Never modifies Payment or Booking financial state.
    """
    if settings.environment.strip().lower() not in ("development", "testing", "test"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generic gateway webhook endpoint is disabled outside development/testing environments.",
        )

    if not x_gateway_name or not x_event_id or not x_event_type:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required gateway webhook headers: X-Gateway-Name, X-Event-ID, X-Event-Type.",
        )

    # Validate supported gateway provider
    gateway_name_upper = x_gateway_name.upper()
    valid_gateways = {g.value for g in PaymentGateway if g != PaymentGateway.OFFLINE_DRIVER}
    if gateway_name_upper not in valid_gateways:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported gateway provider: '{x_gateway_name}'.",
        )

    # Gateway domain handler
    def domain_handler(event_data: dict[str, Any]) -> None:
        # Handler simulation hook for retryability testing
        if event_data.get("force_handler_failure") is True:
            raise PaymentGatewayError("Simulated webhook domain handler failure for retry testing.")
        # Future domain hooks: reconcile async status updates, dispute notifications

    service = WebhookService(db)
    is_new, msg = service.process_webhook_event(
        gateway=gateway_name_upper,
        event_id=x_event_id,
        event_type=x_event_type,
        payload=payload,
        handler=domain_handler,
    )

    if not is_new:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "success": True,
                "status": "duplicate",
                "message": msg,
            },
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "success": True,
            "status": "processed",
            "message": msg,
        },
    )
