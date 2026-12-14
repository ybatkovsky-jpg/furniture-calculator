"""Поэлементная сверка 168 деталей PRO100 с реконструкцией REAL-KITCHEN-02.

Сверка намеренно не подгоняет реконструкцию под исходник. Она сопоставляет
детали один-к-одному по габаритам и толщине, а каждое несовпадение
объясняет: отсутствует в упрощённой модели, добавлено реконструкцией,
отличается материал или не хватает единиц.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

from app.services.bazis_real_kitchen import real_kitchen_spec
from app.services.bazis_real_kitchen_a import (
    detail_role,
    load_detail_registry,
)
from app.services.bazis_tier_estimate import panel_role


def _dims(width: float, height: float, thickness: float) -> tuple[float, float, float]:
    return round(float(width), 3), round(float(height), 3), round(float(thickness), 3)


def _reconstruction_panels(spec) -> list[dict]:
    panels = []
    product = spec.products[0] if spec.products else {}
    for panel in product.get("panels") or []:
        path = str(panel.get("source_path") or "")
        module = path.split(".")[1] if path.startswith("real.") and "." in path else ""
        panels.append({
            "panel_id": path or str(panel.get("source_index")),
            "module": module,
            "name": str(panel.get("name") or ""),
            "material": str(panel.get("material") or ""),
            "thickness_mm": float(panel.get("thickness_mm") or 0),
            "width_mm": float(panel.get("length_mm") or 0),
            "height_mm": float(panel.get("width_mm") or 0),
            "quantity": int(panel.get("quantity") or 1),
            "role": panel_role(
                str(panel.get("material") or ""), panel.get("thickness_mm"),
                str(panel.get("name") or ""),
            ) or "other",
        })
    return panels


def build_reconciliation(
    registry: dict | None = None, spec=None,
) -> dict:
    registry = registry if registry is not None else load_detail_registry()
    spec = spec if spec is not None else real_kitchen_spec()
    reconstruction = _reconstruction_panels(spec)

    # Разворачиваем строки реестра до отдельных единиц (168 шт).
    units: list[dict] = []
    for row in registry["rows"]:
        quantity = int(float(row["quantity"]))
        for index in range(quantity):
            units.append({
                "unit_id": f"{row['row_id']}-{index + 1}",
                "row_id": row["row_id"],
                "name": str(row.get("name") or ""),
                "material": str(row.get("material") or ""),
                "width_mm": float(row["width_mm"]),
                "height_mm": float(row["height_mm"]),
                "thickness_mm": float(row["thickness_mm"]),
                "role": detail_role(row) or "unclassified",
                "_dims": _dims(
                    row["width_mm"], row["height_mm"], row["thickness_mm"]
                ),
            })
    # Пул реконструкции с количеством: обычно quantity=1 у каждой панели.
    pool: list[dict] = []
    for panel in reconstruction:
        for index in range(panel["quantity"]):
            pool.append(panel)
            if index == 0:
                continue
    # При quantity>1 добавляем копии с уникальными id.
    expanded_pool: list[dict] = []
    seen: dict[str, int] = {}
    for panel in pool:
        seen[panel["panel_id"]] = seen.get(panel["panel_id"], 0) + 1
        duplicate = deepcopy(panel)
        if seen[panel["panel_id"]] > 1:
            duplicate["panel_id"] = (
                f"{panel['panel_id']}#{seen[panel['panel_id']]}"
            )
        expanded_pool.append(duplicate)

    by_dims: dict[tuple, list[dict]] = {}
    for panel in expanded_pool:
        key = _dims(panel["width_mm"], panel["height_mm"], panel["thickness_mm"])
        by_dims.setdefault(key, []).append(panel)
    matched_panels: dict[str, dict] = {}
    matched_units: dict[str, dict] = {}
    for unit in units:
        candidates = [
            panel for panel in by_dims.get(unit["_dims"], [])
            if panel["panel_id"] not in matched_panels
        ]
        if not candidates:
            continue
        panel = candidates[0]
        matched_panels[panel["panel_id"]] = unit
        matched_units[unit["unit_id"]] = panel

    source_out: list[dict] = []
    # Для объяснения нехватки единиц считаем, сколько реконструкция имеет
    # панелей того же размера всего.
    available_by_dims = Counter(
        _dims(panel["width_mm"], panel["height_mm"], panel["thickness_mm"])
        for panel in expanded_pool
    )
    for unit in units:
        panel = matched_units.get(unit["unit_id"])
        if panel is not None:
            if unit["material"] != panel["material"]:
                material_note = (
                    "материал реконструкции «"
                    f"{panel['material']}» не совпадает с PRO100 «"
                    f"{unit['material']}»: подстановка материала не подтверждена"
                )
            else:
                material_note = "материал совпадает"
            explanation = (
                f"размеры {unit['width_mm']:g}×{unit['height_mm']:g}×"
                f"{unit['thickness_mm']:g} мм совпали с панелью "
                f"{panel['module']}.{panel['name']} ({panel['panel_id']}); "
                f"{material_note}"
            )
            status = "matched_geometry_material_diff" if (
                unit["material"] != panel["material"]
            ) else "matched"
            source_out.append({
                **{key: value for key, value in unit.items() if key != "_dims"},
                "status": status,
                "matched_panel_id": panel["panel_id"],
                "matched_module": panel["module"],
                "matched_name": panel["name"],
                "matched_material": panel["material"],
                "explanation": explanation,
            })
            continue
        available = available_by_dims.get(unit["_dims"], 0)
        if available and available < sum(
            1 for candidate in units
            if candidate["_dims"] == unit["_dims"]
        ):
            reason = "reconstruction_quantity_shortfall"
        elif unit["role"] == "unclassified":
            reason = "outside_reconstruction_scope"
        else:
            reason = "missing_in_reconstruction"
        explanation = _source_unmatched_explanation(unit, reason)
        source_out.append({
            **{key: value for key, value in unit.items() if key != "_dims"},
            "status": reason,
            "matched_panel_id": None,
            "matched_module": None,
            "matched_name": None,
            "matched_material": None,
            "explanation": explanation,
        })

    reconstruction_out: list[dict] = []
    for panel in expanded_pool:
        unit = matched_panels.get(panel["panel_id"])
        if unit is not None:
            explanation = (
                f"панель реконструкции {panel['module']}.{panel['name']} "
                f"совпала по размерам с {unit['row_id']} «{unit['name']}»; "
                f"материал реконструкции «{panel['material']}» и исходный "
                f"«{unit['material']}» требуют подтверждения"
            )
            status = "matched_geometry_material_diff"
        else:
            status = "added_by_reconstruction"
            explanation = (
                f"панель {panel['module']}.{panel['name']} "
                f"({panel['width_mm']:g}×{panel['height_mm']:g}×"
                f"{panel['thickness_mm']:g} мм) добавлена упрощённой "
                "реконструкцией: точного совпадения в реестре 168 деталей нет"
            )
        reconstruction_out.append({
            **panel,
            "status": status,
            "matched_source_unit_id": unit["unit_id"] if unit else None,
            "matched_source_row_id": unit["row_id"] if unit else None,
            "matched_source_material": unit["material"] if unit else None,
            "explanation": explanation,
        })

    source_reasons = Counter(row["status"] for row in source_out)
    reconstruction_reasons = Counter(
        row["status"] for row in reconstruction_out
    )
    return {
        "project": "REAL-KITCHEN-02",
        "source_units": len(source_out),
        "reconstruction_panels": len(reconstruction_out),
        "source_rows": registry["rows"],
        "summary": {
            "source_units": len(source_out),
            "reconstruction_panels": len(reconstruction_out),
            "matched_units": len(matched_units),
            "source_unmatched_units": len(source_out) - len(matched_units),
            "reconstruction_unmatched_panels": (
                len(reconstruction_out) - len(matched_panels)
            ),
            "source_statuses": dict(sorted(source_reasons.items())),
            "reconstruction_statuses": dict(sorted(
                reconstruction_reasons.items()
            )),
            "all_explained": all(
                row["explanation"] for row in source_out
            ) and all(
                row["explanation"] for row in reconstruction_out
            ),
        },
        "source": source_out,
        "reconstruction": reconstruction_out,
    }


def _source_unmatched_explanation(unit: dict, reason: str) -> str:
    if reason == "reconstruction_quantity_shortfall":
        return (
            f"в реконструкции меньше единиц размера "
            f"{unit['width_mm']:g}×{unit['height_mm']:g}×"
            f"{unit['thickness_mm']:g} мм, чем в PRO100; "
            f"единица «{unit['name'] or unit['row_id']}» не поместилась"
        )
    if reason == "outside_reconstruction_scope":
        return (
            f"тонкая/профильная деталь «{unit['name'] or unit['row_id']}» "
            f"({unit['material']}) не входит в 90 панелей реконструкции: "
            "в модели 8 модулей она не представлена"
        )
    return (
        f"деталь «{unit['name'] or unit['row_id']}» "
        f"({unit['width_mm']:g}×{unit['height_mm']:g}×"
        f"{unit['thickness_mm']:g} мм, {unit['material']}) отсутствует "
        "в реконструкции: модель 8 модулей не воспроизводит всё внутреннее "
        "наполнение исходного PRO100"
    )


def write_reconciliation(reconciliation: dict, directory: str | Path) -> dict:
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "reconciliation_168.json"
    json_path.write_text(
        json.dumps(reconciliation, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    source_csv = target / "reconciliation_168.csv"
    with source_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        fields = [
            "unit_id", "row_id", "name", "material", "width_mm",
            "height_mm", "thickness_mm", "role", "status",
            "matched_panel_id", "matched_module", "matched_name",
            "matched_material", "explanation",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in reconciliation["source"]:
            writer.writerow({key: row.get(key) for key in fields})
    recon_csv = target / "reconciliation_reconstruction_unmatched.csv"
    with recon_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        fields = [
            "panel_id", "module", "name", "material", "role",
            "width_mm", "height_mm", "thickness_mm", "status",
            "matched_source_unit_id", "matched_source_row_id",
            "matched_source_material", "explanation",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in reconciliation["reconstruction"]:
            writer.writerow({key: row.get(key) for key in fields})
    return {
        "json": str(json_path),
        "source_csv": str(source_csv),
        "reconstruction_csv": str(recon_csv),
    }


__all__ = [
    "build_reconciliation",
    "write_reconciliation",
]
