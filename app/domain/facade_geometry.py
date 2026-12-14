"""Геометрия фасада при смене его толщины.

Зачем модуль
------------
Вариант КП меняет материал фасада, а вместе с ним — толщину (ПВХ 16 мм,
акрил 18 мм, эмаль/МДФ 19 мм). Пока толщина не влияла ни на что, кроме цены
квадратного метра: модуль считался по габаритам корпуса, а смена фасада
«проходила» без последствий. В реальности:

* накладной фасад выступает перед корпусом, поэтому общая глубина изделия
  растёт на разницу толщин;
* вкладной фасад уменьшает полезную глубину и требует проёма под толщину;
* ширина створки зависит от числа дверей и зазоров, а не от толщины, поэтому
  при смене толщины её нельзя оставлять «на глаз».

Модуль не меняет расчётный движок и не выдумывает технологические допуски:
он фиксирует геометрию и явные предположения (`notes`), которые должен
подтвердить технолог. Зазоры взяты те же, что уже применяет `quantity_calc`
(3 мм по ширине створки, 2+2 мм по высоте).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FACADE_BASE_THICKNESS_MM = 16.0
FACADE_WIDTH_GAP_MM = 3.0
FACADE_HEIGHT_GAP_MM = 2.0

MOUNTINGS = ("overlay", "inset")


@dataclass(frozen=True)
class FacadeGeometry:
    """Геометрия фасада и изделия после смены толщины."""

    thickness_mm: float
    base_thickness_mm: float
    mounting: str
    leaf_count: int
    leaf_width_mm: float | None
    leaf_height_mm: float | None
    overall_depth_mm: float | None
    depth_delta_mm: float
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "facade_thickness_mm": round(self.thickness_mm, 3),
            "base_thickness_mm": round(self.base_thickness_mm, 3),
            "mounting": self.mounting,
            "leaf_count": self.leaf_count,
            "leaf_width_mm": None
            if self.leaf_width_mm is None
            else round(self.leaf_width_mm, 2),
            "leaf_height_mm": None
            if self.leaf_height_mm is None
            else round(self.leaf_height_mm, 2),
            "overall_depth_mm": None
            if self.overall_depth_mm is None
            else round(self.overall_depth_mm, 2),
            "depth_delta_mm": round(self.depth_delta_mm, 3),
            "notes": list(self.notes),
        }


def _facade_count(module: dict) -> int:
    facades = module.get("facades")
    if isinstance(facades, dict):
        try:
            return max(0, int(facades.get("count") or 0))
        except (TypeError, ValueError):
            return 0
    if isinstance(facades, list):
        return len(facades)
    return 0


def facade_geometry(
    module: dict,
    thickness_mm: float | None,
    *,
    base_thickness_mm: float = FACADE_BASE_THICKNESS_MM,
    mounting: str = "overlay",
) -> FacadeGeometry | None:
    """Посчитать геометрию фасада модуля при заданной толщине.

    `None` — у модуля нет фасадов. Неизвестная толщина заменяется базовой с
    пометкой в `notes`, а не молчаливым допущением.
    """
    count = _facade_count(module)
    if count <= 0:
        return None
    notes: list[str] = []
    thickness = float(thickness_mm) if thickness_mm else base_thickness_mm
    if not thickness_mm:
        notes.append(
            f"толщина фасада не задана, принята базовая {base_thickness_mm:g} мм"
        )
    if mounting not in MOUNTINGS:
        raise ValueError(f"неизвестный способ установки фасада: {mounting!r}")
    width = float(module.get("width") or module.get("width_mm") or 0) or None
    height = float(module.get("height") or module.get("height_mm") or 0) or None
    depth = float(module.get("depth") or module.get("depth_mm") or 0) or None

    leaf_width = None
    leaf_height = None
    if width and height:
        leaf_width = (width - (count + 1) * FACADE_WIDTH_GAP_MM) / count
        if leaf_width <= 0:
            raise ValueError(
                f"фасад {count}×{width:g} мм: ширина створки не положительна"
            )
        leaf_height = height - 2 * FACADE_HEIGHT_GAP_MM
        if leaf_height <= 0:
            raise ValueError(f"фасад высотой {height:g} мм: высота створки не положительна")

    delta = thickness - base_thickness_mm
    overall_depth = None
    if depth:
        overall_depth = depth + delta if mounting == "overlay" else depth
    if abs(delta) > 0.01:
        if mounting == "overlay":
            notes.append(
                f"накладной фасад {thickness:g} мм вместо {base_thickness_mm:g} мм: "
                f"общая глубина изделия изменяется на {delta:+g} мм"
            )
        else:
            notes.append(
                f"вкладной фасад {thickness:g} мм вместо {base_thickness_mm:g} мм: "
                f"полезная глубина уменьшается на {abs(delta):g} мм, нужен проём под толщину"
            )
        if abs(delta) > 2:
            notes.append(
                "толщина отличается больше чем на 2 мм: проверить петли/ответные планки "
                "и зазоры у технолога"
            )
    return FacadeGeometry(
        thickness_mm=thickness,
        base_thickness_mm=base_thickness_mm,
        mounting=mounting,
        leaf_count=count,
        leaf_width_mm=leaf_width,
        leaf_height_mm=leaf_height,
        overall_depth_mm=overall_depth,
        depth_delta_mm=delta if mounting == "overlay" else 0.0,
        notes=tuple(notes),
    )


def apply_facade_thickness(
    modules: list[dict],
    thickness_mm: float | None,
    *,
    base_thickness_mm: float = FACADE_BASE_THICKNESS_MM,
    mounting: str = "overlay",
) -> tuple[list[dict], list[dict]]:
    """Вернуть копии модулей с зафиксированной геометрией фасада.

    Исходные словари не изменяются. В модуль добавляются
    `facade_thickness_mm`, `facade_geometry` и `facade_overall_depth_mm`;
    расчётный движок эти ключи игнорирует, поэтому итоговая цена не меняется
    от самого факта записи — меняется только проверяемая геометрия.
    """
    adjusted: list[dict] = []
    report: list[dict] = []
    for module in modules:
        geometry = facade_geometry(
            module,
            thickness_mm,
            base_thickness_mm=base_thickness_mm,
            mounting=mounting,
        )
        if geometry is None:
            adjusted.append(dict(module))
            continue
        copy = dict(module)
        copy["facade_thickness_mm"] = geometry.thickness_mm
        copy["facade_geometry"] = geometry.as_dict()
        copy["facade_overall_depth_mm"] = geometry.overall_depth_mm
        adjusted.append(copy)
        report.append(
            {
                "module": str(module.get("name") or module.get("type") or ""),
                **geometry.as_dict(),
            }
        )
    return adjusted, report
