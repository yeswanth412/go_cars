#!/usr/bin/env python3
"""
GoCars Scheduled Operational Maintenance Script
Invoked by container cron / platform scheduler to perform recurring payment expiry and reconciliation sweeps.

Usage:
    python backend/scripts/operational_reconcile_and_expire.py [--expiry-limit 100] [--audit-limit 50]
"""

import argparse
import json
import logging
import sys

from app.db.database import SessionLocal
from app.services.operational_runner import OperationalSweepService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("gocars.cli.operational_sweep")


def main():
    parser = argparse.ArgumentParser(description="GoCars Operational Maintenance Sweeper")
    parser.add_argument("--expiry-limit", type=int, default=100, help="Max payments to expire in single sweep")
    parser.add_argument("--audit-limit", type=int, default=50, help="Max discrepancies to audit in single sweep")
    parser.add_argument("--no-auto-repair", action="store_true", help="Disable automatic repair of confirmed payments")
    args = parser.parse_args()

    logger.info("Initiating scheduled operational maintenance sweep...")
    session = SessionLocal()
    try:
        service = OperationalSweepService(session)
        result = service.execute_sweep(
            payment_expiry_limit=args.expiry_limit,
            reconciliation_audit_limit=args.audit_limit,
            auto_repair=not args.no_auto_repair,
        )
        print(json.dumps(result.to_dict(), indent=2))
        if result.status == "ERROR":
            sys.exit(1)
    finally:
        session.close()


if __name__ == "__main__":
    main()
