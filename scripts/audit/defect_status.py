"""Контрольный реестр дефектов: статусы OPEN → IN_PROGRESS → FIXED → VERIFIED.

Реестр аудита (`DEFECT_REGISTER.csv`) не переписывается. Контрольный реестр
(`DEFECT_STATUS.csv`) хранит статус, коммит и доказательство проверки.

Примеры:
    python scripts/audit/defect_status.py init
    python scripts/audit/defect_status.py set SEC-01 FIXED --commit abc1234 --note "..."
    python scripts/audit/defect_status.py set SEC-01 VERIFIED --note "pytest tests/test_access_control.py"
    python scripts/audit/defect_status.py report
"""

from __future__ import annotations

import argparse
import csv
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "docs" / "audit" / "2026-12-14"
REGISTER = AUDIT / "DEFECT_REGISTER.csv"
STATUS = AUDIT / "DEFECT_STATUS.csv"
FIELDS = ["id", "priority", "title", "status", "commit", "verified_by", "verified_at", "note"]
VALID = ("OPEN", "IN_PROGRESS", "FIXED", "VERIFIED")


def load_register() -> list[dict[str, str]]:
    with REGISTER.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_status() -> list[dict[str, str]]:
    if not STATUS.exists():
        return []
    with STATUS.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def save_status(rows: list[dict[str, str]]) -> None:
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    with STATUS.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def cmd_init() -> int:
    register = {row["id"]: row for row in load_register()}
    existing = {row["id"]: row for row in load_status()}
    rows = []
    for defect_id, row in register.items():
        current = existing.get(defect_id)
        rows.append(
            current
            or {
                "id": defect_id,
                "priority": row["priority"],
                "title": row["title"],
                "status": "OPEN",
                "commit": "",
                "verified_by": "",
                "verified_at": "",
                "note": "",
            }
        )
    save_status(rows)
    print(f"init: {len(rows)} defects in {STATUS.relative_to(ROOT)}")
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    if args.status not in VALID:
        print(f"status must be one of {VALID}")
        return 2
    rows = load_status()
    if not rows:
        cmd_init()
        rows = load_status()
    found = False
    for row in rows:
        if row["id"] != args.defect_id:
            continue
        found = True
        row["status"] = args.status
        if args.commit:
            row["commit"] = args.commit
        if args.note:
            row["note"] = args.note
        if args.status == "VERIFIED":
            row["verified_by"] = args.verified_by or "agent"
            row["verified_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    if not found:
        print(f"unknown defect: {args.defect_id}")
        return 1
    save_status(rows)
    print(f"{args.defect_id}: {args.status}")
    return 0


def cmd_report() -> int:
    rows = load_status() or (cmd_init() or load_status())
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print("status counts:", counts)
    for row in rows:
        if row["status"] != "OPEN":
            print(f"  {row['id']:9s} {row['status']:11s} {row['commit']:9s} {row['title'][:60]}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    sub.add_parser("report")
    set_parser = sub.add_parser("set")
    set_parser.add_argument("defect_id")
    set_parser.add_argument("status")
    set_parser.add_argument("--commit", default="")
    set_parser.add_argument("--note", default="")
    set_parser.add_argument("--verified-by", default="")
    args = parser.parse_args()
    if args.command == "init":
        return cmd_init()
    if args.command == "report":
        return cmd_report()
    return cmd_set(args)


if __name__ == "__main__":
    raise SystemExit(main())
