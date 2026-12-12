"""Тот же состав, но исторические цены книги (не production-прайс).

Берём распознанные модули и считаем смету по медианным ценам строк книги
менеджера. Сравнение с книгой показывает, сколько остаётся на ошибку состава
после снятия разницы прайсов. Production-прайс и финансовая политика не
меняются.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\historical_price_quote.py ^
        --result temp/vlm_yusiti/result.json --book-contains "Ю- Сити" ^
        --out docs/historical_price_quote_2026-12-12.md
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("historical_price_quote")

DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _median_prices(sheets: list[dict[str, Any]]) -> dict[str, float]:
    buckets: dict[str, list[float]] = {}
    for sheet in sheets:
        for line in sheet["items"]:
            if line.get("amount_inferred") or float(line["quantity"] or 0) <= 0:
                continue
            amount = float(line["amount"])
            quantity = float(line["quantity"])
            if amount <= 0 or quantity <= 0:
                continue
            unit = amount / quantity
            if unit <= 0:
                continue
            buckets.setdefault(line["metric"], []).append(unit)
    return {
        metric: round(statistics.median(values), 2)
        for metric, values in buckets.items()
        if values
    }


def _build_inputs(prices: dict[str, float]) -> tuple[dict, dict, dict]:
    materials = {}
    if prices.get("ldsp"):
        materials["ldsp"] = {
            "name": "Историческая цена книги",
            "price": prices["ldsp"],
            "price_unit": "лист",
            "thickness_mm": 16,
        }
    if prices.get("edge"):
        materials["edge"] = {
            "name": "Кромка (историческая)",
            "price": prices["edge"],
            "price_unit": "м",
        }
    if prices.get("facade"):
        materials["facades"] = {
            "name": "Фасад (историческая)",
            "price": prices["facade"],
            "price_unit": "м²",
        }
    hardware = {}
    if prices.get("hinges"):
        hardware["hinges"] = {"name": "Петля (историческая)", "price": prices["hinges"]}
    if prices.get("drawers"):
        hardware["drawers"] = {"name": "Ящик (историческая)", "price": prices["drawers"]}
    if prices.get("handles"):
        hardware["handles"] = {"name": "Ручка (историческая)", "price": prices["handles"]}
    price_book = {
        key: prices[metric]
        for key, metric in (
            ("hdf", "hdf"),
            ("countertop", "countertop"),
            ("led_strip", "led_strip"),
            ("led_power", "led_psu"),
            ("led_sensor", "led_sensor"),
            ("confirmat", "other"),
            ("adjustable_feet", "other"),
            ("plinth", "other"),
        )
        if prices.get(metric)
    }
    return materials, hardware, price_book


def build(result: dict[str, Any], book_contains: str) -> dict[str, Any]:
    from app.domain.estimate import PriceCatalog
    from app.services.calc_engine import calculate_full_cost
    from app.services.calculation_persist import quote_from_result

    books = _load(DEFAULT_BOOKS)
    sheets = [
        sheet
        for book in books
        if book_contains.casefold() in book["path"].casefold()
        for sheet in book["sheets"]
        if sheet.get("totals", {}).get("cost_price")
    ]
    prices = _median_prices(sheets)
    materials, hardware, price_book = _build_inputs(prices)
    modules = (result.get("recognition") or {}).get("modules_payload") or []
    cost = calculate_full_cost(
        modules,
        materials,
        hardware,
        [],
        zone_type=(result.get("recognition") or {}).get("zone"),
        price_book=price_book,
    )
    quote = quote_from_result(cost, reason="historical-price", price_catalog=PriceCatalog())
    our_cost = float(cost.cost_breakdown.cost_price)
    our_cash = float(cost.cost_breakdown.final_cash)
    variants = []
    for sheet in sheets:
        totals = sheet["totals"]
        manager_cost = float(totals.get("cost_price") or 0)
        manager_cash = float(totals.get("cash") or 0)
        if manager_cost <= 0 or manager_cash <= 0:
            continue
        variants.append(
            {
                "sheet": sheet["sheet"],
                "manager_cost": manager_cost,
                "manager_cash": manager_cash,
                "cost_error": round(abs(our_cost - manager_cost) / manager_cost, 4),
                "cash_error": round(abs(our_cash - manager_cash) / manager_cash, 4),
            }
        )
    returns = {
        "case": "design_01",
        "prices": prices,
        "modules": len(modules),
        "our_cost": round(our_cost, 2),
        "our_cash": round(our_cash, 2),
        "variants": variants,
        "cost_error_mean": round(
            statistics.fmean([item["cost_error"] for item in variants]), 4
        )
        if variants
        else None,
        "cash_error_mean": round(
            statistics.fmean([item["cash_error"] for item in variants]), 4
        )
        if variants
        else None,
        "cash_error_max": round(max(item["cash_error"] for item in variants), 4)
        if variants
        else None,
    }
    returns["quote_id"] = quote.get("quote_id")
    return returns


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Тот же состав по историческим ценам — 2026-12-12",
        "",
        ("Распознанные модули пересчитаны по медианным ценам книги. "
        "Production-прайс не менялся; это эксперимент, а не новый прайс."),
        "",
        (f"Модулей: {report['modules']}; наша себестоимость "
        f"**{report['our_cost']:.2f} ₽**, наличка **{report['our_cash']:.2f} ₽**."),
        "",
        "| Лист книги | Себестоимость | Наличка | Ошибка себестоимости | Ошибка налички |",
        "|---|---|---|---|---|",
    ]
    for item in report["variants"]:
        lines.append(
            f"| {item['sheet']} | {item['manager_cost']:.2f} | "
            f"{item['manager_cash']:.2f} | {item['cost_error']:.1%} | "
            f"{item['cash_error']:.1%} |"
        )
    lines += [
        "",
        f"Ошибка себестоимости: среднее {report['cost_error_mean']:.1%}.",
        (f"Ошибка налички: среднее {report['cash_error_mean']:.1%}, "
        f"максимум {report['cash_error_max']:.1%}."),
        "",
        ("Если ошибка падает относительно production-прайса, разница была "
        "ценой; остаток — состав и распознавание."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Исторические цены на нашем составе")
    parser.add_argument("--result", required=True)
    parser.add_argument("--book-contains", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--json", default="temp/historical_price_quote.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = _load(Path(args.result))
    report = build(result, args.book_contains)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(
        "Себестоимость %.2f, наличка %.2f, ошибка налички %.1f%%",
        report["our_cost"],
        report["our_cash"],
        (report["cash_error_mean"] or 0) * 100,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
