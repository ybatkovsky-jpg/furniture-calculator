"""Контрольный повтор: три ID с одним составом и материалами."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_auto_pipeline import detailing_from_b3d_trees
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    library_price_matches,
)
from app.services.pricing_policy import load_policy_from_sqlite

ORDERS = ROOT / "docs/bazis/working_library/orders"


def main() -> int:
    plan = json.loads(
        (ORDERS / "REAL-03" / "REAL-03_PLAN.json").read_text(
            encoding="utf-8"
        )
    )
    trees = json.loads(
        (ORDERS / "REAL-03" / "REAL-03_TREE.json").read_text(
            encoding="utf-8"
        )
    )
    catalog = load_project_catalog()
    policy = load_policy_from_sqlite(ROOT / "data" / "furniture.db")
    matches = library_price_matches("base")
    selections = []
    rows = []
    for label in ("CONTROL-01", "CONTROL-02", "CONTROL-03"):
        current = copy.deepcopy(plan)
        current["order_id"] = label
        estimate = detailing_from_b3d_trees(
            current, trees,
            price_catalog=catalog, policy=policy,
            tier_key="base", matches=matches,
        )
        financial = estimate["financial"]
        selections.append(estimate.get("selections") or {})
        rows.append({
            "label": label,
            "purchase_known": financial.get("purchase_known"),
            "diagnostic_cash": financial.get("final_cash"),
            "diagnostic_noncash": financial.get("final_noncash"),
            "missing": len(
                (estimate.get("procurement") or {}).get("missing") or []
            ),
            "client_price_available": (
                (estimate.get("client_price") or {}).get("available")
            ),
        })
    identical = all(
        (
            row["purchase_known"] == rows[0]["purchase_known"]
            and row["diagnostic_cash"] == rows[0]["diagnostic_cash"]
            and row["missing"] == rows[0]["missing"]
        )
        for row in rows
    )
    report = {
        "note": (
            "Контроль воспроизводимости: один и тот же состав "
            "(REAL-03: U3×2, L3, T1) и одни и те же материалы/tier=base "
            "для трёх ID. Это не сравнение с тремя исходными сметами; "
            "суммы остаются диагностическими из-за missing-позиций."
        ),
        "composition": {
            "modules": [
                {
                    "module_id": row.get("module_id"),
                    "construction": row.get("selected_construction_id"),
                }
                for row in plan.get("modules") or []
            ],
        },
        "selections_equal": all(item == selections[0] for item in selections),
        "control_rows": rows,
        "identical": identical,
    }
    target = (
        ROOT / "docs/bazis/working_library"
        / "REAL_SAME_COMPOSITION_2026-12-16.json"
    )
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
