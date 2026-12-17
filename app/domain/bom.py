"""Деталировка модулей до отдельной детали (S5-01, заготовка BOM).

Задача этапа 5 — перейти от «листов ЛДСП» к списку деталей: боковины, дно,
крыша, полки, задняя стенка, фасады, ящики. Здесь строится базовый BOM по
габаритам модуля; он сохраняется в `Calculation.quote["bom"]` и может быть
использован для раскроя/nesting без изменения текущего расчёта количеств.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.parts import (
    Part,
    build_module_parts,
    material_group,
    sales_front_dimensions,
)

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
    # BAZ-06: готовый размер и заготовка разделены; припуск по умолчанию 0.
    finished_width_mm: int = 0
    finished_height_mm: int = 0
    cutting_width_mm: int = 0
    cutting_height_mm: int = 0
    allowance_mm: float = 0.0
    kerf_mm: float = SAW_KERF_MM

    def __post_init__(self) -> None:
        if not self.finished_width_mm:
            self.finished_width_mm = int(self.width_mm)
        if not self.finished_height_mm:
            self.finished_height_mm = int(self.height_mm)
        if not self.cutting_width_mm:
            self.cutting_width_mm = round(
                self.finished_width_mm + self.allowance_mm
            )
        if not self.cutting_height_mm:
            self.cutting_height_mm = round(
                self.finished_height_mm + self.allowance_mm
            )
        self.width_mm = self.cutting_width_mm
        self.height_mm = self.cutting_height_mm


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

    # Технологические параметры конкретной конструкции. Если их нет —
    # сохраняется прежнее поведение (накладные верх/дно, зазор 3 мм, пропил).
    construction = module.get("construction") or {}
    between_sides = construction.get("top_mode") == "between_sides"
    body_t = float(construction.get("body_thickness", LDSP_THICKNESS_MM))
    shelf_offset = int(construction.get("shelf_offset", 0))
    facade_gap = int(construction.get("facade_gap", 3))
    back_inset = construction.get("back_mode") == "inset"

    if construction:
        w = width - 2 * body_t if between_sides else width
        d = depth
        h = height
        shelf_w = max(1, int(w - 2)) if between_sides else w
        shelf_d = max(1, d - shelf_offset)
    else:
        # BAZ-06: без «габаритов с пропилом» — пропил живёт в раскрое.
        w = width
        d = depth
        h = height
        shelf_w = w
        shelf_d = d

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
        and not module.get("sales_explicit_shelves")
        and module_type in ("lower_base", "upper_base")
        and not module.get("appliance")
        and not (drawer_count_raw > 0 and facade_count_raw == 0)
    ):
        shelves = 1
    if shelves:
        result.lines.append(
            BOMLine("Полка", "ЛДСП", shelf_w, shelf_d, shelves, source="shelves")
        )

    # Задняя стенка — ХДФ без припуска на пропил
    back_width = width - 2 * body_t if back_inset else width
    back_height = height - 2 * body_t if back_inset else height
    result.lines.append(
        BOMLine(
            "Задняя стенка", "ХДФ", back_width, back_height, 1,
            thickness_mm=BACK_PANEL_THICKNESS_MM, source="back",
        )
    )

    # Штанга — только если конструкция её содержит.
    if module.get("rod"):
        result.lines.append(
            BOMLine(
                "Штанга", "Металл", max(1, width - 2 * int(body_t)), 25, 1,
                thickness_mm=25.0,
                source="rod",
            )
        )

    facade_type = "МДФ"
    if isinstance(facades_raw, dict) and str(
        facades_raw.get("type") or ""
    ).lower() == "glass":
        facade_type = "Стекло"
    elif isinstance(facades_raw, dict):
        facade_type = str(facades_raw.get("material") or "МДФ")
    facade_thickness = (
        MDF_THICKNESS_MM
        if material_group(facade_type) == "МДФ"
        else LDSP_THICKNESS_MM
    )
    explicit = sales_front_dimensions(module.get("sales_fronts"))
    if module.get("has_glass") or facade_type == "Стекло":
        explicit = None
    if explicit is not None:
        for index, (kind, fw, fh) in enumerate(explicit, 1):
            source = "drawer" if kind == "drawer" else "facade"
            result.lines.append(BOMLine(
                f"Фасад {index}", facade_type, fw, fh, 1,
                thickness_mm=facade_thickness, source=source,
                edge_m=round(2 * (fw + fh) / 1000, 3),
            ))
        return result
    facade_count = facade_count_raw
    if facade_count:
        if construction:
            door_w = max(1, (width - facade_gap * (facade_count + 1)) // facade_count)
        else:
            door_w = max(1, (width - 3 * facade_count) // facade_count)
        door_h = max(1, height - 4)
        for index in range(facade_count):
            result.lines.append(
                BOMLine(
                    f"Фасад {index + 1}", facade_type, door_w, door_h, 1,
                    thickness_mm=facade_thickness, source="facade",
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
                f"Фасад ящика {index + 1}", facade_type,
                width - 2 * facade_gap if construction else width - 3, drawer_facade_h, 1,
                thickness_mm=facade_thickness, source="drawer",
            )
        )

    return result


def build_bom(modules: list[dict]) -> list[ModuleBOM]:
    """BOM по всем модулям проекта."""
    return [
        build_module_bom(module, module_id=f"m{index + 1}")
        for index, module in enumerate(modules or [])
    ]
