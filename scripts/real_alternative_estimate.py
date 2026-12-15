"""Альтернативное закрытие missing-позиций по архивным/справочным ценам.

Не коммерческая цена: альтернативные позиции явно помечены
`alternative` и не допускают выпуск КП.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_auto_pipeline import detailing_from_b3d_trees
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    library_alternative_matches,
    library_catalog_with_alternatives,
    library_price_matches,
)
from app.services.pricing_policy import load_policy_from_sqlite


def main() -> int:
    policy = load_policy_from_sqlite(ROOT / "data" / "furniture.db")
    catalog = library_catalog_with_alternatives(load_project_catalog())
    rows = []
    for project_id in ("REAL-01", "REAL-02", "REAL-03"):
        folder = (
            ROOT / "docs/bazis/working_library/orders" / project_id
        )
        plan = json.loads(
            (folder / f"{project_id}_PLAN.json").read_text(
                encoding="utf-8"
            )
        )
        trees = json.loads(
            (folder / f"{project_id}_TREE.json").read_text(
                encoding="utf-8"
            )
        )
        matches = (
            library_price_matches("base")
            + library_alternative_matches()
        )
        estimate = detailing_from_b3d_trees(
            plan, trees,
            price_catalog=catalog, policy=policy,
            tier_key="base", matches=matches,
        )
        financial = estimate["financial"]
        client_price = estimate["client_price"]
        alternative_lines = [
            {
                "source": line.get("source"),
                "article": line.get("article"),
                "quantity": line.get("quantity"),
                "unit": line.get("unit"),
                "unit_price": line.get("unit_price_rub"),
                "amount": line.get("amount_rub"),
                "confirmation_status": line.get("confirmation_status"),
            }
            for line in (estimate.get("procurement") or {}).get("lines", [])
            if str(line.get("confirmation_status") or "") == "alternative"
            or str(line.get("internal_id") or "").startswith("ALT-")
        ]
        rows.append({
            "project_id": project_id,
            "missing": len(
                (estimate.get("procurement") or {}).get("missing") or []
            ),
            "purchase_known": financial.get("purchase_known"),
            "purchase_confirmed": financial.get("purchase_confirmed"),
            "purchase_alternative": financial.get("purchase_alternative"),
            "diagnostic_cash": financial.get("final_cash"),
            "diagnostic_noncash": financial.get("final_noncash"),
            "client_price_available": client_price.get("available"),
            "blocking_reasons": client_price.get("blocking_reasons"),
            "alternative_lines": alternative_lines,
        })
    report = {
        "note": (
            "Альтернативный расчёт закрывает missing-позиции архивными/"
            "справочными ценами. Это 0 missing в альтернативном сценарии, "
            "но не подтверждённая закупка и не цена клиенту: КП остаётся "
            "заблокированным."
        ),
        "rows": rows,
    }
    target = (
        ROOT / "docs/bazis/working_library"
        / "REAL_ALTERNATIVE_ESTIMATE_2026-12-16.json"
    )
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps({
        "rows": [
            {
                key: row[key] for key in (
                    "project_id", "missing", "purchase_known",
                    "purchase_confirmed", "purchase_alternative",
                    "diagnostic_cash", "client_price_available",
                )
            }
            for row in rows
        ],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
