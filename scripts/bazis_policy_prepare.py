"""Заполнить calc_settings утверждённой политикой 1.0 на КОПИИ БД."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.financial_policy import current_policy, policy_compliance_issues
from app.services.pricing_policy import PricingPolicy, load_policy_from_sqlite


def prepare_policy_copy(source_db: Path, target_db: Path) -> dict:
    source_db = source_db.resolve()
    target_db = target_db.resolve()
    if source_db == target_db:
        raise ValueError("нельзя изменять рабочую БД: target-db должна быть копией")
    if not target_db.exists():
        target_db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_db, target_db)
    record = current_policy()
    defaults = PricingPolicy()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    values = {
        "name": "Политика 1.0 (утверждена 2026-11-24)",
        "description": record.note,
        "manufacturing_rate": record.coefficients["manufacturing_rate"],
        "installation_rate": record.coefficients["installation_rate"],
        "design_rate": record.coefficients["design_rate"],
        "overhead_rate": record.coefficients["overhead_rate"],
        "profit_rate": record.coefficients["profit_rate"],
        "tech_director_rate": record.coefficients["tech_director_rate"],
        "manager_rate": record.coefficients["manager_rate"],
        "designer_rate": record.coefficients["designer_rate"],
        "measurement_fee": defaults.measurement_fee,
        "delivery_fee": defaults.delivery_fee,
        "delivery_fee_client": defaults.delivery_fee_client,
        "noncash_markup": record.coefficients["noncash_markup"],
        "sheet_utilization": defaults.sheet_utilization,
        "designer_bonus_rate": defaults.designer_bonus_rate,
        "is_default": 1,
        "is_active": 1,
        "updated_at": now,
    }
    connection = sqlite3.connect(target_db)
    connection.row_factory = sqlite3.Row
    try:
        table = connection.execute(
            "select name from sqlite_master where type='table' and name='calc_settings'"
        ).fetchone()
        if table is None:
            raise ValueError("в копии БД нет таблицы calc_settings")
        columns = {row[1] for row in connection.execute("pragma table_info(calc_settings)")}
        values = {key: value for key, value in values.items() if key in columns}
        connection.execute("update calc_settings set is_active=0")
        columns_sql = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        connection.execute(
            f"insert into calc_settings ({columns_sql}) values ({placeholders})",
            tuple(values.values()),
        )
        connection.commit()
    finally:
        connection.close()
    policy = load_policy_from_sqlite(target_db)
    issues = policy_compliance_issues(policy)
    return {
        "target_db": str(target_db),
        "policy_version": policy.version,
        "policy_status": policy.policy_status,
        "source": policy.source,
        "profit_rate": policy.profit_rate,
        "installation_rate": policy.installation_rate,
        "noncash_markup": policy.noncash_markup,
        "compliance_issues": issues,
        "inserted": values,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-db", type=Path,
                        default=ROOT / "data" / "furniture.db")
    parser.add_argument("--target-db", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    result = prepare_policy_copy(args.source_db, args.target_db)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(result, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8",
        )
    print(json.dumps({
        key: result[key] for key in (
            "policy_version", "policy_status", "source", "profit_rate",
            "installation_rate", "noncash_markup", "compliance_issues",
        )
    }, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
