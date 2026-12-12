"""Деталировка модулей до отдельной детали (S5-01, заготовка BOM).

Задача этапа 5 — перейти от «листов ЛДСП» к списку деталей: боковины, дно,
крыша, полки, задняя стенка, фасады, ящики. Здесь строится базовый BOM по
габаритам модуля; он сохраняется в `Calculation.quote["bom"]` и может быть
использован для раскроя/nesting без изменения текущего расчёта количеств.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.parts import Part, build_module_parts

SAW_KERF_MM = 4  # припуск на пропил, как в quantity_calc
BACK_PANEL_THICKNESS_MM = 3.0
LDSP_THICKNESS_MM = 16.0
MDF_THICKNESS_MM = 18.0


@dataclass
class BOMLine:
    """Одна деталь в спецификации."""

    part: str
    material: str
    width_mm: int
    height_mm: int
    quantity: int = 1
    thickness_mm: float = LDSP_THICKNESS_MM
    source: str = "carcass"
    edge_m: float = 0.0


@dataclass
class ModuleBOM:
    """BOM одного модуля."""

    module_type: str
    width_mm: int
    depth_mm: int
    height_mm: int
    quantity: int
    lines: list[BOMLine] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    module_id: str = ""


def _int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def build_module_bom(module: dict, module_id: str | None = None) -> ModuleBOM:
    """Деталировка одного модуля (dict из распознавания/ручного ввода)."""
    module_type = str(module.get("type") or "lower_base")
    width = _int(module.get("width") or module.get("width_mm"))
    depth = _int(module.get("depth") or module.get("depth_mm"))
    height = _int(module.get("height") or module.get("height_mm"))
    quantity = max(1, _int(module.get("quantity") or 1))
    mid = module_id or str(module.get("id") or module.get("module_id") or "")

    result = ModuleBOM(module_type, width, depth, height, quantity, module_id=mid)
    if width <= 0 or depth <= 0 or height <= 0:
        return result
    result.parts = build_module_parts(module, module_id=mid or None)

    # Габариты с пропилом
    w = width + SAW_KERF_MM
    d = depth + SAW_KERF_MM
    h = height + SAW_KERF_MM

    result.lines.extend([
        BOMLine("Боковина", "ЛДСП", d, h, 2, source="carcass"),
        BOMLine("Дно", "ЛДСП", w, d, 1, source="carcass"),
        BOMLine("Крыша", "ЛДСП", w, d, 1, source="carcass"),
    ])

    shelves = max(0, _int(module.get("shelves") or 0))
    drawers_raw = module.get("drawers")
    drawer_count_raw = (
        max(0, _int(drawers_raw.get("count")))
        if isinstance(drawers_raw, dict)
        else len(drawers_raw) if isinstance(drawers_raw, list) else 0
    )
    facades_raw = module.get("facades")
    facade_count_raw = (
        max(0, _int(facades_raw.get("count")))
        if isinstance(facades_raw, dict)
        else len(facades_raw) if isinstance(facades_raw, list) else 0
    )
    # P2-10: «только ящики» — без полки по умолчанию (как в quantity_calc).
    if (
        shelves == 0
        and module_type in ("lower_base", "upper_base")
        and not module.get("appliance")
        and not (drawer_count_raw > 0 and facade_count_raw == 0)
    ):
        shelves = 1
    if shelves:
        result.lines.append(BOMLine("Полка", "ЛДСП", w, d, shelves, source="shelves"))

    # Задняя стенка — ХДФ без припуска на пропил
    result.lines.append(
        BOMLine(
            "Задняя стенка", "ХДФ", width, height, 1,
            thickness_mm=BACK_PANEL_THICKNESS_MM, source="back",
        )
    )

    facade_type = "МДФ"
    if isinstance(facades_raw, dict) and str(
        facades_raw.get("type") or ""
    ).lower() == "glass":
        facade_type = "Стекло"
    facade_count = facade_count_raw
    if facade_count:
        door_w = max(1, (width - 3 * facade_count) // facade_count)
        door_h = max(1, height - 4)
        for index in range(facade_count):
            result.lines.append(
                BOMLine(
                    f"Фасад {index + 1}", facade_type, door_w, door_h, 1,
                    thickness_mm=MDF_THICKNESS_MM, source="facade",
                    edge_m=round(2 * (door_w + door_h) / 1000, 3),
                )
            )

    drawer_count = drawer_count_raw
    # P2-11: фасады ящиков делят высоту модуля, а не повторяют её. Раньше
    # каждый из трёх ящиков получал фасад во всю высоту модуля — BOM/раскрой
    # завышали МДФ втрое.
    drawer_facade_h = (
        max(1, (height - 3 * drawer_count) // drawer_count) if drawer_count else 0
    )
    for index in range(drawer_count):
        result.lines.append(
            BOMLine(
                f"Фасад ящика {index + 1}", facade_type, width - 3, drawer_facade_h, 1,
                thickness_mm=MDF_THICKNESS_MM, source="drawer",
            )
        )

    return result


def build_bom(modules: list[dict]) -> list[ModuleBOM]:
    """BOM по всем модулям проекта."""
    return [
        build_module_bom(module, module_id=f"m{index + 1}")
        for index, module in enumerate(modules or [])
    ]
