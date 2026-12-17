"""Этап 12: пересчёт десяти архивных заказов и разложение себестоимости.

В пересчёт входят пять заказов этапа 10 и пять holdout-заказов этапа 11.
Расчёт идёт действующим путём продажного контура по текущему прайсу;
коэффициенты финансовой политики не меняются. Для каждого заказа разница
`текущая себестоимость − архивная себестоимость` раскладывается на:

- изменение закупочных цен (при архивных количествах);
- изменение количества материалов (при архивных ценах);
- эффект взаимодействия;
- различие комплектации/состава (несопоставимые единицы, новые или
  отсутствующие позиции);
- справочно — нормативный запас 30 %: листы ЛДСП и кромка.

Выход: `docs/sales_rules/STAGE12_RECALCULATION_2026-12-17.json`.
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

from app.services.sales_estimate import estimate_sales_kitchen  # noqa: E402
from app.services.sales_drawer_selection import (  # noqa: E402
    apply_drawer_selections,
    select_drawer_systems,
)
from app.services.sales_filling import propose_kitchen_filling  # noqa: E402
from app.services.sales_manual_order import (  # noqa: E402
    ZONE_BY_ROOM,
    _build_modules_with_meta,
    _current_hardware_catalog,
    _manual_options,
    _selection,
    _merge_text_payload,
)
from scripts.stage10_commercial_validation import (  # noqa: E402
    _engine_category,
    build_payload,
)
from scripts.stage11_holdout_validation import (  # noqa: E402
    historical_category,
)

STAGE10 = ROOT / "tests" / "fixtures" / "stage10" / "archived_orders.json"
STAGE11 = ROOT / "tests" / "fixtures" / "stage11" / "holdout_orders.json"
OUT = (
    ROOT / "docs" / "sales_rules"
    / "STAGE12_RECALCULATION_2026-12-17.json"
)


def _payload_stage10(order: dict[str, Any]) -> dict[str, Any]:
    return build_payload(order)


def _payload_stage11(order: dict[str, Any]) -> dict[str, Any]:
    return {
        "room_type": order["room_type"],
        "material": order["material"],
        "options": deepcopy(order.get("options") or {}),
        "modules": deepcopy(order["modules"]),
    }


def _run_payload(
    payload: dict[str, Any],
    *,
    tier: str = "standard",
    settings: dict[str, Any] | None = None,
) -> Any:
    payload = _merge_text_payload(deepcopy(payload))
    modules, room_type, _warnings = _build_modules_with_meta(payload)
    material_key = str(payload.get("material") or "lamarty_evogloss")
    zone_type = ZONE_BY_ROOM[room_type]
    catalog = _current_hardware_catalog()
    filling = propose_kitchen_filling(deepcopy(modules), room_type=room_type)
    selections = select_drawer_systems(
        filling["modules"], tier=tier, catalog=catalog
    )
    apply_drawer_selections(filling["modules"], selections)
    materials, hardware, price_book, options = _selection(material_key, tier)
    options = {**options, **_manual_options(payload)}
    return estimate_sales_kitchen(
        modules,
        selected_materials=materials,
        selected_hardware=hardware,
        price_book=price_book,
        zone_type=zone_type,
        filling=filling,
        options=options,
        settings=settings,
    )


def _historical_lines(order: dict[str, Any], source: str) -> dict[tuple[str, str], dict[str, float]]:
    """Свернуть исторические строки в (категория, единица) → количество/сумма."""
    buckets: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"quantity": 0.0, "amount": 0.0}
    )
    for line in order["historical"]["lines"]:
        if source == "stage10":
            category = str(line.get("category") or "other")
            quantity = float(line.get("compare_quantity") or line.get("quantity") or 0)
            unit = str(line.get("compare_unit") or line.get("unit") or "")
            amount = float(line.get("amount") or 0)
        else:
            category = historical_category(line)
            quantity = float(line.get("quantity") or 0)
            unit = str(line.get("unit") or "")
            amount = float(line.get("amount") or 0)
        if category == "led_strip" and "бухт" in unit.casefold():
            quantity *= 5
            unit = "м"
        buckets[(category, unit)]["quantity"] += quantity
        buckets[(category, unit)]["amount"] += amount
    return buckets


def _engine_buckets(lines: list[Any]) -> dict[tuple[str, str], dict[str, float]]:
    buckets: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"quantity": 0.0, "amount": 0.0}
    )
    for line in lines:
        category = _engine_category({
            "kind": line.kind, "name": line.name,
        })
        unit = str(line.unit or "")
        buckets[(category, unit)]["quantity"] += float(line.quantity or 0)
        buckets[(category, unit)]["amount"] += float(line.amount or 0)
    return buckets


def _decompose(
    engine: dict[tuple[str, str], dict[str, float]],
    historical: dict[tuple[str, str], dict[str, float]],
) -> dict[str, Any]:
    price_effect = 0.0
    quantity_effect = 0.0
    interaction = 0.0
    configuration = 0.0
    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for key in sorted(set(engine) | set(historical)):
        ours = engine.get(key, {"quantity": 0.0, "amount": 0.0})
        theirs = historical.get(key, {"quantity": 0.0, "amount": 0.0})
        delta = ours["amount"] - theirs["amount"]
        if key in engine and key in historical and theirs["quantity"] > 0 and ours["quantity"] > 0:
            eng_price = ours["amount"] / ours["quantity"]
            hist_price = theirs["amount"] / theirs["quantity"]
            p_effect = (eng_price - hist_price) * theirs["quantity"]
            q_effect = (ours["quantity"] - theirs["quantity"]) * hist_price
            i_effect = (ours["quantity"] - theirs["quantity"]) * (eng_price - hist_price)
            price_effect += p_effect
            quantity_effect += q_effect
            interaction += i_effect
            matched.append({
                "category": key[0],
                "unit": key[1],
                "engine_quantity": round(ours["quantity"], 3),
                "historical_quantity": round(theirs["quantity"], 3),
                "engine_amount": round(ours["amount"], 2),
                "historical_amount": round(theirs["amount"], 2),
                "price_effect": round(p_effect, 2),
                "quantity_effect": round(q_effect, 2),
                "interaction": round(i_effect, 2),
                "delta": round(delta, 2),
            })
        else:
            configuration += delta
            unmatched.append({
                "category": key[0],
                "unit": key[1],
                "engine_quantity": round(ours["quantity"], 3),
                "historical_quantity": round(theirs["quantity"], 3),
                "engine_amount": round(ours["amount"], 2),
                "historical_amount": round(theirs["amount"], 2),
                "delta": round(delta, 2),
            })
    return {
        "price_effect": round(price_effect, 2),
        "quantity_effect": round(quantity_effect, 2),
        "interaction": round(interaction, 2),
        "configuration_effect": round(configuration, 2),
        "sum_effect": round(
            price_effect + quantity_effect + interaction + configuration, 2
        ),
        "matched": matched,
        "unmatched": unmatched,
    }


def main() -> int:
    stage10 = json.loads(STAGE10.read_text(encoding="utf-8"))["orders"]
    stage11 = json.loads(STAGE11.read_text(encoding="utf-8"))["orders"]
    orders = [
        ("stage10", order, _payload_stage10(order)) for order in stage10
    ] + [
        ("stage11", order, _payload_stage11(order)) for order in stage11
    ]
    results = []
    for source, order, payload in orders:
        result = _run_payload(payload)
        lines = list(result.lines)
        current_cost = round(float(result.cost_breakdown.cost_price), 2)
        historical_cost = round(float(order["historical"]["cost_price"]), 2)
        engine = _engine_buckets(lines)
        historical = _historical_lines(order, source)
        decomposition = _decompose(engine, historical)
        # Нормативный запас: листы ЛДСП — реальный пересчёт с reserve=0;
        # кромка — аналитическая доля 1,3 в метраже строк кромки.
        zero_reserve = _run_payload(
            payload, settings={"sheet_reserve_rate": 0.0}
        )
        zero_reserve_cost = round(
            float(zero_reserve.cost_breakdown.cost_price), 2
        )
        sheet_reserve_effect = round(current_cost - zero_reserve_cost, 2)
        edge_amount = sum(
            float(line.amount or 0)
            for line in lines
            if str(line.kind) in {"edge"}
        )
        edge_reserve_effect = round(edge_amount - edge_amount / 1.3, 2)
        results.append({
            "id": order["id"],
            "source": source,
            "title": order["title"],
            "historical_cost": historical_cost,
            "current_cost": current_cost,
            "delta": round(current_cost - historical_cost, 2),
            "error": round(
                (current_cost - historical_cost) / historical_cost, 4
            ) if historical_cost else None,
            "decomposition": decomposition,
            "reserve": {
                "sheet_reserve_rate": 0.30,
                "cost_without_sheet_reserve": zero_reserve_cost,
                "sheet_reserve_effect": sheet_reserve_effect,
                "edge_reserve_effect_estimate": edge_reserve_effect,
                "total_reserve_effect_estimate": round(
                    sheet_reserve_effect + edge_reserve_effect, 2
                ),
                "note": (
                    "Нормативный запас входит в эффект количества; здесь показан "
                    "справочно. Кромка: доля 1,3 в метраже строк кромки."
                ),
            },
            "missing_prices": list(result.missing_prices),
            "blocking_reason_count": len(result.blocking_reasons),
            "component_lines": [
                {
                    "kind": line.kind,
                    "name": line.name,
                    "quantity": line.quantity,
                    "unit": line.unit,
                    "unit_price": line.unit_price,
                    "amount": line.amount,
                }
                for line in lines
                if line.kind in {
                    "aluminum_frame", "metal_frame", "drawer_internal",
                    "lift", "led",
                }
                or (line.kind == "fastener" and "Уголок цоколя" in line.name)
            ],
            "current_lines": [
                {
                    "kind": line.kind,
                    "name": line.name,
                    "quantity": line.quantity,
                    "unit": line.unit,
                    "unit_price": line.unit_price,
                    "amount": line.amount,
                    "price_source": line.price_source,
                    "reason": line.reason,
                }
                for line in lines
            ],
        })
    payload_out = {
        "schema_version": "stage12-recalculation-1.0",
        "generated_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
        "note": (
            "Десять архивных заказов (5 этапа 10 + 5 holdout этапа 11). "
            "Цены — текущий прайс, коэффициенты политики не менялись. "
            "Ценовой/количественный эффекты посчитаны по сопоставимым "
            "категориям и единицам; несопоставимые позиции и различия состава "
            "отнесены к эффекту комплектации."
        ),
        "orders": results,
        "summary": {
            "orders": len(results),
            "sum_delta": round(sum(r["delta"] for r in results), 2),
            "mean_abs_error": round(
                sum(abs(r["error"]) for r in results if r["error"] is not None)
                / max(1, sum(1 for r in results if r["error"] is not None)),
                4,
            ),
            "balanced": sum(
                1 for r in results
                if abs(r["decomposition"]["sum_effect"] - r["delta"]) <= 0.02
            ),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(payload_out, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({
        "out": str(OUT),
        "summary": payload_out["summary"],
        "orders": [
            {
                "id": r["id"],
                "historical": r["historical_cost"],
                "current": r["current_cost"],
                "delta": r["delta"],
                "error": r["error"],
                "price": r["decomposition"]["price_effect"],
                "quantity": r["decomposition"]["quantity_effect"],
                "interaction": r["decomposition"]["interaction"],
                "configuration": r["decomposition"]["configuration_effect"],
                "reserve_total": r["reserve"]["total_reserve_effect_estimate"],
            }
            for r in results
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
