from datetime import datetime, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.error_handlers import register_error_handlers
from app.models.booking import Booking
from app.models.enums import (
    IdempotencyStatus,
    PaymentGateway,
    PaymentStage,
    PaymentStatus,
    RefundStatus,
)
from app.models.payment import Payment, Refund, RefundAllocation
from app.schemas.financial import (
    AdminPaymentResponse,
    AdminRefundResponse,
    CustomerPaymentResponse,
    CustomerRefundAllocationResponse,
    CustomerRefundResponse,
    DirectDriverCollectionRequest,
    DriverCollectionResponse,
    IdempotencyResultResponse,
    OwnerFinancialSummaryResponse,
    PaymentConfirmRequest,
    PaymentInitiateRequest,
    RefundAllocationRequest,
    RefundRequest,
)


# ==============================================================================
# 1. Payment Request DTO Tests
# ==============================================================================


def test_payment_initiate_request_valid():
    booking_id = uuid.uuid4()
    req = PaymentInitiateRequest(
        booking_id=booking_id,
        payment_stage=PaymentStage.ADVANCE_20,
        payment_gateway=PaymentGateway.RAZORPAY,
        idempotency_key="ik_init_12345",
    )
    assert req.booking_id == booking_id
    assert req.stage == PaymentStage.ADVANCE_20
    assert req.gateway == PaymentGateway.RAZORPAY
    assert req.idempotency_key == "ik_init_12345"


def test_payment_initiate_request_invalid_uuid():
    with pytest.raises(ValidationError) as exc_info:
        PaymentInitiateRequest(
            booking_id="not-a-valid-uuid",  # type: ignore
            stage=PaymentStage.FULL_100,
            gateway=PaymentGateway.STRIPE,
            idempotency_key="ik_test",
        )
    errors = exc_info.value.errors()
    assert any("uuid" in err["type"] for err in errors)


def test_payment_initiate_request_invalid_stage():
    with pytest.raises(ValidationError) as exc_info:
        PaymentInitiateRequest(
            booking_id=uuid.uuid4(),
            stage="INVALID_STAGE",  # type: ignore
            gateway=PaymentGateway.MOCK,
            idempotency_key="ik_test",
        )
    assert len(exc_info.value.errors()) > 0


def test_payment_initiate_request_invalid_gateway():
    # OFFLINE_DRIVER is forbidden for online payment initiation
    with pytest.raises(ValidationError) as exc_info:
        PaymentInitiateRequest(
            booking_id=uuid.uuid4(),
            stage=PaymentStage.FULL_100,
            gateway=PaymentGateway.OFFLINE_DRIVER,
            idempotency_key="ik_test",
        )
    assert any("OFFLINE_DRIVER" in str(err["msg"]) for err in exc_info.value.errors())


def test_payment_initiate_forbidden_client_controlled_fields():
    # Passing 'amount' or 'customer_obligation' must fail via extra="forbid"
    with pytest.raises(ValidationError) as exc_info:
        PaymentInitiateRequest(
            booking_id=uuid.uuid4(),
            stage=PaymentStage.FULL_100,
            gateway=PaymentGateway.MOCK,
            idempotency_key="ik_test",
            amount=Decimal("100.00"),  # type: ignore
        )
    assert any(err["type"] == "extra_forbidden" for err in exc_info.value.errors())


def test_payment_confirm_request_valid_and_forbidden_fields():
    p_id = uuid.uuid4()
    req = PaymentConfirmRequest(
        payment_id=p_id,
        gateway_payment_id="pay_gw_123456",
    )
    assert req.payment_id == p_id
    assert req.gateway_payment_id == "pay_gw_123456"

    # Extra fields forbidden
    with pytest.raises(ValidationError) as exc_info:
        PaymentConfirmRequest(
            payment_id=p_id,
            gateway_payment_id="pay_gw_123456",
            status="SUCCESSFUL",  # type: ignore
        )
    assert any(err["type"] == "extra_forbidden" for err in exc_info.value.errors())


def test_direct_driver_collection_request_validation():
    b_id = uuid.uuid4()
    # Valid with default collected_amount (None)
    req1 = DirectDriverCollectionRequest(
        booking_id=b_id,
        idempotency_key="ik_drv_1",
    )
    assert req1.collected_amount is None

    # Valid with positive Decimal
    req2 = DirectDriverCollectionRequest(
        booking_id=b_id,
        idempotency_key="ik_drv_2",
        collected_amount=Decimal("250.50"),
    )
    assert req2.collected_amount == Decimal("250.50")

    # Reject zero amount
    with pytest.raises(ValidationError):
        DirectDriverCollectionRequest(
            booking_id=b_id,
            idempotency_key="ik_drv_3",
            collected_amount=Decimal("0.00"),
        )

    # Reject negative amount
    with pytest.raises(ValidationError):
        DirectDriverCollectionRequest(
            booking_id=b_id,
            idempotency_key="ik_drv_4",
            collected_amount=Decimal("-50.00"),
        )


# ==============================================================================
# 2. Refund Request DTO Tests
# ==============================================================================


def test_refund_request_valid():
    b_id = uuid.uuid4()
    p_id1 = uuid.uuid4()
    p_id2 = uuid.uuid4()

    req = RefundRequest(
        booking_id=b_id,
        amount=Decimal("150.00"),
        reason="Trip cancellation",
        idempotency_key="ik_rfnd_1",
        allocations=[
            RefundAllocationRequest(payment_id=p_id1, allocated_amount=Decimal("100.00")),
            RefundAllocationRequest(payment_id=p_id2, allocated_amount=Decimal("50.00")),
        ],
    )
    assert req.amount == Decimal("150.00")
    assert len(req.allocations) == 2


def test_refund_request_invalid_amount():
    b_id = uuid.uuid4()
    # Zero amount
    with pytest.raises(ValidationError):
        RefundRequest(
            booking_id=b_id,
            amount=Decimal("0.00"),
            reason="Zero refund",
            idempotency_key="ik_zero",
        )

    # Negative amount
    with pytest.raises(ValidationError):
        RefundRequest(
            booking_id=b_id,
            amount=Decimal("-10.00"),
            reason="Negative refund",
            idempotency_key="ik_neg",
        )


def test_refund_request_allocation_sum_mismatch():
    b_id = uuid.uuid4()
    p_id = uuid.uuid4()
    with pytest.raises(ValidationError) as exc_info:
        RefundRequest(
            booking_id=b_id,
            amount=Decimal("100.00"),
            reason="Mismatch test",
            idempotency_key="ik_mismatch",
            allocations=[
                RefundAllocationRequest(payment_id=p_id, allocated_amount=Decimal("80.00")),
            ],
        )
    assert any("does not equal total refund amount" in str(err["msg"]) for err in exc_info.value.errors())


def test_refund_request_forbidden_client_accounting_fields():
    b_id = uuid.uuid4()
    with pytest.raises(ValidationError) as exc_info:
        RefundRequest(
            booking_id=b_id,
            amount=Decimal("100.00"),
            reason="Attempted override",
            idempotency_key="ik_test",
            cancellation_fee=Decimal("20.00"),  # type: ignore
        )
    assert any(err["type"] == "extra_forbidden" for err in exc_info.value.errors())


# ==============================================================================
# 3. Financial Privacy & Response DTO Tests
# ==============================================================================


def test_customer_payment_response_privacy():
    payment_id = uuid.uuid4()
    booking_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    # Simulated ORM model with sensitive internals
    orm_payment = Payment(
        id=payment_id,
        booking_id=booking_id,
        user_id=42,
        amount=Decimal("1200.50"),
        currency="INR",
        payment_stage="ADVANCE_20",
        payment_gateway="RAZORPAY",
        status="SUCCESSFUL",
        gateway_order_id="order_12345",
        gateway_payment_id="pay_67890",
        idempotency_key="ik_secret_internal_key",
        gateway_response={
            "raw_pan_last4": "1111",
            "card_network": "VISA",
            "gateway_merchant_secret": "sk_live_secret",
            "internal_settlement_fee": "24.50",
        },
        created_at=now,
        updated_at=now,
    )

    response_dto = CustomerPaymentResponse.model_validate(orm_payment)
    dumped = response_dto.model_dump()
    dumped_json = response_dto.model_dump_json()

    # Safe customer fields present
    assert dumped["id"] == payment_id
    assert dumped["booking_id"] == booking_id
    assert dumped["amount"] == Decimal("1200.50")
    assert dumped["status"] == PaymentStatus.SUCCESSFUL
    assert dumped["payment_stage"] == PaymentStage.ADVANCE_20
    assert dumped["payment_gateway"] == PaymentGateway.RAZORPAY
    assert dumped["gateway_order_id"] == "order_12345"

    # PRIVACY VERIFICATION: Sensitive internals NEVER leak to Customer
    assert "gateway_response" not in dumped
    assert "gateway_merchant_secret" not in dumped_json
    assert "raw_pan_last4" not in dumped_json
    assert "internal_settlement_fee" not in dumped_json
    assert "user_id" not in dumped


def test_customer_refund_response_privacy():
    refund_id = uuid.uuid4()
    booking_id = uuid.uuid4()
    payment_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    orm_refund = Refund(
        id=refund_id,
        booking_id=booking_id,
        amount=Decimal("350.00"),
        currency="INR",
        reason="Customer cancellation within free window",
        status="PROCESSED",
        gateway_refund_id="rfnd_gw_secret_id_999",
        idempotency_key="ik_refund_key",
        created_at=now,
        updated_at=now,
    )
    orm_alloc = RefundAllocation(
        id=uuid.uuid4(),
        refund_id=refund_id,
        payment_id=payment_id,
        allocated_amount=Decimal("350.00"),
        created_at=now,
    )
    orm_refund.allocations = [orm_alloc]

    response_dto = CustomerRefundResponse.model_validate(orm_refund)
    dumped = response_dto.model_dump()
    dumped_json = response_dto.model_dump_json()

    assert dumped["id"] == refund_id
    assert dumped["amount"] == Decimal("350.00")
    assert dumped["status"] == RefundStatus.PROCESSED
    assert len(dumped["allocations"]) == 1
    assert dumped["allocations"][0]["allocated_amount"] == Decimal("350.00")

    # PRIVACY VERIFICATION: Gateway refund reference, idempotency key, GL lines stripped
    assert "gateway_refund_id" not in dumped
    assert "rfnd_gw_secret_id_999" not in dumped_json
    assert "idempotency_key" not in dumped


def test_driver_collection_response_privacy():
    payment_id = uuid.uuid4()
    booking_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    orm_payment = Payment(
        id=payment_id,
        booking_id=booking_id,
        user_id=10,  # customer id
        amount=Decimal("800.00"),
        currency="INR",
        payment_stage="REMAINING",
        payment_gateway="OFFLINE_DRIVER",
        status="SUCCESSFUL",
        idempotency_key="ik_offline_drv",
        gateway_response={"driver_user_id": 99, "mode": "CASH"},
        created_at=now,
        updated_at=now,
    )

    response_dto = DriverCollectionResponse.model_validate(orm_payment)
    dumped = response_dto.model_dump()
    dumped_json = response_dto.model_dump_json()

    assert dumped["payment_id"] == payment_id
    assert dumped["booking_id"] == booking_id
    assert dumped["amount"] == Decimal("800.00")
    assert dumped["status"] == PaymentStatus.SUCCESSFUL
    assert dumped["collected_at"] == now

    # PRIVACY VERIFICATION: Driver does not receive customer ID, owner settlement or internal gateway payload
    assert "user_id" not in dumped
    assert "gateway_response" not in dumped
    assert "ik_offline_drv" not in dumped_json


def test_owner_financial_summary_response_privacy():
    booking_id = uuid.uuid4()
    car_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    # Simulated Booking with complex customer/platform financial breakdown
    orm_booking = Booking(
        id=booking_id,
        car_id=car_id,
        customer_id=123,
        owner_of_record_id=456,
        booking_type="SELF_DRIVE",
        status="CONFIRMED",
        start_time=now,
        end_time=now,
        pickup_location="Airport",
        dropoff_location="Airport",
        payment_option="FULL_100",
        payment_stage="FULLY_PAID",
        base_rental_amount=Decimal("3000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("500.00"),
        platform_fee=Decimal("450.00"),
        security_deposit_amount=Decimal("2000.00"),
        customer_obligation_amount=Decimal("4950.00"),
        amount_collected_by_gocars=Decimal("4950.00"),
        amount_paid=Decimal("4950.00"),
        amount_due=Decimal("0.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("4950.00"),
        cancellation_fee=Decimal("0.00"),
        refund_amount=Decimal("0.00"),
        created_at=now,
        updated_at=now,
    )

    response_dto = OwnerFinancialSummaryResponse.model_validate(orm_booking)
    dumped = response_dto.model_dump()
    dumped_json = response_dto.model_dump_json()

    # Owner receives car rental & operational booking status only
    assert dumped["booking_id"] == booking_id
    assert dumped["car_id"] == car_id
    assert dumped["base_rental_amount"] == Decimal("3000.00")
    assert dumped["payment_stage"] == "FULLY_PAID"
    assert dumped["booking_status"] == "CONFIRMED"

    # PRIVACY VERIFICATION: Internal platform fee, discounts, customer obligation stripped
    assert "platform_fee" not in dumped
    assert "promotional_discount" not in dumped
    assert "customer_obligation_amount" not in dumped
    assert "security_deposit_amount" not in dumped
    assert "customer_id" not in dumped
    assert "4950.00" not in dumped_json
    assert "500.00" not in dumped_json
    assert "450.00" not in dumped_json


def test_admin_payment_response_safety():
    payment_id = uuid.uuid4()
    booking_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    orm_payment = Payment(
        id=payment_id,
        booking_id=booking_id,
        user_id=77,
        amount=Decimal("1500.00"),
        currency="INR",
        payment_stage="FULL_100",
        payment_gateway="STRIPE",
        status="SUCCESSFUL",
        gateway_order_id="pi_stripe_order",
        gateway_payment_id="ch_stripe_charge",
        idempotency_key="ik_admin_check",
        gateway_response={"secret_token": "sk_test_xxx", "cvv_verified": True},
        created_at=now,
        updated_at=now,
    )

    response_dto = AdminPaymentResponse.model_validate(orm_payment)
    dumped = response_dto.model_dump()
    dumped_json = response_dto.model_dump_json()

    # Admin receives operational auditing fields
    assert dumped["id"] == payment_id
    assert dumped["user_id"] == 77
    assert dumped["idempotency_key"] == "ik_admin_check"
    assert dumped["gateway_payment_id"] == "ch_stripe_charge"

    # SAFETY: Raw gateway response with card secrets is NOT included even for Admin
    assert "gateway_response" not in dumped
    assert "sk_test_xxx" not in dumped_json
    assert "cvv_verified" not in dumped_json


def test_idempotency_result_response():
    resp = IdempotencyResultResponse(
        idempotency_key="ik_replay_100",
        status=IdempotencyStatus.COMMITTED,
        result={"payment_id": str(uuid.uuid4()), "amount": "500.00"},
    )
    assert resp.status == IdempotencyStatus.COMMITTED
    assert resp.result["amount"] == "500.00"


# ==============================================================================
# 4. Serialization & Formatting Tests
# ==============================================================================


def test_decimal_quantization_consistency():
    # Pass Decimal with single decimal or non-canonical representation
    payment = CustomerPaymentResponse(
        id=uuid.uuid4(),
        booking_id=uuid.uuid4(),
        amount=Decimal("100.5"),  # 1 decimal place
        currency="INR",
        payment_stage=PaymentStage.ADVANCE_20,
        payment_gateway=PaymentGateway.MOCK,
        status=PaymentStatus.SUCCESSFUL,
        created_at=datetime.now(timezone.utc),
    )
    # Quantized strictly to 2 decimal places
    assert payment.amount == Decimal("100.50")
    assert '"amount":"100.50"' in payment.model_dump_json()


def test_null_handling_in_responses():
    payment = CustomerPaymentResponse(
        id=uuid.uuid4(),
        booking_id=uuid.uuid4(),
        amount=Decimal("200.00"),
        currency="INR",
        payment_stage=PaymentStage.SECURITY_DEPOSIT,
        payment_gateway=PaymentGateway.RAZORPAY,
        status=PaymentStatus.PENDING,
        gateway_order_id=None,
        gateway_payment_id=None,
        created_at=datetime.now(timezone.utc),
    )
    dumped = payment.model_dump()
    assert dumped["gateway_order_id"] is None
    assert dumped["gateway_payment_id"] is None


# ==============================================================================
# 5. Centralized Error Handling Integration with DTOs
# ==============================================================================


def test_fastapi_centralized_validation_error_envelope():
    """Verify that submitting invalid DTO data through FastAPI triggers standardized 422 envelope."""
    app = FastAPI()
    register_error_handlers(app)

    @app.post("/test/payments/initiate")
    def dummy_initiate(req: PaymentInitiateRequest):
        return {"ok": True}

    client = TestClient(app)

    # 1. Invalid UUID and invalid stage
    resp = client.post(
        "/test/payments/initiate",
        json={
            "booking_id": "not-a-uuid",
            "payment_stage": "BOGUS_STAGE",
            "payment_gateway": "MOCK",
            "idempotency_key": "ik_123",
        },
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["success"] is False
    assert body["error_code"] == "VALIDATION_ERROR"
    assert "Request validation failed." in body["message"]
    assert "request_id" in body
    assert isinstance(body["details"], list)
    assert len(body["details"]) >= 2

    # 2. Client tampering by injecting forbidden financial amount
    resp_tamper = client.post(
        "/test/payments/initiate",
        json={
            "booking_id": str(uuid.uuid4()),
            "payment_stage": "ADVANCE_20",
            "payment_gateway": "RAZORPAY",
            "idempotency_key": "ik_123",
            "amount": "1.00",  # forbidden client-controlled total
        },
    )
    assert resp_tamper.status_code == 422
    tamper_body = resp_tamper.json()
    assert tamper_body["success"] is False
    assert tamper_body["error_code"] == "VALIDATION_ERROR"
    assert any("amount" in str(detail["loc"]) for detail in tamper_body["details"])
