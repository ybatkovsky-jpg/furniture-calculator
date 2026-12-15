"""Счётчики корпусных объектов для реальных листов.

Правило не подменяет модель: оно не даёт декору/кровати/перегородке
раздувать число корпусов и не считает тонкую полку-доску корпусом.
"""

from __future__ import annotations

from typing import Any

CLASSES = ("modules", "doors", "drawers", "shelves", "niches")


def _is_cabinet(module: dict[str, Any]) -> bool:
    module_class = str(module.get("class") or "").casefold()
    if module_class == "other":
        return False
    if module_class == "shelf_unit":
        try:
            height = float(module.get("height_mm") or 0)
        except (TypeError, ValueError):
            height = 0.0
        if height <= 50:
            return False
    return True


def cabinet_counts(prediction: dict[str, Any]) -> dict[str, int]:
    counts = {key: 0 for key in CLASSES}
    modules = list(prediction.get("modules") or [])
    has_cabinet = any(
        isinstance(module, dict) and _is_cabinet(module)
        for module in modules
    )
    for module in modules:
        if not isinstance(module, dict):
            continue
        module_class = str(module.get("class") or "").casefold()
        purpose = str(module.get("purpose") or "").casefold()
        if module_class == "other" and "зеркал" in purpose:
            # Зеркало/декоративная панель — не корпусной модуль.
            continue
        if module_class == "other" and not has_cabinet:
            continue
        if module_class == "shelf_unit" and not _is_cabinet(module):
            continue
        if not _is_cabinet(module) and module_class != "other":
            continue
        counts["modules"] += 1
        for key in ("doors", "drawers", "shelves", "niches"):
            counts[key] += int(
                sum(
                    child.get("count", 1)
                    for child in module.get(key) or []
                    if isinstance(child, dict)
                )
            )
    return counts


__all__ = ["cabinet_counts"]
