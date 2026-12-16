"""Запрос цен на исходную фурнитуру, которой нет в библиотечной B3D-сборке."""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.source_construction import (
    load_elements_report,
    load_source_profiles,
)
from app.services.source_hardware_overlay import overlay_source_hardware

REPORTS = {
    "REAL-01": "Кухня Истомина 23 УГЛОВАЯ",
    "REAL-02": "Кухня со скрытыми ящиками",
    "REAL-03": "Санузел Полина",
}


def build_rows() -> list[dict]:
    by_name: dict[str, dict] = {}
    for project_id, report_name in REPORTS.items():
        source = load_elements_report(
            ROOT / "docs/pro100_reports" / report_name / "elements.txt"
        )
        profiles = load_source_profiles(
            ROOT / "docs/pro100_reports" / report_name / "details.txt"
        )
        order = json.loads(
            (
                ROOT / "docs/bazis/working_library/orders"
                / project_id / f"{project_id}_RESULT.json"
            ).read_text(encoding="utf-8")
        )
        overlay = overlay_source_hardware(
            source,
            order["estimate"]["specification"]["products"],
            source_profiles=profiles,
        )
        for row in overlay["added"]:
            key = row["name"]
            target = by_name.setdefault(key, {
                "source": key,
                "category": row["category"],
                "unit": "м" if row["category"] == "profile" else "шт",
                **{project: 0.0 for project in REPORTS},
                "supplier_article": "",
                "supplier_unit_price": "",
                "supplier_invoice": "",
                "confirmation_status": "требуется счёт/подтверждение поставщика",
            })
            target[project_id] += row["quantity"]
    return sorted(by_name.values(), key=lambda row: (row["category"], row["source"]))


def main() -> int:
    rows = build_rows()
    base = ROOT / "docs/bazis/working_library"
    json_path = base / "SOURCE_HARDWARE_PRICE_REQUEST_2026-12-16.json"
    csv_path = base / "SOURCE_HARDWARE_PRICE_REQUEST_2026-12-16.csv"
    json_path.write_text(
        json.dumps({"rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), "позиций")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
