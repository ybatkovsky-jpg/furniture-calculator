"""Сформировать поэлементную сверку 168 деталей и перечень недостающих данных."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_real_kitchen import SOURCE_HARDWARE
from app.services.bazis_real_kitchen_a import (
    estimate_contour_a,
    load_detail_registry,
    load_source_hardware,
)
from app.services.bazis_real_kitchen_b import estimate_contour_b
from app.services.bazis_real_kitchen_c import (
    estimate_contour_c,
    load_recognition,
)
from app.services.bazis_real_kitchen_classification import (
    build_classification,
    write_classification,
)
from app.services.bazis_real_kitchen_materials import (
    build_material_identities,
    load_project_catalog,
)
from app.services.bazis_real_kitchen_missing import (
    build_missing_rows,
    render_markdown,
)
from app.services.bazis_real_kitchen_reconciliation import (
    build_reconciliation,
    write_reconciliation,
)
from app.services.pricing_policy import load_policy_from_sqlite


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "furniture.db")
    parser.add_argument(
        "--out-dir", type=Path,
        default=ROOT / "docs" / "bazis" / "real_kitchen_02",
    )
    args = parser.parse_args()
    registry = load_detail_registry()
    hardware = load_source_hardware()
    catalog = load_project_catalog(args.db)
    material_data = build_material_identities(catalog)
    policy = load_policy_from_sqlite(args.db)
    estimate = estimate_contour_a(
        catalog, policy, registry=registry,
        matches=material_data["matches"],
    )
    original_estimate = estimate_contour_a(
        catalog, policy, registry=registry,
        matches=material_data["matches"], basis="original",
        job_id="real-kitchen-02-a-original",
    )
    material_path = args.out_dir / "MATERIAL_IDENTITIES_2026-12-15.json"
    material_path.write_text(
        json.dumps(material_data, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    classification = build_classification()
    classification_path = write_classification(classification, args.out_dir)
    reconciliation = build_reconciliation(registry)
    artifacts = write_reconciliation(reconciliation, args.out_dir)

    offer_hardware = [
        row for row in SOURCE_HARDWARE
        if str(row.get("source")) not in {"elements.txt"}
    ]
    rows = build_missing_rows(
        registry, hardware, estimate, offer_hardware=offer_hardware,
    )
    markdown_path = args.out_dir / "MISSING_DATA_2026-12-15.md"
    json_path = args.out_dir / "MISSING_DATA_2026-12-15.json"
    markdown_path.write_text(
        render_markdown(rows, registry=registry), encoding="utf-8",
    )
    json_path.write_text(
        json.dumps({
            "project": "REAL-KITCHEN-02",
            "contour": "A",
            "source_registry": registry.get("totals"),
            "estimate": {
                "complete": estimate.get("complete"),
                "purchase_known": estimate.get("financial", {}).get(
                    "purchase_known"
                ),
                "client_price": estimate.get("client_price"),
                "missing_count": len(estimate.get("missing") or []),
                "missing_summary": A_missing_summary(estimate),
            },
            "rows": rows,
        }, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    a_artifact = {
        "project": "REAL-KITCHEN-02",
        "contour": "A",
        "source_registry": registry.get("totals"),
        "source_registry_meta": registry.get("source"),
        "source_coverage": estimate.get("source_coverage"),
        "source_accounting": estimate.get("source_accounting"),
        "selection_policy": estimate.get("selection_policy"),
        "financial": estimate.get("financial"),
        "client_price": estimate.get("client_price"),
        "complete": estimate.get("complete"),
        "basis": "original_plus_alternatives",
        "financial_by_spec_basis": estimate.get("financial_by_spec_basis"),
        "missing_count": len(estimate.get("missing") or []),
        "missing_summary": A_missing_summary(estimate),
        "procurement_lines": (estimate.get("procurement") or {}).get("lines"),
        "unregistered_source_rows": estimate.get("unregistered_source_rows"),
        "note": (
            "Цены не подтверждены текущим прайсом; сумма является "
            "диагностической. Историческая стоимость не использовалась."
        ),
    }
    a_path = args.out_dir / "CONTOUR_A_ESTIMATE_2026-12-15.json"
    a_path.write_text(
        json.dumps(a_artifact, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    original_artifact = {
        "project": "REAL-KITCHEN-02",
        "contour": "A_original",
        "basis": "original",
        "source_registry": registry.get("totals"),
        "financial": original_estimate.get("financial"),
        "financial_by_spec_basis": original_estimate.get(
            "financial_by_spec_basis"
        ),
        "client_price": original_estimate.get("client_price"),
        "complete": original_estimate.get("complete"),
        "missing_count": len(original_estimate.get("missing") or []),
        "missing_summary": A_missing_summary(original_estimate),
        "procurement_lines": (
            original_estimate.get("procurement") or {}
        ).get("lines"),
        "note": (
            "Только исходная спецификация PRO100: без замены фасада 19→18 мм, "
            "фурнитуры и без альтернативного правила кромки."
        ),
    }
    original_path = args.out_dir / "CONTOUR_A_ORIGINAL_2026-12-15.json"
    original_path.write_text(
        json.dumps(original_artifact, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    contour_b = estimate_contour_b(catalog, policy)
    contour_c = estimate_contour_c(
        catalog, policy, recognition=load_recognition()
    )
    contours_path = args.out_dir / "CONTOURS_2026-12-15.json"
    contours_path.write_text(json.dumps({
        "project": "REAL-KITCHEN-02",
        "A": {
            "status": "blocked_by_missing_prices" if not estimate.get("complete")
            else "complete",
            "source_units": registry.get("totals", {}).get("units"),
            "source_accounting": estimate.get("source_accounting"),
            "financial": estimate.get("financial"),
            "financial_by_spec_basis": estimate.get(
                "financial_by_spec_basis"
            ),
            "original_financial": original_estimate.get("financial"),
            "client_price": estimate.get("client_price"),
        },
        "B": {
            "status": contour_b.get("status"),
            "used_verified_library": contour_b.get("used_verified_library"),
            "experimental_fallback": contour_b.get("experimental_fallback"),
            "selected_modules": contour_b.get("selected_modules"),
            "blocked_reasons": contour_b.get("blocked_reasons"),
            "unconfirmed_modules": contour_b.get("unconfirmed_modules"),
        },
        "C": {
            "status": contour_c.get("status"),
            "complete": contour_c.get("complete"),
            "modules": len(contour_c.get("modules") or []),
            "detailing": {
                "parts_total": (contour_c.get("detailing") or {}).get(
                    "parts_total"
                ),
                "lines_total": (contour_c.get("detailing") or {}).get(
                    "lines_total"
                ),
            },
            "financial": contour_c.get("financial"),
            "blocking_reasons": contour_c.get("blocking_reasons"),
            "missing_prices": contour_c.get("missing_prices"),
        },
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "reconciliation": reconciliation["summary"],
        "missing_rows": len(rows),
        "artifacts": {**artifacts, "missing_md": str(markdown_path),
                      "missing_json": str(json_path),
                      "contour_a": str(a_path),
                      "contour_a_original": str(original_path),
                      "contours": str(contours_path),
                      "material_identities": str(material_path),
                      "classification": str(classification_path)},
    }, ensure_ascii=False, indent=1))
    return 0


def A_missing_summary(estimate: dict) -> list[dict]:
    from app.services.bazis_real_kitchen_a import missing_summary

    return missing_summary(estimate)


if __name__ == "__main__":
    raise SystemExit(main())
