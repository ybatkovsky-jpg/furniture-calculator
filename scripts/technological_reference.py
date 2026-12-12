"""Пять независимых технологических эталонов (P1.7).

Считает деталировку простыми формулами, не вызывая расчётное ядро.
Фиксирует результат в JSON. Синтетические эталоны не являются реальными
заказами и не подменяют исторические КП.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\technological_reference.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

T = 16.0
HDF_T = 3.0
SHEET_M2 = 2750 * 1830 / 1_000_000
HDF_SHEET_M2 = 2800 * 2070 / 1_000_000
PRICES = {
    "ldsp_sheet": 6650.0,
    "hdf_sheet": 1380.0,
    "edge_m": 34.0,
    "facade_m2": 4751.0,
    "hinge": 165.0,
    "handle": 550.0,
    "drawer": 1656.0,
    "leg": 50.0,
    "plinth": 1500.0,
    "shelf_support": 20.0,
    "confirmat": 2.0,
    "wall_mount": 120.0,
    "rod": 407.0,
}
SPECS = [
    {
        "id": "single_cabinet",
        "title": "Распашной шкаф 600×720×560",
        "width": 600,
        "height": 720,
        "depth": 560,
        "shelves": 2,
        "doors": 1,
        "drawers": 0,
        "rod": False,
        "floor": True,
    },
    {
        "id": "double_cabinet",
        "title": "Двухдверный шкаф 1000×720×560",
        "width": 1000,
        "height": 720,
        "depth": 560,
        "shelves": 2,
        "doors": 2,
        "drawers": 0,
        "rod": False,
        "floor": True,
    },
    {
        "id": "drawer_unit",
        "title": "Тумба с тремя ящиками 600×720×560",
        "width": 600,
        "height": 720,
        "depth": 560,
        "shelves": 0,
        "doors": 0,
        "drawers": 3,
        "rod": False,
        "floor": True,
    },
    {
        "id": "upper_cabinet",
        "title": "Верхний шкаф 600×720×320",
        "width": 600,
        "height": 720,
        "depth": 320,
        "shelves": 1,
        "doors": 1,
        "drawers": 0,
        "rod": False,
        "floor": False,
    },
    {
        "id": "wardrobe",
        "title": "Высокий шкаф 1000×2200×600",
        "width": 1000,
        "height": 2200,
        "depth": 600,
        "shelves": 5,
        "doors": 2,
        "drawers": 0,
        "rod": True,
        "floor": True,
    },
]

# P1.8: пять конфигураций, не использованных при разработке P1.7.
ADDITIONAL_SPECS = [
    {
        "id": "extra_narrow",
        "title": "Узкий шкаф 400×720×560",
        "width": 400,
        "height": 720,
        "depth": 560,
        "shelves": 3,
        "doors": 1,
        "drawers": 0,
        "rod": False,
        "floor": True,
    },
    {
        "id": "extra_tall_double",
        "title": "Высокий двухдверный 1200×2000×600",
        "width": 1200,
        "height": 2000,
        "depth": 600,
        "shelves": 4,
        "doors": 2,
        "drawers": 0,
        "rod": False,
        "floor": True,
    },
    {
        "id": "extra_drawer_wide",
        "title": "Широкая тумба 900×720×560, 4 ящика",
        "width": 900,
        "height": 720,
        "depth": 560,
        "shelves": 0,
        "doors": 0,
        "drawers": 4,
        "rod": False,
        "floor": True,
    },
    {
        "id": "extra_upper_wide",
        "title": "Широкий верхний 800×720×320",
        "width": 800,
        "height": 720,
        "depth": 320,
        "shelves": 2,
        "doors": 2,
        "drawers": 0,
        "rod": False,
        "floor": False,
    },
    {
        "id": "extra_wardrobe_rod",
        "title": "Гардероб 1400×2400×600 со штангой",
        "width": 1400,
        "height": 2400,
        "depth": 600,
        "shelves": 6,
        "doors": 2,
        "drawers": 0,
        "rod": True,
        "floor": True,
    },
]


def _hinges(height_mm: float) -> int:
    """Петли EVO (FIRMAX): правила заказчика только по высоте, максимум 4."""
    if height_mm <= 900:
        return 2
    if height_mm <= 1600:
        return 3
    return 4


def _part(name: str, material: str, thickness: float, width: float, height: float, qty: int, edges: list[str]) -> dict[str, Any]:
    return {
        "name": name,
        "material": material,
        "thickness_mm": thickness,
        "width_mm": round(width, 1),
        "height_mm": round(height, 1),
        "quantity": qty,
        "edges": edges,
    }


def build_product(spec: dict[str, Any]) -> dict[str, Any]:
    w, h, d = float(spec["width"]), float(spec["height"]), float(spec["depth"])
    shelves, doors, drawers = int(spec["shelves"]), int(spec["doors"]), int(spec["drawers"])
    parts = [
        _part("Боковина", "ЛДСП", T, d, h, 2, ["front"]),
        _part("Дно", "ЛДСП", T, w - 2 * T, d, 1, ["front"]),
        _part("Крыша", "ЛДСП", T, w - 2 * T, d, 1, ["front"]),
        _part("Задняя стенка", "ХДФ", HDF_T, w, h, 1, []),
    ]
    if shelves:
        parts.append(
            _part("Полка", "ЛДСП", T, w - 2 * T - 2, d - 20, shelves, ["front"])
        )
    door_w = (w - 2 * (doors + 1)) / doors if doors else 0.0
    door_h = h - 4
    if doors:
        for index in range(doors):
            parts.append(
                _part(f"Фасад {index + 1}", "МДФ", 18, door_w, door_h, 1, ["all"])
            )
    drawer_w = w - 4
    drawer_h = (h - 3 * drawers) / drawers if drawers else 0.0
    for index in range(drawers):
        parts.append(
            _part(f"Фасад ящика {index + 1}", "МДФ", 18, drawer_w, drawer_h, 1, ["all"])
        )
    if spec["rod"]:
        parts.append(_part("Штанга", "Металл", 25, w - 2 * T, 25, 1, []))

    area_ldsp = sum(
        p["width_mm"] * p["height_mm"] * p["quantity"] / 1e6
        for p in parts
        if p["material"] == "ЛДСП"
    )
    area_hdf = sum(
        p["width_mm"] * p["height_mm"] * p["quantity"] / 1e6
        for p in parts
        if p["material"] == "ХДФ"
    )
    area_facade = sum(
        p["width_mm"] * p["height_mm"] * p["quantity"] / 1e6
        for p in parts
        if p["material"] == "МДФ"
    )
    edge_m = 0.0
    for p in parts:
        if "all" in p["edges"]:
            edge_m += 2 * (p["width_mm"] + p["height_mm"]) * p["quantity"] / 1000
        else:
            edge_m += p["height_mm"] * p["quantity"] / 1000 if p["name"] == "Боковина" else p["width_mm"] * p["quantity"] / 1000
    sheets = math.ceil(area_ldsp * 1.3 / SHEET_M2) if area_ldsp else 0
    hdf_sheets = math.ceil(area_hdf * 1.3 / HDF_SHEET_M2) if area_hdf else 0
    hinges = _hinges(door_h) * doors
    handles = doors + drawers
    legs = 0 if not spec["floor"] else (6 if w > 1200 else 4)
    plinth = 1 if spec["floor"] else 0
    wall_mounts = 0 if spec["floor"] else 2
    cost = 0.0
    cost += sheets * PRICES["ldsp_sheet"]
    cost += hdf_sheets * PRICES["hdf_sheet"]
    cost += edge_m * PRICES["edge_m"]
    cost += area_facade * PRICES["facade_m2"]
    cost += hinges * PRICES["hinge"]
    cost += handles * PRICES["handle"]
    cost += drawers * PRICES["drawer"]
    cost += legs * PRICES["leg"]
    cost += plinth * PRICES["plinth"]
    cost += shelves * 4 * PRICES["shelf_support"]
    cost += 8 * PRICES["confirmat"]
    cost += wall_mounts * PRICES["wall_mount"]
    if spec["rod"]:
        cost += PRICES["rod"]
    return {
        "id": spec["id"],
        "title": spec["title"],
        "module": {
            "type": "wardrobe"
            if spec["id"] == "wardrobe"
            else ("upper_base" if not spec["floor"] else "lower_base"),
            "width": int(w),
            "height": int(h),
            "depth": int(d),
            "shelves": shelves,
            "facades": {"count": doors} if doors else None,
            "drawers": {"count": drawers} if drawers else None,
            "rod": bool(spec["rod"]),
            "construction": {
                "top_mode": "between_sides",
                "body_thickness": 16,
                "shelf_offset": 20,
                "facade_gap": 2,
                "back_mode": "overlay",
                "edge_sides": ["front"],
            },
        },
        "parts": parts,
        "area_ldsp_m2": round(area_ldsp, 4),
        "area_hdf_m2": round(area_hdf, 4),
        "area_facade_m2": round(area_facade, 4),
        "edge_m": round(edge_m, 3),
        "ldsp_sheets": sheets,
        "hdf_sheets": hdf_sheets,
        "hardware": {
            "hinges": hinges,
            "handles": handles,
            "drawer_systems": drawers,
            "legs": legs,
            "plinth": plinth,
            "wall_mounts": wall_mounts,
            "shelf_supports": shelves * 4,
            "confirmats": 8,
            "rod": 1 if spec["rod"] else 0,
        },
        "cost_price": round(cost, 2),
        "note": "Синтетический технологический эталон, не реальный заказ.",
    }


def main() -> int:
    reference = {
        "version": "1.0",
        "prices": PRICES,
        "products": [build_product(spec) for spec in SPECS],
        "additional_products": [build_product(spec) for spec in ADDITIONAL_SPECS],
    }
    path = Path("tests/fixtures/technological_reference.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reference, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
