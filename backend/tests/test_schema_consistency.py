import psycopg2
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext

from app.db.base import Base
import app.models  # load all 16 models

DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "user": "postgres",
    "password": "Yesh@123",
    "dbname": "gocars"
}

EXPECTED_TABLES = {
    "users",
    "cars",
    "driver_profiles",
    "bookings",
    "chart_of_accounts",
    "financial_transactions",
    "financial_transaction_lines",
    "payments",
    "refunds",
    "refund_allocations",
    "settlements",
    "settlement_items",
    "settlement_adjustments",
    "cancellation_policies",
    "idempotency_records",
    "processed_webhook_events",
    "pricing_configurations",
    "car_images",
    "booking_status_history",
    "dispatch_offers",
    "trip_handoffs",
    "trip_returns",
    "trip_telemetry",
    "payout_runs",
    "payout_items",
    "owner_profiles",
    "car_documents",
    "car_maintenance_blocks",
    "support_tickets",
    "support_messages",
    "notifications",
    "customer_verifications",
    "auth_email_tokens",
    "dev_email_outbox",
}

EXPECTED_COA_ROSTER = {
    ("ASSET_CASH_GATEWAY", "ASSET", "DEBIT"),
    ("ASSET_AR_DRIVER", "ASSET", "DEBIT"),
    ("ASSET_AR_OWNER", "ASSET", "DEBIT"),
    ("LIABILITY_CUSTOMER_HOLD", "LIABILITY", "CREDIT"),
    ("LIABILITY_SECURITY_DEPOSIT", "LIABILITY", "CREDIT"),
    ("LIABILITY_TAX_PAYABLE", "LIABILITY", "CREDIT"),
    ("LIABILITY_OWNER_PAYABLE", "LIABILITY", "CREDIT"),
    ("LIABILITY_DRIVER_PAYABLE", "LIABILITY", "CREDIT"),
    ("REVENUE_PLATFORM_COMMISSION", "REVENUE", "CREDIT"),
    ("EXPENSE_PROMOTIONAL_SUBSIDY", "EXPENSE", "DEBIT"),
}


@pytest.fixture(scope="module")
def db_conn():
    conn = psycopg2.connect(**DB_CONFIG)
    yield conn
    conn.close()


def test_table_count_and_roster(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT table_name 
        FROM information_schema.tables 
        WHERE table_schema = 'public' 
          AND table_type = 'BASE TABLE'
          AND table_name != 'alembic_version';
    """)
    live_tables = {row[0] for row in cur.fetchall()}
    assert live_tables == EXPECTED_TABLES
    assert len(live_tables) == 34
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_primary_key_datatypes(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT tc.table_name, c.column_name, c.data_type
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.columns c
            ON c.table_name = tc.table_name AND c.column_name = kcu.column_name
        WHERE tc.table_schema = 'public'
          AND tc.constraint_type = 'PRIMARY KEY'
          AND tc.table_name != 'alembic_version';
    """)
    pk_map = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
    
    assert pk_map["users"] == ("id", "integer")
    assert pk_map["chart_of_accounts"] == ("account_code", "character varying")
    
    for tbl in EXPECTED_TABLES:
        if tbl not in ("users", "chart_of_accounts"):
            assert pk_map[tbl] == ("id", "uuid"), f"Table {tbl} does not have UUID PK"


def test_user_foreign_keys_are_integer(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT tc.table_name, kcu.column_name, c.data_type
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
        JOIN information_schema.columns c
            ON c.table_name = tc.table_name AND c.column_name = kcu.column_name
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND ccu.table_name = 'users'
          AND ccu.column_name = 'id';
    """)
    user_fks = cur.fetchall()
    assert len(user_fks) == 31
    for tbl, col, dtype in user_fks:
        assert dtype == "integer", f"FK {tbl}.{col} is {dtype}, expected integer"


def test_uuid_pk_has_no_server_defaults(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT tc.table_name, c.column_name, c.column_default
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.columns c
            ON c.table_name = tc.table_name AND c.column_name = kcu.column_name
        WHERE tc.table_schema = 'public'
          AND tc.constraint_type = 'PRIMARY KEY'
          AND c.data_type = 'uuid';
    """)
    rows = cur.fetchall()
    assert len(rows) == 32
    for tbl, col, col_def in rows:
        assert col_def is None, f"Table {tbl} PK has server_default {col_def}, expected None"


def test_booking_schema_strictness(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_name = 'bookings';
    """)
    booking_cols = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
    
    # 1. Driver and owner FKs
    assert "driver_id" in booking_cols
    assert booking_cols["driver_id"] == ("integer", "YES")
    assert "owner_of_record_id" in booking_cols
    assert booking_cols["owner_of_record_id"] == ("integer", "YES")
    assert "assigned_driver_id" not in booking_cols
    assert "claimed_by_driver_id" not in booking_cols
    
    # 2. Financial fields exact names
    required_financial_cols = [
        "base_rental_amount",
        "driver_charge",
        "promotional_discount",
        "platform_fee",
        "security_deposit_amount",
        "customer_obligation_amount",
        "amount_collected_by_gocars",
        "amount_collected_by_driver",
        "amount_paid",
        "amount_due",
        "amount_refunded",
        "net_paid",
        "cancellation_fee",
        "refund_amount",
    ]
    for col in required_financial_cols:
        assert col in booking_cols, f"Missing financial column {col}"
        assert booking_cols[col][0] == "numeric"
        assert booking_cols[col][1] == "NO"
        
    assert "base_price" not in booking_cols
    assert "security_deposit" not in booking_cols
    assert "refunded_amount" not in booking_cols


def test_cars_table_strictness(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = 'cars';
    """)
    car_cols = {row[0] for row in cur.fetchall()}
    assert "daily_rate" not in car_cols


def test_financial_transactions_relationships(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT kcu.column_name, ccu.table_name, rc.delete_rule
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
        JOIN information_schema.referential_constraints rc
            ON tc.constraint_name = rc.constraint_name
        WHERE tc.table_name = 'financial_transactions'
          AND tc.constraint_type = 'FOREIGN KEY';
    """)
    fks = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
    assert fks["booking_id"] == ("bookings", "RESTRICT")
    assert fks["payment_id"] == ("payments", "RESTRICT")
    assert fks["refund_id"] == ("refunds", "RESTRICT")


def test_financial_transaction_lines_relationships(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT kcu.column_name, ccu.table_name, rc.delete_rule
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
        JOIN information_schema.referential_constraints rc
            ON tc.constraint_name = rc.constraint_name
        WHERE tc.table_name = 'financial_transaction_lines'
          AND tc.constraint_type = 'FOREIGN KEY';
    """)
    fks = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
    assert fks["transaction_id"] == ("financial_transactions", "RESTRICT")
    assert fks["account_code"] == ("chart_of_accounts", "RESTRICT")
    assert fks["party_id"] == ("users", "RESTRICT")


def test_chart_of_accounts_exact_roster(db_conn):
    cur = db_conn.cursor()
    cur.execute("""
        SELECT account_code, account_type, normal_balance, is_active
        FROM chart_of_accounts;
    """)
    rows = cur.fetchall()
    assert len(rows) == 10
    actual_roster = {(r[0], r[1], r[2]) for r in rows}
    assert actual_roster == EXPECTED_COA_ROSTER
    for r in rows:
        assert r[3] is True


def test_cancellation_policies_row_count(db_conn):
    cur = db_conn.cursor()
    cur.execute("SELECT COUNT(*) FROM cancellation_policies;")
    count = cur.fetchone()[0]
    assert count == 9


def test_alembic_revision_head():
    import os
    ini_path = "backend/alembic.ini" if os.path.exists("backend/alembic.ini") else "alembic.ini"
    alembic_cfg = Config(ini_path)
    script = ScriptDirectory.from_config(alembic_cfg)
    heads = script.get_heads()
    assert len(heads) == 1
    head_rev = heads[0]
    
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    cur.execute("SELECT version_num FROM alembic_version;")
    current_rev = cur.fetchone()[0]
    conn.close()
    
    assert current_rev == head_rev
    assert current_rev == "g7b8c9d0e1f2"
