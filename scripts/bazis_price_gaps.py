"""P0-04: ценовой разрыв по проектам и категориям (без PII)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

METRICS = {
    "ldsp": "ldsp_cost",
    "edge": "edge_cost",
    "hdf": "hdf_cost",
    "hinges": "hinge_cost",
    "drawers": "drawer_cost",
}


def main() -> int:
    data = json.loads(Path("temp/reconstruction_cost.json").read_text(encoding="utf-8"))
    records = list(data.get("accepted") or []) + list(data.get("rejected") or [])
    mapping = json.loads(Path("temp/diagnostics_project_map.json").read_text(encoding="utf-8"))
    reverse = {name: key for key, name in mapping.items()}
    rows = []
    totals: dict[str, dict[str, float]] = {}
    for index, record in enumerate(records, start=1):
        project_id = reverse.get(str(record.get("project")), f"P{index:02d}")
        actuals = (record.get("manager") or {}).get("by_metric") or {}
        ours = (record.get("estimate") or {}).get("components") or {}
        for metric, component in METRICS.items():
            actual = float(actuals.get(metric) or 0)
            our = float(ours.get(component) or 0)
            if actual == 0 and our == 0:
                continue
            row = {
                "project_id": project_id,
                "metric": metric,
                "manager_rub": round(actual, 2),
                "our_rub": round(our, 2),
                "difference_rub": round(our - actual, 2),
                "our_to_manager": round(our / actual, 3) if actual else None,
            }
            rows.append(row)
            agg = totals.setdefault(metric, {"manager": 0.0, "ours": 0.0})
            agg["manager"] += actual
            agg["ours"] += our
    out = Path("docs/bazis")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "price_gap_by_project.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "version": "2026-12-13",
        "records": len(records),
        "categories": {
            key: {
                "manager_rub": round(value["manager"], 2),
                "our_rub": round(value["ours"], 2),
                "difference_rub": round(value["ours"] - value["manager"], 2),
            }
            for key, value in totals.items()
        },
        "note": "Идентификаторы проектов обезличены; цены не менялись.",
    }
    (out / "price_gap_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
