"""SALES MVP, этап 4: независимый расчёт и универсальность.

Сценарий A этапа 3 больше не используется как доказательство точности:
он остаётся только проверкой импорта исторических строк и финансовой
арифметики. Здесь строится независимый расчёт из подтверждённых внешних
деталей, исторической комплектации и исторических цен за единицу.

Также проверяются три других заказа (кухня, гардеробная, шкаф) и
минимальный ручной ввод.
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import sales_mvp_stage2 as s2  # noqa: E402

from app.domain.parts import Part  # noqa: E402
from app.domain.nesting import nest_parts_guillotine  # noqa: E402
from app.services.calc_engine import _dict_to_recognized_module  # noqa: E402
from app.services.cost_calc import DiscountInfo, calculate_cost  # noqa: E402
from app.services.pricing_policy import coerce_policy  # noqa: E402
from app.services.quantity_calc import calculate_quantities  # noqa: E402
from app.services.sales_drawer_selection import (  # noqa: E402
    apply_drawer_selections,
    select_drawer_systems,
)
from app.services.sales_estimate import (  # noqa: E402
    default_sales_selection,
    estimate_sales_kitchen,
    to_engine_modules,
)
from app.services.sales_filling import propose_kitchen_filling  # noqa: E402

OUT_DIR = ROOT / "docs" / "sales_rules"
REFERENCE_JSON = OUT_DIR / "REFERENCE_KITCHEN_REAL_KITCHEN_02_2026-12-16.json"
STAGE3_JSON = OUT_DIR / "SALES_MVP_STAGE3_EXPERIMENT_2026-12-16.json"
DETAILS_JSON = ROOT / "docs" / "bazis" / "real_kitchen_02" / "pro100_details_168.json"
GOLDEN_KP = ROOT / "tests" / "fixtures" / "kp_volunteer_golden.json"
EXPERIMENT_JSON = OUT_DIR / "SALES_MVP_STAGE4_EXPERIMENT_2026-12-16.json"
REPORT_MD = OUT_DIR / "SALES_MVP_STAGE4_REPORT_2026-12-16.md"

SALES_KIND = {
    "tall_fridge": "tall_fridge",
    "upper_glass": "upper_glass",
    "upper": "upper_base",
    "lower": "lower_base",
    "lower_oven": "lower_oven",
    "lower_drawers": "drawer_base",
    "lower_sink": "lower_sink",
}
ZONE_BY_KIND = {
    "lower_sink": "sink",
    "lower_oven": "cooking",
    "upper": "storage",
    "upper_glass": "storage",
    "tall_fridge": "storage",
}
ROW_DIMENSION_MM = (2800, 2070)
FACADE_SHEET_MM = (2800, 1220)
ALUMINUM_KIT = {
    "kind": "facade",
    "name": (
        "Алюминиевый фасад витрины (комплект: 2 стеклянные двери, "
        "6 стеклянных полок, алюминиевые рамки)"
    ),
    "quantity": 1,
    "unit": "компл",
    "unit_price": 20000.0,
    "sku": "ARCH-ALUM-SHOWCASE",
    "price_source": "archive",
    "field": "aluminum_facade_kit",
    "note": (
        "Архивная строка P118; применяется только к подтверждённой "
        "витрине REAL-KITCHEN-02, не к произвольным стеклянным фасадам"
    ),
}


def _reference_modules() -> list[dict[str, Any]]:
    reference = json.loads(REFERENCE_JSON.read_text(encoding="utf-8"))
    modules = []
    for module in reference["modules"]:
        fronts = []
        drawer_index = 0
        for front in module["fronts"]:
            item = {
                "id": front["id"], "kind": front["kind"],
                "width_mm": front["width_mm"], "height_mm": front["height_mm"],
            }
            if front.get("material"):
                item["material"] = front["material"]
            if front.get("purpose"):
                item["purpose"] = front["purpose"]
            if front["kind"] == "drawer":
                item["storage_class"] = "shallow" if drawer_index == 0 else "deep"
                drawer_index += 1
            fronts.append(item)
        kind = module["kind"]
        modules.append({
            "id": module["id"], "kind": SALES_KIND[kind],
            "width_mm": module["width_mm"], "height_mm": module["height_mm"],
            "depth_mm": module["depth_mm"], "zone": ZONE_BY_KIND.get(kind, "prep"),
            "shelves": module["shelves"], "shelf_kind": module.get("shelf_kind"),
            "filling_proposal": {
                "shelves": module["shelves"],
                "purpose": module.get("purpose"),
            },
            "fronts": fronts,
        })
    return modules


def _historical_unit_prices(history: dict[str, Any]) -> dict[str, float]:
    """Берём только цену за единицу из строк P118, не итоги и не количества."""
    lines = history.get("lines") or []

    def price(label: str, section: str | None = None, *, per: float = 1.0) -> float:
        for line in lines:
            if label.lower() not in str(line["label"]).lower():
                continue
            if section is not None and line["section"] != section:
                continue
            quantity = float(line["quantity"] or 0)
            if quantity <= 0:
                continue
            return round(float(line["amount"]) / quantity / per, 4)
        raise KeyError(f"нет цены в архиве: {label}")

    return {
        "tomlesdrev": price("ТОМЛЕСДРЕВ", "ЛДСП"),
        "extravert": price("EXTRAVERT", "ЛДСП"),
        "evogloss": price("EVOGLOSS", "ПЛИТНЫЙ"),
        "hdf": price("ХДФ", "ХДФ"),
        "edge_tom": price("EGGER 0,8", "КРОМКА К ЛДСП"),
        "edge_extra": price("EXTRAVERT 0,8", "КРОМКА К ЛДСП"),
        "edge_facade": price("EVO 1*22", "КРОМКА К МДФ"),
        "hinge": price("Петля EVO", "ПЕТЛИ BOYARD"),
        "hinge_glass": price("Петля Блюм для узкой", "ПЕТЛИ BLUM"),
        "aluminum": price("АЛЮМИНИЕВЫЙ ФАСАД", "АЛЮМИНИЕВЫЙ ФАСАД"),
        "gola": price("GOLA профиль горизонтальный", "ДЛИННОМЕРЫ"),
        "plinth": price("Цоколь", "ДЛИННОМЕРЫ"),
        "led_profile": price("Профиль для подсветки", "ПОДСВЕТКА"),
        "led_strip_coil": price("Подсветка LED", "ПОДСВЕТКА"),
        "led_power": price("Блок питания", "ПОДСВЕТКА"),
        "led_sensor": price("Датчик", "ПОДСВЕТКА"),
        "ventilation": price("решетка вентиляции", "комплектующие к шкафам"),
        "cutlery": price("Лоток", "КУХОННЫЙ СТАНДАРТ"),
        "drying": price("Сушка", "КУХОННЫЙ СТАНДАРТ"),
        "hygienic": price("Гигиенический", "КУХОННЫЙ СТАНДАРТ"),
        "countertop": price("Столешница", "ОТ ПОДРЯДЧИКОВ"),
        "drawer_internal": price("Ящик внутренний", "ЯЩИКИ HETTICH"),
        "drawer_low": price("Ящик стандартный", "ЯЩИКИ HETTICH"),
        "drawer_mid": price("Ящик с 1м", "ЯЩИКИ HETTICH"),
    }


def _assign_details() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    data = json.loads(DETAILS_JSON.read_text(encoding="utf-8"))
    assigned = []
    excluded = []
    covered_drawers = []
    for row in data["rows"]:
        thickness = float(row.get("thickness_mm") or 0)
        name = str(row.get("name") or "").strip()
        if name.startswith("Tandem"):
            # Готовые короба ящиков не режутся из листов ЛДСП.
            covered_drawers.append({
                "row_id": row["row_id"], "name": name,
                "width_mm": row["width_mm"], "height_mm": row["height_mm"],
                "quantity": row["quantity"],
                "covered_by": "drawer_systems",
            })
            continue
        if thickness == 16:
            if name == "Полка":
                material, reason = "extravert", (
                    "полка Kronospan 5500 — видимый текстильный декор Extravert"
                )
            else:
                material, reason = "tomlesdrev", (
                    "корпусная деталь 16 мм — ТОМЛЕСДРЕВ (историческая комплектация)"
                )
        elif thickness == 19:
            material, reason = "evogloss", "фасадная/видимая деталь 19 мм — EVOGLOSS"
        elif thickness == 3:
            material, reason = "hdf", "задняя стенка/ДВП 3 мм — ХДФ"
        else:
            excluded.append({
                "row_id": row["row_id"], "name": name,
                "thickness_mm": thickness, "quantity": row["quantity"],
                "reason": "тонкая/профильная/технологическая деталь вне основного раскроя",
            })
            continue
        assigned.append({
            "row_id": row["row_id"], "name": name, "material": material,
            "reason": reason, "width_mm": row["width_mm"],
            "height_mm": row["height_mm"], "quantity": row["quantity"],
        })
    return assigned, excluded, covered_drawers


def _nest_detailed(assigned: list[dict[str, Any]]) -> dict[str, Any]:
    specs = {
        "tomlesdrev": ("ТОМЛЕСДРЕВ белый", ROW_DIMENSION_MM, False, 16),
        "extravert": ("EXTRAVERT текстуры", ROW_DIMENSION_MM, True, 16),
        "evogloss": ("EVOGLOSS 18мм", FACADE_SHEET_MM, False, 19),
        "hdf": ("ХДФ 3 мм", ROW_DIMENSION_MM, False, 3),
    }
    result = {}
    for material, (title, sheet, grain_locked, thickness) in specs.items():
        rows = [r for r in assigned if r["material"] == material]
        parts = [
            Part(
                id=f"{material}-{r['row_id']}", module_id="RK2",
                name=r["name"] or r["row_id"], material=material,
                width_mm=int(r["width_mm"]), height_mm=int(r["height_mm"]),
                thickness_mm=thickness, quantity=int(r["quantity"]),
            )
            for r in rows
        ]
        nesting = nest_parts_guillotine(
            parts, sheet_sizes={material: sheet}, grain_locked=grain_locked,
        )
        result[material] = {
            "title": title, "sheet_mm": list(sheet), "grain_locked": grain_locked,
            "parts": len(parts),
            "parts_units": int(sum(p.quantity for p in parts)),
            "area_m2": round(sum(
                p.width_mm * p.height_mm * p.quantity for p in parts
            ) / 1e6, 3),
            "sheets": len(nesting.layouts),
            "used_area_m2": round(float(nesting.used_area_m2), 3),
            "unplaced": [
                {
                    "name": p.get("part"), "width_mm": p.get("width_mm"),
                    "height_mm": p.get("height_mm"),
                    "quantity": p.get("quantity", 1),
                }
                for p in nesting.unplaced
            ],
        }
    return result


def _lines_from_independent_a(
    history: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    prices = _historical_unit_prices(history)
    assigned, excluded, covered_drawers = _assign_details()
    nesting = _nest_detailed(assigned)
    lines: list[dict[str, Any]] = []

    def add(kind: str, name: str, quantity: float, unit: str,
            unit_price: float, sku: str = "", note: str = "") -> None:
        if quantity <= 0:
            return
        lines.append({
            "kind": kind, "name": name, "quantity": round(quantity, 3),
            "unit": unit, "unit_price": round(unit_price, 4),
            "amount": round(quantity * unit_price, 2),
            "sku": sku, "price_source": "archive_unit_price", "note": note,
        })

    material_titles = {k: v["title"] for k, v in nesting.items()}
    add("ldsp", f"ЛДСП {material_titles['tomlesdrev']}",
        nesting["tomlesdrev"]["sheets"], "лист", prices["tomlesdrev"],
        note="автоматический раскрой 16 мм, без исторического числа листов")
    add("ldsp", f"ЛДСП {material_titles['extravert']}",
        nesting["extravert"]["sheets"], "лист", prices["extravert"],
        note="полки — видимый декор; автоматический раскрой")
    add("facade", f"Фасады {material_titles['evogloss']}",
        nesting["evogloss"]["sheets"], "лист", prices["evogloss"],
        note="автоматический раскрой 19-мм деталей")
    add("hdf", "ХДФ (задние стенки)", nesting["hdf"]["sheets"], "лист",
        prices["hdf"], note="автоматический раскрой 3-мм деталей")

    # Кромка: геометрический метраж по деталям, без искусственного запаса.
    body_rows = [r for r in assigned if r["material"] in {"tomlesdrev", "extravert"}]
    tom_m = sum(
        (float(r["width_mm"]) + float(r["height_mm"])) * r["quantity"] / 1000
        for r in body_rows if r["material"] == "tomlesdrev"
    )
    extra_m = sum(
        (float(r["width_mm"]) + float(r["height_mm"])) * r["quantity"] / 1000
        for r in body_rows if r["material"] == "extravert"
    )
    facade_m = sum(
        2 * (float(r["width_mm"]) + float(r["height_mm"])) * r["quantity"] / 1000
        for r in assigned if r["material"] == "evogloss"
    )
    add("edge", "Кромка ТОМЛЕСДРЕВ 0,8 мм (2 торца)", tom_m, "м",
        prices["edge_tom"], note="геометрия: ширина + высота каждой детали")
    add("edge", "Кромка EXTRAVERT 0,8 мм (2 торца)", extra_m, "м",
        prices["edge_extra"], note="геометрия: ширина + высота каждой детали")
    add("edge", "Кромка EVO 1 мм (периметр фасада)", facade_m, "м",
        prices["edge_facade"], note="геометрия: периметр каждой 19-мм детали")

    modules = _reference_modules()
    recognized = [
        _dict_to_recognized_module(m)
        for m in to_engine_modules(modules)
    ]
    quantities = calculate_quantities(
        recognized, "", ["LAMARTY однотон", "EVOGLOSS 18мм"],
        zone_type="Кухня", handle_mode="gola", auto_led=False,
        auto_gola=False, auto_accessories=False,
    )
    # Количества фурнитуры считаются из внешних фронтов и правил
    # исторической комплектации; исторические итоги не подаются на вход.
    hinged = [
        f for m in modules for f in m["fronts"]
        if f["kind"] == "hinged" and f.get("material") != "glass"
    ]
    glass = [
        f for m in modules for f in m["fronts"]
        if f["kind"] == "hinged" and f.get("material") == "glass"
    ]
    lifts = [f for m in modules for f in m["fronts"] if f["kind"] == "lift"]
    drawers = [f for m in modules for f in m["fronts"] if f["kind"] == "drawer"]
    add("hinge", "Петля BOYARD EVO (3 на дверь)", len(hinged) * 3, "шт",
        prices["hinge"], note="количество из числа распашных дверей")
    add("hinge", "Петля BLUM для алюм. рамки (3 на стеклянную дверь)",
        len(glass) * 3, "шт", prices["hinge_glass"],
        note="количество из числа стеклянных дверей")
    for front in drawers:
        purpose = str(front.get("purpose") or "")
        if purpose == "cutlery":
            add("drawer", "Ящик внутренний Innotech", 1, "шт",
                prices["drawer_internal"], note="верхний ящик для приборов")
        elif purpose in {"pots"}:
            add("drawer", "Ящик Innotech для высоких фасадов", 1, "шт",
                prices["drawer_low"], note="глубокий ящик")
        elif purpose in {"dry_goods"}:
            add("drawer", "Ящик Innotech для средних фасадов", 1, "шт",
                prices["drawer_mid"], note="ящик для средних фасадов")
        else:
            add("drawer", "Ящик Innotech стандартный", 1, "шт",
                prices["drawer_low"], note="стандартный ящик")
    add("lift", "Подъёмный механизм (из каталога)", len(lifts), "шт",
        1829.0,
        note="историческая смета не содержала строку подъёмника; цена текущего прайса")

    lower_width_m = sum(
        m["width_mm"] / 1000 for m in modules if m["kind"] in {
            "lower_base", "drawer_base", "lower_oven", "lower_sink",
        }
    )
    glass_width_m = sum(
        m["width_mm"] / 1000 for m in modules if m["kind"] == "upper_glass"
    )
    add("gola", "GOLA профиль горизонтальный 3 м",
        math.ceil(lower_width_m / 3), "шт", prices["gola"],
        note="по ширине нижнего ряда; вертикальный профиль в исторической конфигурации не применялся")
    add("led", "Профиль для подсветки 3 м",
        max(1, math.ceil((lower_width_m * 0.7 + glass_width_m) / 3)), "шт",
        prices["led_profile"], note="рабочая зона + витрина")
    add("led", "Подсветка LED (бухта 5 м)",
        math.ceil((lower_width_m * 0.7 + glass_width_m) / 5), "шт",
        prices["led_strip_coil"], note="закупочная единица — бухта 5 м")
    zones = 2 if glass_width_m > 0 else 1
    add("led", "Блок питания", zones, "шт", prices["led_power"],
        note="отдельный контур на витрину")
    add("led", "Датчик", zones, "шт", prices["led_sensor"],
        note="отдельный контур на витрину")
    appliance_spaces = sum(
        1 for m in modules
        if m["kind"] in {"tall_fridge", "lower_oven"}
    )
    add("fastener", "Решётка вентиляции", appliance_spaces, "шт",
        prices["ventilation"], note="ниши встроенной техники")
    add("fastener", "Регистрируемая опора", quantities.adjustable_feet, "шт",
        float(default_sales_selection()[2].get("adjustable_feet") or 50.0),
        note="автоматический расчёт по нижним модулям")
    add("fastener", "Настенный подвес", quantities.wall_mounts, "шт",
        float(default_sales_selection()[2].get("wall_mount") or 120.0),
        note="автоматический расчёт по верхним модулям")
    add("fastener", "Конфирмат 7×50", quantities.confirmat_count, "шт",
        float(default_sales_selection()[2].get("confirmat") or 2.0),
        note="автоматический расчёт по модулям")
    add("fastener", "Цоколь ПВХ 4 м", quantities.plinth_strips, "шт",
        prices["plinth"], note="автоматический расчёт по нижнему ряду")
    has_cutlery = any(
        str(f.get("purpose") or "") == "cutlery" for f in drawers
    )
    has_sink = any(m["kind"] == "lower_sink" for m in modules)
    if has_cutlery:
        add("cutlery_tray", "Лоток для столовых приборов", 1, "шт",
            prices["cutlery"], note="назначение верхнего ящика")
    if has_sink:
        add("drying_rack", "Сушка для посуды", 1, "шт", prices["drying"])
        add("hygienic_mat", "Гигиенический поддон", 1, "шт",
            prices["hygienic"])
    add("countertop", "Столешница ЛДСП", 1, "шт", prices["countertop"],
        note="историческая конфигурация включает столешницу отдельной позицией")
    add("facade", "Алюминиевый фасад витрины (из архива P118)",
        1, "компл", prices["aluminum"],
        note="архивная строка закупки; для других заказов не применяется автоматически")

    details = {
        "assignment": assigned,
        "excluded": excluded,
        "covered_drawer_boxes": covered_drawers,
        "nesting": nesting,
        "edge_m": {
            "tomlesdrev_0.8": round(tom_m, 3),
            "extravert_0.8": round(extra_m, 3),
            "evogloss_mdf_1.0": round(facade_m, 3),
        },
        "computed_quantities": {
            "hinged_doors": len(hinged),
            "glass_doors": len(glass),
            "lift_mechanisms": len(lifts),
            "drawer_fronts": len(drawers),
            "lower_width_m": round(lower_width_m, 3),
            "glass_width_m": round(glass_width_m, 3),
            "appliance_spaces": appliance_spaces,
        },
    }
    return lines, details


def _sum_lines(lines: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for line in lines:
        totals[line["kind"]] = round(
            totals.get(line["kind"], 0.0) + float(line["amount"]), 2
        )
    return totals


def _finance_from_lines(lines: list[dict[str, Any]]) -> dict[str, Any]:
    totals = _sum_lines(lines)
    policy = coerce_policy(None)
    breakdown = calculate_cost(
        material_cost=round(totals.get("ldsp", 0.0) + totals.get("hdf", 0.0), 2),
        edge_cost=round(totals.get("edge", 0.0), 2),
        facade_cost=round(totals.get("facade", 0.0), 2),
        hardware_cost=round(
            totals.get("hinge", 0.0) + totals.get("drawer", 0.0)
            + totals.get("handle", 0.0) + totals.get("push_open", 0.0)
            + totals.get("lift", 0.0) + totals.get("drawer_internal", 0.0),
            2,
        ),
        glass_cost=round(totals.get("glass", 0.0), 2),
        lighting_cost=round(totals.get("led", 0.0), 2),
        countertop_cost=round(totals.get("countertop", 0.0), 2),
        accessories_cost=round(
            totals.get("gola", 0.0) + totals.get("rod", 0.0)
            + totals.get("bottle_holder", 0.0)
            + totals.get("cutlery_tray", 0.0)
            + totals.get("drying_rack", 0.0)
            + totals.get("hygienic_mat", 0.0),
            2,
        ),
        fastener_cost=round(totals.get("fastener", 0.0), 2),
        manufacturing_rate=policy.manufacturing_rate,
        installation_rate=policy.installation_rate,
        design_rate=policy.design_rate,
        overhead_rate=policy.overhead_rate,
        risk_reserve_rate=getattr(policy, "risk_reserve_rate", 0.0),
        profit_rate=policy.profit_rate,
        tech_director_rate=policy.tech_director_rate,
        manager_rate=policy.manager_rate,
        designer_rate=policy.designer_rate,
        measurement_fee=policy.measurement_fee,
        delivery_fee=policy.delivery_fee,
        delivery_fee_client=policy.delivery_fee_client,
        noncash_markup=policy.noncash_markup,
        min_margin_rate=policy.min_margin_rate,
        discount=DiscountInfo(),
    )
    line_total = round(sum(float(line["amount"]) for line in lines), 2)
    return {
        "cost_price": round(float(breakdown.cost_price), 2),
        "final_cash": round(float(breakdown.final_cash), 2),
        "final_noncash": round(float(breakdown.final_noncash), 2),
        "line_total": line_total,
        "line_total_matches_cost_price": abs(line_total - float(breakdown.cost_price)) <= 0.02,
        "components": totals,
    }


def _material_selection(handle_mode: str = "gola") -> dict[str, Any]:
    _, hardware, price_book = default_sales_selection()
    materials = {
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
            "grain_locked": False,
        },
    }
    price_book.update({
        "hdf": 1380.0, "countertop": 2500.0,
        "led_strip": 364.0, "led_power": 1171.0, "led_sensor": 1555.0,
        "led_profile": 1651.0, "gola_horizontal": 3550.0,
        "gola_vertical": 1835.0, "plinth": 1500.0,
        "ventilation_grille": 1000.0, "glass_shelf": 2500.0,
        "lift_mechanism": 1829.0,
    })
    hardware.setdefault("glass_hinges", {
        "id": 115, "sku": "CAT-00115", "brand": "BOYARD",
        "name": "Петля Боярд для узкой алюм. Рамки (с доводчиком)",
        "price": 150.0,
    })
    hardware.setdefault("lift", {
        "id": 375, "sku": "CAT-00375", "brand": "DTC",
        "name": "Подъемник DTC Top Stay SE (HK-XS) 2 рычага",
        "price": 1829.0,
    })
    hardware["handle_mode"] = handle_mode
    return {"materials": materials, "hardware": hardware, "price_book": price_book}


def _generic_fronts(spec: dict[str, Any]) -> list[dict[str, Any]]:
    doors = int(spec.get("doors") or 0)
    drawers = int(spec.get("drawers") or 0)
    kind = spec.get("type") or "lower_base"
    width = float(spec["width"])
    height = float(spec["height"])
    fronts = []
    if kind.startswith("lower"):
        effective_h = height - 100.0
    else:
        effective_h = height
    if drawers:
        gap = 3.0
        part_h = (effective_h - gap * (drawers + 1)) / drawers
        for index in range(drawers):
            fronts.append({
                "id": f"{spec['id']}_r{index + 1}", "kind": "drawer",
                "width_mm": round(width - 6, 1),
                "height_mm": round(part_h, 1),
                "storage_class": "shallow" if index == 0 else "deep",
            })
    if doors:
        gap = 3.0
        door_w = (width - gap * (doors + 1)) / doors
        door_h = effective_h - gap * 2
        opening = spec.get("opening") or "hinged"
        front_kind = "lift" if opening == "lift" else "hinged"
        material = spec.get("front_material")
        for index in range(doors):
            front = {
                "id": f"{spec['id']}_d{index + 1}", "kind": front_kind,
                "width_mm": round(door_w, 1), "height_mm": round(door_h, 1),
            }
            if material:
                front["material"] = material
            fronts.append(front)
    return fronts


def _generic_module(spec: dict[str, Any]) -> dict[str, Any]:
    kind = spec.get("type") or "lower_base"
    shelves = int(spec.get("shelves") or 0) + int(spec.get("open_sections") or 0)
    module = {
        "id": spec["id"], "kind": kind,
        "width_mm": spec["width"], "height_mm": spec["height"],
        "depth_mm": spec["depth"], "zone": spec.get("zone") or "prep",
        "shelves": shelves,
        "fronts": _generic_fronts(spec),
    }
    if spec.get("shelf_kind"):
        module["shelf_kind"] = spec["shelf_kind"]
    if spec.get("door_system"):
        module["door_system"] = spec["door_system"]
    if spec.get("opening") in {"gola", "push", "lift"}:
        module["handle_mode"] = spec["opening"]
    return module


def _estimate_generic_order(
    specs: list[dict[str, Any]], *, room_type: str, zone_type: str,
    options: dict[str, Any] | None = None, tier: str = "standard",
    handle_mode: str = "gola",
) -> dict[str, Any]:
    modules = [_generic_module(spec) for spec in specs]
    filling = propose_kitchen_filling(modules, room_type=room_type)
    selections = select_drawer_systems(filling["modules"], tier=tier)
    apply_drawer_selections(filling["modules"], selections)
    selection = _material_selection(handle_mode)
    result = estimate_sales_kitchen(
        modules, selected_materials=selection["materials"],
        selected_hardware=selection["hardware"],
        price_book=selection["price_book"], zone_type=zone_type,
        filling=filling, options=options,
    )
    lines = [{
        "kind": line.kind, "name": line.name,
        "quantity": line.quantity, "unit": line.unit,
        "unit_price": line.unit_price, "amount": line.amount,
        "sku": line.sku, "price_source": line.price_source,
    } for line in result.lines]
    return {
        "room_type": room_type, "zone_type": zone_type, "tier": tier,
        "external_params": specs,
        "purpose_counts": filling.get("purpose_counts"),
        "purposes": {
            module["id"]: (
                module.get("filling_proposal") or {}
            ).get("purpose")
            for module in filling["modules"]
        },
        "unresolved": filling.get("unresolved"),
        "drawer_selections": selections,
        "cost_price": round(float(result.cost_breakdown.cost_price), 2),
        "final_cash": round(float(result.cost_breakdown.final_cash), 2),
        "missing_prices": list(result.missing_prices),
        "can_issue_kp": bool(result.can_issue_kp),
        "lines": lines,
        "line_total": round(sum(line["amount"] for line in lines), 2),
    }


def _three_orders() -> dict[str, Any]:
    golden = json.loads(GOLDEN_KP.read_text(encoding="utf-8"))
    items = {item["title"]: item for item in golden["items"]}
    kitchen = items["Кухонный гарнитур 3000×1700 H2550"]
    wardrobe = items["Шкаф большой под одежду 2000×550 H2550"]
    cabinet = items["Шкаф для бумаг 1000×450 H2550"]

    def expand(item: dict[str, Any], prefix: str, *, zone: str) -> list[dict[str, Any]]:
        specs = []
        for index, mod in enumerate(item["modules"]):
            for copy in range(int(mod.get("quantity") or 1)):
                specs.append({
                    "id": f"{prefix}{index}_{copy}",
                    "type": mod["type"], "width": mod["width"],
                    "height": mod["height"], "depth": mod["depth"],
                    "doors": int((mod.get("facades") or {}).get("count") or 0),
                    "drawers": int((mod.get("drawers") or {}).get("count") or 0),
                    "open_sections": 0,
                    "shelves": int(mod.get("shelves") or 0),
                    "zone": zone,
                    "opening": "hinged",
                    **({"door_system": "hinged"} if mod["type"] == "penal" else {}),
                })
        return specs

    kitchen_specs = expand(kitchen, "K", zone="prep")
    wardrobe_specs = expand(wardrobe, "W", zone="storage")
    cabinet_specs = expand(cabinet, "C", zone="storage")
    return {
        "kitchen": _estimate_generic_order(
            kitchen_specs, room_type="kitchen", zone_type="Кухня",
            options={"led": True, "gola": True}, tier="standard",
        ),
        "wardrobe": _estimate_generic_order(
            wardrobe_specs, room_type="wardrobe", zone_type="Гардеробная",
            tier="standard", handle_mode="handles",
        ),
        "cabinet": _estimate_generic_order(
            cabinet_specs, room_type="storage", zone_type="Кабинет",
            tier="standard", handle_mode="handles",
        ),
    }


def _rational_reference() -> dict[str, Any]:
    """Рациональное предложение для REAL-KITCHEN-02 без снятия unresolved."""
    modules = _reference_modules()
    filling = propose_kitchen_filling(modules)
    selections = select_drawer_systems(filling["modules"], tier="standard")
    apply_drawer_selections(filling["modules"], selections)
    selection = _material_selection("gola")
    options = {
        "accessories": True, "led": True, "gola": True,
        "edge_round_m": True, "led_round_coil": True,
        "sales_purchase": {
            "replace_kinds": ["glass", "countertop"],
            "extra_lines": [deepcopy(ALUMINUM_KIT)],
        },
    }
    result = estimate_sales_kitchen(
        modules, selected_materials=selection["materials"],
        selected_hardware=selection["hardware"],
        price_book=selection["price_book"], zone_type="Кухня",
        filling=filling, options=options,
    )
    lines = [{
        "kind": line.kind, "name": line.name,
        "quantity": line.quantity, "unit": line.unit,
        "unit_price": line.unit_price, "amount": line.amount,
        "sku": line.sku,
    } for line in result.lines]
    return {
        "cost_price": round(float(result.cost_breakdown.cost_price), 2),
        "final_cash": round(float(result.cost_breakdown.final_cash), 2),
        "missing_prices": list(result.missing_prices),
        "unresolved": filling.get("unresolved"),
        "drawer_selections": selections,
        "purpose_counts": filling.get("purpose_counts"),
        "lines": lines,
        "line_total": round(sum(line["amount"] for line in lines), 2),
        "statuses": {
            "proposed": "наполнение и требования предложены",
            "candidate_selected": "кандидат с ценой выбран, но совместимость не подтверждена",
            "compatibility_confirmed": False,
            "price_confirmed": True,
            "note": (
                "неподтверждённые требования сохранены в unresolved; "
                "наличие цены у кандидата не является подтверждением"
            ),
        },
    }


def main() -> dict[str, Any]:
    started = time.perf_counter()
    history = s2.parse_historical()
    if not history.get("available"):
        raise SystemExit("Историческая смета недоступна: задайте SALES_HISTORICAL_XLSX")
    independent_lines, independent_details = _lines_from_independent_a(history)
    independent_finance = _finance_from_lines(independent_lines)
    historical_cost = float(history["self_cost"])
    deviation = round(
        (independent_finance["cost_price"] - historical_cost) / historical_cost * 100, 2
    )
    historical_cash = float(history["cost_block"].get("ИТОГО за наличку:", 0.0))
    cash_deviation = round(
        (independent_finance["final_cash"] - historical_cash) / historical_cash * 100, 2
    ) if historical_cash else None
    stage3 = json.loads(STAGE3_JSON.read_text(encoding="utf-8"))
    orders = _three_orders()
    rational_reference = _rational_reference()
    experiment = {
        "schema_version": "sales-mvp-stage4-1.0",
        "status": "diagnostic_experiment",
        "project": "REAL-KITCHEN-02 (архивная кухня, смета P118)",
        "import_arithmetic_check": {
            "source": "stage3 scenario_a",
            "renamed_role": (
                "проверка импорта исторических строк и финансовой арифметики; "
                "не доказательство точности автоматического расчёта"
            ),
            "cost_price": stage3["scenario_a"]["cost_price"],
            "historical_self_cost": stage3["scenario_a"]["historical_self_cost"],
            "deviation_percent": stage3["scenario_a"]["deviation_percent"],
        },
        "independent_a": {
            "status": "independent_automatic_calculation",
            "configured_materials": {
                "body": "ТОМЛЕСДРЕВ белый (кроме полок)",
                "visible_shelves": "EXTRAVERT текстуры",
                "facades": "EVOGLOSS 18 мм",
                "hdf": "ХДФ 3 мм",
            },
            "design_material_assignment": independent_details["assignment"],
            "excluded_details": independent_details["excluded"],
            "covered_by_drawer_systems": independent_details["covered_drawer_boxes"],
            "nesting": independent_details["nesting"],
            "edge_m": independent_details["edge_m"],
            "computed_quantities": independent_details["computed_quantities"],
            "lines": independent_lines,
            "finance": independent_finance,
            "historical_self_cost": historical_cost,
            "deviation_percent": deviation,
            "within_5_percent": abs(deviation) <= 5.0,
            "historical_cash": historical_cash,
            "cash_deviation_percent": cash_deviation,
            "historical_quantities_used_as_input": False,
        },
        "three_orders": orders,
        "rational_reference": rational_reference,
        "universal_checks": {
            "three_orders_present": set(orders) == {"kitchen", "wardrobe", "cabinet"},
            "three_orders_no_missing": all(
                order["missing_prices"] == [] for order in orders.values()
            ),
            "independent_a_line_total_matches": independent_finance["line_total_matches_cost_price"],
            "independent_a_within_5": abs(deviation) <= 5.0,
            "aluminum_kit_not_global": all(
                "Алюминиевый фасад" not in " ".join(
                    line["name"] for line in order["lines"]
                )
                for order in orders.values()
            ),
            "unresolved_not_cleared_by_price": bool(
                rational_reference["unresolved"]
            ),
        },
        "timing": {"script_total_seconds": round(time.perf_counter() - started, 3)},
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    EXPERIMENT_JSON.write_text(
        json.dumps(experiment, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    REPORT_MD.write_text(build_report(experiment), encoding="utf-8")
    print(json.dumps({
        "independent_a_cost": independent_finance["cost_price"],
        "historical_self_cost": historical_cost,
        "independent_a_deviation_percent": deviation,
        "independent_a_cash": independent_finance["final_cash"],
        "independent_a_cash_deviation_percent": cash_deviation,
        "independent_a_line_total_matches": independent_finance["line_total_matches_cost_price"],
        "universal_checks": experiment["universal_checks"],
        "orders": {
            key: {
                "cost": value["cost_price"],
                "missing": value["missing_prices"],
                "lines": len(value["lines"]),
            }
            for key, value in orders.items()
        },
    }, ensure_ascii=False, indent=1))
    return experiment


def build_report(experiment: dict[str, Any]) -> str:
    a = experiment["independent_a"]
    orders = experiment["three_orders"]
    lines = [
        "# SALES MVP — этап 4: независимая проверка и универсальность",
        "",
        "**Дата:** 2026-12-16",
        "",
        "Рабочая БД, финансовая политика и оригиналы проектов не изменялись.",
        "Массовые VLM-прогоны и обязательный B3D не запускались.",
        "",
        "## P0-01. Разделение сценариев",
        "",
        "Сценарий A этапа 3 переименован по смыслу: это **проверка импорта "
        "исторических строк и финансовой арифметики**, а не доказательство "
        "точности автоматического расчёта. В нём `replace_all=True` заменял "
        "расчёт готовыми строками, поэтому он исключён из доказательств.",
        "",
        "Ниже — независимый расчёт из подтверждённых внешних деталей "
        "PRO100, исторической комплектации и исторических цен за единицу. "
        "Исторические количества листов, метры кромки, количество комплектов "
        "и суммы на вход не подавались; они используются только для сравнения.",
        "",
        "### Материалы и декоры по деталям",
        "",
        "| Деталь / правило | Материал | Причина |",
        "|---|---|---|",
        "| 16-мм корпусные детали | ТОМЛЕСДРЕВ белый | историческая комплектация |",
        "| 16-мм полки | EXTRAVERT текстуры | видимый декоративный элемент |",
        "| 19-мм фасады/видимые детали | EVOGLOSS 18 мм | историческая комплектация |",
        "| 3-мм задние стенки | ХДФ 3 мм | конструкция |",
        "| готовые короба Tandem | вне раскроя листов | покрываются системами ящиков, двойного учёта нет |",
        "",
        "### Автоматический раскрой",
        "",
        "| Материал | Деталей, шт | Площадь, м² | Занято листов | Не размещено |",
        "|---|---:|---:|---:|---:|",
    ]
    for material, info in a["nesting"].items():
        lines.append(
            f"| {info['title']} | {info['parts_units']} | "
            f"{info['area_m2']:,.3f} | {info['sheets']} | "
            f"{len(info['unplaced'])} |"
        )
    lines += [
        "",
        f"Кромка рассчитана из геометрии деталей: "
        f"{a['edge_m']['tomlesdrev_0.8']:g} м ТОМЛЕСДРЕВ 0,8, "
        f"{a['edge_m']['extravert_0.8']:g} м EXTRAVERT 0,8, "
        f"{a['edge_m']['evogloss_mdf_1.0']:g} м EVO 1 мм.",
        "",
        "Неразмещённые детали не удаляются молча: они показаны в JSON и "
        "блокируют производственную приёмку.",
        "",
        "### Финансовый результат независимого A",
        "",
        f"- себестоимость: **{a['finance']['cost_price']:,.2f} ₽** против "
        f"исторической **{a['historical_self_cost']:,.2f} ₽**; отклонение "
        f"**{a['deviation_percent']:+.2f}%** (цель ≤ 5%: "
        f"{'выполнена' if a['within_5_percent'] else 'не выполнена'});",
        f"- наличные: {a['finance']['final_cash']:,.2f} ₽ против исторических "
        f"{a['historical_cash']:,.2f} ₽ "
        f"({a['cash_deviation_percent']:+.2f}%);",
        f"- сумма строк закупки = {a['finance']['line_total']:,.2f} ₽; "
        f"совпадение с себестоимостью: "
        f"{'да' if a['finance']['line_total_matches_cost_price'] else 'нет'}.",
        "",
        "## P0-02. Универсальность и статусы",
        "",
        "Алюминиевый комплект витрины 20 000 ₽ — архивная строка конкретной "
        "витрины REAL-KITCHEN-02. В универсальном контуре он не применяется "
        "к произвольным стеклянным фасадам automatically; для других заказов "
        "стеклянные полки считаются конструкцией модуля, а рамка/профиль "
        "остаётся неподтверждённым требованием до выбора артикула.",
        "",
        "Материалы и декоры назначаются деталям по правилам выше. "
        "Количество стеклянных полок берётся из конструкции модуля, а не "
        "из общего числа полок. Подсветка считается по фактическим зонам "
        "(рабочая зона + витрина).",
        "",
        "Статусы разделены: `предложено` → `подобран кандидат` → "
        "`подтверждена совместимость` → `подтверждена цена`. Наличие цены "
        "у кандидата не удаляет неподтверждённые требования из `unresolved`: "
        "подбор ящиков и подъёмников остаётся кандидатским до подтверждения "
        "производителем/технологом.",
        "",
        "## P0-03. Три независимых заказа",
        "",
        "| Заказ | Тип | Позиций | Себестоимость, ₽ | Строк закупки | missing | Назначения |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for key, order in orders.items():
        lines.append(
            f"| {key} | {order['room_type']} | "
            f"{len(order['external_params'])} | {order['cost_price']:,.2f} | "
            f"{len(order['lines'])} | {len(order['missing_prices'])} | "
            f"{order['purpose_counts']} |"
        )
    lines += [
        "",
        "Проверены: кухня другой конфигурации (3000×1700, 12 корпусов), "
        "гардеробная (2000×550×2550, 4 двери, 4 полки) и шкаф для бумаг "
        "(1000×450×2550, 2 двери, 5 полок) как другая корпусная мебель. "
        "Для гардеробной и шкафа реализованы отдельные правила назначения "
        "`room_type=wardrobe|storage`, а не кухонные назначения.",
        "",
        f"Рациональное наполнение контрольной кухни: себестоимость "
        f"{experiment['rational_reference']['cost_price']:,.2f} ₽; "
        f"неподтверждённых требований сохранено в unresolved: "
        f"{len(experiment['rational_reference']['unresolved'])}. "
        "Кандидаты с ценой не переводятся в подтверждённые: статус "
        "`candidate_selected`, совместимость — `unconfirmed`.",
        "",
        "## P0-04. Ручной ввод и экономика",
        "",
        "Минимальный Web-интерфейс ручного ввода добавлен в приложение: "
        "`GET /sales`, `POST /api/sales/quote`. Поля: тип модуля, габариты, "
        "двери, ящики, открытые секции, материал, способ открывания; "
        "после отправки менеджер получает наполнение и три варианта "
        "(Стандарт/Премиум/VIP).",
        "",
        "**Измерение времени человека:** в этом машинном прогоне фактическое "
        "время работы человека не замерялось; интерфейс содержит таймер "
        "заполнения, но время скрипта не подменяет трудозатраты менеджера. "
        "Требуется отдельный хронометраж менеджера (цель ≤ 10 минут).",
        "",
        "## Критерии",
        "",
        f"- Независимый расчёт количества материалов: да, "
        f"{a['computed_quantities']}.",
        f"- Отклонение независимого A: {a['deviation_percent']:+.2f}%.",
        f"- Проверки универсальности: {experiment['universal_checks']}.",
        "- Подмена расчёта историческими строками в независимом A: нет.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
