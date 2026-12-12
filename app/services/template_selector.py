"""Выбор конструктивного шаблона P1.8 по распознанному модулю."""

from __future__ import annotations

from typing import Any

CONSTRUCTION_DEFAULT = {
    "top_mode": "between_sides",
    "body_thickness": 16,
    "shelf_offset": 20,
    "facade_gap": 2,
    "back_mode": "overlay",
    "edge_sides": ["front"],
}


def select_template(module: Any) -> tuple[str | None, dict[str, Any], list[str]]:
    """Вернуть (template_key, construction, assumptions) для модуля."""
    module_type = str(getattr(module, "type", "") or "")
    facades = getattr(module, "facades", None) or {}
    doors = int(facades.get("count") or 0) if isinstance(facades, dict) else 0
    drawers_raw = getattr(module, "drawers", None) or {}
    drawers = int(drawers_raw.get("count") or 0) if isinstance(drawers_raw, dict) else 0
    handle_mode = str(getattr(module, "handle_mode", "") or "").lower()

    key: str | None = None
    if module_type == "corner":
        key = "corner_upper" if getattr(module, "height", 0) <= 900 else "corner_lower"
    elif module_type == "penal":
        key = "penal"
    elif module_type == "wardrobe":
        key = "wardrobe_hinged"
    elif module_type == "shelf_unit":
        key = "open_shelf"
    elif module_type == "upper_base":
        key = "upper_lift" if handle_mode == "lift" else "upper_door"
    elif module_type == "lower_base":
        if drawers > 0 and doors == 0:
            key = "drawer_unit"
        elif doors >= 2:
            key = "lower_double"
        elif doors == 1:
            key = "lower_door"
    elif module_type == "table":
        key = "table_1200"

    assumptions = [
        "конструкция выбрана по шаблону; внутренние параметры требуют подтверждения"
    ]
    if not getattr(module, "bbox", None) or not (
        getattr(module, "bbox", {}) or {}
    ).get("complete"):
        assumptions.append("bbox неполный: y/h не подтверждены")
    return key, dict(CONSTRUCTION_DEFAULT), assumptions
