"""Сверка исходной фурнитуры PRO100 с фурнитурой B3D трёх реальных проектов."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.source_construction import (
    load_elements_report,
    load_source_profiles,
)
from app.services.source_hardware import (
    compare_hardware,
    compare_profile_lengths,
)

REPORTS = {
    "REAL-01": "Кухня Истомина 23 УГЛОВАЯ",
    "REAL-02": "Кухня со скрытыми ящиками",
    "REAL-03": "Санузел Полина",
}


def main() -> int:
    result = {}
    for project_id, report_name in REPORTS.items():
        source = load_elements_report(
            ROOT / "docs/pro100_reports" / report_name / "elements.txt"
        )
        order = json.loads(
            (
                ROOT / "docs/bazis/working_library/orders"
                / project_id / f"{project_id}_RESULT.json"
            ).read_text(encoding="utf-8")
        )
        products = order["estimate"]["specification"]["products"]
        result[project_id] = compare_hardware(source, products)
        result[project_id]["profiles"] = compare_profile_lengths(
            load_source_profiles(
                ROOT / "docs/pro100_reports" / report_name / "details.txt"
            ),
            products,
        )
    target = (
        ROOT / "docs/bazis/working_library/source"
        / "SOURCE_HARDWARE_RECONCILIATION_2026-12-16.json"
    )
    target.write_text(
        json.dumps(result, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
