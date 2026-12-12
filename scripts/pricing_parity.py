"""Ценовой паритет: расчёт менеджера против финансовой модели.

Проверяются две разные вещи, которые нельзя смешивать:

1. **Модель себестоимости** — сумма строк менеджера должна сходиться с его
   `СЕБЕСТОИМОСТЬ`. Если не сходится, часть строк не разобрана.
2. **Финансовая политика** — коэффициенты. Исторические книги считают
   30 % прибыли, ×1,13 и монтаж 0,55×себестоимости; действующая политика
   (решение собственника 24.11.2026) — 35 %, ×1,10, монтаж 15 % от конечной
   цены. Поэтому «ошибка» конечной цены к исторической книге — это дельта
   политики, а не ошибка расчёта.

Для проверки модели историческая формула воспроизводится отдельно
(`historical_totals`) и сравнивается с книгой. Действующая политика
считается тем же `calculate_cost`, что и в продукте.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\pricing_parity.py
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from reconstruction_cost import _pick_sheet_price, load_price_catalog

from app.services.cost_calc import calculate_cost

logger = logging.getLogger("pricing_parity")

DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_OUT = Path("temp") / "pricing_parity.json"
DEFAULT_PUBLIC = Path("docs") / "pricing_parity_summary.json"
DEFAULT_DB = _PROJECT_ROOT / "data" / "furniture.db"

HISTORICAL = {
    "manufacturing_rate": 0.80,
    "installation_rate": 0.55,
    "design_rate": 0.08,
    "overhead_rate": 0.05,
    "profit_rate": 0.30,
    "tech_director_rate": 0.015,
    "noncash_markup": 1.13,
    "measurement_fee": 2500.0,
    "delivery_fee": 6500.0,
}

CURRENT = {
    "manufacturing_rate": 0.80,
    "installation_rate": 0.15,
    "design_rate": 0.10,
    "overhead_rate": 0.05,
    "profit_rate": 0.35,
    "tech_director_rate": 0.015,
    "noncash_markup": 1.10,
    "measurement_fee": 2500.0,
    "delivery_fee": 6500.0,
    "delivery_fee_client": 10000.0,
}

BUCKETS = {
    "ldsp": "material_cost",
    "hdf": "material_cost",
    "edge": "edge_cost",
    "facade": "facade_cost",
    "hinges": "hardware_cost",
    "hinge_sets": "hardware_cost",
    "drawers": "hardware_cost",
    "guides": "hardware_cost",
    "lift": "hardware_cost",
    "handles": "hardware_cost",
    "glass": "glass_cost",
    "countertop": "countertop_cost",
    "led": "lighting_cost",
    "led_strip": "lighting_cost",
    "led_psu": "lighting_cost",
    "led_sensor": "lighting_cost",
    "led_profile": "lighting_cost",
}
COMPONENT_KEYS = (
    "material_cost",
    "edge_cost",
    "facade_cost",
    "hardware_cost",
    "glass_cost",
    "lighting_cost",
    "countertop_cost",
    "accessories_cost",
    "subcontractor_cost",
    "fastener_cost",
)


def roundup(value: float) -> float:
    return float(math.ceil(value - 1e-9))


def historical_totals(cost_price: float) -> dict[str, float]:
    """Воспроизвести формулы исторического листа менеджера."""
    manufacturing = roundup(0.80 * cost_price)
    installation = roundup(0.55 * cost_price)
    measurement = 2500.0
    delivery_internal = 6500.0
    design = roundup(0.08 * cost_price)
    overhead = roundup(0.05 * cost_price)
    subtotal = roundup(
        cost_price + manufacturing + installation + measurement
        + delivery_internal + design + overhead
    )
    profit = roundup(0.30 * subtotal)
    total_with_profit = float(round(subtotal + profit))
    tech = roundup((total_with_profit * 0.30) * 0.05)
    cash = roundup(total_with_profit + tech)
    return {
        "cost_price": cost_price,
        "manufacturing": manufacturing,
        "installation": installation,
        "measurement": measurement,
        "delivery_internal": delivery_internal,
        "design": design,
        "overhead": overhead,
        "subtotal": subtotal,
        "profit": profit,
        "total_with_profit": total_with_profit,
        "tech_director": tech,
        "cash": cash,
        "noncash": round(cash * 1.13, 2),
    }


def components_from_lines(lines: list[dict[str, Any]]) -> dict[str, float]:
    """Суммы по компонентам; выдуманные суммы (без F в книге) не берутся."""
    components = {key: 0.0 for key in COMPONENT_KEYS}
    for line in lines:
        if line.get("amount_inferred"):
            continue
        key = BUCKETS.get(line["metric"], "accessories_cost")
        components[key] += float(line["amount"])
    return {key: round(value, 2) for key, value in components.items()}


def _brand_from_line(name: str) -> str:
    lowered = name.casefold()
    for token, brand in (
        ("egger", "EGGER"),
        ("эггер", "EGGER"),
        ("lamarty", "LAMARTY"),
        ("ламарти", "LAMARTY"),
        ("томлес", "TOMILES"),
        ("slotex", "SLOTEX"),
        ("emdiway", "EMDIWAY"),
    ):
        if token in lowered:
            return brand
    return "OTHER"


def _edge_thickness(name: str) -> float | None:
    match = re.search(r"(\d+[.,]\d+)\s*\*", name)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "."))
    except ValueError:
        return None


def _our_edge_price(items: list[dict[str, Any]], name: str) -> float | None:
    thickness = _edge_thickness(name)
    pool = [item for item in items if item["category"] == "Кромка"]
    if thickness is not None:
        matched = [
            item for item in pool
            if item.get("thickness_mm") is not None
            and abs(float(item["thickness_mm"]) - thickness) < 0.01
        ]
        pool = matched or pool
    return min((float(item["unit_price"]) for item in pool), default=None)


def _our_hinge_price(items: list[dict[str, Any]], name: str) -> float | None:
    lowered = name.casefold()
    pool = [item for item in items if item["category"] == "Петли"]
    for brand in ("boyard", "боярд", "blum", "hettich", "хеттих", "evo", "firmax"):
        if brand in lowered:
            matched = [
                item for item in pool
                if brand in (item["name"] or "").casefold()
                or brand in (item["brand"] or "").casefold()
            ]
            if matched:
                pool = matched
                break
    return min((float(item["unit_price"]) for item in pool), default=None)


def price_ratios(
    sheet: dict[str, Any], items: list[dict[str, Any]]
) -> dict[str, Any]:
    """Отношение нашей цены к цене менеджера по одинаковым позициям.

    Это не ошибка расчёта, а разница прайс-листов: книга менеджера могла быть
    посчитана по старому прайсу. Кромка сравнивается по толщине, петли — по
    бренду, иначе «самая дешёвая позиция» даёт бессмысленное отношение.
    """
    buckets: dict[str, list[float]] = {"ldsp": [], "edge": [], "hinges": []}
    for line in sheet["items"]:
        if line.get("amount_inferred") or float(line["quantity"] or 0) <= 0:
            continue
        unit_price = float(line["amount"]) / float(line["quantity"])
        if unit_price <= 0:
            continue
        ours: float | None = None
        if line["metric"] == "ldsp":
            ours = _pick_sheet_price(items, _brand_from_line(line["name"]))
            bucket = "ldsp"
        elif line["metric"] == "edge":
            ours = _our_edge_price(items, line["name"])
            bucket = "edge"
        elif line["metric"] == "hinges":
            ours = _our_hinge_price(items, line["name"])
            bucket = "hinges"
        else:
            continue
        if ours is not None and ours > 0:
            buckets[bucket].append(round(ours / unit_price, 4))
    result = {}
    for key, values in buckets.items():
        if not values:
            result[key] = {"count": 0}
            continue
        result[key] = aggregate(values)
        result[key]["within_5pct"] = sum(1 for value in values if abs(value - 1) <= 0.05)
    return result


def analyze_sheet(
    sheet: dict[str, Any], items: list[dict[str, Any]]
) -> dict[str, Any] | None:
    totals = sheet.get("totals") or {}
    manager_cost = totals.get("cost_price")
    manager_cash = totals.get("cash")
    if not manager_cost or not manager_cash:
        return None
    components = components_from_lines(sheet["items"])
    component_sum = round(sum(components.values()), 2)
    historical = historical_totals(float(manager_cost))
    current = calculate_cost(**components, **CURRENT)

    def error(actual: float, reference: float) -> float:
        return round(abs(actual - reference) / reference, 4) if reference else 0.0

    manager_subtotal = totals.get("subtotal")
    manager_profit = totals.get("profit")
    implied_profit = (
        round(float(manager_profit) / float(manager_subtotal), 2)
        if manager_subtotal and manager_profit
        else None
    )
    return {
        "book": None,
        "sheet": sheet["sheet"],
        "implied_profit_rate": implied_profit,
        "components": components,
        "component_sum": component_sum,
        "manager": {
            "cost_price": manager_cost,
            "cash": manager_cash,
            "noncash": totals.get("noncash"),
            "subtotal": totals.get("subtotal"),
            "profit": totals.get("profit"),
        },
        "historical": {
            "cash": historical["cash"],
            "noncash": historical["noncash"],
            "subtotal": historical["subtotal"],
            "errors": {
                "cost_price": error(component_sum, manager_cost),
                "cash": error(historical["cash"], manager_cash),
                "noncash": error(
                    historical["noncash"], totals.get("noncash") or manager_cash
                ),
            },
        },
        "current_policy": {
            "cash": round(current.final_cash, 2),
            "noncash": round(current.final_noncash, 2),
            "cost_price": round(current.cost_price, 2),
            "installation": round(current.installation, 2),
            "design": round(current.design, 2),
            "profit": round(current.profit, 2),
            "delta_cash": round(current.final_cash - manager_cash, 2),
            "delta_noncash": round(
                current.final_noncash - (totals.get("noncash") or manager_cash), 2
            ),
        },
        "price_ratios": price_ratios(sheet, items),
    }


def aggregate(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 4),
        "median": round(statistics.median(ordered), 4),
        "max": round(ordered[-1], 4),
        "p95": round(ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))], 4),
    }


def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    cost_err = [case["historical"]["errors"]["cost_price"] for case in cases]
    cash_err = [case["historical"]["errors"]["cash"] for case in cases]
    noncash_err = [case["historical"]["errors"]["noncash"] for case in cases]
    delta_cash = [
        case["current_policy"]["delta_cash"] / case["manager"]["cash"]
        for case in cases
    ]
    # Когорта, где книга посчитана той же формулой, что мы воспроизвели:
    # только на ней дельта политики сопоставима.
    standard = [
        case for case in cases if case["historical"]["errors"]["cash"] <= 0.01
    ]
    standard_delta = [
        case["current_policy"]["delta_cash"] / case["manager"]["cash"]
        for case in standard
    ]
    price = {}
    for metric in ("ldsp", "edge", "hinges"):
        values = [
            ratio
            for case in cases
            for ratio in (
                [case["price_ratios"][metric].get("median")]
                if case["price_ratios"][metric].get("count")
                else []
            )
        ]
        price[metric] = aggregate([value for value in values if value is not None])
    profit_rates: dict[str, int] = {}
    for case in cases:
        rate = case.get("implied_profit_rate")
        if rate is None:
            continue
        key = f"{rate:.2f}"
        profit_rates[key] = profit_rates.get(key, 0) + 1
    return {
        "sheets": len(cases),
        "cost_model": aggregate(cost_err),
        "historical_cash": aggregate(cash_err),
        "historical_noncash": aggregate(noncash_err),
        "current_vs_historical_cash_delta": aggregate(delta_cash),
        "standard_formula_cohort": {
            "sheets": len(standard),
            "share": round(len(standard) / max(1, len(cases)), 4),
            "current_vs_historical": aggregate(standard_delta),
            "within_5pct": sum(1 for value in standard_delta if abs(value) <= 0.05),
            "within_10pct": sum(1 for value in standard_delta if abs(value) <= 0.10),
        },
        "price_list_vs_manager": price,
        "implied_profit_rates": dict(
            sorted(profit_rates.items(), key=lambda kv: -kv[1])
        ),
        "cost_model_exact_within_1pct": sum(1 for value in cost_err if value <= 0.01),
        "historical_cash_within_1pct": sum(1 for value in cash_err if value <= 0.01),
        "note": (
            "history_cash сравнивает воспроизведённую историческую формулу с книгой; "
            "current_vs_historical — дельта утверждённой политики 35 %/×1,10/15 %. "
            "price_list_vs_manager — отношение нашего прайса к цене строки менеджера, "
            "это разница прайс-листов, а не ошибка формулы."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ценовой паритет по книгам менеджера")
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--public", default=str(DEFAULT_PUBLIC))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    books = json.loads(Path(args.books).read_text(encoding="utf-8-sig"))
    items = load_price_catalog(Path(args.db)) if Path(args.db).is_file() else []
    cases = []
    for book in books:
        for sheet in book["sheets"]:
            case = analyze_sheet(sheet, items)
            if case:
                case["book"] = book["name"]
                case["catalog_group"] = book.get("group")
                cases.append(case)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    public = summarize(cases)
    public_path = Path(args.public)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.write_text(
        json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Листов: %s; сводка: %s", len(cases), json.dumps(public, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
