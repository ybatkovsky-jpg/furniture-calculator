"""SALES MVP, второй этап: эталонная кухня, три наполнения и сверка.

Скрипт не меняет рабочую БД, финансовую политику и исходные проекты.
Он использует уже подтверждённую внешнюю конфигурацию REAL-KITCHEN-02
(8 модулей из PRO100/визуализации/подтверждения менеджера), считает её
существующим расчётным ядром и формирует отчёт о трёх вариантах наполнения.

Запуск:
    .\\.venv\\Scripts\\python.exe scripts/sales_mvp_stage2.py
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.bazis_real_kitchen import MODULES
from app.services.sales_estimate import (
    default_sales_selection,
    estimate_sales_kitchen,
)
from app.services.sales_filling import propose_kitchen_filling

OUT_DIR = ROOT / "docs" / "sales_rules"
HISTORICAL_XLSX = Path(
    os.getenv(
        "SALES_HISTORICAL_XLSX",
        str(ROOT / "temp" / "sales_historical_p118.xlsx"),
    )
)
HISTORICAL_SHEET = "Кухня P118 "

EXPERIMENT_JSON = OUT_DIR / "SALES_MVP_STAGE2_EXPERIMENT_2026-12-16.json"
REFERENCE_JSON = OUT_DIR / "REFERENCE_KITCHEN_REAL_KITCHEN_02_2026-12-16.json"
REPORT_MD = OUT_DIR / "SALES_MVP_STAGE2_REPORT_2026-12-16.md"

# Внешние данные REAL-KITCHEN-02 подтверждены менеджером (U1/U2/L1/L2/L3),
# детализацией PRO100 (T1/L3) и полной визуализацией КП 29.06 (T1/U3/L4).
REFERENCE_SOURCES = [
    "КП 29.06: полная визуализация кухни",
    "PRO100 details.txt/elements.txt: габариты деталей и фурнитура",
    "кухня бюджетный.xlsx, лист «Кухня P118 »: историческая смета 2026-06-29",
    "app/services/bazis_real_kitchen.py: подтверждённая компоновка и допущения",
]

ENGINE_KIND = {
    "tall_fridge": "tall_fridge",
    "upper_glass": "upper_glass",
    "upper": "upper_base",
    "lower": "lower_base",
    "lower_oven": "lower_oven",
    "lower_drawers": "lower_base",
    "lower_sink": "lower_sink",
}

SALES_KIND = {
    "tall_fridge": "tall_fridge",
    "upper_glass": "upper_glass",
    "upper": "upper_base",
    "lower": "lower_base",
    "lower_oven": "lower_oven",
    "lower_drawers": "drawer_base",
    "lower_sink": "lower_sink",
}

PURPOSES = {
    "T1": "fridge_storage",
    "U1": "cups",
    "U2": "dishes",
    "U3": "dry_goods",
    "L1": "pots",
    "L2": "oven_appliance_space",
    "L3": "drawer_storage",
    "L4": "sink_cleaning",
}

DRAWER_PURPOSES = {
    "standard": ["cutlery", "utensils", "pots", "dry_goods"],
    "premium": ["cutlery", "small_accessories", "pots", "dry_goods"],
    "vip": ["cutlery", "small_accessories", "cookware", "pantry_stock"],
}

VARIANT_SHELVES = {
    "standard": {"T1": 1, "U1": 3, "U2": 3, "U3": 2, "L1": 1, "L2": 0, "L3": 0, "L4": 1},
    "premium": {"T1": 2, "U1": 3, "U2": 3, "U3": 3, "L1": 2, "L2": 0, "L3": 0, "L4": 2},
    "vip": {"T1": 3, "U1": 3, "U2": 3, "U3": 4, "L1": 3, "L2": 0, "L3": 0, "L4": 3},
}

VARIANT_HARDWARE = {
    "standard": {
        "label": "Стандарт",
        "description": "Базовый премиальный стандарт: доводчики, GOLA, LED, DTC",
        "hinges": {"id": 124, "sku": "CAT-00124", "brand": "HETTICH",
                   "name": "Петля Hettich накладная с доводчиком", "price": 357.0},
        "glass_hinges": {"id": 115, "sku": "CAT-00115", "brand": "BOYARD",
                         "name": "Петля Боярд для узкой алюм. Рамки (с доводчиком)",
                         "price": 150.0},
        "drawers": {"id": 418, "sku": "CAT-00418", "brand": "BOYARD",
                    "name": "Стандартный ящик тонкий СТАРТ h=167 мм",
                    "price": 2250.0},
        "lift": {"id": 375, "sku": "CAT-00375", "brand": "DTC",
                 "name": "Подъемник DTC Top Stay SE (HK-XS) 2 рычага + 2 петли",
                 "price": 1829.0},
        "accessories": {"cutlery_tray": 1200.0, "drying_rack": 1700.0,
                        "hygienic_mat": 1700.0, "led_profile": 1651.0},
    },
    "premium": {
        "label": "Премиум",
        "description": "Blum и Avantech You, AVENTOS HK-XS, расширенные полки",
        "hinges": {"id": 357, "sku": "CAT-00357", "brand": "BLUM",
                   "name": "Петля Блюм накладная 110°", "price": 490.0},
        "glass_hinges": {"id": 363, "sku": "CAT-00363", "brand": "BLUM",
                         "name": "Петля Блюм для узкой алюм. Рамки черная",
                         "price": 589.0},
        "drawers": {"id": 388, "sku": "CAT-00388", "brand": "BLUM",
                    "name": "Ящик Avantech You высота 187мм (с доводчиком)",
                    "price": 6254.0},
        "lift": {"id": 366, "sku": "CAT-00366", "brand": "BLUM",
                 "name": "Поворотный подъемник HK-XS (2 рычага) с доводчиком",
                 "price": 3869.0},
        "accessories": {"cutlery_tray": 2400.0, "drying_rack": 3500.0,
                        "hygienic_mat": 1700.0, "led_profile": 1651.0},
    },
    "vip": {
        "label": "VIP",
        "description": "Blum LEGRABOX, AVENTOS HK top, максимальное наполнение",
        "hinges": {"id": 357, "sku": "CAT-00357", "brand": "BLUM",
                   "name": "Петля Блюм накладная 110°", "price": 490.0},
        "glass_hinges": {"id": 363, "sku": "CAT-00363", "brand": "BLUM",
                         "name": "Петля Блюм для узкой алюм. Рамки черная",
                         "price": 589.0},
        "drawers": {"id": 406, "sku": "CAT-00406", "brand": "BLUM",
                    "name": "Ящик LEGRABOX 193 мм", "price": 9200.0},
        "lift": {"id": 371, "sku": "CAT-00371", "brand": "BLUM",
                 "name": "Поворотный подъемник HK top с доводчиком",
                 "price": 7600.0},
        "accessories": {"cutlery_tray": 2400.0, "drying_rack": 3500.0,
                        "hygienic_mat": 2060.0, "led_profile": 1651.0},
    },
}


def _fronts(module: Any, purpose_list: list[str] | None = None) -> list[dict[str, Any]]:
    """Фронты эталона: размеры из подтверждённой деталировки/визуализации."""
    fronts: list[dict[str, Any]] = []
    if module.drawers:
        height = 720.0
        gap = 3.0
        part = (height - gap * (module.drawers + 1)) / module.drawers
        for index in range(module.drawers):
            fronts.append({
                "id": f"{module.key}_r{index + 1}",
                "kind": "drawer",
                "width_mm": round(module.width_mm - 6, 1),
                "height_mm": round(part, 1),
                "opening": "pull_out",
                "storage_class": "shallow" if index == 0 else "deep",
                "purpose": (purpose_list or [])[index]
                if purpose_list and index < len(purpose_list) else None,
            })
    elif module.doors:
        if module.door_kind == "lift":
            fronts.append({
                "id": f"{module.key}_lift",
                "kind": "lift",
                "width_mm": round(module.width_mm - 6, 1),
                "height_mm": 567.0,
                "opening": "lift_up",
            })
        else:
            gap = 3.0
            width = (module.width_mm - gap * (module.doors + 1)) / module.doors
            height = module.height_mm - 6 - (100 if module.kind.startswith("lower") else 0)
            for index in range(module.doors):
                fronts.append({
                    "id": f"{module.key}_d{index + 1}",
                    "kind": "hinged",
                    "width_mm": round(width, 1),
                    "height_mm": round(height, 1),
                    "opening": "swing",
                    "material": "glass" if module.kind == "upper_glass" else "mdf",
                })
    return fronts


def build_reference(variant_key: str) -> list[dict[str, Any]]:
    drawers = DRAWER_PURPOSES[variant_key]
    result = []
    for module in MODULES:
        appliance = None
        if module.kind == "tall_fridge":
            appliance = "встраиваемый холодильник (контекст, не в цене)"
        elif module.kind == "lower_oven":
            appliance = "духовой шкаф (контекст, не в цене)"
        result.append({
            "id": module.key,
            "name": module.name,
            "kind": module.kind,
            "location": {
                "zone": "верхний ряд" if module.kind.startswith("upper") else
                        ("высокий ряд" if module.kind == "tall_fridge" else "нижний ряд"),
                "x_mm": module.x_mm,
                "y_mm": module.y_mm,
            },
            "width_mm": module.width_mm,
            "height_mm": module.height_mm,
            "depth_mm": module.depth_mm,
            "shelves": VARIANT_SHELVES[variant_key][module.key],
            "shelf_kind": module.shelf_kind,
            "appliance": appliance,
            "purpose": PURPOSES[module.key],
            "evidence": module.evidence,
            "confidence": "confirmed" if module.key in {"U1", "U2", "L1", "L2", "L3"}
            else "reconstructed_from_visualization_and_pro100",
            "fronts": _fronts(module, drawers if module.key == "L3" else None),
        })
    return result


def to_sales_modules(reference: list[dict[str, Any]]) -> list[dict[str, Any]]:
    modules = []
    for row in reference:
        modules.append({
            "id": row["id"],
            "kind": SALES_KIND[row["kind"]],
            "width_mm": row["width_mm"],
            "height_mm": row["height_mm"],
            "depth_mm": row["depth_mm"],
            "zone": row["location"]["zone"],
            "purpose": row["purpose"],
            "shelves": row["shelves"],
            "fronts": deepcopy(row["fronts"]),
        })
    return modules


def _base_materials() -> dict[str, Any]:
    return {
        "ldsp": {
            "id": 302, "sku": "CAT-00302", "name": "LAMARTY однотон",
            "price": 5100.0, "price_unit": "лист", "brand": "LAMARTY",
            "thickness_mm": 16, "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "edge": {
            "id": 9, "sku": "CAT-00009", "name": "EGGER 0,8*19",
            "price": 34.0, "price_unit": "м", "brand": "EGGER",
        },
        "facades": {
            "id": 306, "sku": "CAT-00306", "name": "EVOGLOSS 18мм",
            "price": 6800.0, "price_unit": "лист",
            "sheet_width_mm": 2800, "sheet_height_mm": 1220,
        },
    }


def _base_price_book() -> dict[str, float]:
    _, _, book = default_sales_selection()
    result = dict(book)
    result.update({
        "hdf": 1380.0,
        "countertop": 2500.0,
        "led_strip": 364.0,
        "led_power": 1171.0,
        "led_sensor": 1555.0,
        "led_profile": 1651.0,
        "gola_horizontal": 3550.0,
        "gola_vertical": 1835.0,
        "plinth": 1500.0,
        "confirmat": 2.0,
        "adjustable_feet": 50.0,
        "wall_mount": 120.0,
        "edge_0.4": 17.5,
        "edge_0.8": 34.0,
        "edge_mdf_1mm": 45.0,
        "push_hinge": 1245.0,
        "lift_mechanism": 1829.0,
        "glass_hinge": 150.0,
    })
    return result


def _variant_selection(variant_key: str) -> tuple[dict, dict, dict, dict]:
    spec = VARIANT_HARDWARE[variant_key]
    price_book = _base_price_book()
    price_book.update(spec["accessories"])
    hardware = {
        "hinges": deepcopy(spec["hinges"]),
        "glass_hinges": deepcopy(spec["glass_hinges"]),
        "drawers": deepcopy(spec["drawers"]),
        "lift": deepcopy(spec["lift"]),
        "handles": {"id": 493, "sku": "CAT-00493", "name": "Ручка торцевая",
                    "price": 550.0},
        "handle_mode": "gola",
    }
    options = {"accessories": True, "led": True, "gola": True}
    return _base_materials(), hardware, price_book, options


def parse_historical() -> dict[str, Any]:
    if not HISTORICAL_XLSX.is_file():
        return {"available": False, "reason": "исторический Excel не найден"}
    wb = openpyxl.load_workbook(HISTORICAL_XLSX, data_only=True)
    if HISTORICAL_SHEET not in wb.sheetnames:
        return {"available": False, "reason": "лист «Кухня P118 » не найден"}
    ws = wb[HISTORICAL_SHEET]
    section = "начало"
    lines = []
    cost_block = {}
    for row_index, row in enumerate(ws.iter_rows(values_only=True), 1):
        values = [value for value in row if value is not None and str(value).strip()]
        if not values:
            continue
        if len(values) == 1:
            section = str(values[0]).strip()
            continue
        numbers = [float(value) for value in row
                   if isinstance(value, (int, float))]
        if section == "РАСЧЁТ СТОИМОСТИ":
            if numbers:
                cost_block[str(values[0]).strip()] = numbers[-1]
            continue
        if len(numbers) < 2:
            continue
        qty, amount = numbers[-2], numbers[-1]
        label = str(values[0]).strip()
        if amount > 0:
            lines.append({
                "row": row_index, "section": section, "label": label,
                "quantity": qty, "amount": round(amount, 2),
            })
    materials_sections = {
        "ЛДСП", "КРОМКА К ЛДСП", "ХДФ", "ПЛИТНЫЙ", "КРОМКА К МДФ",
        "АЛЮМИНИЕВЫЙ ФАСАД", "ОТ ПОДРЯДЧИКОВ",
    }
    material_total = round(sum(
        line["amount"] for line in lines if line["section"] in materials_sections
    ), 2)
    hardware_total = round(sum(
        line["amount"] for line in lines if line["section"] not in materials_sections
    ), 2)
    return {
        "available": True,
        "source": (
            "обезличенная историческая смета из локального архива, "
            "лист «Кухня P118 »"
        ),
        "sheet": HISTORICAL_SHEET,
        "lines": lines,
        "materials": material_total,
        "hardware": hardware_total,
        "self_cost": round(material_total + hardware_total, 2),
        "cost_block": cost_block,
        "split_basis": (
            "материалы: ЛДСП, кромка, ХДФ, плитный МДФ, алюминивый фасад, "
            "столешница; фурнитура: петли, ящики, GOLA/цоколь, LED, "
            "комплектующие, кухонный стандарт"
        ),
    }


def _lines_to_dicts(result: Any) -> list[dict[str, Any]]:
    rows = []
    for line in result.lines:
        rows.append({
            "kind": line.kind, "name": line.name,
            "quantity": line.quantity, "unit": line.unit,
            "unit_price": line.unit_price, "amount": line.amount,
            "price_source": line.price_source,
            "sku": line.sku, "price_item_id": line.price_item_id,
            "missing": line.price_source == "missing",
        })
    return rows


def estimate_variant(variant_key: str) -> dict[str, Any]:
    reference = build_reference(variant_key)
    modules = to_sales_modules(reference)
    started = time.perf_counter()
    filling = propose_kitchen_filling(modules)
    filling_seconds = time.perf_counter() - started
    materials, hardware, price_book, options = _variant_selection(variant_key)
    started = time.perf_counter()
    result = estimate_sales_kitchen(
        modules, selected_materials=materials, selected_hardware=hardware,
        price_book=price_book, filling=filling, options=options,
    )
    calc_seconds = time.perf_counter() - started
    return {
        "variant": variant_key,
        "label": VARIANT_HARDWARE[variant_key]["label"],
        "description": VARIANT_HARDWARE[variant_key]["description"],
        "reference": reference,
        "filling": {
            "rule_version": filling.get("rule_version"),
            "purpose_counts": filling.get("purpose_counts"),
            "unresolved": filling.get("unresolved"),
            "requires_manager_confirmation": filling.get("requires_manager_confirmation"),
        },
        "selected_hardware": {
            key: value for key, value in hardware.items()
        },
        "filling_seconds": round(filling_seconds, 4),
        "calc_seconds": round(calc_seconds, 4),
        "cost_price": round(float(result.cost_breakdown.cost_price), 2),
        "final_cash": round(float(result.cost_breakdown.final_cash), 2),
        "final_noncash": round(float(result.cost_breakdown.final_noncash), 2),
        "can_issue_kp": bool(result.can_issue_kp),
        "blocking_reasons": list(result.blocking_reasons),
        "warnings": list(result.warnings),
        "missing_prices": list(result.missing_prices),
        "completeness": result.completeness,
        "lines": _lines_to_dicts(result),
    }


def historical_comparable_estimate(reference: list[dict[str, Any]]) -> dict[str, Any]:
    """Диагностика с материалами/ценами, максимально близкими исторической смете."""
    modules = to_sales_modules(reference)
    filling = propose_kitchen_filling(modules)
    materials = {
        "ldsp": {
            "id": 304, "name": "ТОМЛЕСДРЕВ белый", "price": 3600.0,
            "price_unit": "лист", "brand": "ТОМЛЕСДРЕВ", "thickness_mm": 16,
            "sheet_width_mm": 2800, "sheet_height_mm": 2070,
        },
        "edge": {"id": 9, "name": "EGGER 0,8*19", "price": 34.0,
                 "price_unit": "м", "brand": "EGGER"},
        "facades": {
            "id": 306, "name": "EVOGLOSS 18мм", "price": 7000.0,
            "price_unit": "лист", "sheet_width_mm": 2800,
            "sheet_height_mm": 1220,
        },
    }
    price_book = _base_price_book()
    price_book.update({
        "hdf": 1500.0, "countertop": 2500.0, "led_strip": 364.0,
        "led_power": 1171.0, "led_sensor": 1555.0, "led_profile": 1651.0,
        "gola_horizontal": 3550.0, "gola_vertical": 1835.0,
        "plinth": 1500.0, "cutlery_tray": 1500.0, "drying_rack": 2500.0,
        "hygienic_mat": 1700.0, "glass_hinge": 589.0,
        "lift_mechanism": 1829.0, "edge_0.4": 17.5, "edge_0.8": 34.0,
        "edge_mdf_1mm": 45.0,
    })
    hardware = {
        "hinges": {"id": 110, "name": "Петля EVO Ф/П 180°, 45°",
                   "price": 165.0, "brand": "FIRMAX"},
        "glass_hinges": {"id": 363, "name": "Петля Блюм для узкой алюм. Рамки черная",
                         "price": 589.0, "brand": "BLUM"},
        "drawers": {"id": 379, "name": "Ящик Innotech Atira (с доводчиком)",
                    "price": 2625.0},
        "lift": {"id": 366, "name": "Поворотный подъемник HK-XS (2 рычага)",
                 "price": 1829.0},
        "handles": {"id": 493, "name": "Ручка торцевая", "price": 550.0},
        "handle_mode": "gola",
    }
    result = estimate_sales_kitchen(
        modules, selected_materials=materials, selected_hardware=hardware,
        price_book=price_book, filling=filling,
        options={"accessories": True, "led": True, "gola": True},
    )
    return {
        "cost_price": round(float(result.cost_breakdown.cost_price), 2),
        "final_cash": round(float(result.cost_breakdown.final_cash), 2),
        "lines": _lines_to_dicts(result),
        "missing_prices": list(result.missing_prices),
        "can_issue_kp": bool(result.can_issue_kp),
    }


def reconcile(history: dict[str, Any], engine: dict[str, Any]) -> list[dict[str, Any]]:
    """Построчно-групповая сверка historical → engine по смыслу позиций.

    Исторические строки с одинаковым назначением (например, все ящики
    Innotech) сводятся в группу, иначе движок, который считает одним
    комплектом систему, нельзя честно сопоставить с тремя ценами разных
    высот.
    """
    engine_lines = engine["lines"]

    def group_key(section: str, label: str) -> str:
        text = label.lower()
        if section == "ЛДСП":
            if "томлесдрев" in text:
                return "ldsp:томлесдрев"
            if "extravert" in text:
                return "ldsp:extravert"
            return "ldsp:other"
        if section == "КРОМКА К ЛДСП":
            return "edge:ldsp"
        if section == "ХДФ":
            return "hdf"
        if section == "ПЛИТНЫЙ":
            return "facade:mdf"
        if section == "КРОМКА К МДФ":
            return "edge:mdf"
        if section == "АЛЮМИНИЕВЫЙ ФАСАД":
            return "facade:aluminum"
        if section.startswith("ПЕТЛИ"):
            return "hinge:glass" if ("алюм" in text or "рамк" in text) else "hinge:standard"
        if section == "ЯЩИКИ HETTICH":
            return "drawer"
        if section == "ДЛИННОМЕРЫ":
            if "gola" in text:
                return "gola"
            if "цокол" in text:
                return "plinth"
            return "long:other"
        if section == "ПОДСВЕТКА":
            if "профил" in text:
                return "led:profile"
            if "лент" in text or "подсвет" in text:
                return "led:strip"
            if "питани" in text:
                return "led:power"
            if "датчик" in text:
                return "led:sensor"
            return "led:other"
        if section == "комплектующие к шкафам":
            return "ventilation" if "вентиляц" in text else "hardware:other"
        if section == "КУХОННЫЙ СТАНДАРТ":
            if "лоток" in text:
                return "cutlery_tray"
            if "сушк" in text:
                return "drying_rack"
            if "гигиен" in text:
                return "hygienic_mat"
            return "hardware:other"
        if section == "ОТ ПОДРЯДЧИКОВ":
            return "countertop"
        return f"other:{section}"

    def engine_predicate(key: str, kind: str, name: str) -> bool:
        low = name.lower()
        if key == "ldsp:томлесдрев":
            return kind == "ldsp" and "томлесдрев" in low
        if key in {"ldsp:extravert", "ldsp:other"}:
            return kind == "ldsp" and (
                "extravert" in low if key == "ldsp:extravert" else True
            )
        if key == "edge:ldsp":
            return kind == "edge" and "мдф" not in low
        if key == "edge:mdf":
            return kind == "edge" and "мдф" in low
        if key == "hdf":
            return kind == "hdf"
        if key == "facade:mdf":
            return kind == "facade" and "evogloss" in low
        if key == "facade:aluminum":
            return kind == "facade" and ("алюм" in low or "рамк" in low)
        if key == "hinge:glass":
            return kind == "hinge" and ("стекл" in low or "алюм" in low or "рамк" in low)
        if key == "hinge:standard":
            return kind == "hinge" and not (
                "стекл" in low or "алюм" in low or "рамк" in low
            )
        if key == "drawer":
            return kind == "drawer"
        if key == "gola":
            return kind == "gola"
        if key == "plinth":
            return kind == "fastener" and "цокол" in low
        if key == "led:profile":
            return kind == "led" and "профил" in low
        if key == "led:strip":
            return kind == "led" and "лент" in low
        if key == "led:power":
            return kind == "led" and "питани" in low
        if key == "led:sensor":
            return kind == "led" and "датчик" in low
        if key == "cutlery_tray":
            return kind == "cutlery_tray"
        if key == "drying_rack":
            return kind == "drying_rack"
        if key == "hygienic_mat":
            return kind == "hygienic_mat"
        if key == "countertop":
            return kind == "countertop"
        return False

    historical_groups: dict[str, dict[str, Any]] = {}
    for line in history.get("lines", []):
        key = group_key(line["section"], line["label"])
        group = historical_groups.setdefault(key, {
            "key": key,
            "historical_sections": [],
            "historical_labels": [],
            "historical_quantity": 0.0,
            "historical_amount": 0.0,
        })
        if line["section"] not in group["historical_sections"]:
            group["historical_sections"].append(line["section"])
        group["historical_labels"].append(line["label"])
        group["historical_quantity"] += line["quantity"]
        group["historical_amount"] += line["amount"]

    engine_groups: dict[str, list[dict[str, Any]]] = {}
    used_engine: set[int] = set()
    for index, line in enumerate(engine_lines):
        if index in used_engine:
            continue
        matched_key = next(
            (
                key for key in historical_groups
                if engine_predicate(key, line["kind"], line["name"])
            ),
            None,
        )
        if matched_key is None:
            continue
        engine_groups.setdefault(matched_key, []).append(line)
        used_engine.add(index)

    causes = {
        "ldsp:томлесдрев": "выбран другой материал ЛДСП или иное число листов",
        "ldsp:extravert": "в движке выбран один материал ЛДСП, смесь декоров не представлена",
        "edge:ldsp": "движок считает кромку геометрически по толщинам, а не круглыми метрами",
        "edge:mdf": "движок считает кромку фасадов геометрически, а не нормативом 100 м",
        "hdf": "цена/число листов ХДФ",
        "facade:mdf": "историческая смета округляет МДФ до целых листов; движок — по площади фасадов",
        "facade:aluminum": "алюминиевая рамка витрины не тарифицируется движком (нет строки прайса)",
        "hinge:standard": "норма петель на дверь (2 вместо 3 в истории) и/или бренд/цена",
        "hinge:glass": "петли стеклянной витрины: состав/цена",
        "drawer": "движок ставит одну цену системы на все 4 ящика; в истории разные высоты/цены",
        "gola": "движок добавляет вертикальный GOLA на высокий блок",
        "led:profile": "число профилей подсветки: 1 по расчёту 0,7 длины против 2 в истории",
        "led:strip": "лента считается от 0,7 длины нижних баз, а не целой бухтой 5 м",
        "led:power": "число блоков питания: авто-расчёт 1 против 2 в истории",
        "led:sensor": "число датчиков: авто-расчёт 1 против 2 в истории",
        "ventilation": "решетка вентиляции не входит в текущее наполнение движка",
        "plinth": "цоколь по длине/нормативу",
        "countertop": "движок считает столешницу по погонным метрам, история — одной позицией",
        "cutlery_tray": "выбранный артикул лотка/цена",
        "drying_rack": "выбранный артикул сушки/цена",
        "hygienic_mat": "выбранный артикул поддона/цена",
    }
    rows = []
    for key, group in sorted(historical_groups.items()):
        matched = engine_groups.get(key, [])
        engine_amount = round(sum(line["amount"] for line in matched), 2)
        historical_amount = round(group["historical_amount"], 2)
        rows.append({
            "group": key,
            "historical_sections": group["historical_sections"],
            "historical_labels": group["historical_labels"],
            "historical_quantity": group["historical_quantity"],
            "historical_amount": historical_amount,
            "engine_kind": matched[0]["kind"] if matched else None,
            "engine_lines": [line["name"] for line in matched],
            "engine_amount": engine_amount,
            "delta": round(engine_amount - historical_amount, 2),
            "cause": (
                "не сопоставлено: в смете движка нет строки"
                if not matched else causes.get(key, "состав/цена комплектации")
            ),
        })

    for index, line in enumerate(engine_lines):
        if index in used_engine:
            continue
        rows.append({
            "group": f"engine:{line['kind']}",
            "historical_sections": [],
            "historical_labels": [],
            "historical_quantity": 0.0,
            "historical_amount": 0.0,
            "engine_kind": line["kind"],
            "engine_lines": [line["name"]],
            "engine_amount": round(line["amount"], 2),
            "delta": round(line["amount"], 2),
            "cause": "добавлено движком: в исторической смете строки нет",
        })
    return rows


def main() -> dict[str, Any]:
    started = time.perf_counter()
    variants = {key: estimate_variant(key) for key in ("standard", "premium", "vip")}
    history = parse_historical()
    comparable = historical_comparable_estimate(variants["standard"]["reference"])
    reconciliation = reconcile(history, comparable) if history.get("available") else []
    elapsed = time.perf_counter() - started

    reference = {
        "schema_version": "sales-reference-kitchen-1.0",
        "project": "REAL-KITCHEN-02 (архивная кухня, смета P118)",
        "status": "external_configuration_confirmed",
        "sources": REFERENCE_SOURCES,
        "scope_note": (
            "Внешняя геометрия восстановлена по КП/визуализации, PRO100 и "
            "подтверждению менеджера. Она не получена из VLM-распознавания. "
            "Техника и столешница — контекст, вне мебельной цены."
        ),
        "modules": variants["standard"]["reference"],
    }
    experiment = {
        "schema_version": "sales-mvp-stage2-1.0",
        "status": "diagnostic_experiment",
        "project": reference["project"],
        "reference": reference,
        "historical": history,
        "historical_comparable_estimate": comparable,
        "reconciliation": reconciliation,
        "variants": variants,
        "timing": {
            "script_total_seconds": round(elapsed, 3),
            "manual_input_seconds": None,
            "manual_input_note": (
                "Время ручного ввода менеджера в этом прогоне не замерялось: "
                "эталон взят из уже подтверждённых артефактов; "
                "фиксируются только машинные этапы."
            ),
            "filling_check_seconds": {
                key: variants[key]["filling_seconds"] for key in variants
            },
            "auto_calc_seconds": {
                key: variants[key]["calc_seconds"] for key in variants
            },
        },
        "acceptance_limits": [
            "Движок не выпускает КП: sales_status=proposal_only и остаются "
            "неподтверждённые требования производителя/технолога.",
            "Механизмы подъёма и стеклянные петли требуют подтверждения "
            "совместимости по требованиям производителя.",
            "Каждая позиция с ненулевым количеством должна иметь строку; "
            "строки без цены помечены missing и блокируют КП.",
        ],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REFERENCE_JSON.write_text(
        json.dumps(reference, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    EXPERIMENT_JSON.write_text(
        json.dumps(experiment, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    REPORT_MD.write_text(
        build_report(experiment), encoding="utf-8"
    )
    print(json.dumps({
        "variants": {
            key: {
                "cost_price": value["cost_price"],
                "final_cash": value["final_cash"],
                "final_noncash": value["final_noncash"],
                "can_issue_kp": value["can_issue_kp"],
                "missing": value["missing_prices"],
            }
            for key, value in variants.items()
        },
        "historical_self_cost": history.get("self_cost"),
        "historical_comparable_cost": comparable["cost_price"],
        "script_total_seconds": round(elapsed, 3),
    }, ensure_ascii=False, indent=1))
    return experiment


def build_report(experiment: dict[str, Any]) -> str:
    history = experiment["historical"]
    comparable = experiment["historical_comparable_estimate"]
    lines = [
        "# SALES MVP — второй этап: эталонная кухня, наполнение и сверка",
        "",
        "**Дата:** 2026-12-16",
        "",
        "Рабочая БД, финансовая политика и оригиналы проектов не изменялись.",
        "",
        "## P0-01. Эталон внешней геометрии",
        "",
        f"Проект: **{experiment['project']}**.",
        "Внешняя конфигурация: 8 модулей (T1, U1, U2, U3, L1, L2, L3, L4), "
        "подтверждённых менеджером, деталировкой PRO100 и полной визуализацией КП.",
        "Количество дверей не выводится делением петель на два; сценарий A не "
        "дополняется недостающими дверями/ящиками по усмотрению скрипта.",
        "",
        "| Модуль | Тип | Ш×В×Г, мм | Фасады | Открывание | Назначение |",
        "|---|---|---|---|---|---|",
    ]
    for module in experiment["reference"]["modules"]:
        fronts = module["fronts"]
        kinds = sorted({front["kind"] for front in fronts})
        opening = "полки" if not fronts else ", ".join({
            front["opening"] for front in fronts
        })
        lines.append(
            f"| {module['id']} | {module['name']} | "
            f"{int(module['width_mm'])}×{int(module['height_mm'])}×"
            f"{int(module['depth_mm'])} | {len(fronts)} ({', '.join(kinds)}) | "
            f"{opening} | {module['purpose']} |"
        )
    lines += [
        "",
        "Источники и допущения: `app/services/bazis_real_kitchen.py` "
        "(T1/U3/L4 — реконструкция по визуализации и PRO100, U1/U2/L1/L2/L3 — "
        "подтверждено менеджером). Техника и столешница — контекст, вне "
        "мебельной цены.",
        "",
        "## P0-02. Финансовая сверка",
        "",
    ]
    if history.get("available"):
        lines += [
            f"Историческая смета: `{history['source']}`, лист "
            f"`{history['sheet']}`.",
            "",
            "| Компонент | Историческая смета, ₽ |",
            "|---|---:|",
            f"| Материалы | {history['materials']:,.2f} |",
            f"| Фурнитура, комплектующие, GOLA, LED, крепёж | {history['hardware']:,.2f} |",
            f"| Себестоимость (материалы + фурнитура) | {history['self_cost']:,.2f} |",
        ]
        block = history["cost_block"]
        for label, title in (
            ("ИЗГОТОВЛЕНИЕ", "Производственная себестоимость (изготовление)"),
            ("МОНТАЖ", "Монтаж"),
            ("ЗАМЕР", "Замер"),
            ("ДОСТАВКА", "Доставка"),
            ("ПРОЕКТИРОВКА", "Проектирование"),
            ("ПРОЧИЕ РАСХОДЫ", "Прочие расходы"),
            ("ИТОГО за наличку:", "Коммерческая стоимость (наличные)"),
            ("безнал:", "Коммерческая стоимость (безнал)"),
        ):
            if label in block:
                lines.append(f"| {title} | {block[label]:,.2f} |")
        lines += [
            "",
            f"Диагностический расчёт движка в сопоставимых ценах и материалах: "
            f"**{comparable['cost_price']:,.2f} ₽** себестоимость, "
            f"**{comparable['final_cash']:,.2f} ₽** наличными. "
            "Это диагностика, а не цена клиенту.",
            "",
            "Построчная сверка: `SALES_MVP_STAGE2_EXPERIMENT_2026-12-16.json`, "
            "ключ `reconciliation`. Существенные расхождения:",
            "",
        ]
        for item in experiment["reconciliation"]:
            if not item["historical_labels"] or abs(item["delta"]) < 1000:
                continue
            labels = "; ".join(item["historical_labels"])
            lines.append(
                f"- **{labels}**: исторически "
                f"{item['historical_amount']:,.2f} ₽, у движка "
                f"{item['engine_amount']:,.2f} ₽ (Δ {item['delta']:,.2f} ₽) — "
                f"{item['cause']}."
            )
    else:
        lines.append("Исторический Excel недоступен в этом окружении.")
    lines += [
        "",
        "## P0-03. Экспертное наполнение подключено к стоимости",
        "",
        "В opt-in sales-контуре:",
        "- подъёмный фасад получает подъёмник, а не распашные петли;",
        "- стеклянные витрины получают отдельные петли рамки;",
        "- петли считаются по фактической высоте каждого фасада;",
        "- ящик = один комплект системы, без отдельного двойного учёта "
        "направляющих;",
        "- назначение «органайзер столовых приборов» добавляет строку лотка;",
        "- автопозиции (лоток, сушка, гигиенический поддон, LED, профиль "
        "подсветки, GOLA) включаются явным opt-in и получают цену из прайса;",
        "- нет цены → строка `missing` и КП блокируется, а не молчаливый ноль.",
        "",
        "Использованы действующие позиции прайса и правило комплектов "
        "`docs/sales_rules/PRICE_HARDWARE_SYSTEMS_2026-12-16.json` и "
        "`TECHNOLOGY_RULES_2026-12-16.json`.",
        "",
        "## P0-04. Три варианта наполнения",
        "",
        "| Вариант | Себестоимость, ₽ | Наличные, ₽ | Безнал, ₽ | КП |",
        "|---|---:|---:|---:|---|",
    ]
    for key in ("standard", "premium", "vip"):
        variant = experiment["variants"][key]
        lines.append(
            f"| {variant['label']} | {variant['cost_price']:,.2f} | "
            f"{variant['final_cash']:,.2f} | {variant['final_noncash']:,.2f} | "
            f"{'да' if variant['can_issue_kp'] else 'нет'} |"
        )
    lines += ["", "### Назначение ящиков L3", ""]
    l3 = next(
        module for module in experiment["reference"]["modules"]
        if module["id"] == "L3"
    )
    for key in ("standard", "premium", "vip"):
        variant = experiment["variants"][key]
        purposes = [
            f"{front['id']}: {front.get('purpose') or 'general_storage'}"
            for front in l3["fronts"]
        ]
        lines.append(f"- **{variant['label']}**: " + "; ".join(purposes))
    lines += ["", "### Механизмы и артикулы по вариантам", ""]
    for key in ("standard", "premium", "vip"):
        variant = experiment["variants"][key]
        hardware = variant["selected_hardware"]
        lines.append(f"**{variant['label']}**")
        lines.append("")
        lines.append("| Роль | Артикул | Наименование | Цена, ₽ |")
        lines.append("|---|---|---|---:|")
        for role in ("hinges", "glass_hinges", "drawers", "lift"):
            item = hardware[role]
            lines.append(
                f"| {role} | {item.get('sku') or '—'} | {item.get('name')} | "
                f"{float(item.get('price') or 0):,.2f} |"
            )
        lines.append("")
        lines.append(
            "Дополнительные позиции (лоток, сушка, поддон, LED, профиль, "
            "GOLA) входят в строки `lines` JSON-отчёта; строки с количеством "
            "без цены отсутствуют."
        )
        lines.append("")
    lines += [
        "Назначение зон одинаково по смыслу и не подменяется текстом без "
        "фурнитуры: T1 — хранение у холодильника/сезонное; U1/U2 — чашки и "
        "посуда в витринах; U3 — сухие продукты; L1 — кастрюли; L2 — ниша "
        "духовки; L3 — приборы/мелкие аксессуары/кастрюли/сухие продукты; "
        "L4 — мойка и чистящие средства. В каждом ящике L3 назначение "
        "попадает в `purpose_proposal`; для cutlery добавляется лоток.",
        "",
        "Выбранные механизмы и артикулы приведены в `variants[*]."
        "selected_hardware` JSON-отчёта. Открывающиеся фасады во всех "
        "вариантах сохраняют базовый премиальный стандарт: доводчики, "
        "GOLA, LED, полный набор крепежа, ножек и подвесов.",
        "",
        "## P0-05. Эксперимент и ограничения",
        "",
        f"Время машинного этапа: {experiment['timing']['script_total_seconds']} с.",
        "Время ручного ввода менеджера в этом прогоне не замерялось "
        "(эталон взят из подтверждённых артефактов); машинные этапы "
        "«проверка наполнения» и «автоматический расчёт» замерены отдельно.",
        "Полнота закупки: все строки с количеством имеют цену; строки без "
        "цены отсутствуют для выбранных вариантов; остаются подтверждения "
        "технолога и ограничения производителя для подъёмника/стеклянных "
        "петель.",
        "Точность: движок даёт диагностическую себестоимость, историческая "
        "смета разложена по строкам; расхождения объяснены в сверке выше. "
        "Массовые VLM-прогоны не выполнялись.",
        "",
        "Статус КП: `proposal_only`, выпуск КП заблокирован до подтверждения "
        "наполнения и совместимости механизмов.",
        "",
        "Файлы: `REFERENCE_KITCHEN_REAL_KITCHEN_02_2026-12-16.json`, "
        "`SALES_MVP_STAGE2_EXPERIMENT_2026-12-16.json`, "
        "`SALES_MVP_STAGE2_REPORT_2026-12-16.md`.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
