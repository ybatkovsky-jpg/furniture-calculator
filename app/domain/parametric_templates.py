"""15 конструктивных шаблонов P1.5.

Шаблон — детерминированная заготовка: тип, габариты, полки/двери/ящики,
техника, способ открывания. Деталировку строит `build_module_bom`, а не VLM.
Неизвестные внутренние параметры перечислены в `assumptions` и требуют
подтверждения менеджера.

Шаблоны проверяются тестами на положительные габариты, детали, площадь,
кромку и фурнитуру. Это не эталон ПРО100: сравнение с ПРО100 — отдельный шаг.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.bom import build_module_bom
from app.domain.parts import parts_area_m2


@dataclass(frozen=True)
class TemplateSpec:
    key: str
    title: str
    module_type: str
    width_mm: int
    depth_mm: int
    height_mm: int
    shelves: int = 0
    doors: int = 0
    drawers: int = 0
    glass: bool = False
    lift: bool = False
    appliance: str | None = None
    floor_standing: bool = True
    is_corner: bool = False
    assumptions: tuple[str, ...] = field(default_factory=tuple)


TEMPLATES: dict[str, TemplateSpec] = {
    spec.key: spec
    for spec in (
        TemplateSpec(
            "lower_door", "Нижний кухонный шкаф с дверью", "lower_base",
            600, 560, 716, shelves=1, doors=1,
            assumptions=("глубина 560 принята", "одна полка принята"),
        ),
        TemplateSpec(
            "lower_double", "Нижний двухдверный шкаф", "lower_base",
            1200, 560, 716, shelves=1, doors=2,
            assumptions=("глубина 560 принята", "одна полка принята"),
        ),
        TemplateSpec(
            "drawer_unit", "Тумба с выдвижными ящиками", "lower_base",
            600, 560, 716, drawers=3,
            assumptions=("три ящика приняты", "высота ящиков не подтверждена"),
        ),
        TemplateSpec(
            "sink_base", "Шкаф под мойку", "lower_base",
            800, 560, 716, doors=2, appliance="sink",
            assumptions=("вырез под мойку не подтверждён", "полки убраны под мойку"),
        ),
        TemplateSpec(
            "oven_base", "Модуль под духовку", "lower_base",
            600, 560, 716, appliance="oven",
            assumptions=("ниша под духовку не подтверждена", "полки убраны"),
        ),
        TemplateSpec(
            "dishwasher_base", "Модуль под посудомоечную машину", "lower_base",
            600, 560, 716, doors=1, appliance="dishwasher",
            assumptions=("ниша под ПММ не подтверждена", "полки убраны"),
        ),
        TemplateSpec(
            "upper_door", "Верхний кухонный шкаф", "upper_base",
            600, 320, 596, shelves=1, doors=1,
            assumptions=("глубина 320 принята", "одна полка принята"),
        ),
        TemplateSpec(
            "upper_lift", "Верхний шкаф с подъёмным фасадом", "upper_base",
            800, 320, 596, shelves=1, doors=1, lift=True,
            assumptions=("подъёмник принят", "глубина 320 принята"),
        ),
        TemplateSpec(
            "corner_lower", "Угловой нижний шкаф", "corner",
            900, 900, 716, shelves=2, doors=1, is_corner=True,
            assumptions=("угол 90° принят", "форма угла не подтверждена"),
        ),
        TemplateSpec(
            "corner_upper", "Угловой верхний шкаф", "corner",
            600, 600, 596, shelves=1, doors=1, is_corner=True,
            assumptions=("угол 90° принят", "глубина угла не подтверждена"),
        ),
        TemplateSpec(
            "penal", "Пенал", "penal",
            600, 560, 2380, shelves=4, doors=2,
            assumptions=("четыре полки приняты", "глубина 560 принята"),
        ),
        TemplateSpec(
            "wardrobe_hinged", "Распашной гардеробный шкаф", "wardrobe",
            1200, 600, 2400, shelves=5, doors=2,
            assumptions=("пять полок приняты", "штанга не подтверждена"),
        ),
        TemplateSpec(
            "open_shelf", "Открытый стеллаж", "shelf_unit",
            800, 400, 2000, shelves=5,
            assumptions=("пять полок приняты", "задняя стенка не подтверждена"),
        ),
        TemplateSpec(
            "wall_cabinet", "Подвесная тумба", "lower_base",
            700, 450, 850, shelves=1, doors=2, floor_standing=False,
            assumptions=("подвесная, ножек нет", "глубина 450 принята"),
        ),
        TemplateSpec(
            "chest_drawers", "Комод", "lower_base",
            800, 450, 800, drawers=4, floor_standing=True,
            assumptions=("четыре ящика приняты", "высота ящиков не подтверждена"),
        ),
    )
}


def build_template(
    key: str,
    *,
    width_mm: int | None = None,
    depth_mm: int | None = None,
    height_mm: int | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """Собрать модуль из шаблона. Габариты можно переопределить."""
    if key not in TEMPLATES:
        raise KeyError(f"Неизвестный шаблон: {key}")
    spec = TEMPLATES[key]
    module = {
        "type": spec.module_type,
        "width": width_mm or spec.width_mm,
        "depth": depth_mm or spec.depth_mm,
        "height": height_mm or spec.height_mm,
        "quantity": 1,
        "shelves": spec.shelves,
        "facades": (
            {"count": spec.doors, "type": "glass" if spec.glass else "doors"}
            if spec.doors
            else None
        ),
        "drawers": {"count": spec.drawers} if spec.drawers else None,
        "has_glass": spec.glass,
        "lift": spec.lift,
        "appliance": spec.appliance,
        "is_corner": spec.is_corner,
        "handle_mode": "lift" if spec.lift else None,
        "template": key,
        "needs_confirmation": True,
        "assumptions": list(spec.assumptions),
    }
    module.update(overrides)
    return module


def _material(part_name: str, part_material: str, glass: bool) -> str:
    if part_name.startswith("Фасад"):
        return "Стекло" if glass else "МДФ"
    if part_name == "Задняя стенка":
        return "ХДФ"
    return part_material


def _grain(part_name: str) -> str | None:
    if part_name.startswith("Фасад"):
        return "vertical"
    if part_name in {"Боковина", "Задняя стенка"}:
        return "vertical"
    if part_name in {"Дно", "Крыша", "Полка", "Фасад ящика"}:
        return "horizontal"
    return None


def template_bom(key: str, **kwargs: Any) -> dict[str, Any]:
    """Модуль, деталировка, кромка и фурнитура для проверки."""
    module = build_template(key, **kwargs)
    spec = TEMPLATES[key]
    bom = build_module_bom(module, module_id=key)
    details = []
    for part in bom.parts:
        details.append(
            {
                "name": part.name,
                "material": _material(part.name, part.material, spec.glass),
                "thickness_mm": part.thickness_mm,
                "width_mm": part.width_mm,
                "height_mm": part.height_mm,
                "quantity": part.quantity,
                "grain_direction": part.grain_direction or _grain(part.name),
                "edges": [
                    {
                        "side": edge.side,
                        "edge_type": edge.edge_type,
                        "thickness_mm": edge.thickness_mm,
                        "length_mm": edge.length_mm,
                    }
                    for edge in part.edge_operations
                ],
            }
        )
    doors = spec.doors
    drawers = spec.drawers
    hardware = {
        "hinges": 0 if spec.lift else doors * 2,
        "handles": 0 if spec.lift else doors + drawers,
        "drawer_systems": drawers,
        "lift_mechanisms": 1 if spec.lift else 0,
        "legs": 4 if spec.floor_standing and spec.appliance != "dishwasher" else 0,
        "shelf_supports": spec.shelves * 4,
    }
    assumptions = list(spec.assumptions)
    if spec.appliance:
        assumptions.append(f"встроенная техника: {spec.appliance}, вырез не подтверждён")
    return {
        "module": module,
        "parts": len(details),
        "details": details,
        "area_m2": round(parts_area_m2(bom.parts), 4),
        "edge_m": round(
            sum(
                edge["length_mm"] * detail["quantity"]
                for detail in details
                for edge in detail["edges"]
            )
            / 1000,
            3,
        ),
        "hardware": hardware,
        "assumptions": assumptions,
    }
