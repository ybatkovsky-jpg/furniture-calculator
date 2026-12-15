"""Три сквозных испытания: подтверждённый состав → B3D → смета → SVG."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_auto_pipeline import (
    detailing_from_b3d_trees,
    order_from_confirmed_recognition,
)
from app.services.bazis_library_visual import render_order_svg
from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    library_price_matches,
)
from app.services.pricing_policy import load_policy_from_sqlite
from scripts.bazis_auto_assembly import process_order

RAW_PATH = LIBRARY_DIR / "raw" / "final_all_modules.json"
ORDERS_DIR = LIBRARY_DIR / "orders"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _panel_signature(panel: dict[str, Any]) -> tuple:
    return (
        str(panel.get("name") or ""),
        round(float(panel.get("w") or 0), 2),
        round(float(panel.get("h") or 0), 2),
        round(float(panel.get("t") or 0), 2),
        str(panel.get("material") or ""),
    )


def _compare_trees(
    extracted: dict[str, dict],
    reference: dict[str, dict],
    plan: dict[str, Any],
) -> dict[str, Any]:
    modules = []
    for row in plan.get("modules") or []:
        module_id = row["module_id"]
        construction_id = row["selected_construction_id"]
        actual = extracted.get(module_id) or {}
        expected = reference.get(module_id) or {}
        actual_panels = actual.get("panels") or []
        expected_panels = expected.get("panels") or []
        actual_signatures = [_panel_signature(p) for p in actual_panels]
        expected_signatures = [_panel_signature(p) for p in expected_panels]
        name_mismatch = 0
        dimension_mismatch = 0
        material_mismatch = 0
        if len(actual_signatures) == len(expected_signatures):
            for got, wanted in zip(
                actual_signatures, expected_signatures, strict=True
            ):
                if got[0] != wanted[0]:
                    name_mismatch += 1
                if got[1:4] != wanted[1:4]:
                    dimension_mismatch += 1
                if got[4] != wanted[4]:
                    material_mismatch += 1
        else:
            name_mismatch = abs(
                len(actual_signatures) - len(expected_signatures)
            )
            dimension_mismatch = name_mismatch
            material_mismatch = name_mismatch
        actual_leaves = sorted(
            str(item.get("name") or "")
            for item in actual.get("leaves") or []
        )
        expected_leaves = sorted(
            str(item.get("name") or "")
            for item in expected.get("leaves") or []
        )
        modules.append({
            "module_id": module_id,
            "construction_id": construction_id,
            "actual_panels": len(actual_panels),
            "reference_panels": len(expected_panels),
            "actual_leaf_count": len(actual_leaves),
            "reference_leaf_count": len(expected_leaves),
            "panel_names_match": actual_signatures == expected_signatures,
            "leaf_names_match": actual_leaves == expected_leaves,
            "name_mismatch": name_mismatch,
            "dimension_mismatch": dimension_mismatch,
            "material_mismatch": material_mismatch,
        })
    return {
        "ok": all(
            item["actual_panels"] == item["reference_panels"]
            and item["panel_names_match"]
            and item["leaf_names_match"]
            for item in modules
        ),
        "modules": modules,
    }


def _compare_estimates(actual: dict, reference: dict) -> dict[str, Any]:
    fields = {
        "purchase_known": (
            actual["financial"].get("purchase_known"),
            reference["financial"].get("purchase_known"),
        ),
        "purchase_confirmed": (
            actual["financial"].get("purchase_confirmed"),
            reference["financial"].get("purchase_confirmed"),
        ),
        "purchase_alternative": (
            actual["financial"].get("purchase_alternative"),
            reference["financial"].get("purchase_alternative"),
        ),
        "purchase_assumed": (
            actual["financial"].get("purchase_assumed"),
            reference["financial"].get("purchase_assumed"),
        ),
        "final_cash": (
            actual["financial"].get("final_cash"),
            reference["financial"].get("final_cash"),
        ),
        "final_noncash": (
            actual["financial"].get("final_noncash"),
            reference["financial"].get("final_noncash"),
        ),
        "profit": (
            actual["financial"].get("profit"),
            reference["financial"].get("profit"),
        ),
    }
    rows = []
    for name, (got, wanted) in fields.items():
        if got is None or wanted is None:
            rows.append({
                "field": name, "actual": got, "reference": wanted,
                "absolute_delta": None, "relative_delta": None,
            })
            continue
        absolute = abs(float(got) - float(wanted))
        relative = absolute / abs(float(wanted)) if float(wanted) else 0.0
        rows.append({
            "field": name,
            "actual": got,
            "reference": wanted,
            "absolute_delta": round(absolute, 4),
            "relative_delta": round(relative, 6),
        })
    return {
        "ok": all(
            row["absolute_delta"] is not None and row["absolute_delta"] <= 0.01
            for row in rows
        ),
        "fields": rows,
        "actual_lines": len(actual.get("procurement", {}).get("lines") or []),
        "reference_lines": len(
            reference.get("procurement", {}).get("lines") or []
        ),
        "actual_missing": len(
            actual.get("procurement", {}).get("missing") or []
        ),
        "reference_missing": len(
            reference.get("procurement", {}).get("missing") or []
        ),
    }


def run_project(recognition_path: Path) -> dict[str, Any]:
    started = time.perf_counter()
    source = _load(recognition_path)
    project_id = str(source["project_id"])
    folder = ORDERS_DIR / project_id
    folder.mkdir(parents=True, exist_ok=True)
    read_seconds = round(time.perf_counter() - started, 3)

    confirmation_started = time.perf_counter()
    order = order_from_confirmed_recognition(
        project_id,
        source["modules"],
        confirmed=bool(source.get("confirmed")),
        tier=str(source.get("tier") or "base"),
        source=str(recognition_path.relative_to(ROOT)),
    )
    confirmation_seconds = round(
        time.perf_counter() - confirmation_started, 3
    )
    order_path = folder / f"{project_id}_INPUT.json"
    order_path.write_text(
        json.dumps(order, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    result = process_order(order_path, output_dir=folder)
    if result["status"] != "assembled":
        return {
            "project_id": project_id,
            "status": "blocked",
            "recognition_source": str(recognition_path.relative_to(ROOT)),
            "order_result": result,
            "timings": {
                "source_read": read_seconds,
                "confirmation": confirmation_seconds,
                "total": round(time.perf_counter() - started, 3),
            },
        }

    trees = _load(folder / f"{project_id}_TREE.json")
    plan = result["plan"]
    raw = _load(RAW_PATH)["items"]
    reference_trees = {
        row["module_id"]: raw[row["selected_construction_id"]]
        for row in plan["modules"]
    }
    price_catalog = load_project_catalog()
    policy = load_policy_from_sqlite(ROOT / "data" / "furniture.db")
    matches = library_price_matches(plan.get("tier") or "base")
    reference_started = time.perf_counter()
    reference_estimate = detailing_from_b3d_trees(
        plan,
        reference_trees,
        price_catalog=price_catalog,
        policy=policy,
        tier_key=plan.get("tier") or "base",
        matches=matches,
    )
    comparison_started = time.perf_counter()
    tree_comparison = _compare_trees(trees, reference_trees, plan)
    estimate_comparison = _compare_estimates(
        result["estimate"], reference_estimate
    )
    comparison_seconds = round(
        time.perf_counter() - comparison_started, 3
    )
    reference_seconds = round(
        time.perf_counter() - reference_started, 3
    )

    visualization_started = time.perf_counter()
    svg_path = folder / f"{project_id}_VISUAL.svg"
    render_order_svg(
        trees,
        str(plan.get("tier") or "base"),
        f"Комплектация {plan.get('tier') or 'base'}",
        svg_path,
        project_name=project_id,
        module_order=[row["module_id"] for row in plan["modules"]],
        purchase_known=result["estimate"]["financial"].get("purchase_known"),
        final_cash=result["estimate"]["financial"].get("final_cash"),
    )
    visualization_seconds = round(
        time.perf_counter() - visualization_started, 3
    )
    total_seconds = round(time.perf_counter() - started, 3)
    e2e_result = {
        "project_id": project_id,
        "status": (
            "ok"
            if tree_comparison["ok"] and estimate_comparison["ok"]
            else "check_failed"
        ),
        "generated_at": datetime.now(UTC).isoformat(),
        "recognition_source": str(recognition_path.relative_to(ROOT)),
        "confirmed": True,
        "detailing_source": result["detailing_source"],
        "order_result": str(
            (folder / f"{project_id}_RESULT.json").relative_to(LIBRARY_DIR)
        ),
        "b3d_file": result["b3d_file"],
        "tree_file": result["tree_file"],
        "visualization_file": str(svg_path.relative_to(LIBRARY_DIR)),
        "geometry": result["geometry"],
        "primary_documents": {
            "library_records": str(
                (LIBRARY_DIR / "library.json").relative_to(ROOT)
            ),
            "raw_b3d_trees": str(RAW_PATH.relative_to(ROOT)),
            "price_list": "действующий прайс data/furniture.db",
        },
        "detailing_comparison": tree_comparison,
        "cost_comparison": estimate_comparison,
        "timings": {
            "source_read": read_seconds,
            "confirmation": confirmation_seconds,
            "plan": result["timings"].get("plan"),
            "assembly": result["timings"].get("assembly"),
            "tree_extraction": result["timings"].get("tree_extraction"),
            "estimate": result["timings"].get("estimate"),
            "reference_estimate": reference_seconds,
            "comparison": comparison_seconds,
            "visualization": visualization_seconds,
            "total": total_seconds,
        },
        "note": (
            "Распознавание для этих испытаний подано подтверждённым "
            "JSON (fixture); VLM повторно не вызывался. Стоимость "
            "сверена с первичным расчётом по библиотечным B3D-деревьям."
        ),
    }
    (folder / f"{project_id}_E2E_RESULT.json").write_text(
        json.dumps(e2e_result, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8",
    )
    return e2e_result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", nargs="+", required=True)
    args = parser.parse_args()
    results = [run_project(Path(path).resolve()) for path in args.input]
    summary = {
        "projects": [item["project_id"] for item in results],
        "statuses": {item["project_id"]: item["status"] for item in results},
        "total_seconds": {
            item["project_id"]: item.get("timings", {}).get("total")
            for item in results
        },
        "median_total_seconds": (
            round(
                statistics.median(
                    item.get("timings", {}).get("total") or 0
                    for item in results
                ),
                3,
            )
            if results else None
        ),
    }
    out = ORDERS_DIR / "E2E_3_RESULTS_2026-12-15.json"
    out.write_text(
        json.dumps(
            {"summary": summary, "results": results},
            ensure_ascii=False,
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
