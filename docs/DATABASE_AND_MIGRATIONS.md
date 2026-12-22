# GoCars — Database, Migrations & Backup/Restore Guide

GoCars uses PostgreSQL with SQLAlchemy 2.0 ORM and a single linear Alembic migration chain.

---

## 1. Schema Summary

- **Alembic Head Revision:** `d4e5f6a7b8c9` (`add_customer_verifications_table`)
- **Total Application Tables:** 32 (plus `alembic_version`)
- **Seeded Reference Data:**
  - `chart_of_accounts`: 10 authoritative double-entry accounts
  - `cancellation_policies`: 9 tiered cancellation rules covering `SELF_DRIVE`, `DRIVER_ONLY`, and `WITH_DRIVER`
- **Primary Key Conventions:**
  - `users.id` and `driver_profiles.id` use `INTEGER`
  - Domain transactional entities (`cars`, `bookings`, `payments`, `trips`, `settlements`, `payout_runs`, `notifications`, `customer_verifications`, etc.) use application-generated `UUID` primary keys without server defaults

---

## 2. Linear Alembic Migration Chain

| Order | Revision | Parent | Description |
| :---: | :--- | :--- | :--- |
| 1 | `5d9e628bc084` | `<base>` | Initial Stage 3.1D relational & financial ledger schema |
| 2 | `3861c89d5686` | `5d9e628bc084` | Add `pricing_configurations` table |
| 3 | `395246744bb8` | `3861c89d5686` | Add `pricing_configurations` unique constraints |
| 4 | `5aab7d9c5e5c` | `395246744bb8` | Support `DRIVER_ONLY` booking type |
| 5 | `6bca8e71f92a` | `5aab7d9c5e5c` | Add `car_images` table & partial primary-image unique index |
| 6 | `7a1b2c3d4e5f` | `6bca8e71f92a` | Add booking status history & cancellation policies |
| 7 | `8b2c3d4e5f6a` | `7a1b2c3d4e5f` | Add dispatch, vehicle handoff, trip telemetry & adjustments |
| 8 | `9c3d4e5f6a7b` | `8b2c3d4e5f6a` | Add `payout_runs`, `payout_run_items` & banking refs |
| 9 | `a1b2c3d4e5f6` | `9c3d4e5f6a7b` | Add owner profiles, car documents & car availability blocks |
| 10 | `b2c3d4e5f6a7` | `a1b2c3d4e5f6` | Add customer emergency contacts & support tickets |
| 11 | `c3d4e5f6a7b8` | `b2c3d4e5f6a7` | Add persistent `notifications` table |
| 12 | `d4e5f6a7b8c9` | `c3d4e5f6a7b8` | Add `customer_verifications` table (migrating KYC out of JSON) |

---

## 3. Common Migration Commands

```bash
# Inspect single Alembic head (must return only d4e5f6a7b8c9)
.venv/bin/alembic -c backend/alembic.ini heads

# Inspect full linear migration history
.venv/bin/alembic -c backend/alembic.ini history

# Check current applied revision on configured DATABASE_URL
.venv/bin/alembic -c backend/alembic.ini current

# Upgrade database to latest head
.venv/bin/alembic -c backend/alembic.ini upgrade head

# Upgrade an isolated local test database
DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_test_20261110" \
  .venv/bin/alembic -c backend/alembic.ini upgrade head
```

---

## 4. Legacy Customer KYC JSON Import Utility

Customer driving/identity KYC records are persisted authoritatively in PostgreSQL (`customer_verifications`). If migrating a local development database that previously stored KYC entries in `backend/storage/records/verifications.json`, use the safe idempotent importer:

```bash
# Dry-run inspection (writes nothing)
PYTHONPATH=backend .venv/bin/python scripts/migration/import_kyc_json_to_db.py --dry-run

# Perform idempotent import (never overwrites existing DB rows, skips missing users, preserves source JSON)
PYTHONPATH=backend .venv/bin/python scripts/migration/import_kyc_json_to_db.py
```

---

## 5. Local Backup & Restore Procedures

### Logical Backup (`pg_dump`)

```bash
mkdir -p backups
pg_dump \
  --format=custom \
  --no-owner \
  --no-privileges \
  --file="backups/gocars_$(date +%Y%m%d_%H%M%S).dump" \
  "$DATABASE_URL"
```

### Restore into a Clean Isolated Database (`pg_restore`)

Never restore directly over an active production database without a verified pre-restore snapshot.

```bash
createdb gocars_restore_verification
pg_restore \
  --no-owner \
  --no-privileges \
  --exit-on-error \
  --dbname="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_verification" \
  backups/gocars_YYYYMMDD_HHMMSS.dump

# Verify Alembic state and row counts after restore
DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/gocars_restore_verification" \
  .venv/bin/alembic -c backend/alembic.ini current
```

### Media & Document Backups

When `DOCUMENT_STORAGE_PROVIDER=LOCAL`, back up `backend/storage/documents/` and `backend/storage/cars/` on the same schedule as PostgreSQL dumps. In multi-node production, switch to S3/GCS with bucket versioning enabled.
