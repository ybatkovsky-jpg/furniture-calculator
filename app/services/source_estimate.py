"""Диагностическая смета по исходной деталировке PRO100.

Строит спецификацию из исходных панелей/профилей и считает её существующим
финансовым ядром с действующим прайсом. Это не подмена библиотечной
B3D-сборки: изделие остаётся панельным банком, а неподтверждённые
позиции честно остаются в missing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    evaluate_library_spec,
    library_price_matches,
    library_tree_to_spec,
)
from app.services.pricing_policy import load_policy_from_sqlite
from app.services.source_construction import (
    load_elements_report,
    load_materials_report,
    load_source_panels,
    load_source_profiles,
    source_panel_summary,
    source_panel_tree,
)
from app.services.source_hardware_overlay import overlay_source_hardware


def source_panel_estimate(
    details_path: str | Path,
    project_id: str,
    *,
    catalog: dict[str, Any] | None = None,
    policy: Any | None = None,
    matches: list[dict[str, Any]] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    resolved_db = Path(db_path) if db_path is not None else Path("data/furniture.db")
    rows = load_source_panels(details_path)
    tree = source_panel_tree(rows, project_name=project_id)
    for profile in load_source_profiles(details_path):
        dimensions = sorted([
            float(profile["width_mm"]),
            float(profile["height_mm"]),
            float(profile["thickness_mm"]),
        ])
        for index in range(int(profile["quantity"])):
            tree["panels"].append({
                "index": len(tree["panels"]),
                "name": profile["name"],
                "material": profile["material"],
                "w": profile["length_mm"],
                "h": dimensions[-2],
                "t": dimensions[0],
                "source_line": profile["line"],
                "source_quantity_index": index,
            })
    spec = library_tree_to_spec(
        tree, project_id, project_name=project_id
    )
    warnings: list[str] = []
    elements_path = Path(details_path).with_name("elements.txt")
    elements: list[dict[str, Any]] = []
    if elements_path.is_file():
        elements = load_elements_report(elements_path)
        overlay = overlay_source_hardware(
            elements,
            spec.products,
            source_profiles=load_source_profiles(details_path),
        )
        spec.products = overlay["products"]
    if not elements:
        warnings.append(
            "В модели ПРО100 не выгружена фурнитура (elements.txt пуст) — "
            "фурнитура и наполнение требуют подтверждения технолога"
        )
    materials_path = Path(details_path).with_name("materials.txt")
    materials = []
    if materials_path.is_file():
        materials = load_materials_report(materials_path)
    estimate = evaluate_library_spec(
        spec,
        catalog=catalog or load_project_catalog(
            resolved_db
        ),
        policy=policy or load_policy_from_sqlite(
            resolved_db
        ),
        tier_key="base",
        matches=matches if matches is not None else library_price_matches(),
        job_id=f"source-panel-{project_id}",
    )
    procurement = estimate.get("procurement") or {}
    lines = []
    for line in procurement.get("lines") or []:
        lines.append({
            "source": str(line.get("source") or ""),
            "role": str(line.get("role") or ""),
            "price_name": str(line.get("price_name") or ""),
            "price_category": str(line.get("price_category") or ""),
            "quantity": line.get("quantity"),
            "unit": line.get("unit"),
            "unit_price": line.get("unit_price_rub"),
            "amount": line.get("amount_rub"),
            "price_source": line.get("price_source"),
            "internal_id": line.get("internal_id"),
        })
    financial = estimate.get("financial") or {}
    return {
        "project_id": project_id,
        "panels": len(tree["panels"]),
        "products": len(spec.products),
        "purchase_known": financial.get("purchase_known"),
        "final_cash_diagnostic": financial.get("final_cash"),
        "final_noncash_diagnostic": financial.get("final_noncash"),
        "financial": financial,
        "client_price": estimate.get("client_price") or {},
        "lines": lines,
        "summary": source_panel_summary(rows),
        "hardware_items": elements,
        "materials_report": materials,
        "warnings": warnings,
        "complete": estimate.get("complete"),
        "missing": estimate.get("missing"),
        "unverified_quantities": estimate.get("unverified_quantities") or [],
        "assumptions": estimate.get("assumptions") or [],
        "diagnostic_only": True,
        "can_issue_kp": bool(
            (estimate.get("client_price") or {}).get("available")
        ),
        "source_note": (
            "Предварительная смета по панельной деталировке модели ПРО100; "
            "не является утверждённым КП до подтверждения технологом и цен."
        ),
    }


__all__ = ["source_panel_estimate"]
