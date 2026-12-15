"""Пересчёт реальных проектов по подтверждённым ценам поставщика."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_auto_pipeline import detailing_from_b3d_trees
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_supplier_prices import (
    catalog_with_supplier_prices,
    confirmed_overlay_from_rows,
    load_price_rows,
)
from app.services.bazis_working_library import library_price_matches
from app.services.pricing_policy import load_policy_from_sqlite


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--prices",
        default=(
            "docs/bazis/working_library"
            "/SUPPLIER_PRICE_REQUEST_2026-12-16.csv"
        ),
    )
    args = parser.parse_args()
    rows = load_price_rows(ROOT / args.prices)
    overlay = confirmed_overlay_from_rows(rows)
    if not overlay["items"]:
        report = {
            "status": "awaiting_supplier_prices",
            "confirmed_rows": 0,
            "rejected": overlay["rejected"],
            "note": (
                "В запросе нет строк с ценой и ссылкой на счёт поставщика. "
                "Подтверждённая полнота закупки не пересчитывалась."
            ),
        }
        target = (
            ROOT / "docs/bazis/working_library"
            / "REAL_SUPPLIER_ESTIMATE_2026-12-16.json"
        )
        target.write_text(
            json.dumps(report, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    policy = load_policy_from_sqlite(ROOT / "data" / "furniture.db")
    catalog = catalog_with_supplier_prices(
        load_project_catalog(), overlay
    )
    result_rows = []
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
        estimate = detailing_from_b3d_trees(
            plan, trees,
            price_catalog=catalog, policy=policy,
            tier_key="base",
            matches=(
                library_price_matches("base")
                + overlay["matches"]
            ),
        )
        financial = estimate["financial"]
        result_rows.append({
            "project_id": project_id,
            "missing": len(
                (estimate.get("procurement") or {}).get("missing") or []
            ),
            "purchase_known": financial.get("purchase_known"),
            "purchase_confirmed": financial.get("purchase_confirmed"),
            "purchase_alternative": financial.get("purchase_alternative"),
            "diagnostic_cash": financial.get("final_cash"),
            "procurement_complete": bool(
                (estimate.get("procurement") or {}).get("complete")
            ),
            "client_price_available": (
                (estimate.get("client_price") or {}).get("available")
            ),
            "blocking_reasons": (
                (estimate.get("client_price") or {})
                .get("blocking_reasons")
            ),
        })
    report = {
        "status": "calculated_from_supplier_prices",
        "confirmed_rows": len(overlay["items"]),
        "rejected": overlay["rejected"],
        "rows": result_rows,
        "note": (
            "Использованы только строки с положительной ценой и ссылкой "
            "на счёт; исходная БД и библиотечные оригиналы не менялись."
        ),
    }
    target = (
        ROOT / "docs/bazis/working_library"
        / "REAL_SUPPLIER_ESTIMATE_2026-12-16.json"
    )
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
