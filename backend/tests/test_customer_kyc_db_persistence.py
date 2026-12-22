"""
Phase 1 (Task 8) — Customer KYC PostgreSQL Persistence, Authorization, Concurrency & JSON Migration Tests.

Verifies:
1. Customer KYC submissions persist in PostgreSQL `customer_verifications` across sessions (no JSON dependency).
2. Submission, admin approval, admin rejection, resubmission (`version` monotonicity), and expired license handling.
3. Authorization: customers can only read/submit their own verification; non-admins get 403 on admin endpoints;
   admins cannot approve or reject their own KYC applications.
4. Row-level locking (`SELECT ... FOR UPDATE`) serializes concurrent updates cleanly without lost updates.
5. Safe, idempotent `import_kyc_json_records()` migration script imports new rows, skips existing DB rows
   without overwriting, skips missing users, and writes nothing during `--dry-run`.
"""

from datetime import date, timedelta
import json
from pathlib import Path
import threading
import uuid

from fastapi import status
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import engine, get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.user import User
from app.models.verification import CustomerVerification
from app.schemas.verification import CustomerVerificationSubmitRequest
from app.services.verification_service import VerificationService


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


def _create_user(db_session: Session, role: str, prefix: str) -> User:
    uid = uuid.uuid4().hex[:8]
    user = User(
        first_name=prefix.title(),
        last_name="Tester",
        email=f"{prefix}_{uid}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_test_password",
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


def test_customer_kyc_persists_in_postgresql_and_tracks_version(
    db_session: Session,
    customer_user: User,
):
    """Customer KYC records are stored directly in PostgreSQL customer_verifications with version increments."""
    admin_user = _create_user(db_session, "ADMIN", "kyc_admin")
    svc = VerificationService(db=db_session)

    # 1. Submit initial KYC
    req = CustomerVerificationSubmitRequest(
        legal_name="Ananya Sharma",
        identity_doc_type="DRIVING_LICENSE",
        license_number="TS0920260001",
        license_expiry_date=date.today() + timedelta(days=365),
    )
    submitted = svc.submit_customer_verification(customer_user, req, db=db_session)
    assert submitted.status == "SUBMITTED"
    assert submitted.is_eligible is False
    assert submitted.license_number == "TS0920260001"

    row = db_session.execute(
        select(CustomerVerification).where(CustomerVerification.user_id == customer_user.id)
    ).scalar_one()
    assert row.version == 1
    assert row.status == "SUBMITTED"

    # 2. Admin rejects with reason
    rejected = svc.reject_customer_verification(
        customer_user_id=customer_user.id,
        reason="Blurry license scan",
        admin_user_id=admin_user.id,
        db=db_session,
    )
    assert rejected.status == "REJECTED"
    assert rejected.is_eligible is False
    assert rejected.rejection_reason == "Blurry license scan"
    assert rejected.reviewed_by == admin_user.id
    db_session.refresh(row)
    assert row.version == 2

    # 3. Customer resubmits updated credentials -> status resets to SUBMITTED, version increments
    resub_req = CustomerVerificationSubmitRequest(
        legal_name="Ananya Sharma",
        identity_doc_type="DRIVING_LICENSE",
        license_number="TS0920260002",
        license_expiry_date=date.today() + timedelta(days=730),
    )
    resubmitted = svc.submit_customer_verification(customer_user, resub_req, db=db_session)
    assert resubmitted.status == "SUBMITTED"
    assert resubmitted.rejection_reason is None
    db_session.refresh(row)
    assert row.version == 3

    # 4. Admin approves -> customer becomes eligible for SELF_DRIVE
    approved = svc.approve_customer_verification(
        customer_user_id=customer_user.id,
        admin_user_id=admin_user.id,
        db=db_session,
    )
    assert approved.status == "APPROVED"
    assert approved.is_eligible is True
    assert approved.reviewed_by == admin_user.id
    db_session.refresh(row)
    assert row.version == 4

    eligible, reason = svc.is_customer_self_drive_eligible(customer_user.id, strict=True, db=db_session)
    assert eligible is True
    assert reason is None


def test_customer_kyc_expired_license_rejected_on_submission(
    db_session: Session,
    customer_user: User,
):
    """Expired licenses cannot be submitted."""
    svc = VerificationService(db=db_session)
    req = CustomerVerificationSubmitRequest(
        legal_name="Expired Driver",
        identity_doc_type="DRIVING_LICENSE",
        license_number="DL0120100001",
        license_expiry_date=date.today() - timedelta(days=1),
    )
    with pytest.raises(Exception) as exc_info:
        svc.submit_customer_verification(customer_user, req, db=db_session)
    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST


def test_customer_kyc_api_authorization_and_self_approval_blocked(
    api_client: TestClient,
    db_session: Session,
    customer_user: User,
):
    """Verify RBAC boundaries across customer and admin KYC API routes."""
    other_customer = _create_user(db_session, "CUSTOMER", "other_cust")
    admin_user = _create_user(db_session, "ADMIN", "rbac_admin")

    cust_token = create_access_token(user_id=customer_user.id, role="CUSTOMER")
    other_token = create_access_token(user_id=other_customer.id, role="CUSTOMER")
    admin_token = create_access_token(user_id=admin_user.id, role="ADMIN")

    # 1. Customer submits own KYC via API
    payload = {
        "legal_name": "Kiran Rao",
        "identity_doc_type": "DRIVING_LICENSE",
        "license_number": "KA0520269999",
        "license_expiry_date": (date.today() + timedelta(days=400)).isoformat(),
    }
    resp = api_client.post(
        "/api/v1/customer/verification",
        json=payload,
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["status"] == "SUBMITTED"

    # 2. Other customer cannot view admin queue or approve/reject
    resp_list_forbidden = api_client.get(
        "/api/v1/admin/customers/pending",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert resp_list_forbidden.status_code == status.HTTP_403_FORBIDDEN

    resp_approve_forbidden = api_client.post(
        f"/api/v1/admin/customers/{customer_user.id}/approve",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert resp_approve_forbidden.status_code == status.HTTP_403_FORBIDDEN

    # 3. Admin can see pending customer and approve
    resp_pending = api_client.get(
        "/api/v1/admin/customers/pending",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp_pending.status_code == status.HTTP_200_OK
    pending_ids = [item["user_id"] for item in resp_pending.json()]
    assert customer_user.id in pending_ids

    resp_approve = api_client.post(
        f"/api/v1/admin/customers/{customer_user.id}/approve",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp_approve.status_code == status.HTTP_200_OK
    assert resp_approve.json()["status"] == "APPROVED"

    # 4. Admin cannot approve or reject their own KYC application
    svc = VerificationService(db=db_session)
    svc.submit_customer_verification(
        admin_user,
        CustomerVerificationSubmitRequest(
            legal_name="Self Admin",
            identity_doc_type="DRIVING_LICENSE",
            license_number="MH1220267777",
            license_expiry_date=date.today() + timedelta(days=300),
        ),
        db=db_session,
    )
    resp_self_approve = api_client.post(
        f"/api/v1/admin/customers/{admin_user.id}/approve",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp_self_approve.status_code == status.HTTP_403_FORBIDDEN

    resp_self_reject = api_client.post(
        f"/api/v1/admin/customers/{admin_user.id}/reject",
        json={"reason": "Self reject test"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp_self_reject.status_code == status.HTTP_403_FORBIDDEN


def test_customer_kyc_concurrent_updates_serialized_with_row_locking():
    """
    Two concurrent PostgreSQL sessions updating the same customer_verifications row
    are serialized via SELECT ... FOR UPDATE without errors or lost version increments.
    Uses isolated disposable user rows committed and cleaned up cleanly.
    """
    SessionFactory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    setup_db = SessionFactory()
    uid = uuid.uuid4().hex[:8]
    customer = User(
        first_name="Concurrent",
        last_name="Customer",
        email=f"conc_cust_{uid}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_test_pw",
        role="CUSTOMER",
        is_active=True,
    )
    admin = User(
        first_name="Concurrent",
        last_name="Admin",
        email=f"conc_admin_{uid}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash="hashed_test_pw",
        role="ADMIN",
        is_active=True,
    )
    setup_db.add_all([customer, admin])
    setup_db.commit()
    cust_id = customer.id
    admin_id = admin.id
    setup_db.close()

    try:
        # Create initial verification row
        init_db = SessionFactory()
        try:
            init_cust = init_db.get(User, cust_id)
            VerificationService(db=init_db).submit_customer_verification(
                init_cust,
                CustomerVerificationSubmitRequest(
                    legal_name="Concurrent User",
                    identity_doc_type="DRIVING_LICENSE",
                    license_number=f"CC{uid.upper()}",
                    license_expiry_date=date.today() + timedelta(days=365),
                ),
                db=init_db,
            )
            init_db.commit()
        finally:
            init_db.close()

        # Run two concurrent admin review updates in separate threads & DB sessions
        errors: list[Exception] = []
        barrier = threading.Barrier(2)

        def worker(action: str):
            sess = SessionFactory()
            try:
                barrier.wait(timeout=5)
                svc = VerificationService(db=sess)
                if action == "approve":
                    svc.approve_customer_verification(cust_id, admin_id, db=sess)
                else:
                    svc.reject_customer_verification(cust_id, "Re-check required", admin_id, db=sess)
                sess.commit()
            except Exception as exc:
                sess.rollback()
                errors.append(exc)
            finally:
                sess.close()

        t1 = threading.Thread(target=worker, args=("approve",))
        t2 = threading.Thread(target=worker, args=("reject",))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        assert not errors, f"Concurrent KYC updates raised errors: {errors}"

        check_db = SessionFactory()
        try:
            final_row = check_db.execute(
                select(CustomerVerification).where(CustomerVerification.user_id == cust_id)
            ).scalar_one()
            # Initial submit (v1) + two serialized updates (v2, v3) -> version MUST be 3
            assert final_row.version == 3
            assert final_row.status in ("APPROVED", "REJECTED")
        finally:
            check_db.close()
    finally:
        cleanup_db = SessionFactory()
        try:
            verif_row = cleanup_db.execute(
                select(CustomerVerification).where(CustomerVerification.user_id == cust_id)
            ).scalar_one_or_none()
            if verif_row:
                cleanup_db.delete(verif_row)
            c_obj = cleanup_db.get(User, cust_id)
            a_obj = cleanup_db.get(User, admin_id)
            if c_obj:
                cleanup_db.delete(c_obj)
            if a_obj:
                cleanup_db.delete(a_obj)
            cleanup_db.commit()
        finally:
            cleanup_db.close()


def test_kyc_json_migration_script_is_safe_and_idempotent(
    db_session: Session,
    tmp_path: Path,
):
    """
    Verify scripts/migration/import_kyc_json_to_db.py:
    - dry_run writes nothing
    - imports valid legacy records for existing users
    - skips existing DB records without overwriting them
    - skips missing/orphaned users safely
    - leaves source JSON untouched
    """
    import importlib.util

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "migration" / "import_kyc_json_to_db.py"
    spec = importlib.util.spec_from_file_location("import_kyc_json_to_db", script_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    user_new = _create_user(db_session, "CUSTOMER", "mig_new")
    user_existing = _create_user(db_session, "CUSTOMER", "mig_exist")
    admin = _create_user(db_session, "ADMIN", "mig_admin")

    # Pre-seed an authoritative PostgreSQL row for user_existing
    svc = VerificationService(db=db_session)
    svc.submit_customer_verification(
        user_existing,
        CustomerVerificationSubmitRequest(
            legal_name="Authoritative DB Name",
            identity_doc_type="DRIVING_LICENSE",
            license_number="DBKEEP0001",
            license_expiry_date=date.today() + timedelta(days=500),
        ),
        db=db_session,
    )
    svc.approve_customer_verification(user_existing.id, admin.id, db=db_session)

    # Create temporary legacy JSON fixture
    legacy_payload = {
        "customers": {
            str(user_new.id): {
                "user_id": user_new.id,
                "legal_name": "Legacy Migrated Customer",
                "identity_doc_type": "DRIVING_LICENSE",
                "license_number": "LEG20260001",
                "license_expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                "status": "APPROVED",
                "rejection_reason": None,
                "document_id": None,
                "submitted_at": "2026-10-01T10:00:00+00:00",
                "reviewed_at": "2026-10-01T11:00:00+00:00",
                "reviewed_by": admin.id,
            },
            str(user_existing.id): {
                "user_id": user_existing.id,
                "legal_name": "Stale JSON Should Not Overwrite",
                "identity_doc_type": "DRIVING_LICENSE",
                "license_number": "STALE9999",
                "license_expiry_date": (date.today() + timedelta(days=100)).isoformat(),
                "status": "REJECTED",
                "rejection_reason": "Stale rejection",
                "submitted_at": "2026-09-01T10:00:00+00:00",
            },
            "99999999": {
                "user_id": 99999999,
                "legal_name": "Orphaned User",
                "identity_doc_type": "DRIVING_LICENSE",
                "license_number": "ORPHAN001",
                "license_expiry_date": (date.today() + timedelta(days=100)).isoformat(),
                "status": "SUBMITTED",
            },
        }
    }
    json_file = tmp_path / "verifications.json"
    original_text = json.dumps(legacy_payload, indent=2)
    json_file.write_text(original_text, encoding="utf-8")

    # 1. Dry-run reports 1 importable, 1 existing, 1 missing user — writes nothing
    dry_summary = mod.import_kyc_json_records(db=db_session, json_path=json_file, dry_run=True)
    assert dry_summary == {
        "imported": 1,
        "skipped_existing": 1,
        "skipped_missing_user": 1,
        "skipped_invalid": 0,
    }
    assert svc.get_customer_verification(user_new.id, db=db_session) is None

    # 2. Real import writes user_new, leaves user_existing untouched
    real_summary = mod.import_kyc_json_records(db=db_session, json_path=json_file, dry_run=False)
    assert real_summary == {
        "imported": 1,
        "skipped_existing": 1,
        "skipped_missing_user": 1,
        "skipped_invalid": 0,
    }

    migrated = svc.get_customer_verification(user_new.id, db=db_session)
    assert migrated is not None
    assert migrated.legal_name == "Legacy Migrated Customer"
    assert migrated.status == "APPROVED"

    preserved = svc.get_customer_verification(user_existing.id, db=db_session)
    assert preserved is not None
    assert preserved.legal_name == "Authoritative DB Name"
    assert preserved.status == "APPROVED"
    assert preserved.license_number == "DBKEEP0001"

    # 3. Second run is completely idempotent (0 newly imported, 2 skipped_existing)
    repeat_summary = mod.import_kyc_json_records(db=db_session, json_path=json_file, dry_run=False)
    assert repeat_summary == {
        "imported": 0,
        "skipped_existing": 2,
        "skipped_missing_user": 1,
        "skipped_invalid": 0,
    }

    # 4. Source JSON file was never modified
    assert json_file.read_text(encoding="utf-8") == original_text
