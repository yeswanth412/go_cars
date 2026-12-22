from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    DuplicateSettlementPayoutError,
    InvalidPayoutRunStateError,
    PayoutError,
)
from app.dependencies.auth import create_access_token
from app.gateways.mock_banking import MockBankingAdapter
from app.main import app
from app.models.booking import Booking
from app.models.enums import (
    FinancialTransactionType,
    PartyType,
    PayoutItemStatus,
    PayoutRunStatus,
    RecipientType,
    ReconciliationStatus,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import ChartOfAccounts, FinancialTransaction, FinancialTransactionLine
from app.models.payout import PayoutItem, PayoutRun
from app.models.settlement import Settlement, SettlementItem
from app.models.user import User
from app.schemas.financial import FinancialTransactionCreate, LedgerLineCreate
from app.services.ledger_service import LedgerService
from app.services.payout_service import PayoutService
from app.services.settlement_service import SettlementService


@pytest.fixture
def admin_user(db_session: Session) -> User:
    user = User(
        first_name="Admin",
        last_name="Payout",
        email=f"admin_payout_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_pw_test",
        role="ADMIN",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def owner_with_settlement(db_session: Session, owner_user: User, test_booking: Booking) -> tuple[User, Settlement]:
    """Create owner with initial ledger payable and a completed settlement."""
    ledger_svc = LedgerService(db_session)
    # Post liability payable to owner
    debit_line = LedgerLineCreate(
        account_code="LIABILITY_CUSTOMER_HOLD",
        party_type=PartyType.CUSTOMER,
        party_id=None,
        debit=Decimal("10000.00"),
        credit=Decimal("0.00"),
        currency="INR",
    )
    credit_line = LedgerLineCreate(
        account_code="LIABILITY_OWNER_PAYABLE",
        party_type=PartyType.OWNER,
        party_id=owner_user.id,
        debit=Decimal("0.00"),
        credit=Decimal("10000.00"),
        currency="INR",
    )
    tx = ledger_svc.post_transaction(
        FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"OWNER_EARN_{uuid.uuid4().hex[:8]}",
            description="Owner initial earnings allocation",
            currency="INR",
            lines=[debit_line, credit_line],
        )
    )

    now = datetime.now(timezone.utc)
    settlement = Settlement(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER.value,
        period_start=now - timedelta(days=7),
        period_end=now,
        gross_amount=Decimal("10000.00"),
        deductions_amount=Decimal("2000.00"),
        net_amount=Decimal("8000.00"),
        currency="INR",
        status=SettlementStatus.PROCESSING.value,
    )
    db_session.add(settlement)
    db_session.flush()

    item = SettlementItem(
        settlement_id=settlement.id,
        obligation_line_id=tx.lines[1].id,
        booking_id=test_booking.id,
        item_type=SettlementItemType.TRIP_EARNING.value,
        allocated_amount=Decimal("10000.00"),
    )
    db_session.add(item)
    db_session.flush()
    return owner_user, settlement


@pytest.fixture
def driver_with_settlement(db_session: Session, driver_user: User, test_booking: Booking) -> tuple[User, Settlement]:
    """Create driver with initial ledger payable and a completed settlement."""
    ledger_svc = LedgerService(db_session)
    # Post liability payable to driver
    debit_line = LedgerLineCreate(
        account_code="LIABILITY_CUSTOMER_HOLD",
        party_type=PartyType.CUSTOMER,
        party_id=None,
        debit=Decimal("5000.00"),
        credit=Decimal("0.00"),
        currency="INR",
    )
    credit_line = LedgerLineCreate(
        account_code="LIABILITY_DRIVER_PAYABLE",
        party_type=PartyType.DRIVER,
        party_id=driver_user.id,
        debit=Decimal("0.00"),
        credit=Decimal("5000.00"),
        currency="INR",
    )
    tx = ledger_svc.post_transaction(
        FinancialTransactionCreate(
            transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
            reference_id=f"DRIVER_EARN_{uuid.uuid4().hex[:8]}",
            description="Driver initial earnings allocation",
            currency="INR",
            lines=[debit_line, credit_line],
        )
    )

    now = datetime.now(timezone.utc)
    settlement = Settlement(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER.value,
        period_start=now - timedelta(days=7),
        period_end=now,
        gross_amount=Decimal("5000.00"),
        deductions_amount=Decimal("500.00"),
        net_amount=Decimal("4500.00"),
        currency="INR",
        status=SettlementStatus.PROCESSING.value,
    )
    db_session.add(settlement)
    db_session.flush()

    item = SettlementItem(
        settlement_id=settlement.id,
        obligation_line_id=tx.lines[1].id,
        booking_id=test_booking.id,
        item_type=SettlementItemType.TRIP_EARNING.value,
        allocated_amount=Decimal("5000.00"),
    )
    db_session.add(item)
    db_session.flush()
    return driver_user, settlement



# =============================================================================
# 1. Payout Eligibility & Aggregation Tests
# =============================================================================

def test_payout_eligibility_and_aggregation(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
    driver_with_settlement: tuple[User, Settlement],
):
    owner, owner_settle = owner_with_settlement
    driver, driver_settle = driver_with_settlement

    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
        currency="INR",
    )

    assert run.id is not None
    assert run.status == PayoutRunStatus.DRAFT.value
    assert run.total_partners == 2
    assert run.total_gross_amount == Decimal("15000.00")
    assert run.total_deductions_amount == Decimal("2500.00")
    assert run.total_net_amount == Decimal("12500.00")
    assert len(run.items) == 2

    # Verify items have masked bank account details
    for item in run.items:
        assert item.bank_account_mask.startswith("XXXX-XXXX-")
        assert item.status == PayoutItemStatus.PENDING.value
        assert item.net_amount in (Decimal("8000.00"), Decimal("4500.00"))


def test_payout_filtering_by_partner_type(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
    driver_with_settlement: tuple[User, Settlement],
):
    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
        currency="INR",
        partner_type="OWNER",
    )

    assert run.total_partners == 1
    assert run.total_net_amount == Decimal("8000.00")
    assert len(run.items) == 1
    assert run.items[0].partner_type == "OWNER"


# =============================================================================
# 2. Duplicate Settlement Inclusion & Constraint Tests
# =============================================================================

def test_duplicate_settlement_inclusion_prevented(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
):
    owner, settlement = owner_with_settlement
    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    # First run includes settlement
    service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
        settlement_ids=[settlement.id],
    )

    # Attempting to include the same settlement in a second run must raise DuplicateSettlementPayoutError
    with pytest.raises(DuplicateSettlementPayoutError):
        service.create_payout_run(
            admin_user_id=admin_user.id,
            period_start=now - timedelta(days=10),
            period_end=now + timedelta(days=1),
            settlement_ids=[settlement.id],
        )


# =============================================================================
# 3. Payout Run Lifecycle State Transitions
# =============================================================================

def test_payout_run_approval_and_invalid_state_transitions(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
):
    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )

    # Cannot process DRAFT run before approval
    with pytest.raises(InvalidPayoutRunStateError):
        service.process_payout_run(payout_run_id=run.id, admin_user_id=admin_user.id)

    # Approve run
    approved_run = service.approve_payout_run(payout_run_id=run.id, admin_user_id=admin_user.id)
    assert approved_run.status == PayoutRunStatus.APPROVED.value
    assert approved_run.approved_by_user_id == admin_user.id

    # Cannot re-approve APPROVED run
    with pytest.raises(InvalidPayoutRunStateError):
        service.approve_payout_run(payout_run_id=run.id, admin_user_id=admin_user.id)


# =============================================================================
# 4. Successful Disbursement & Double-Entry Ledger Tests
# =============================================================================

def test_successful_payout_disbursement_and_gl_postings(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
    driver_with_settlement: tuple[User, Settlement],
):
    owner, owner_settle = owner_with_settlement
    driver, driver_settle = driver_with_settlement

    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )
    service.approve_payout_run(run.id, admin_user.id)

    # Process run with default mock banking (SUCCESS)
    processed_run = service.process_payout_run(run.id, admin_user.id)

    assert processed_run.status == PayoutRunStatus.SETTLED.value
    assert processed_run.settled_at is not None

    for item in processed_run.items:
        assert item.status == PayoutItemStatus.SETTLED.value
        assert item.banking_reference is not None
        assert item.disbursed_at is not None
        assert item.financial_transaction_id is not None

        # Verify balanced GL transaction
        tx = db_session.get(FinancialTransaction, item.financial_transaction_id)
        assert tx is not None
        assert tx.transaction_type == FinancialTransactionType.SETTLEMENT_DISBURSEMENT.value
        assert len(tx.lines) == 2

        debit_line = next(line for line in tx.lines if line.debit > Decimal("0.00"))
        credit_line = next(line for line in tx.lines if line.credit > Decimal("0.00"))

        assert debit_line.debit == item.net_amount
        assert credit_line.credit == item.net_amount
        assert credit_line.account_code == "ASSET_CASH_GATEWAY"

        if item.partner_type == "OWNER":
            assert debit_line.account_code == "LIABILITY_OWNER_PAYABLE"
            assert debit_line.party_id == owner.id
        else:
            assert debit_line.account_code == "LIABILITY_DRIVER_PAYABLE"
            assert debit_line.party_id == driver.id

    # Verify source settlements are updated to SETTLED
    db_session.refresh(owner_settle)
    db_session.refresh(driver_settle)
    assert owner_settle.status == SettlementStatus.SETTLED.value
    assert driver_settle.status == SettlementStatus.SETTLED.value
    assert owner_settle.payout_reference is not None


# =============================================================================
# 5. Partial Batch Failure & Retry Tests
# =============================================================================

def test_partial_batch_disbursement_and_retry(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
    driver_with_settlement: tuple[User, Settlement],
):
    owner, owner_settle = owner_with_settlement
    driver, driver_settle = driver_with_settlement

    mock_bank = MockBankingAdapter()
    # Force driver payout to fail
    mock_bank.set_partner_override(driver.id, "FAILED")

    service = PayoutService(db_session, banking_adapter=mock_bank)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )
    service.approve_payout_run(run.id, admin_user.id)

    processed_run = service.process_payout_run(run.id, admin_user.id, banking_adapter=mock_bank)

    # Partial success
    assert processed_run.status == PayoutRunStatus.PARTIALLY_SETTLED.value

    owner_item = next(i for i in processed_run.items if i.partner_id == owner.id)
    driver_item = next(i for i in processed_run.items if i.partner_id == driver.id)

    assert owner_item.status == PayoutItemStatus.SETTLED.value
    assert owner_item.financial_transaction_id is not None
    first_tx_id = owner_item.financial_transaction_id

    assert driver_item.status == PayoutItemStatus.FAILED.value
    assert driver_item.failure_reason is not None
    assert driver_item.financial_transaction_id is None

    # Now clear driver failure override and retry
    mock_bank.set_partner_override(driver.id, "SUCCESS")
    retried_run = service.retry_failed_items(run.id, admin_user.id, banking_adapter=mock_bank)

    assert retried_run.status == PayoutRunStatus.SETTLED.value

    # Refresh items
    db_session.refresh(owner_item)
    db_session.refresh(driver_item)

    # Driver item is now SETTLED with a new GL transaction
    assert driver_item.status == PayoutItemStatus.SETTLED.value
    assert driver_item.financial_transaction_id is not None

    # Crucial: Owner item was NOT re-disbursed and GL transaction was NOT duplicated
    assert owner_item.status == PayoutItemStatus.SETTLED.value
    assert owner_item.financial_transaction_id == first_tx_id


# =============================================================================
# 6. Simulated Pending Disbursement & Reconciliation Tests
# =============================================================================

def test_pending_disbursement_and_banking_reconciliation(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
):
    owner, owner_settle = owner_with_settlement

    mock_bank = MockBankingAdapter(force_status="PENDING")
    service = PayoutService(db_session, banking_adapter=mock_bank)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )
    service.approve_payout_run(run.id, admin_user.id)
    service.process_payout_run(run.id, admin_user.id, banking_adapter=mock_bank)

    item = run.items[0]
    assert item.status == PayoutItemStatus.SUBMITTED.value
    banking_ref = item.banking_reference
    assert banking_ref is not None

    # Simulate bank reconciliation confirmation
    confirmations = [
        {
            "banking_reference": banking_ref,
            "status": "SUCCESS",
            "amount": str(item.net_amount),
            "notes": "Bank settlement confirmation",
        },
        {
            "banking_reference": "NON_EXISTENT_REF_999",
            "status": "SUCCESS",
            "amount": "1000.00",
        },
    ]

    recon_result = service.reconcile_banking_results(
        payout_run_id=run.id,
        confirmations=confirmations,
        admin_user_id=admin_user.id,
    )

    assert recon_result["matched_count"] == 1
    assert recon_result["unknown_count"] == 1

    # Verify item transitioned to SETTLED and GL transaction posted
    db_session.refresh(item)
    assert item.status == PayoutItemStatus.SETTLED.value
    assert item.reconciliation_status == ReconciliationStatus.MATCHED.value
    assert item.financial_transaction_id is not None


# =============================================================================
# 7. Banking Batch Export & Masking Tests
# =============================================================================

def test_banking_batch_export_masks_account_details(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
):
    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )

    batch_data = service.export_banking_batch(run.id)
    assert batch_data["batch_reference"] == run.batch_reference
    assert batch_data["total_records"] == 1
    assert batch_data["currency"] == "INR"

    rec = batch_data["records"][0]
    assert rec["bank_account_mask"].startswith("XXXX-XXXX-")
    assert "password" not in rec
    assert "token" not in rec


# =============================================================================
# 8. Webhook Signature & Duplicate Protection Tests
# =============================================================================

def test_mock_banking_adapter_webhook_signature_and_duplicates():
    adapter = MockBankingAdapter(secret="test_secret_key_123")
    payload = b'{"event_id": "evt_123", "status": "SUCCESS"}'

    import hashlib
    import hmac
    valid_sig = hmac.new(b"test_secret_key_123", payload, hashlib.sha256).hexdigest()

    assert adapter.verify_webhook_signature(payload, valid_sig) is True
    assert adapter.verify_webhook_signature(payload, "invalid_sig_abc") is False

    # Duplicate webhook handling
    parsed1 = adapter.parse_confirmation_webhook({"event_id": "evt_unique_1", "status": "SUCCESS"})
    assert parsed1["is_duplicate"] is False

    parsed2 = adapter.parse_confirmation_webhook({"event_id": "evt_unique_1", "status": "SUCCESS"})
    assert parsed2["is_duplicate"] is True


# =============================================================================
# 9. RBAC & API Endpoints Tests
# =============================================================================

@pytest.fixture
def client(db_session: Session):
    def override_get_db():
        yield db_session

    from app.db.database import get_db
    from app.dependencies.transaction import get_db_transaction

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
    test_client = TestClient(app, raise_server_exceptions=False)
    yield test_client
    app.dependency_overrides.clear()


def test_admin_and_partner_payout_api_endpoints_rbac(
    client: TestClient,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
    customer_user: User,
):
    owner, settle = owner_with_settlement

    admin_token = create_access_token(admin_user.id, role="ADMIN")
    owner_token = create_access_token(owner.id, role="OWNER")
    customer_token = create_access_token(customer_user.id, role="CUSTOMER")

    now = datetime.now(timezone.utc)
    create_payload = {
        "period_start": (now - timedelta(days=10)).isoformat(),
        "period_end": (now + timedelta(days=1)).isoformat(),
        "currency": "INR",
    }

    # 1. Customer cannot create payout run (403)
    resp = client.post(
        "/api/v1/admin/payouts/runs",
        json=create_payload,
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert resp.status_code == 403

    # 2. Admin creates payout run (201)
    resp = client.post(
        "/api/v1/admin/payouts/runs",
        json=create_payload,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 201
    run_data = resp.json()
    run_id = run_data["id"]

    # 3. Admin lists payout runs (200)
    resp = client.get(
        "/api/v1/admin/payouts/runs",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) >= 1

    # 4. Admin gets payout run detail (200)
    resp = client.get(
        f"/api/v1/admin/payouts/runs/{run_id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()["items"]) == 1
    payout_item_id = resp.json()["items"][0]["id"]

    # 5. Admin approves payout run (200)
    resp = client.post(
        f"/api/v1/admin/payouts/runs/{run_id}/approve",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "APPROVED"

    # 6. Admin processes payout run (200)
    resp = client.post(
        f"/api/v1/admin/payouts/runs/{run_id}/process",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "SETTLED"

    # 7. Admin exports banking batch (200)
    resp = client.get(
        f"/api/v1/admin/payouts/runs/{run_id}/export",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    assert "records" in resp.json()

    # 8. Owner views their payout history (200)
    resp = client.get(
        "/api/v1/owner/payouts",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) >= 1
    assert resp.json()[0]["id"] == payout_item_id

    # 9. Owner views their payout item detail (200)
    resp = client.get(
        f"/api/v1/owner/payouts/{payout_item_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == payout_item_id

    # 10. Owner views pending payable balance (200)
    resp = client.get(
        "/api/v1/owner/payouts/pending",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp.status_code == 200
    assert "outstanding_payable" in resp.json()

    # 11. Customer attempts to view owner payout item (403)
    resp = client.get(
        f"/api/v1/owner/payouts/{payout_item_id}",
        headers={"Authorization": f"Bearer {customer_token}"},
    )
    assert resp.status_code == 403


def test_driver_payout_api_endpoints_rbac(
    client: TestClient,
    admin_user: User,
    driver_with_settlement: tuple[User, Settlement],
    owner_with_settlement: tuple[User, Settlement],
):
    driver, driver_settle = driver_with_settlement
    owner, owner_settle = owner_with_settlement

    admin_token = create_access_token(admin_user.id, role="ADMIN")
    driver_token = create_access_token(driver.id, role="DRIVER")
    owner_token = create_access_token(owner.id, role="OWNER")

    now = datetime.now(timezone.utc)
    create_payload = {
        "period_start": (now - timedelta(days=10)).isoformat(),
        "period_end": (now + timedelta(days=1)).isoformat(),
        "currency": "INR",
        "partner_type": "DRIVER",
    }

    # Admin creates and processes driver payout run
    resp = client.post(
        "/api/v1/admin/payouts/runs",
        json=create_payload,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 201
    run_id = resp.json()["id"]

    client.post(
        f"/api/v1/admin/payouts/runs/{run_id}/approve",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    resp = client.post(
        f"/api/v1/admin/payouts/runs/{run_id}/process",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    driver_item_id = resp.json()["items"][0]["id"]

    # 1. Driver views payout history (200)
    resp = client.get(
        "/api/v1/drivers/payouts",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 1
    assert resp.json()[0]["id"] == driver_item_id

    # 2. Driver views specific payout item (200)
    resp = client.get(
        f"/api/v1/drivers/payouts/{driver_item_id}",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == driver_item_id

    # 3. Driver views pending payable (200)
    resp = client.get(
        "/api/v1/drivers/payouts/pending",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert resp.status_code == 200
    assert "available_headroom" in resp.json()

    # 4. Cross-tenant isolation: Owner cannot access driver's item (404)
    resp = client.get(
        f"/api/v1/owner/payouts/{driver_item_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp.status_code == 404

    # 5. Cross-tenant isolation: Driver cannot access driver route with non-existent or other id (404)
    resp = client.get(
        f"/api/v1/drivers/payouts/{uuid.uuid4()}",
        headers={"Authorization": f"Bearer {driver_token}"},
    )
    assert resp.status_code == 404


def test_payout_run_all_items_failed_status(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
):
    mock_bank = MockBankingAdapter(force_status="FAILED", failure_reason="Bank network outage")
    service = PayoutService(db_session, banking_adapter=mock_bank)
    now = datetime.now(timezone.utc)

    run = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )
    service.approve_payout_run(run.id, admin_user.id)
    processed_run = service.process_payout_run(run.id, admin_user.id, banking_adapter=mock_bank)

    assert processed_run.status == PayoutRunStatus.FAILED.value
    assert "All payout items failed banking disbursement" in processed_run.failure_reason
    assert processed_run.items[0].status == PayoutItemStatus.FAILED.value


def test_database_partial_unique_index_enforcement(
    db_session: Session,
    admin_user: User,
    owner_with_settlement: tuple[User, Settlement],
):
    owner, settlement = owner_with_settlement
    service = PayoutService(db_session)
    now = datetime.now(timezone.utc)

    run1 = service.create_payout_run(
        admin_user_id=admin_user.id,
        period_start=now - timedelta(days=10),
        period_end=now + timedelta(days=1),
    )

    # Attempt to directly insert a second active PayoutItem with the same settlement_id in DB
    duplicate_item = PayoutItem(
        payout_run_id=run1.id,
        partner_id=owner.id,
        partner_type="OWNER",
        settlement_id=settlement.id,
        gross_amount=settlement.gross_amount,
        deductions_amount=settlement.deductions_amount,
        net_amount=settlement.net_amount,
        currency="INR",
        status=PayoutItemStatus.PENDING.value,
    )
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError) as exc_info:
        with db_session.begin_nested():
            db_session.add(duplicate_item)
            db_session.flush()
    assert "uq_payout_items_active_settlement" in str(exc_info.value)

