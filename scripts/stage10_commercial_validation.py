"""Этап 10: коммерческая валидация себестоимости на пяти архивных заказах.

Вход расчёта — только внешние параметры: габариты, состав модулей,
материалы, способ открывания и явные опции. Историческая деталировка и
закупочные строки используются только для сверки и в расчёт не подаются.
Финансовая политика, рабочая БД и оригиналы проектов не изменяются.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.sales_estimate import estimate_sales_kitchen  # noqa: E402
from app.services.sales_filling import propose_kitchen_filling  # noqa: E402
from app.services.sales_manual_order import (  # noqa: E402
    _build_modules_with_meta,
    estimate_manual_order,
)

FIXTURE = ROOT / "tests" / "fixtures" / "stage10" / "archived_orders.json"
REFERENCE = (
    ROOT / "docs" / "sales_rules"
    / "REFERENCE_KITCHEN_REAL_KITCHEN_02_2026-12-16.json"
)
OUT_JSON = ROOT / "docs" / "sales_rules" / "STAGE10_VALIDATION_2026-12-17.json"
DEVIATION_THRESHOLD = 0.05

KIND_MAP = {
    "tall_fridge": "tall_fridge",
    "upper_glass": "upper_glass",
    "upper": "upper_base",
    "lower": "lower_base",
    "lower_oven": "lower_oven",
    "lower_drawers": "drawer_base",
    "lower_sink": "lower_sink",
}


def load_orders() -> list[dict[str, Any]]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data["orders"]


def _reference_modules() -> list[dict[str, Any]]:
    data = json.loads(REFERENCE.read_text(encoding="utf-8"))
    rows = []
    for module in data["modules"]:
        fronts = []
        for front in module.get("fronts") or []:
            kind = str(front.get("kind") or "hinged")
            if kind not in {"hinged", "lift", "drawer"}:
                kind = "hinged"
            item = {
                "id": front.get("id"),
                "kind": kind,
                "width_mm": front.get("width_mm"),
                "height_mm": front.get("height_mm"),
            }
            if front.get("material"):
                item["material"] = front["material"]
            fronts.append(item)
        row: dict[str, Any] = {
            "type": KIND_MAP[module["kind"]],
            "width": module["width_mm"],
            "height": module["height_mm"],
            "depth": module["depth_mm"],
            "shelves": module.get("shelves"),
            "opening": "gola",
        }
        if fronts:
            row["fronts"] = fronts
        rows.append(row)
    return rows


def build_payload(order: dict[str, Any]) -> dict[str, Any]:
    if order.get("reference_configuration"):
        modules = _reference_modules()
    else:
        modules = []
        order_quantity = int(order.get("quantity") or 1)
        for module in order["modules"]:
            for _ in range(order_quantity * int(module.get("quantity") or 1)):
                row = {k: v for k, v in module.items() if k != "quantity"}
                modules.append(deepcopy(row))
    return {
        "room_type": order["room_type"],
        "material": order["material"],
        "zone_type": order["zone_type"],
        "special_wishes": order.get("special_wishes") or "",
        "options": deepcopy(order.get("options") or {}),
        "modules": modules,
    }

def estimate_archive(order: dict[str, Any]) -> dict[str, Any]:
    payload = build_payload(order)
    modules, room_type, warnings = _build_modules_with_meta(payload)
    filling = propose_kitchen_filling(modules, room_type=room_type)
    basis = order["price_basis"]
    options = {**deepcopy(basis.get("options") or {}), **deepcopy(payload.get("options") or {})}
    started = time.perf_counter()
    result = estimate_sales_kitchen(
        modules,
        selected_materials=deepcopy(basis["materials"]),
        selected_hardware=deepcopy(basis["hardware"]),
        price_book=deepcopy(basis["price_book"]),
        zone_type=order["zone_type"],
        filling=filling,
        options=options,
    )
    elapsed = time.perf_counter() - started
    lines = [{
        "kind": line.kind, "name": line.name, "quantity": line.quantity,
        "unit": line.unit, "unit_price": line.unit_price, "amount": line.amount,
        "price_source": line.price_source, "sku": line.sku,
    } for line in result.lines]
    return {
        "cost_price": round(float(result.cost_breakdown.cost_price), 2),
        "line_total": round(sum(line["amount"] for line in lines), 2),
        "lines": lines,
        "missing_prices": list(result.missing_prices),
        "warnings": list(result.warnings),
        "fill_unresolved": filling.get("unresolved"),
        "module_count": len(modules),
        "input_warnings": warnings,
        "elapsed_s": round(elapsed, 4),
    }


def estimate_current(order: dict[str, Any]) -> dict[str, Any]:
    payload = build_payload(order)
    started = time.perf_counter()
    result = estimate_manual_order(payload)
    elapsed = time.perf_counter() - started
    variants = {}
    for tier, variant in result["variants"].items():
        variants[tier] = {
            "label": variant["label"],
            "cost_price": variant["cost_price"],
            "final_cash": variant["final_cash"],
            "final_noncash": variant["final_noncash"],
            "can_issue_kp": variant["can_issue_kp"],
            "missing_prices": variant["missing_prices"],
            "line_total": variant["line_total"],
            "lines_match": variant["lines_match"],
            "lines": variant["lines"],
        }
    return {
        "variants": variants,
        "layout_warnings": result["layout_warnings"],
        "elapsed_s": round(elapsed, 4),
    }


def _engine_category(line: dict[str, Any]) -> str:
    kind = str(line.get("kind") or "")
    name = str(line.get("name") or "").casefold()
    if kind in {"ldsp", "hdf", "countertop", "cutlery_tray",
                "drying_rack", "hygienic_mat", "glass"}:
        return kind
    if kind == "edge":
        if "0,4" in name or "0.4" in name:
            return "edge_04"
        if "0,8" in name or "0.8" in name:
            return "edge_08"
        if "мдф" in name:
            return "edge_facade_1mm"
        return "edge"
    if kind == "facade":
        return "aluminum_kit" if "алюмин" in name else "facade"
    if kind == "hinge":
        return "hinge_glass" if "стекл" in name else "hinge"
    if kind == "led":
        if "лента" in name:
            return "led_strip"
        if "профил" in name:
            return "led_profile"
        if "блок питания" in name:
            return "led_power"
        if "датчик" in name:
            return "led_sensor"
        return "led"
    if kind == "fastener":
        if "конфирмат" in name:
            return "confirmat"
        if "опора" in name:
            return "feet"
        if "подвес" in name:
            return "wall_mount"
        if "цоколь" in name:
            return "plinth"
        if "решётка" in name or "решетка" in name:
            return "ventilation"
        return "fastener"
    if kind == "rod":
        return "rod"
    if kind in {"drawer", "lift", "handle", "gola"}:
        return kind
    return kind or "other"


def _historical_category(line: dict[str, Any]) -> str:
    category = str(line.get("category") or "other")
    return category


def compare(order: dict[str, Any], estimate: dict[str, Any]) -> dict[str, Any]:
    engine: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"quantity": 0.0, "unit": "", "amount": 0.0}
    )
    for line in estimate["lines"]:
        category = _engine_category(line)
        bucket = engine[category]
        bucket["quantity"] += float(line.get("quantity") or 0)
        bucket["unit"] = str(line.get("unit") or bucket["unit"])
        bucket["amount"] += float(line.get("amount") or 0)
    historical: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"quantity": 0.0, "unit": "", "amount": 0.0}
    )
    for line in order["historical"]["lines"]:
        category = _historical_category(line)
        bucket = historical[category]
        bucket["quantity"] += float(line.get("compare_quantity") or 0)
        bucket["unit"] = str(line.get("compare_unit") or bucket["unit"])
        bucket["amount"] += float(line.get("amount") or 0)
    categories = sorted(set(engine) | set(historical))
    rows = []
    for category in categories:
        ours = engine.get(category, {"quantity": 0.0, "unit": "", "amount": 0.0})
        theirs = historical.get(category, {"quantity": 0.0, "unit": "", "amount": 0.0})
        quantity_delta = (
            (ours["quantity"] - theirs["quantity"]) / theirs["quantity"]
            if theirs["quantity"] else None
        )
        cost_delta = (
            (ours["amount"] - theirs["amount"]) / theirs["amount"]
            if theirs["amount"] else None
        )
        quantity_comparable = (
            bool(theirs["unit"]) and (
                not ours["unit"] or ours["unit"] == theirs["unit"]
            )
        )
        flags = []
        if quantity_comparable and quantity_delta is not None and abs(quantity_delta) > DEVIATION_THRESHOLD:
            flags.append("quantity")
        if cost_delta is not None and abs(cost_delta) > DEVIATION_THRESHOLD:
            flags.append("cost")
        if not ours["quantity"] and theirs["quantity"]:
            flags.append("missing_in_calculation")
        if ours["quantity"] and not theirs["quantity"]:
            flags.append("extra_in_calculation")
        rows.append({
            "category": category,
            "engine_quantity": round(ours["quantity"], 3),
            "engine_unit": ours["unit"],
            "engine_amount": round(ours["amount"], 2),
            "historical_quantity": round(theirs["quantity"], 3),
            "historical_unit": theirs["unit"],
            "historical_amount": round(theirs["amount"], 2),
            "quantity_delta": round(quantity_delta, 4) if quantity_delta is not None else None,
            "cost_delta": round(cost_delta, 4) if cost_delta is not None else None,
            "quantity_comparable": quantity_comparable,
            "flags": flags,
        })
    historical_cost = float(order["historical"]["cost_price"] or 0)
    error = (
        (estimate["cost_price"] - historical_cost) / historical_cost
        if historical_cost else None
    )
    return {
        "historical_cost": historical_cost,
        "engine_cost": estimate["cost_price"],
        "cost_error": round(error, 4) if error is not None else None,
        "within_10": error is not None and abs(error) <= 0.10,
        "within_5": error is not None and abs(error) <= 0.05,
        "categories": rows,
        "deviations": [row for row in rows if row["flags"]],
    }


def main() -> int:
    orders = load_orders()
    results = []
    for order in orders:
        estimate = estimate_archive(order)
        comparison = compare(order, estimate)
        current = estimate_current(order)
        standard = current["variants"]["standard"]
        historical_kp_cash = order["historical"].get("kp_cash")
        cash_deviation = (
            (float(standard["final_cash"]) - float(historical_kp_cash))
            / float(historical_kp_cash)
            if historical_kp_cash else None
        )
        results.append({
            "id": order["id"],
            "title": order["title"],
            "source": order["source"],
            "external_input": {
                "room_type": order["room_type"],
                "material": order["material"],
                "options": order["options"],
                "historical_details_used_as_input": False,
                "quantity": order["quantity"],
                "reference_configuration": order.get("reference_configuration"),
            },
            "archive_price_estimate": estimate,
            "comparison": comparison,
            "price_comparison": {
                "historical_kp_cash": historical_kp_cash,
                "current_standard_cost": standard["cost_price"],
                "current_standard_cash": standard["final_cash"],
                "current_standard_noncash": standard["final_noncash"],
                "cash_deviation": round(cash_deviation, 4) if cash_deviation is not None else None,
                "note": (
                    "Текущая цена — предварительный расчёт по действующему прайсу "
                    "и политике; архивная цена — историческое КП."
                ),
            },
            "current_offer": current,
        })
    payload = {
        "schema_version": "stage10-validation-1.0",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "criteria": {
            "preliminary_cost_error": "<= 10% (архивные подтверждённые цены)",
            "confirmed_cost_error": "<= 5% (после сверки категорий)",
            "purchase_spec_complete": "все строки с ценой и количеством, missing=0",
        },
        "orders": results,
        "summary": {
            "orders": len(results),
            "within_10": sum(
                1 for row in results if row["comparison"]["within_10"]
            ),
            "within_5": sum(
                1 for row in results if row["comparison"]["within_5"]
            ),
            "max_abs_error": max(
                (abs(row["comparison"]["cost_error"]) for row in results
                 if row["comparison"]["cost_error"] is not None),
                default=None,
            ),
            "missing_prices_archive": sum(
                len(row["archive_price_estimate"]["missing_prices"])
                for row in results
            ),
            "missing_prices_current_standard": sum(
                len(row["current_offer"]["variants"]["standard"]["missing_prices"])
                for row in results
            ),
        },
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({
        "out": str(OUT_JSON),
        "summary": payload["summary"],
        "orders": [
            {
                "id": row["id"],
                "engine_cost": row["comparison"]["engine_cost"],
                "historical_cost": row["comparison"]["historical_cost"],
                "error": row["comparison"]["cost_error"],
                "within_10": row["comparison"]["within_10"],
                "within_5": row["comparison"]["within_5"],
            }
            for row in results
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
