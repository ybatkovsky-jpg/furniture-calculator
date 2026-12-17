"""Whole-sheet purchasing for the opt-in sales estimate.

Only one selected facade sheet SKU is supported here. The caller must not
merge multiple decors. Non-sales and ready-facade area pricing are unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil, isfinite
from typing import Any

from app.domain.nesting import NestingResult, nest_parts_guillotine
from app.domain.parts import sales_front_dimensions


@dataclass
class _FacadeBlank:
    name: str
    width_mm: int
    height_mm: int
    material: str = "МДФ"
    quantity: int = 1


@dataclass
class FacadeSheetPlan:
    nesting: NestingResult = field(default_factory=NestingResult)
    issues: list[str] = field(default_factory=list)


def plan_sales_facade_sheets(
    modules: list[dict], selection: Any, *, reserve_rate: float = 0.3,
) -> FacadeSheetPlan | None:
    if not any("sales_fronts" in module for module in modules):
        return None
    if isinstance(selection, list):
        if any(isinstance(item, dict) and (
            item.get("price_unit") or item.get("unit")
        ) in {"лист", "шт"} for item in selection):
            return FacadeSheetPlan(issues=[
                "Листовые фасады: требуется отдельный раскрой каждого артикула"
            ])
        return None
    if not isinstance(selection, dict):
        return None
    unit = selection.get("price_unit") or selection.get("unit")
    if unit != "лист":
        # A piece can be a ready-made facade, not a raw sheet.
        if unit == "шт" and selection.get("sheet_width_mm"):
            return FacadeSheetPlan(issues=[
                "Фасады: подтвердите закупочную единицу листового материала"
            ])
        return None
    plan = FacadeSheetPlan()
    parts = []
    for module in modules:
        mid = str(module.get("id") or "")
        fronts = module.get("sales_fronts")
        if not isinstance(fronts, list):
            plan.issues.append(f"{mid}: отсутствует список фасадов")
            continue
        if module.get("has_glass"):
            if any(not isinstance(front, dict) or (
                front.get("kind") in {"hinged", "lift", "drawer"}
                and str(front.get("material") or "").lower() not in {"glass", "стекло"}
            ) for front in fronts):
                plan.issues.append(f"{mid}: смешанные материалы фасадов не распределены")
            continue
        dims = sales_front_dimensions(fronts)
        if dims is None:
            plan.issues.append(f"{mid}: неполные размеры фасадов")
            continue
        for front in fronts:
            if not isinstance(front, dict):
                continue
            if front.get("kind") not in {"hinged", "lift", "drawer"}:
                continue
            if str(front.get("material") or "").lower() in {"glass", "стекло"}:
                plan.issues.append(f"{mid}: стеклянный фасад требует отдельной спецификации")
            assigned = front.get("material_id")
            if assigned and str(assigned) != str(selection.get("id") or ""):
                plan.issues.append(f"{mid}: другой артикул фасада требует отдельного раскроя")
        for index, (_, w, h) in enumerate(dims, 1):
            parts.append(_FacadeBlank(
                name=f"{mid}:front:{index}", width_mm=w, height_mm=h,
            ))
    if not parts and not plan.issues:
        return plan
    try:
        w, h = float(selection["sheet_width_mm"]), float(selection["sheet_height_mm"])
        if not (isfinite(w) and isfinite(h) and w >= 1 and h >= 1):
            raise ValueError("invalid format")
    except (KeyError, TypeError, ValueError, OverflowError):
        plan.issues.append("Листовые фасады: не задан корректный формат листа")
    if plan.issues:
        return plan
    # Without an explicit no-grain policy the conservative estimate forbids
    # rotation. Unknown or oversized details are not silently dropped.
    plan.nesting = nest_parts_guillotine(
        parts, sheet_sizes={"МДФ": (int(w), int(h))},
        grain_locked=selection.get("grain_locked") is not False,
    )
    if plan.nesting.unplaced:
        plan.issues.append(
            f"Листовые фасады: не размещено деталей {len(plan.nesting.unplaced)}"
        )
    elif plan.nesting.layouts:
        sheet_area = float(w) * float(h) / 1_000_000
        used_area = sum(
            float(getattr(layout, "used_area_m2", 0.0) or 0.0)
            for layout in plan.nesting.layouts
        )
        if sheet_area > 0:
            with_reserve = max(0.0, float(reserve_rate)) + 1.0
            # Решение собственника 17.11: запас 30 % к занятой доле листа,
            # каждый занятый лист — целый. Для листовых фасадов это тот же
            # закупочный принцип, что и для ЛДСП.
            needed = ceil(used_area * with_reserve / sheet_area - 1e-9)
            if needed > len(plan.nesting.layouts):
                plan.nesting.reserved_sheets = needed - len(plan.nesting.layouts)
    return plan
