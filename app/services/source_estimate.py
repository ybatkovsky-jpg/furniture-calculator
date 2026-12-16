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
    load_source_panels,
    load_source_profiles,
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
) -> dict[str, Any]:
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
    elements_path = Path(details_path).with_name("elements.txt")
    if elements_path.is_file():
        overlay = overlay_source_hardware(
            load_elements_report(elements_path),
            spec.products,
            source_profiles=load_source_profiles(details_path),
        )
        spec.products = overlay["products"]
    estimate = evaluate_library_spec(
        spec,
        catalog=catalog or load_project_catalog(
            Path("data/furniture.db")
        ),
        policy=policy or load_policy_from_sqlite(
            Path("data/furniture.db")
        ),
        tier_key="base",
        matches=matches if matches is not None else library_price_matches(),
        job_id=f"source-panel-{project_id}",
    )
    return {
        "project_id": project_id,
        "panels": len(tree["panels"]),
        "products": len(spec.products),
        "purchase_known": estimate.get("financial", {}).get("purchase_known"),
        "final_cash_diagnostic": estimate.get("financial", {}).get("final_cash"),
        "complete": estimate.get("complete"),
        "missing": estimate.get("missing"),
        "source_note": (
            "Панельная смета по исходной деталировке; не является "
            "финальной ценой КП."
        ),
    }


__all__ = ["source_panel_estimate"]
