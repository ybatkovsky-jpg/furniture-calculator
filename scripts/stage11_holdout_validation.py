"""Этап 11: независимая проверка на пяти новых архивных заказах (holdout).

Внешние параметры заказов зафиксированы в
`tests/fixtures/stage11/holdout_orders.json` до расчёта: тип помещения,
материал, опции и модули (габариты, двери/ящики/полки, открывание).
Архивная деталировка и строки закупки лежат в том же файле отдельным блоком
`historical` и в расчёт не передаются.

Проверка выполняется **действующим** путём `estimate_manual_order` по текущему
прайсу. Коэффициенты финансовой политики не меняются, архивные цены и готовые
закупочные комплекты не импортируются. Результат:
`docs/sales_rules/STAGE11_HOLDOUT_VALIDATION_2026-12-17.json`.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.sales_manual_order import estimate_manual_order  # noqa: E402
from scripts.stage10_commercial_validation import _engine_category  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "stage11" / "holdout_orders.json"
OUT = (
    ROOT / "docs" / "sales_rules"
    / "STAGE11_HOLDOUT_VALIDATION_2026-12-17.json"
)
TOLERANCE_PRELIMINARY = 0.10
TOLERANCE_CONFIRMED = 0.05


def load_orders() -> list[dict[str, Any]]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["orders"]


def payload_of(order: dict[str, Any]) -> dict[str, Any]:
    """Только внешние параметры; historical/price_basis не передаются."""
    return {
        "room_type": order["room_type"],
        "material": order["material"],
        "options": deepcopy(order.get("options") or {}),
        "modules": deepcopy(order["modules"]),
    }


def historical_category(line: dict[str, Any]) -> str:
    section = str(line.get("section") or "").casefold()
    name = str(line.get("name") or "").casefold()
    if "кромка" in section or "кромка" in name:
        if "0,4" in name or "0.4" in name:
            return "edge_04"
        if "0,8" in name or "0.8" in name:
            return "edge_08"
        if "мдф" in section or "1*22" in name or "evo" in name:
            return "edge_facade_1mm"
        return "edge"
    if "лдсп" in section:
        return "ldsp"
    if "хдф" in section or "лхдф" in name:
        return "hdf"
    if "плитный" in section or "evogloss" in name:
        return "facade"
    if "лакокраска" in section:
        return "facade"
    if "алюминиевый фасад" in section:
        return "aluminum_kit"
    if "стекло" in section:
        return "glass"
    if "петл" in section:
        if "рамк" in name or "алюм" in name:
            return "hinge_glass"
        return "hinge"
    if "подъемник" in section or "подъёмник" in section or "газлифт" in name:
        return "lift"
    if "старт" in section or "направляющ" in name or "ящик" in name:
        return "drawer"
    if "подсветка" in section:
        if "блок питания" in name:
            return "led_power"
        if "датчик" in name:
            return "led_sensor"
        if "профиль" in name:
            return "led_profile"
        if "лент" in name or "бухт" in name:
            return "led_strip"
        return "led"
    if "gola" in name or "гола" in name:
        return "gola"
    if "цоколь" in name:
        return "plinth"
    if "металокаркас" in name:
        return "metal_frame"
    if "лоток" in name:
        return "cutlery_tray"
    if "сушк" in name:
        return "drying_rack"
    if "поддон" in name or "коврик" in name:
        return "hygienic_mat"
    if "ручк" in name:
        return "handle"
    if "штанга" in name:
        return "rod"
    if "навеск" in name:
        return "other"
    if "алюмин" in name and "профил" in name:
        return "other"
    return "other"


def compare_quantities(
    engine_lines: list[dict[str, Any]], historical_lines: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    engine: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"quantity": 0.0, "unit": "", "amount": 0.0}
    )
    for line in engine_lines:
        category = _engine_category(line)
        bucket = engine[category]
        bucket["quantity"] += float(line.get("quantity") or 0)
        bucket["unit"] = str(line.get("unit") or bucket["unit"])
        bucket["amount"] += float(line.get("amount") or 0)
    historical: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"quantity": 0.0, "unit": "", "amount": 0.0}
    )
    for line in historical_lines:
        category = historical_category(line)
        bucket = historical[category]
        bucket["quantity"] += float(line.get("quantity") or 0)
        bucket["unit"] = str(line.get("unit") or bucket["unit"])
        bucket["amount"] += float(line.get("amount") or 0)
    rows = []
    for category in sorted(set(engine) | set(historical)):
        ours = engine.get(category, {"quantity": 0.0, "unit": "", "amount": 0.0})
        theirs = historical.get(category, {"quantity": 0.0, "unit": "", "amount": 0.0})
        comparable = (
            bool(theirs["unit"])
            and bool(ours["unit"])
            and ours["unit"] == theirs["unit"]
        )
        quantity_delta = (
            (ours["quantity"] - theirs["quantity"]) / theirs["quantity"]
            if comparable and theirs["quantity"]
            else None
        )
        rows.append({
            "category": category,
            "engine_quantity": round(ours["quantity"], 3),
            "engine_unit": ours["unit"],
            "engine_amount": round(ours["amount"], 2),
            "historical_quantity": round(theirs["quantity"], 3),
            "historical_unit": theirs["unit"],
            "historical_amount": round(theirs["amount"], 2),
            "quantity_comparable": comparable,
            "quantity_delta": round(quantity_delta, 4) if quantity_delta is not None else None,
        })
    return rows


def main() -> int:
    orders = load_orders()
    results = []
    for order in orders:
        payload = payload_of(order)
        result = estimate_manual_order(payload)
        standard = result["variants"]["standard"]
        historical_cost = float(order["historical"]["cost_price"])
        engine_cost = float(standard["cost_price"])
        error = (engine_cost - historical_cost) / historical_cost if historical_cost else None
        quantity_rows = compare_quantities(
            standard["lines"], order["historical"]["lines"]
        )
        results.append({
            "id": order["id"],
            "title": order["title"],
            "external_input": {
                "room_type": order["room_type"],
                "material": order["material"],
                "options": order.get("options") or {},
                "modules": payload["modules"],
                "historical_lines_used_as_input": False,
                "price_basis_imported": False,
            },
            "historical_cost": historical_cost,
            "engine_cost": engine_cost,
            "cost_error": round(error, 4) if error is not None else None,
            "within_10": error is not None and abs(error) <= TOLERANCE_PRELIMINARY,
            "within_5": error is not None and abs(error) <= TOLERANCE_CONFIRMED,
            "engine_cash": standard["final_cash"],
            "engine_noncash": standard["final_noncash"],
            "missing_prices": standard["missing_prices"],
            "unresolved": standard.get("unresolved") or [],
            "blocking_reasons": standard.get("blocking_reasons") or [],
            "lines": standard["lines"],
            "quantity_comparison": quantity_rows,
            "quantity_deviations": [
                row for row in quantity_rows
                if row["quantity_delta"] is not None
                and abs(row["quantity_delta"]) > TOLERANCE_CONFIRMED
            ],
            "historical_line_total": round(
                sum(float(line["amount"]) for line in order["historical"]["lines"]), 2
            ),
        })
    errors = [row["cost_error"] for row in results if row["cost_error"] is not None]
    payload = {
        "schema_version": "stage11-holdout-validation-1.0",
        "generated_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
        "fixture": str(FIXTURE.relative_to(ROOT)).replace("\\", "/"),
        "criteria": {
            "preliminary_cost_error": "<= 10% к архивной себестоимости",
            "confirmed_cost_error": "<= 5% к архивной себестоимости",
            "no_tuning": "коэффициенты не менялись; price_basis/архивные цены не импортировались",
        },
        "orders": results,
        "summary": {
            "orders": len(results),
            "within_10": sum(1 for row in results if row["within_10"]),
            "within_5": sum(1 for row in results if row["within_5"]),
            "max_abs_error": max((abs(error) for error in errors), default=None),
            "mean_abs_error": (
                round(sum(abs(error) for error in errors) / len(errors), 4)
                if errors else None
            ),
            "orders_with_missing_prices": sum(
                1 for row in results if row["missing_prices"]
            ),
            "orders_with_unresolved": sum(
                1 for row in results if row["unresolved"]
            ),
            "orders_with_quantity_deviations": sum(
                1 for row in results if row["quantity_deviations"]
            ),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "out": str(OUT),
        "summary": payload["summary"],
        "orders": [
            {
                "id": row["id"],
                "engine_cost": row["engine_cost"],
                "historical_cost": row["historical_cost"],
                "error": row["cost_error"],
                "within_10": row["within_10"],
                "within_5": row["within_5"],
                "unresolved": len(row["unresolved"]),
                "missing": len(row["missing_prices"]),
            }
            for row in results
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
