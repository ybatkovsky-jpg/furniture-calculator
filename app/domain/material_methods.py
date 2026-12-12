"""Сравнение методов расхода листового материала (P1).

Задача: не выдавать один коэффициент за истину. На одних и тех же деталях
считаются четыре способа и показывается, из чего складывается разница:

* `area_30` — площадь деталей + 30 % запаса (действующее правило сметы);
* `area_20` — площадь + 20 %;
* `parametric_10` — площадь + 10 % (параметрическая оценка);
* `nesting` — реальная укладка деталей на листы (Guillotine) с пропилом,
  поворотом и запретом поворота для текстурных деталей.

Важно не смешивать два разных числа:

* `reserve_m2` — оценочный запас «на глаз» (входит только в area-методы);
* `packing_waste_m2` — физический отход раскроя (лист минус площадь деталей).

В area-методах `waste_m2` — это суммарный «неиспользованный» материал, и он
включает запас; в `nesting` запаса нет, только реальный отход. Поэтому
сравнивать методы нужно по числу листов и по `packing_waste_m2`, а не по
одному слову «отход».

Остатки (reusable remnants) здесь НЕ учитываются: их учёт требует согласия
производства и отдельного склада. Это зафиксировано в отчёте.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part, material_group

METHOD_AREA_30 = "area+30%"
METHOD_AREA_20 = "area+20%"
METHOD_PARAMETRIC_10 = "parametric+10%"
METHOD_NESTING = "nesting"


@dataclass(frozen=True)
class MethodResult:
    """Результат одного метода расхода."""

    method: str
    sheets: int
    parts_area_m2: float
    sheet_area_m2: float
    reserve_m2: float
    packing_waste_m2: float
    waste_percent: float
    runtime_ms: float
    unplaced_parts: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "sheets": self.sheets,
            "parts_area_m2": round(self.parts_area_m2, 4),
            "sheet_area_m2": round(self.sheet_area_m2, 4),
            "reserve_m2": round(self.reserve_m2, 4),
            "packing_waste_m2": round(self.packing_waste_m2, 4),
            "waste_percent": round(self.waste_percent, 2),
            "runtime_ms": round(self.runtime_ms, 2),
            "unplaced_parts": self.unplaced_parts,
            "notes": list(self.notes),
        }


def _ldsp_parts(parts: Iterable[Part]) -> list[Part]:
    return [part for part in parts if material_group(part.material) == "ЛДСП"]


def parts_area_m2(parts: Iterable[Part]) -> float:
    return round(
        sum(
            part.width_mm * part.height_mm * max(1, part.quantity) / 1_000_000
            for part in parts
        ),
        4,
    )


def area_method(
    parts: list[Part],
    *,
    sheet_width_mm: int,
    sheet_height_mm: int,
    reserve_rate: float,
    name: str,
) -> MethodResult:
    """Площадь + запас, округление вверх до целого листа."""
    started = perf_counter()
    sheet_area = sheet_width_mm * sheet_height_mm / 1_000_000
    area = parts_area_m2(parts)
    reserve = area * max(0.0, reserve_rate)
    needed = area + reserve
    sheets = math.ceil(needed / sheet_area) if needed > 0 and sheet_area > 0 else 0
    total_sheet_area = sheets * sheet_area
    waste = max(0.0, total_sheet_area - area)
    runtime = (perf_counter() - started) * 1000
    return MethodResult(
        method=name,
        sheets=sheets,
        parts_area_m2=area,
        sheet_area_m2=total_sheet_area,
        reserve_m2=reserve,
        packing_waste_m2=max(0.0, total_sheet_area - needed),
        waste_percent=(waste / total_sheet_area * 100) if total_sheet_area else 0.0,
        runtime_ms=runtime,
        notes=(
            f"запас {reserve_rate:.0%} — оценочный, не физический отход раскроя",
        ),
    )


def nesting_method(
    parts: list[Part],
    *,
    sheet_width_mm: int,
    sheet_height_mm: int,
    grain_locked: bool = False,
) -> MethodResult:
    """Реальный раскрой Guillotine по деталям."""
    started = perf_counter()
    sheet_area = sheet_width_mm * sheet_height_mm / 1_000_000
    area = parts_area_m2(parts)
    result = nest_parts_guillotine(
        parts,
        sheet_sizes={"ЛДСП": (sheet_width_mm, sheet_height_mm)},
        grain_locked=grain_locked,
    )
    sheets = result.sheets_count
    total_sheet_area = sheets * sheet_area
    waste = max(0.0, total_sheet_area - area)
    runtime = (perf_counter() - started) * 1000
    notes: list[str] = []
    if grain_locked:
        notes.append("поворот деталей запрещён (текстурный рисунок)")
    if result.unplaced:
        notes.append(f"не размещено деталей: {len(result.unplaced)}")
    return MethodResult(
        method=METHOD_NESTING,
        sheets=sheets,
        parts_area_m2=area,
        sheet_area_m2=total_sheet_area,
        reserve_m2=0.0,
        packing_waste_m2=waste,
        waste_percent=(waste / total_sheet_area * 100) if total_sheet_area else 0.0,
        runtime_ms=runtime,
        unplaced_parts=len(result.unplaced),
        notes=tuple(notes),
    )


def compare_material_methods(
    parts: Iterable[Part],
    *,
    sheet_width_mm: int = 2800,
    sheet_height_mm: int = 2070,
    grain_locked: bool = False,
) -> list[MethodResult]:
    """Посчитать все методы на ОДНИХ И ТЕХ ЖЕ деталях."""
    ldsp = _ldsp_parts(parts)
    results = [
        area_method(
            ldsp,
            sheet_width_mm=sheet_width_mm,
            sheet_height_mm=sheet_height_mm,
            reserve_rate=0.30,
            name=METHOD_AREA_30,
        ),
        area_method(
            ldsp,
            sheet_width_mm=sheet_width_mm,
            sheet_height_mm=sheet_height_mm,
            reserve_rate=0.20,
            name=METHOD_AREA_20,
        ),
        area_method(
            ldsp,
            sheet_width_mm=sheet_width_mm,
            sheet_height_mm=sheet_height_mm,
            reserve_rate=0.10,
            name=METHOD_PARAMETRIC_10,
        ),
        nesting_method(
            ldsp,
            sheet_width_mm=sheet_width_mm,
            sheet_height_mm=sheet_height_mm,
            grain_locked=grain_locked,
        ),
    ]
    return results


def compare_to_reference(
    results: list[MethodResult],
    reference_sheets: int,
) -> dict[str, Any]:
    """Ошибка каждого метода к эталонному числу листов (например, у менеджера)."""
    if reference_sheets <= 0:
        raise ValueError("Эталонное число листов должно быть больше нуля")
    rows = []
    for result in results:
        error = (result.sheets - reference_sheets) / reference_sheets
        rows.append(
            {
                "method": result.method,
                "sheets": result.sheets,
                "reference_sheets": reference_sheets,
                "error": round(error, 4),
                "absolute_error": round(abs(error), 4),
            }
        )
    return {
        "reference_sheets": reference_sheets,
        "rows": rows,
        "methods_within_10_percent": sum(
            1 for row in rows if row["absolute_error"] <= 0.10
        ),
    }
