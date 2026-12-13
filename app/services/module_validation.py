"""P1-08: проверка реализуемости модуля после подбора шаблона."""

from __future__ import annotations

from typing import Any


def _field(module: Any, name: str, default: Any = None) -> Any:
    if isinstance(module, dict):
        return module.get(name, default)
    return getattr(module, name, default)


def validate_module(module: Any, entry: dict[str, Any]) -> list[str]:
    """Вернуть список технологических нарушений (пусто — допустимо)."""
    issues: list[str] = []
    width = float(_field(module, "width", 0) or 0)
    depth = float(_field(module, "depth", 0) or 0)
    height = float(_field(module, "height", 0) or 0)
    ranges = entry.get("ranges") or {}
    for name, value in (("width_mm", width), ("depth_mm", depth), ("height_mm", height)):
        bounds = ranges.get(name)
        if not bounds or len(bounds) != 2:
            continue
        low, high = float(bounds[0]), float(bounds[1])
        if not low <= value <= high:
            issues.append(f"{name} {value:.0f} вне диапазона {low:.0f}…{high:.0f}")

    facades = _field(module, "facades", None) or {}
    doors = int(facades.get("count") or 0) if isinstance(facades, dict) else 0
    if doors > 1 and width / doors < 200:
        issues.append(f"дверь {width / doors:.0f} мм уже 200 мм")
    if doors > 0 and height < 300:
        issues.append("фасад ниже 300 мм")

    drawers = _field(module, "drawers", None) or {}
    drawer_count = int(drawers.get("count") or 0) if isinstance(drawers, dict) else 0
    if drawer_count > 0 and width > 1200:
        issues.append("ящик шире 1200 мм — нужна перегородка")

    if depth > 0 and height > 0 and depth > height * 2:
        issues.append("глубина больше двух высот — проверить конструкцию")
    return issues
