"""Передача распознанного состава в параметрический калькулятор /sales.

Мост сохраняет не только итоговые числа «двери/ящики», но и явные фасады:
тип (распашной/подъёмный/ящик/открытая ниша/техника/панель), размеры,
стекло, способ открывания и неизвестность наполнения. Ноль полок не
подставляется: если полки не подтверждены, ключ `shelves` не передаётся.
"""

from __future__ import annotations

from math import isfinite
from typing import Any

SALES_TYPES = {
    "lower_base", "upper_base", "upper_glass", "penal", "open",
    "drawer_base", "lower_sink", "lower_oven", "corner",
}


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(number) or number <= 0:
        return None
    return number


def _opening(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if text in {"hinged", "lift", "gola", "push"}:
        return text
    if text in {"петли", "распашной", "распашные"}:
        return "hinged"
    if text in {"подъёмник", "подъемник", "подъёмный", "подъемный"}:
        return "lift"
    return None


def _sales_type(module: dict[str, Any], fronts: list[dict[str, Any]]) -> str:
    source = str(module.get("type") or "lower_base").lower()
    door_count = sum(
        1 for front in fronts
        if front.get("kind") in {"hinged", "lift"}
    )
    drawer_count = sum(
        1 for front in fronts if front.get("kind") == "drawer"
    )
    has_glass = bool(module.get("has_glass")) or any(
        front.get("material") == "glass" for front in fronts
    )
    if source in {"upper_base", "upper_glass"}:
        return "upper_glass" if has_glass else "upper_base"
    if source in {"penal", "wardrobe", "tall_cabinet"}:
        return "penal"
    if source in {"open_unit", "shelf_unit", "open"}:
        return "open"
    if source == "corner":
        return "corner"
    if (
        source in {"lower_base", "drawer_unit", "tumbler", "column"}
        and door_count == 0
        and drawer_count > 0
        and not any(
            front.get("kind") in {"open", "appliance"} for front in fronts
        )
    ):
        return "drawer_base"
    if source in {"lower_sink", "lower_oven"}:
        return source
    return "lower_base"


def _child_fronts(
    module: dict[str, Any],
    module_id: str,
    row_opening: str,
) -> list[dict[str, Any]]:
    children = module.get("children")
    if not isinstance(children, list):
        children = []
    fronts: list[dict[str, Any]] = []
    for position, child in enumerate(children, start=1):
        if not isinstance(child, dict):
            continue
        source_kind = str(child.get("kind") or "door").lower()
        width = _positive_float(child.get("width_mm"))
        height = _positive_float(child.get("height_mm"))
        opening = _opening(child.get("opening")) or row_opening
        material = (
            "glass"
            if source_kind == "glass" or child.get("is_glass")
            else None
        )
        base = {
            "id": f"{module_id}_f{position}",
            "source_kind": source_kind,
            "material": material,
            "opening": opening,
            "origin": str(child.get("origin") or "recognized"),
        }
        if child.get("synthetic"):
            base["synthetic"] = True
        if width is not None:
            base["width_mm"] = round(width, 1)
        if height is not None:
            base["height_mm"] = round(height, 1)
        if child.get("storage_class"):
            base["storage_class"] = child["storage_class"]
        if child.get("lift_system"):
            base["lift_system"] = child["lift_system"]

        if source_kind in {"door", "glass"}:
            front = {
                **base,
                "kind": "lift" if opening == "lift" else "hinged",
            }
            fronts.append(front)
        elif source_kind == "drawer":
            try:
                count = max(1, int(child.get("drawer_count") or 1))
            except (TypeError, ValueError):
                count = 1
            part_height = height / count if height and count > 1 else height
            for number in range(count):
                fronts.append({
                    **base,
                    "id": f"{module_id}_f{position}_{number + 1}",
                    "kind": "drawer",
                    **(
                        {"height_mm": round(part_height, 1)}
                        if part_height is not None else {}
                    ),
                })
        elif source_kind == "niche":
            fronts.append({**base, "kind": "open"})
        elif source_kind == "appliance":
            fronts.append({**base, "kind": "appliance"})
        elif source_kind == "panel":
            fronts.append({**base, "kind": "panel"})
        elif source_kind == "lift":
            fronts.append({**base, "kind": "lift"})
        elif source_kind == "open":
            fronts.append({**base, "kind": "open"})
        else:
            fronts.append({**base, "kind": "unknown"})
    return fronts


def recognition_modules_to_sales_rows(
    modules: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Преобразовать RecognizedModule-словари в строки /sales без потерь."""
    rows: list[dict[str, Any]] = []
    for index, module in enumerate(modules or [], start=1):
        if not isinstance(module, dict):
            continue
        module_id = str(module.get("id") or f"R{index}")
        children = module.get("children")
        if not isinstance(children, list):
            children = []
        row_opening = (
            _opening(module.get("opening"))
            or _opening(module.get("handle_mode"))
            or "hinged"
        )
        fronts = _child_fronts(module, module_id, row_opening)
        if not fronts and children == []:
            # Старые модули без дочерних наблюдений: не теряем хотя бы
            # агрегированный состав, но не выдаём полки за ноль.
            facades = module.get("facades") or {}
            drawers = module.get("drawers") or {}
            try:
                doors = max(0, int(facades.get("count") or 0))
            except (AttributeError, TypeError, ValueError):
                doors = 0
            try:
                drawer_count = max(0, int(drawers.get("count") or 0))
            except (AttributeError, TypeError, ValueError):
                drawer_count = 0
            width = _positive_float(module.get("width")) or 0
            height = _positive_float(module.get("height")) or 0
            for number in range(doors):
                fronts.append({
                    "id": f"{module_id}_derived_d{number + 1}",
                    "kind": "hinged",
                    "width_mm": round(width / doors, 1) if width and doors else None,
                    "height_mm": round(height, 1) if height else None,
                    "material": "glass" if module.get("has_glass") else None,
                    "source_kind": "derived",
                    "opening": row_opening,
                    "origin": "proposed",
                })
            for number in range(drawer_count):
                fronts.append({
                    "id": f"{module_id}_derived_r{number + 1}",
                    "kind": "drawer",
                    "width_mm": round(width, 1) if width else None,
                    "height_mm": round(height / drawer_count, 1) if height and drawer_count else None,
                    "source_kind": "derived",
                    "opening": row_opening,
                    "origin": "proposed",
                })
        row: dict[str, Any] = {
            "type": _sales_type(module, fronts),
            "source_type": module.get("type"),
            "source_module_id": module_id,
            "width": round(_positive_float(module.get("width")) or 0),
            "height": round(_positive_float(module.get("height")) or 0),
            "depth": round(_positive_float(module.get("depth")) or 0),
            "doors": sum(
                1 for front in fronts if front.get("kind") in {"hinged", "lift"}
            ),
            "drawers": sum(
                1 for front in fronts if front.get("kind") == "drawer"
            ),
            "opening": row_opening,
            "fronts": fronts,
            "has_glass": bool(module.get("has_glass")) or any(
                front.get("material") == "glass" for front in fronts
            ),
            "niches": sum(
                1 for front in fronts
                if front.get("kind") == "open"
                and front.get("source_kind") == "niche"
            ),
            "appliances": sum(
                1 for front in fronts if front.get("kind") == "appliance"
            ),
        }
        # Полки передаём только как подтверждённые; иначе оставляем
        # неизвестность, чтобы калькулятор не считал 0 полок фактом.
        if module.get("sales_explicit_shelves") is True:
            shelves = module.get("shelves")
            if isinstance(shelves, int) and not isinstance(shelves, bool) and shelves >= 0:
                row["shelves"] = shelves
        if module.get("handle_mode"):
            row["handle_mode"] = module["handle_mode"]
        if module.get("door_system"):
            row["door_system"] = module["door_system"]
        for key in ("lift_system",):
            if module.get(key):
                row[key] = module[key]
        rows.append(row)
    return rows


__all__ = ["recognition_modules_to_sales_rows"]
