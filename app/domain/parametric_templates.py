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
from app.services.compatibility import (
    HINGE_RATED_WEIGHT_KG,
    check_drawers,
    check_hinges,
    required_hinges,
)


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
    facade_material: str = "МДФ"
    facade_thickness_mm: float = 18.0
    facade_density_kg_m3: float = 750.0
    drawer_max_width_mm: float = 900.0
    drawer_max_load_kg: float = 30.0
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
        "facade_spec": {
            "material": "Стекло" if spec.glass else spec.facade_material,
            "thickness_mm": spec.facade_thickness_mm,
            "density_kg_m3": spec.facade_density_kg_m3,
        },
        "handle_mode": "lift" if spec.lift else None,
        "template": key,
        "needs_confirmation": True,
        "assumptions": list(spec.assumptions),
    }
    module.update(overrides)
    return module


def _material(part_name: str, part_material: str, module: dict[str, Any]) -> str:
    if part_name.startswith("Фасад"):
        return str((module.get("facade_spec") or {}).get("material") or "МДФ")
    if part_name == "Задняя стенка":
        return "ХДФ"
    return part_material


def _grain(part_name: str, material: str, width_mm: int, height_mm: int) -> str | None:
    if material in {"Стекло", "ХДФ"}:
        return None
    if part_name.startswith("Фасад"):
        return "vertical"
    if part_name == "Задняя стенка":
        return None
    if part_name in {"Боковина"}:
        return "vertical"
    if part_name in {"Дно", "Крыша", "Полка", "Фасад ящика"}:
        return "horizontal"
    # ЛДСП: текстура вдоль длинной стороны конкретной детали.
    return "vertical" if height_mm >= width_mm else "horizontal"


def template_bom(key: str, **kwargs: Any) -> dict[str, Any]:
    """Модуль, деталировка, кромка и фурнитура для проверки."""
    module = build_template(key, **kwargs)
    spec = TEMPLATES[key]
    bom = build_module_bom(module, module_id=key)
    details = []
    for part in bom.parts:
        material = _material(part.name, part.material, module)
        details.append(
            {
                "name": part.name,
                "material": material,
                "thickness_mm": part.thickness_mm,
                "width_mm": part.width_mm,
                "height_mm": part.height_mm,
                "quantity": part.quantity,
                "grain_direction": part.grain_direction
                or _grain(part.name, material, part.width_mm, part.height_mm),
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
    doors = int((module.get("facades") or {}).get("count") or 0)
    drawers = int((module.get("drawers") or {}).get("count") or 0)
    lift = bool(module.get("lift"))
    shelves = int(module.get("shelves") or 0)
    facade_spec = module.get("facade_spec") or {}
    door_width = max(1, (int(module["width"]) - 3 * doors) // max(1, doors)) if doors else 0
    door_height = max(1, int(module["height"]) - 4) if doors else 0
    door_area_m2 = door_width * door_height / 1_000_000 if doors else 0.0
    door_weight_kg = (
        door_area_m2
        * float(facade_spec.get("thickness_mm") or 18.0)
        / 1000
        * float(facade_spec.get("density_kg_m3") or 750.0)
        if doors
        else 0.0
    )
    hinges_per_door = 0
    if doors and not lift:
        hinges_per_door = required_hinges(door_height)
        while (
            hinges_per_door < 8
            and door_weight_kg / max(1, hinges_per_door) > HINGE_RATED_WEIGHT_KG
        ):
            hinges_per_door += 1
    hinges = hinges_per_door * doors
    issues: list[dict[str, Any]] = []
    if doors and not lift:
        issues.extend(
            issue.as_dict()
            if hasattr(issue, "as_dict")
            else {"code": issue.code, "severity": issue.severity}
            for issue in check_hinges(
                doors=doors,
                hinge_count=hinges,
                door_height_mm=door_height,
                door_weight_kg=door_weight_kg,
            )
        )
    if drawers:
        issues.extend(
            issue.as_dict()
            if hasattr(issue, "as_dict")
            else {"code": issue.code, "severity": issue.severity}
            for issue in check_drawers(
                drawers=drawers,
                drawer_width_mm=float(module["width"]),
                load_kg=25.0,
                series_max_width_mm=spec.drawer_max_width_mm,
                series_max_load_kg=spec.drawer_max_load_kg,
            )
        )
    if not spec.floor_standing or spec.appliance == "dishwasher":
        legs = 0
    elif int(module["width"]) > 1200:
        legs = 6
    else:
        legs = 4
    hardware = {
        "hinges": hinges,
        "hinges_per_door": hinges_per_door,
        "door_weight_kg": round(door_weight_kg, 2),
        "handles": 0 if lift else doors + drawers,
        "drawer_systems": drawers,
        "lift_mechanisms": 1 if lift else 0,
        "legs": legs,
        "shelf_supports": shelves * 4,
        "compatibility_issues": issues,
    }
    assumptions = list(spec.assumptions)
    if module.get("appliance"):
        assumptions.append(
            f"встроенная техника: {module['appliance']}, вырез не подтверждён"
        )
    return {
        "module": module,
        "parts": len(details),
        "unique_parts": len(details),
        "total_pieces": sum(detail["quantity"] for detail in details),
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
