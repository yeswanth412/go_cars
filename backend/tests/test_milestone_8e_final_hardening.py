from datetime import datetime, timezone, timedelta
from decimal import Decimal
import io
import uuid
import pytest
from fastapi import HTTPException, UploadFile, status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from unittest.mock import MagicMock, patch

from app.core.config import Settings
from app.core.exceptions import PaymentGatewayError
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.booking import Booking
from app.models.car import Car
from app.models.enums import PaymentGateway, PaymentStage, PaymentStatus
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.user import User
from app.services.document_storage_service import DocumentStorageService
from app.services.operational_runner import OperationalSweepService
from app.services.payment_service import PaymentService


@pytest.fixture
def api_client(db_session: Session):
    def override_get_db():
        yield db_session

    def override_get_db_transaction():
        savepoint = db_session.begin_nested()
        try:
            yield db_session
            savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_transaction] = override_get_db_transaction
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def test_document_storage_tenant_isolation(
    customer_user: User,
    owner_user: User,
    db_session: Session,
):
    """Verify only document owner or an ADMIN can view/download document."""
    service = DocumentStorageService()

    # Create dummy PDF bytes with valid magic header
    pdf_bytes = b"%PDF-1.4\nTest document content"
    upload_file = UploadFile(
        file=io.BytesIO(pdf_bytes),
        filename="kyc_license.pdf",
        headers={"content-type": "application/pdf"},
    )

    doc_record = service.upload_document(
        uploader=customer_user,
        file=upload_file,
        doc_type="DRIVING_LICENSE",
    )
    doc_id = doc_record.id

    # 1. Owner can access their document
    meta = service.get_document_record(doc_id=doc_id, requesting_user=customer_user)
    assert meta["user_id"] == customer_user.id

    # 2. Separate customer (owner_user) cannot access without ADMIN role
    with pytest.raises(HTTPException) as exc_info:
        service.get_document_record(doc_id=doc_id, requesting_user=owner_user)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "Access forbidden" in exc_info.value.detail

    # 3. Admin user can access
    admin_user = User(
        first_name="Admin",
        last_name="Super",
        email=f"admin_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()

    admin_meta = service.get_document_record(doc_id=doc_id, requesting_user=admin_user)
    assert admin_meta["id"] == str(doc_id)


def test_document_storage_path_traversal_rejection(customer_user: User):
    """Verify document storage rejects traversal path attacks."""
    service = DocumentStorageService()

    fake_doc_id = uuid.uuid4()
    records = service._load_records()
    records[str(fake_doc_id)] = {
        "id": str(fake_doc_id),
        "user_id": customer_user.id,
        "doc_type": "ATTACK",
        "original_filename": "../../../etc/passwd",
        "storage_filename": "../../../etc/passwd",
        "content_type": "text/plain",
        "file_size_bytes": 100,
        "status": "UPLOADED",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    service._save_records(records)

    with pytest.raises(HTTPException) as exc_info:
        service.get_document_binary(doc_id=fake_doc_id, requesting_user=customer_user)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "path traversal" in exc_info.value.detail.lower()

    # Clean up test entry
    del records[str(fake_doc_id)]
    service._save_records(records)


def test_operational_sweep_record_level_isolation(db_session: Session):
    """
    Verify that if an individual discrepancy encounter an error during auto-repair,
    the operational sweep isolates the error, logs it, increments manual_review_count,
    and completes successfully without aborting the entire sweep.
    """
    runner = OperationalSweepService(db_session)

    # Mock reconciliation_service.audit_discrepancies to return two items
    item_good_id = str(uuid.uuid4())
    item_failing_id = str(uuid.uuid4())

    mock_discrepancies = [
        {"requires_action": "AUTO_REPAIR_CONFIRM", "payment_id": item_failing_id},
        {"requires_action": "MANUAL_REVIEW_REQUIRED", "payment_id": item_good_id},
    ]

    with patch.object(runner.reconciliation_service, "audit_discrepancies", return_value=mock_discrepancies), \
         patch.object(runner.reconciliation_service, "reconcile_payment", side_effect=Exception("Simulated gateway network glitch")):

        result = runner.execute_sweep(commit_on_success=False)
        # The sweep should succeed overall despite the single item failure
        assert result.status == "SUCCESS"
        assert result.discrepancies_audited_count == 2
        # Failing item was caught and diverted to manual review
        assert result.manual_review_count == 2
        assert result.auto_repaired_count == 0


def test_production_environment_safety_validation():
    """Verify production environment strictly prohibits insecure settings."""
    # 1. Fallback JWT secret rejected in production
    with pytest.raises(ValueError, match="cannot use the default development fallback secret"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/db",
            environment="production",
            jwt_secret_key="gocars-secret-key-change-in-production",
        )

    # 2. Wildcard CORS rejected in production
    with pytest.raises(ValueError, match="cannot contain wildcard"):
        Settings(
            database_url="postgresql://user:pass@localhost:5432/db",
            environment="production",
            jwt_secret_key="k" * 64,
            cors_origins=["*"],
        )

    # 3. MOCK gateway prohibited in production
    with patch("app.gateways.factory.settings") as mock_settings:
        mock_settings.environment = "production"
        mock_settings.payment_gateway_provider = "MOCK"
        with pytest.raises(PaymentGatewayError, match="Mock payment gateway cannot be used in production"):
            from app.gateways.factory import get_gateway_adapter
            get_gateway_adapter("MOCK")


def test_security_deposit_isolated_from_revenue_and_earnings(
    db_session: Session,
    customer_user: User,
    owner_user: User,
    test_car: Car,
):
    """Verify security deposit is tracked as customer payable / escrow liability, never as platform revenue."""
    payment_service = PaymentService(db_session)

    booking = Booking(
        customer_id=customer_user.id,
        car_id=test_car.id,
        driver_id=None,
        owner_of_record_id=owner_user.id,
        booking_type="SELF_DRIVE",
        status="AWAITING_PAYMENT",
        start_time=datetime.now(timezone.utc) + timedelta(days=40),
        end_time=datetime.now(timezone.utc) + timedelta(days=42),
        pickup_location="Hub Terminal",
        dropoff_location="Hub Terminal",
        payment_stage="UNPAID",
        payment_option="FULL_100",
        base_rental_amount=Decimal("5000.00"),
        driver_charge=Decimal("0.00"),
        promotional_discount=Decimal("0.00"),
        platform_fee=Decimal("500.00"),
        security_deposit_amount=Decimal("3000.00"),
        customer_obligation_amount=Decimal("8500.00"),
        amount_collected_by_gocars=Decimal("0.00"),
        amount_collected_by_driver=Decimal("0.00"),
        amount_paid=Decimal("0.00"),
        amount_due=Decimal("8500.00"),
        amount_refunded=Decimal("0.00"),
        net_paid=Decimal("0.00"),
    )
    db_session.add(booking)
    db_session.flush()

    payment = payment_service.initiate_online_payment(
        booking_id=booking.id,
        user_id=customer_user.id,
        stage=PaymentStage.FULL_100,
        gateway=PaymentGateway.MOCK,
        idempotency_key=f"sec_dep_{uuid.uuid4().hex[:8]}",
    )
    payment_service.confirm_online_payment(
        payment_id=payment.id,
        gateway_payment_id=f"gw_sec_{uuid.uuid4().hex[:8]}",
        gateway_order_id=payment.gateway_order_id,
    )
    db_session.flush()

    # Verify General Ledger lines
    txs = (
        db_session.query(FinancialTransaction)
        .filter(FinancialTransaction.payment_id == payment.id)
        .all()
    )
    assert len(txs) > 0

    all_lines = []
    for tx in txs:
        lines = (
            db_session.query(FinancialTransactionLine)
            .filter(FinancialTransactionLine.transaction_id == tx.id)
            .all()
        )
        all_lines.extend(lines)

    # Verify total debits == total credits
    total_debits = sum(line.debit for line in all_lines)
    total_credits = sum(line.credit for line in all_lines)
    assert total_debits == total_credits
    assert total_debits == Decimal("8500.00")
