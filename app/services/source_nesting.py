"""Проверка раскроя исходных панелей PRO100.

Использует исходные размеры/количество и существующий guillotine-nesting.
Группа материала определяется по семейству/толщине; это проверка
материальной части, а не проектная привязка к B3D-модулям.
"""

from __future__ import annotations

from typing import Any

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part


def _material_group(row: dict[str, Any]) -> str | None:
    family = str(row.get("family") or "")
    thickness = float(row.get("thickness_mm") or 0)
    if family == "ldsp":
        return "ЛДСП"
    if family == "hdf":
        return "ХДФ"
    if family == "facade":
        return "МДФ" if thickness >= 16 else "ЛДСП"
    if family == "glass":
        return "Стекло"
    return None


def nest_source_panels(rows: list[dict[str, Any]]) -> dict[str, Any]:
    parts: list[Part] = []
    skipped = 0
    for index, row in enumerate(rows):
        material = _material_group(row)
        if material is None:
            skipped += 1
            continue
        parts.append(Part(
            id=f"source-{index}",
            module_id="SOURCE",
            name=str(row.get("name") or f"panel-{index}"),
            material=material,
            width_mm=int(round(float(row["width_mm"]))),
            height_mm=int(round(float(row["height_mm"]))),
            thickness_mm=float(row["thickness_mm"]),
            quantity=int(row["quantity"]),
        ))
    result = nest_parts_guillotine(parts, grain_locked=False)
    by_material: dict[str, dict[str, Any]] = {}
    for layout in result.layouts:
        bucket = by_material.setdefault(layout.material, {
            "sheets": 0, "used_area_m2": 0.0, "sheet_area_m2": 0.0,
        })
        bucket["sheets"] += 1
        bucket["used_area_m2"] += layout.used_area_m2
        bucket["sheet_area_m2"] += (
            layout.width_mm * layout.height_mm / 1_000_000
        )
    return {
        "panels_in": len(rows),
        "panels_used": len(parts),
        "panels_skipped_material": skipped,
        "sheets": result.sheets_count,
        "sheet_area_m2": result.sheet_area_m2,
        "used_area_m2": result.used_area_m2,
        "waste_percent": result.waste_percent,
        "unplaced": result.unplaced,
        "by_material": by_material,
    }


__all__ = ["nest_source_panels"]
