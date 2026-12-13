"""Экономика REAL-KITCHEN-02: деталировка -> раскрой -> стоимость.

Не публикует клиентские данные: входы лежат в локальном пакете.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(r"C:\Users\Public\FurnitureCalculator\REAL-KITCHEN-02")
PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from openpyxl import load_workbook

from app.domain.nesting import nest_parts_guillotine
from app.domain.parts import Part
from app.services.cost_calc import calculate_cost


def build_parts() -> list[Part]:
    path = ROOT / "bom" / "details_panels.csv"
    parts: list[Part] = []
    for index, row in enumerate(csv.DictReader(path.open(encoding="utf-8-sig")), 1):
        kind = row.get("kind")
        if kind not in {"LDSP", "HDF", "MDF"}:
            continue
        try:
            w = int(float(row["w_mm"]))
            h = int(float(row["h_mm"]))
            qty = max(1, int(float(row["qty"])))
        except (KeyError, TypeError, ValueError):
            continue
        if w <= 0 or h <= 0:
            continue
        material = {"LDSP": "ЛДСП", "HDF": "ХДФ", "MDF": "МДФ"}[kind]
        parts.append(
            Part(
                id=f"p{index}",
                module_id="real-kitchen-02",
                name=row.get("name") or f"part-{index}",
                material=material,
                width_mm=w,
                height_mm=h,
                thickness_mm=float(row.get("t_mm") or 0),
                quantity=qty,
                grain_direction=None,
            )
        )
    return parts


def selected_budget() -> dict:
    path = ROOT / "source" / "кухня бюджетный.xlsx"
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb["Кухня ЛКР"]
    rows = list(ws.iter_rows(values_only=True))
    # Явно выбранные строки сметы: наименование, цена, количество.
    wanted = {
        "EGGER ЛДСП ": "ldsp_sheet",
        "EGGER 0,4*19": "edge04",
        "EGGER 0,8*19": "edge08",
        "ХДФ": "hdf_sheet",
        "IVEGO ПЛИТНЫЙ III категория (акрил)": "facade",
        "IVEGO ПЛИТНЫЙ IV категория (акрил)": "facade",
        "Петля Hettich накладная с доводчиком ": "hinges",
        "Внутренний ящик 500 Soft стекло": "drawers",
        "Ящик   Alphalux Crystal Soft - стекло, 500мм, высота 132мм ": "drawers",
        "Ящик   Alphalux Crystal Soft - стекло, 500мм, высота 180,5мм ": "drawers",
        "Комплект LED-подсветки ALPHALUX для ящика CRYSTAL": "lighting",
        "Бутылочница Квадро-1 в базу на 150 мм + Hettich": "accessories",
        " GOLA профиль вертикальный промежуточный 3 м ": "accessories",
        "GOLA профиль горизонтальный 3 м (C,L) ": "accessories",
        "Сушка выкатная в нижнюю базу 600 мм VIBO + направляющие Blum": "accessories",
        "Профиль для подсветки (Хлыст 3 м) ": "lighting",
        "Подсветка LED (Бухта 5м)": "lighting",
        "Блок питания": "lighting",
        "Датчик": "lighting",
        "Лоток для столовых приборов пластиковый подрезной \n(ящик шириной до 900мм)": "accessories",
        "Гигиенический поддон (шириной до 900мм)": "accessories",
    }
    result = {key: 0.0 for key in set(wanted.values())}
    for row in rows:
        name = row[0] if row else None
        if name not in wanted:
            continue
        price = float(row[3] or 0)
        qty = float(row[4] or 0)
        result[wanted[name]] += price * qty
    return result


def main() -> int:
    parts = build_parts()
    nesting = nest_parts_guillotine(parts, grain_locked=False)
    budget = selected_budget()
    # Себестоимость листов: 7 листов EGGER и 3 ХДФ из сметы проекта.
    sheet_counts = Counter(layout.material for layout in nesting.layouts)
    material_cost = sheet_counts.get("ЛДСП", 0) * 6650 + sheet_counts.get("ХДФ", 0) * 1500
    edge_cost = 150 * 17.5 + 150 * 34
    facade_cost = 7 * 9000 + 6 * 13000
    hardware_cost = budget.get("hinges", 0) + budget.get("drawers", 0)
    accessories_cost = budget.get("accessories", 0)
    lighting_cost = budget.get("lighting", 0)
    cost = calculate_cost(
        material_cost=material_cost,
        edge_cost=edge_cost,
        facade_cost=facade_cost,
        hardware_cost=hardware_cost,
        lighting_cost=lighting_cost,
        accessories_cost=accessories_cost,
        fastener_cost=0,
        countertop_cost=0,
    )
    payload = {
        "project": "REAL-KITCHEN-02",
        "source_estimate": {"cash_rub": 446200, "noncash_rub": 491000, "budget_xlsx_cash": 941132, "budget_xlsx_noncash": 1063479.16},
        "parts": len(parts),
        "parts_qty": sum(p.quantity for p in parts),
        "nesting": {
            "sheets": nesting.sheets_count,
            "by_material": dict(sheet_counts),
            "sheet_area_m2": nesting.sheet_area_m2,
            "used_area_m2": nesting.used_area_m2,
            "waste_percent": nesting.waste_percent,
            "unplaced": nesting.unplaced,
        },
        "components": {
            "material_cost": material_cost,
            "edge_cost": edge_cost,
            "facade_cost": facade_cost,
            "hardware_cost": hardware_cost,
            "accessories_cost": accessories_cost,
            "lighting_cost": lighting_cost,
        },
        "cost": {
            "cost_price": cost.cost_price,
            "subtotal": cost.subtotal,
            "total_base_cash": cost.total_base_cash,
            "final_cash": cost.final_cash,
            "final_noncash": cost.final_noncash,
        },
        "difference": {
            "cash": round(cost.final_cash - 446200, 2),
            "cash_percent": round((cost.final_cash / 446200 - 1) * 100, 1),
        },
        "limitations": [
            "Edge 0.4/0.8 — 150/150 м из сметы, не из геометрии",
            "Фасады — 7 м² акрил III + 6 м² акрил IV из сметы",
            "Стоимость листов/фурнитуры — из выбранных строк сметы",
            "Деталировка PRO100 не содержит позиций модулей и кромки",
        ],
    }
    (ROOT / "economics.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("parts", "nesting", "cost", "difference")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
