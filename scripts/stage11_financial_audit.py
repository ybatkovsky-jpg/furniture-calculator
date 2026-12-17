"""Этап 11: финансовая сверка цены с архивными КП.

Скрипт ничего не меняет в финансовой политике. Он раскладывает разницу между
текущей ценой продажи и архивным КП на составляющие: материалы, производство,
проектирование, замер, накладные, монтаж, прибыль, техдиректора, доставку,
безналичную наценку и округление КП. Налоги считаются отдельно: по политике
УСН они не входят в цену клиента.

Входы:
- `tests/fixtures/stage10/archived_orders.json` — пять архивных заказов этапа 10;
- `docs/sales_rules/STAGE10_VALIDATION_2026-12-17.json` — текущие расчёты
  (строки закупки, себестоимость, итог) по действующему прайсу;
- `tests/fixtures/stage11/financial_reconciliation.json` — исторические блоки
  стоимости (`СЕБЕСТОИМОСТЬ → ... → безнал`).

Выход: `docs/sales_rules/STAGE11_FINANCIAL_AUDIT_2026-12-17.json`.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.cost_calc import calculate_cost  # noqa: E402
from app.services.pricing_policy import PricingPolicy  # noqa: E402
from app.services.tax_policy import TaxPolicy  # noqa: E402

STAGE10_FIXTURE = ROOT / "tests" / "fixtures" / "stage10" / "archived_orders.json"
STAGE10_VALIDATION = (
    ROOT / "docs" / "sales_rules" / "STAGE10_VALIDATION_2026-12-17.json"
)
FINANCIAL_FIXTURE = (
    ROOT / "tests" / "fixtures" / "stage11" / "financial_reconciliation.json"
)
OUT = ROOT / "docs" / "sales_rules" / "STAGE11_FINANCIAL_AUDIT_2026-12-17.json"

# Как calc_engine раскладывает строки закупки по компонентам CostBreakdown.
COMPONENT_KINDS: dict[str, tuple[str, ...]] = {
    "material_cost": ("ldsp", "hdf"),
    "edge_cost": ("edge",),
    "facade_cost": ("facade",),
    "hardware_cost": (
        "hinge", "drawer", "handle", "drawer_internal", "push_open", "lift",
    ),
    "glass_cost": ("glass",),
    "lighting_cost": ("led",),
    "countertop_cost": ("countertop",),
    "accessories_cost": (
        "gola", "rod", "bottle_holder", "cutlery_tray", "drying_rack",
        "hygienic_mat",
    ),
    "fastener_cost": ("fastener",),
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def components_from_lines(lines: list[dict[str, Any]]) -> dict[str, float]:
    """Суммы строк закупки по полям CostBreakdown."""
    totals: dict[str, float] = defaultdict(float)
    for line in lines:
        totals[str(line.get("kind") or "other")] += float(line.get("amount") or 0)
    result: dict[str, float] = {}
    for component, kinds in COMPONENT_KINDS.items():
        result[component] = round(sum(totals.get(kind, 0.0) for kind in kinds), 2)
    return result


def current_breakdown(
    lines: list[dict[str, Any]], policy: PricingPolicy
) -> dict[str, Any]:
    """Восстановить CostBreakdown текущего расчёта из строк снимка."""
    kwargs = components_from_lines(lines)
    breakdown = calculate_cost(**kwargs, **policy.as_cost_kwargs())
    return breakdown


def tax_for(revenue: float, expenses: float) -> dict[str, float]:
    tax = TaxPolicy.from_config().calculate(
        revenue=revenue, deductible_expenses=expenses
    )
    return {
        "revenue": round(revenue, 2),
        "deductible_expenses": round(expenses, 2),
        "tax_base": round(tax.tax_base, 2),
        "tax_usn": round(tax.tax_usn, 2),
        "min_tax": round(tax.min_tax, 2),
        "tax_accrual": round(tax.tax_accrual, 2),
        "net_profit": round(tax.net_profit, 2),
    }


def cash_bridge(
    current: dict[str, float],
    historical: dict[str, Any],
) -> dict[str, Any]:
    """Прямой аддитивный мост от текущей наличной цены к исторической."""
    steps = [
        {
            "key": "materials",
            "label": "Материалы, кромка, фасады, фурнитура и комплектующие (себестоимость)",
            "delta": round(
                float(historical["cost_price"]) - float(current["cost_price"]), 2
            ),
        },
        {
            "key": "manufacturing",
            "label": "Производство (изготовление)",
            "delta": round(
                float(historical["manufacturing"]) - float(current["manufacturing"]), 2
            ),
        },
        {
            "key": "installation",
            "label": "Монтаж",
            "delta": round(
                float(historical["installation"]) - float(current["installation"]), 2
            ),
        },
        {
            "key": "measurement",
            "label": "Замер",
            "delta": round(
                float(historical["measurement"]) - float(current["measurement"]), 2
            ),
        },
        {
            "key": "design",
            "label": "Проектирование",
            "delta": round(
                float(historical["design"]) - float(current["design"]), 2
            ),
        },
        {
            "key": "overhead",
            "label": "Накладные / прочие расходы",
            "delta": round(
                float(historical["overhead"]) - float(current["overhead"]), 2
            ),
        },
        {
            "key": "profit",
            "label": "Прибыль",
            "delta": round(
                float(historical["profit"]) - float(current["profit"]), 2
            ),
        },
        {
            "key": "tech_director",
            "label": "Технический директор",
            "delta": round(
                float(historical["tech_director"]) - float(current["tech_director"]), 2
            ),
        },
        {
            "key": "delivery",
            "label": "Доставка клиенту",
            "delta": round(
                float(historical["delivery"]) - float(current["delivery_client"]), 2
            ),
            "note": (
                "В обоих случаях клиенту предъявлено 10 000 ₽. В архиве доставка "
                "входила в базу прибыли, в текущей политике — отдельная строка без "
                "наценки; эффект уже учтён в строках прибыли и техдиректора."
            ),
        },
    ]
    total = round(sum(step["delta"] for step in steps), 2)
    target = float(historical["cash"])
    current_cash = float(current["final_cash"])
    residual = round(target - current_cash - total, 2)
    return {
        "from": round(current_cash, 2),
        "to": round(target, 2),
        "total_delta": round(target - current_cash, 2),
        "steps": steps,
        "steps_sum": total,
        "residual": residual,
        "balanced": abs(residual) <= 1.0,
    }


def historical_tax(historical: dict[str, Any]) -> dict[str, float]:
    """УСН по той же действующей политике, но на исторические суммы."""
    revenue = float(historical["cash"])
    expenses = (
        float(historical["subtotal"])
        + float(historical["delivery"])
        + float(historical["tech_director"])
        + float(historical.get("manager") or 0)
    )
    # В историческом блоке доставка уже входит в subtotal; не считаем её дважды.
    # Формула исторического subtotal в фикстуре — до прибыли, но с доставкой.
    expenses = float(historical["subtotal"]) + float(historical["tech_director"])
    return tax_for(revenue, expenses)


def kp_bridge(historical: dict[str, Any]) -> dict[str, Any]:
    """От исторической наличной цены к цене архивного КП."""
    cash = float(historical["cash"])
    kp = float(historical["kp_cash"])
    markup = float(historical.get("noncash_markup") or 1.13)
    noncash = float(historical["noncash"])
    if abs(kp - cash) < 0.01:
        return {
            "from": cash,
            "to": kp,
            "total_delta": 0.0,
            "steps": [
                {
                    "key": "kp_equals_cash",
                    "label": "КП совпадает с внутренней наличной ценой",
                    "delta": 0.0,
                }
            ],
            "residual": 0.0,
            "balanced": True,
            "noncash_reference": noncash,
        }
    markup_amount = round(cash * (markup - 1), 2)
    rounding = round(kp - cash - markup_amount, 2)
    return {
        "from": cash,
        "to": kp,
        "total_delta": round(kp - cash, 2),
        "steps": [
            {
                "key": "noncash_markup",
                "label": f"Безналичная наценка ×{markup:g}",
                "delta": markup_amount,
            },
            {
                "key": "kp_rounding",
                "label": "Округление цены КП до удобной суммы",
                "delta": rounding,
            },
        ],
        "residual": 0.0,
        "balanced": True,
        "noncash_reference": noncash,
    }


def category_totals(lines: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for line in lines:
        kind = str(line.get("kind") or "other")
        totals[kind] += float(line.get("amount") or 0)
    return {key: round(value, 2) for key, value in totals.items()}


def main() -> int:
    stage10_orders = {
        order["id"]: order
        for order in load_json(STAGE10_FIXTURE)["orders"]
    }
    stage10_validation = {
        order["id"]: order
        for order in load_json(STAGE10_VALIDATION)["orders"]
    }
    financial_orders = {
        order["id"]: order for order in load_json(FINANCIAL_FIXTURE)["orders"]
    }
    policy = PricingPolicy.from_config()
    results = []
    for order_id in ("ARCH-01", "ARCH-02", "ARCH-03", "ARCH-04", "ARCH-05"):
        historical = financial_orders[order_id]["historical"]
        stage10_order = stage10_orders[order_id]
        standard = stage10_validation[order_id]["current_offer"]["variants"]["standard"]
        breakdown = current_breakdown(standard["lines"], policy)
        current = {
            "cost_price": round(breakdown.cost_price, 2),
            "manufacturing": round(breakdown.manufacturing, 2),
            "installation": round(breakdown.installation, 2),
            "measurement": round(breakdown.measurement, 2),
            "design": round(breakdown.design, 2),
            "overhead": round(breakdown.overhead, 2),
            "subtotal": round(breakdown.subtotal, 2),
            "profit": round(breakdown.profit, 2),
            "tech_director": round(breakdown.tech_director, 2),
            "delivery_internal": round(breakdown.delivery_internal, 2),
            "delivery_client": round(breakdown.delivery_client, 2),
            "final_cash": round(breakdown.final_cash, 2),
            "final_noncash": round(breakdown.final_noncash, 2),
            "tax_base": round(breakdown.tax_base, 2),
            "tax_usn": round(breakdown.tax_usn, 2),
            "tax_accrual": round(breakdown.tax_accrual, 2),
            "net_profit": round(breakdown.net_profit, 2),
            "below_cost": bool(breakdown.below_cost),
        }
        # Сверка с сохранённым результатом этапа 10: восстановление из строк
        # не должно менять итог.
        stored_cash = float(standard["final_cash"])
        stored_cost = float(standard["cost_price"])
        current["restored_cash_matches_snapshot"] = (
            abs(current["final_cash"] - stored_cash) <= 1.0
        )
        current["restored_cost_matches_snapshot"] = (
            abs(current["cost_price"] - stored_cost) <= 0.05
        )
        bridge = cash_bridge(current, historical)
        kp = kp_bridge(historical)
        current_tax = tax_for(
            current["final_cash"],
            float(current["subtotal"])
            + float(current["delivery_internal"])
            + float(current["tech_director"]),
        )
        hist_tax = historical_tax(historical)
        current_lines = standard["lines"]
        historical_lines = stage10_order["historical"]["lines"]
        results.append({
            "id": order_id,
            "title": stage10_order["title"],
            "policy_used": {
                "manufacturing_rate": policy.manufacturing_rate,
                "installation_rate": policy.installation_rate,
                "design_rate": policy.design_rate,
                "overhead_rate": policy.overhead_rate,
                "profit_rate": policy.profit_rate,
                "tech_director_rate": policy.tech_director_rate,
                "measurement_fee": policy.measurement_fee,
                "delivery_fee_client": policy.delivery_fee_client,
                "noncash_markup": policy.noncash_markup,
                "version": policy.version,
                "policy_status": policy.policy_status,
            },
            "current": current,
            "historical": historical,
            "price_comparison": {
                "current_cash": current["final_cash"],
                "historical_internal_cash": float(historical["cash"]),
                "historical_kp_cash": float(historical["kp_cash"]),
                "kp_deviation_vs_current": round(
                    (current["final_cash"] - float(historical["kp_cash"]))
                    / float(historical["kp_cash"]),
                    4,
                ),
                "cash_deviation_vs_historical_internal": round(
                    (current["final_cash"] - float(historical["cash"]))
                    / float(historical["cash"]),
                    4,
                ),
            },
            "cash_bridge": bridge,
            "kp_bridge": kp,
            "taxes": {
                "note": (
                    "УСН 15% (доходы минус расходы) — управленческий результат, "
                    "не входит в цену клиента; НДС 0."
                ),
                "current_policy_on_current_price": current_tax,
                "same_tax_policy_on_historical_cash": hist_tax,
                "tax_delta": round(
                    current_tax["tax_accrual"] - hist_tax["tax_accrual"], 2
                ),
            },
            "components": {
                "current": components_from_lines(current_lines),
                "current_line_amounts_by_kind": category_totals(current_lines),
                "historical_line_amounts_by_category": category_totals(
                    [
                        {
                            "kind": line.get("category"),
                            "amount": line.get("amount"),
                        }
                        for line in historical_lines
                    ]
                ),
            },
        })
    payload = {
        "schema_version": "stage11-financial-audit-1.0",
        "generated_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
        "policy_note": (
            "Финансовая политика не изменялась: используются действующие "
            "коэффициенты. Расхождения с архивными КП объясняются исторической "
            "политикой (изготовление 0,9/0,8; монтаж 0,55 себестоимости; прибыль "
            "0,35/0,30; доставка в базе; безнал ×1,13) и округлением КП."
        ),
        "orders": results,
        "summary": {
            "orders": len(results),
            "balanced_bridges": sum(
                1 for row in results if row["cash_bridge"]["balanced"]
            ),
            "snapshot_restored": sum(
                1 for row in results
                if row["current"]["restored_cash_matches_snapshot"]
                and row["current"]["restored_cost_matches_snapshot"]
            ),
            "max_abs_kp_deviation": max(
                abs(row["price_comparison"]["kp_deviation_vs_current"])
                for row in results
            ),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "out": str(OUT),
        "summary": payload["summary"],
        "kp": [
            {
                "id": row["id"],
                "current_cash": row["price_comparison"]["current_cash"],
                "historical_internal_cash": row["price_comparison"]["historical_internal_cash"],
                "historical_kp": row["price_comparison"]["historical_kp_cash"],
                "kp_deviation": row["price_comparison"]["kp_deviation_vs_current"],
                "bridge": row["cash_bridge"],
                "kp_bridge": row["kp_bridge"],
            }
            for row in results
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
