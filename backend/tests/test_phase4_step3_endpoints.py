from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.enums import (
    AdjustmentType,
    FinancialTransactionType,
    PartyType,
    PayoutEffect,
    RecipientType,
    SettlementItemType,
    SettlementStatus,
)
from app.models.ledger import FinancialTransaction, FinancialTransactionLine
from app.models.settlement import Settlement, SettlementAdjustment, SettlementItem
from app.models.user import User
from app.schemas.financial import (
    FinancialTransactionCreate,
    LedgerLineCreate,
    SettlementAdjustmentCreate,
    SettlementItemCreate,
)
from app.services.ledger_service import LedgerService
from app.services.settlement_service import SettlementService


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the test session with savepoint rollback."""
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

    test_client = TestClient(app, raise_server_exceptions=False)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def owner_token(owner_user: User) -> str:
    return create_access_token(user_id=owner_user.id, role="CAR_OWNER")


@pytest.fixture
def driver_token(driver_user: User) -> str:
    return create_access_token(user_id=driver_user.id, role="DRIVER")


@pytest.fixture
def customer_token(customer_user: User) -> str:
    return create_access_token(user_id=customer_user.id, role="CUSTOMER")


# ==============================================================================
# 1. Authentication & Authorization Tests
# ==============================================================================


def test_customer_cannot_access_partner_balance(client, customer_token: str):
    """Verify customer role is forbidden from partner balance endpoint."""
    res = client.get(
        "/api/v1/partners/me/balance",
        headers={"Authorization": f"Bearer {customer_token}"}
    )
    assert res.status_code == 403
    assert "partner role required" in res.json()["message"].lower()


def test_customer_cannot_access_partner_settlement_list(client, customer_token: str):
    """Verify customer role is forbidden from partner settlements endpoint."""
    res = client.get(
        "/api/v1/partners/me/settlements",
        headers={"Authorization": f"Bearer {customer_token}"}
    )
    assert res.status_code == 403
    assert "partner role required" in res.json()["message"].lower()


def test_customer_cannot_access_partner_settlement_detail(client, customer_token: str):
    """Verify customer role is forbidden from partner settlement detail endpoint."""
    res = client.get(
        f"/api/v1/partners/me/settlements/{uuid.uuid4()}",
        headers={"Authorization": f"Bearer {customer_token}"}
    )
    assert res.status_code == 403
    assert "partner role required" in res.json()["message"].lower()


def test_unauthenticated_request_rejected(client):
    """Verify missing authorization header returns 401."""
    res = client.get("/api/v1/partners/me/balance")
    assert res.status_code == 401


# ==============================================================================
# 2. Balance Tests (Owner & Driver Distinction, Accounts, Headroom)
# ==============================================================================


def test_owner_receives_only_owner_balance(
    client,
    db_session: Session,
    owner_user: User,
    owner_token: str,
    test_booking
):
    """Verify owner balance derives LIABILITY_OWNER_PAYABLE and ASSET_AR_OWNER."""
    ledger = LedgerService(db_session)

    # Post an owner payable obligation (Credit 4000)
    tx_payable = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWN_PAY_{uuid.uuid4().hex[:8]}",
        description="Owner rental revenue",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("4000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("4000.00")
            )
        ]
    ))

    # Post an owner receivable obligation (Debit 500 on ASSET_AR_OWNER)
    tx_recv = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.OWNER_RECOVERY,
        reference_id=f"OWN_REC_{uuid.uuid4().hex[:8]}",
        description="Owner maintenance advance",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_AR_OWNER",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("500.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="ASSET_CASH_GATEWAY",
                party_type=PartyType.GATEWAY,
                debit=Decimal("0.00"),
                credit=Decimal("500.00")
            )
        ]
    ))

    # Create a draft settlement and allocate 1500
    settle_svc = SettlementService(db_session)
    st = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=st.id,
        item_data=SettlementItemCreate(
            obligation_line_id=tx_payable.lines[1].id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1500.00")
        )
    )

    res = client.get(
        "/api/v1/partners/me/balance",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    data = res.json()

    assert data["recipient_id"] == owner_user.id
    assert data["recipient_type"] == "OWNER"
    assert Decimal(str(data["ledger_partner_payable"])) == Decimal("4000.00")
    assert Decimal(str(data["pending_settlement_amount"])) == Decimal("1500.00")
    assert Decimal(str(data["settled_amount"])) == Decimal("0.00")
    assert Decimal(str(data["outstanding_partner_payable"])) == Decimal("4000.00")  # 4000 - 0 settled
    assert Decimal(str(data["available_settlement_headroom"])) == Decimal("2500.00")  # 4000 - 1500 pending
    assert Decimal(str(data["owner_receivable"])) == Decimal("500.00")
    assert "driver_receivable" not in data or data.get("driver_receivable") is None
    assert data["currency"] == "INR"


def test_driver_receives_only_driver_balance(
    client,
    db_session: Session,
    driver_user: User,
    driver_token: str,
    test_booking
):
    """Verify driver balance derives LIABILITY_DRIVER_PAYABLE and ASSET_AR_DRIVER."""
    ledger = LedgerService(db_session)

    # Post driver payable (Credit 1200)
    tx_drv_pay = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"DRV_PAY_{uuid.uuid4().hex[:8]}",
        description="Driver service fee",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1200.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_DRIVER_PAYABLE",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1200.00")
            )
        ]
    ))

    # Post driver receivable (Debit 300 on ASSET_AR_DRIVER)
    tx_drv_recv = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.DIRECT_COMMISSION_ACCRUAL,
        reference_id=f"DRV_REC_{uuid.uuid4().hex[:8]}",
        description="Driver cash collected offset",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="ASSET_AR_DRIVER",
                party_type=PartyType.DRIVER,
                party_id=driver_user.id,
                debit=Decimal("300.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="REVENUE_PLATFORM_COMMISSION",
                party_type=PartyType.PLATFORM,
                debit=Decimal("0.00"),
                credit=Decimal("300.00")
            )
        ]
    ))

    # Create settled settlement for driver (400 settled)
    settle_svc = SettlementService(db_session)
    st = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=datetime.now(timezone.utc) - timedelta(days=14),
        period_end=datetime.now(timezone.utc) - timedelta(days=7)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=st.id,
        item_data=SettlementItemCreate(
            obligation_line_id=tx_drv_pay.lines[1].id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("400.00")
        )
    )
    settle_svc.transition_status(st.id, SettlementStatus.PROCESSING)
    settle_svc.transition_status(st.id, SettlementStatus.SETTLED, payout_reference="DRV_PAID_001")

    res = client.get(
        "/api/v1/partners/me/balance",
        headers={"Authorization": f"Bearer {driver_token}"}
    )
    assert res.status_code == 200
    data = res.json()

    assert data["recipient_id"] == driver_user.id
    assert data["recipient_type"] == "DRIVER"
    assert Decimal(str(data["ledger_partner_payable"])) == Decimal("1200.00")
    assert Decimal(str(data["settled_amount"])) == Decimal("400.00")
    assert Decimal(str(data["pending_settlement_amount"])) == Decimal("0.00")
    assert Decimal(str(data["outstanding_partner_payable"])) == Decimal("800.00")  # 1200 - 400
    assert Decimal(str(data["available_settlement_headroom"])) == Decimal("800.00")  # 1200 - 400 - 0
    assert Decimal(str(data["driver_receivable"])) == Decimal("300.00")
    assert "owner_receivable" not in data or data.get("owner_receivable") is None


def test_client_cannot_override_partner_identity_via_params(
    client,
    owner_token: str,
    driver_user: User
):
    """Verify supplying recipient_id or partner_id in query params is ignored."""
    res = client.get(
        f"/api/v1/partners/me/balance?recipient_id={driver_user.id}&partner_id={driver_user.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    data = res.json()
    # Still resolves to authenticated owner, not driver
    assert data["recipient_type"] == "OWNER"


# ==============================================================================
# 3. Settlement History Tests
# ==============================================================================


def test_partner_sees_only_own_settlements_and_deterministic_order(
    client,
    db_session: Session,
    owner_user: User,
    driver_user: User,
    owner_token: str
):
    """Verify owner sees only owner settlements in newest-first order."""
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)

    # Create 2 owner settlements at different times
    st1 = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=20),
        period_end=now - timedelta(days=14)
    )
    st2 = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=14),
        period_end=now - timedelta(days=7)
    )

    # Create 1 driver settlement
    st_driver = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=now - timedelta(days=7),
        period_end=now
    )

    res = client.get(
        "/api/v1/partners/me/settlements",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    runs = res.json()

    assert len(runs) >= 2
    run_ids = [r["id"] for r in runs]
    assert str(st2.id) in run_ids
    assert str(st1.id) in run_ids
    assert str(st_driver.id) not in run_ids

    # Verify deterministic ordering: st2 should appear before st1 (newer created_at)
    idx2 = run_ids.index(str(st2.id))
    idx1 = run_ids.index(str(st1.id))
    assert idx2 < idx1


def test_failed_settlements_do_not_appear_as_settled(
    client,
    db_session: Session,
    owner_user: User,
    owner_token: str
):
    """Verify a FAILED settlement reports status FAILED, not SETTLED."""
    settle_svc = SettlementService(db_session)
    st_failed = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.transition_status(st_failed.id, SettlementStatus.FAILED)

    res = client.get(
        "/api/v1/partners/me/settlements",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    runs = res.json()
    match = next(r for r in runs if r["id"] == str(st_failed.id))
    assert match["status"] == "FAILED"


# ==============================================================================
# 4. Settlement Detail Tests & Cross-Partner Isolation
# ==============================================================================


def test_partner_can_retrieve_own_settlement_detail(
    client,
    db_session: Session,
    owner_user: User,
    owner_token: str,
    test_booking
):
    """Verify owner retrieves full settlement detail including items and adjustments."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"OWN_DET_{uuid.uuid4().hex[:8]}",
        description="Detail test",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("2000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("2000.00")
            )
        ]
    ))

    settle_svc = SettlementService(db_session)
    st = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=st.id,
        item_data=SettlementItemCreate(
            obligation_line_id=tx.lines[1].id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1500.00")
        )
    )
    settle_svc.add_adjustment(SettlementAdjustmentCreate(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        adjustment_type=AdjustmentType.PROMOTIONAL_CREDIT,
        amount=Decimal("100.00"),
        payout_effect=PayoutEffect.INCREASE,
        reason="Owner performance bonus",
        settlement_id=st.id
    ))

    res = client.get(
        f"/api/v1/partners/me/settlements/{st.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    data = res.json()

    assert data["id"] == str(st.id)
    assert Decimal(str(data["gross_amount"])) == Decimal("1500.00")
    assert Decimal(str(data["net_amount"])) == Decimal("1600.00")  # 1500 + 100 bonus
    assert len(data["items"]) == 1
    assert data["items"][0]["allocated_amount"] == "1500.00"
    assert data["items"][0]["booking_id"] == str(test_booking.id)
    assert len(data["adjustments"]) == 1
    assert data["adjustments"][0]["amount"] == "100.00"
    assert data["adjustments"][0]["payout_effect"] == "INCREASE"


def test_cross_partner_settlement_access_returns_404(
    client,
    db_session: Session,
    owner_user: User,
    driver_user: User,
    owner_token: str,
    driver_token: str
):
    """Verify owner cannot access driver settlement (404) and driver cannot access owner settlement (404)."""
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)

    st_owner = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    st_driver = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=now - timedelta(days=7),
        period_end=now
    )

    # 1. Driver attempts to access Owner's settlement -> 404
    res1 = client.get(
        f"/api/v1/partners/me/settlements/{st_owner.id}",
        headers={"Authorization": f"Bearer {driver_token}"}
    )
    assert res1.status_code == 404
    assert f"Settlement '{st_owner.id}' not found" in res1.json()["message"]

    # 2. Owner attempts to access Driver's settlement -> 404
    res2 = client.get(
        f"/api/v1/partners/me/settlements/{st_driver.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res2.status_code == 404
    assert f"Settlement '{st_driver.id}' not found" in res2.json()["message"]


def test_nonexistent_settlement_returns_404(client, owner_token: str):
    """Verify non-existent UUID returns 404."""
    random_id = uuid.uuid4()
    res = client.get(
        f"/api/v1/partners/me/settlements/{random_id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 404
    assert f"Settlement '{random_id}' not found" in res.json()["message"]


def test_invalid_settlement_uuid_returns_422(client, owner_token: str):
    """Verify malformed UUID string returns 422."""
    res = client.get(
        "/api/v1/partners/me/settlements/not-a-uuid",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 422


# ==============================================================================
# 5. Privacy Boundary Verification on Live Responses
# ==============================================================================


def test_internal_identifiers_and_customer_data_absent_from_responses(
    client,
    db_session: Session,
    owner_user: User,
    owner_token: str,
    test_booking
):
    """Verify partner detail response strictly hides obligation lines, tx IDs, customer IDs, and gateway info."""
    ledger = LedgerService(db_session)
    tx = ledger.post_transaction(FinancialTransactionCreate(
        transaction_type=FinancialTransactionType.REVENUE_RECOGNITION,
        reference_id=f"PRIV_{uuid.uuid4().hex[:8]}",
        description="Privacy test",
        booking_id=test_booking.id,
        lines=[
            LedgerLineCreate(
                account_code="LIABILITY_CUSTOMER_HOLD",
                party_type=PartyType.CUSTOMER,
                party_id=test_booking.customer_id,
                debit=Decimal("1000.00"),
                credit=Decimal("0.00")
            ),
            LedgerLineCreate(
                account_code="LIABILITY_OWNER_PAYABLE",
                party_type=PartyType.OWNER,
                party_id=owner_user.id,
                debit=Decimal("0.00"),
                credit=Decimal("1000.00")
            )
        ]
    ))

    settle_svc = SettlementService(db_session)
    st = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc)
    )
    settle_svc.allocate_obligation_item(
        settlement_id=st.id,
        item_data=SettlementItemCreate(
            obligation_line_id=tx.lines[1].id,
            booking_id=test_booking.id,
            item_type=SettlementItemType.TRIP_EARNING,
            allocated_amount=Decimal("1000.00")
        )
    )

    res = client.get(
        f"/api/v1/partners/me/settlements/{st.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    data = res.json()

    # Ensure root level has no internal leaks
    assert "recipient_id" not in data
    assert "recipient_type" not in data
    assert "customer_id" not in data
    assert "gateway" not in data

    # Check items
    item = data["items"][0]
    assert "obligation_line_id" not in item
    assert "financial_transaction_id" not in item
    assert "account_code" not in item
    assert "customer_id" not in item
    assert "payment_id" not in item


# ==============================================================================
# 6. Explicit 1-to-1 Tests for Section 12 Specification Requirements
# ==============================================================================


def test_owner_cannot_access_driver_settlement(
    client,
    db_session: Session,
    driver_user: User,
    owner_token: str
):
    """(Requirement 4) Owner cannot access driver's settlement."""
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)
    st = settle_svc.create_settlement_run(
        recipient_id=driver_user.id,
        recipient_type=RecipientType.DRIVER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    res = client.get(
        f"/api/v1/partners/me/settlements/{st.id}",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 404


def test_driver_cannot_access_owner_settlement(
    client,
    db_session: Session,
    owner_user: User,
    driver_token: str
):
    """(Requirement 5) Driver cannot access owner's settlement."""
    settle_svc = SettlementService(db_session)
    now = datetime.now(timezone.utc)
    st = settle_svc.create_settlement_run(
        recipient_id=owner_user.id,
        recipient_type=RecipientType.OWNER,
        period_start=now - timedelta(days=7),
        period_end=now
    )
    res = client.get(
        f"/api/v1/partners/me/settlements/{st.id}",
        headers={"Authorization": f"Bearer {driver_token}"}
    )
    assert res.status_code == 404


def test_partner_id_derived_from_authenticated_user(
    client,
    owner_user: User,
    owner_token: str
):
    """(Requirement 8) Partner ID is derived strictly from authenticated user."""
    res = client.get(
        "/api/v1/partners/me/balance",
        headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert res.status_code == 200
    assert res.json()["recipient_id"] == owner_user.id


def test_correct_payable_and_receivable_accounts_used(
    client,
    db_session: Session,
    owner_user: User,
    driver_user: User,
    owner_token: str,
    driver_token: str
):
    """(Requirements 10, 11, 12) Correct payable & receivable accounts are used."""
    res_owner = client.get("/api/v1/partners/me/balance", headers={"Authorization": f"Bearer {owner_token}"})
    assert res_owner.status_code == 200
    owner_data = res_owner.json()
    assert "owner_receivable" in owner_data
    assert owner_data["recipient_type"] == "OWNER"

    res_driver = client.get("/api/v1/partners/me/balance", headers={"Authorization": f"Bearer {driver_token}"})
    assert res_driver.status_code == 200
    driver_data = res_driver.json()
    assert "driver_receivable" in driver_data
    assert driver_data["recipient_type"] == "DRIVER"

