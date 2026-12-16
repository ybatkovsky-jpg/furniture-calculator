"""SALES MVP, этап 5: практическая проверка параметрического калькулятора.

Вход — только внешние параметры заказа (габариты, количество корпусов,
двери/ящики, материал, пожелания). Готовая деталировка и исторические
строки закупки на вход калькулятора не подаются. Они используются только
для сверки результата. Цены читаются из действующей БД-прайса (read-only).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.sales_manual_order import estimate_manual_order  # noqa: E402

OUT_DIR = ROOT / "docs" / "sales_rules"
STAGE4_JSON = OUT_DIR / "SALES_MVP_STAGE4_EXPERIMENT_2026-12-16.json"
GOLDEN_KP = ROOT / "tests" / "fixtures" / "kp_volunteer_golden.json"
EXPERIMENT_JSON = (
    OUT_DIR / "SALES_MVP_STAGE5_PRACTICAL_2026-12-16.json"
)
REPORT_MD = OUT_DIR / "SALES_MVP_STAGE5_REPORT_2026-12-16.md"

ORDERS: dict[str, dict[str, Any]] = {
    "kitchen": {
        "title": "Кухонный гарнитур 3000×1700 H2550",
        "room_type": "kitchen",
        "material": "lamarty_evogloss",
        "overall": {
            "width": 3000, "height": 2550,
            "lower_count": 5, "lower_width": 600,
            "lower_height": 820, "lower_depth": 560,
            "upper_count": 5, "upper_width": 600,
            "upper_height": 720, "upper_depth": 300,
            "penal_count": 2, "penal_width": 600,
            "penal_height": 2100, "penal_depth": 560,
            "doors_lower": 1, "doors_upper": 1, "doors_penal": 2,
        },
        "special_wishes": "без ручек (GOLA)",
    },
    "wardrobe": {
        "title": "Шкаф большой под одежду 2000×550 H2550",
        "room_type": "wardrobe",
        "material": "lamarty_evogloss",
        "overall": {
            "width": 2000, "height": 2550,
            "lower_count": 0, "upper_count": 0,
            "penal_count": 1, "penal_width": 2000,
            "penal_height": 2550, "penal_depth": 550,
            "doors_penal": 4,
            "opening_penal": "hinged",
        },
        "special_wishes": "штанга для длинной одежды",
    },
    "cabinet": {
        "title": "Шкаф для бумаг 1000×450 H2550",
        "room_type": "storage",
        "material": "lamarty_evogloss",
        "overall": {
            "width": 1000, "height": 2550,
            "lower_count": 0, "upper_count": 0,
            "penal_count": 1, "penal_width": 1000,
            "penal_height": 2550, "penal_depth": 450,
            "doors_penal": 2,
            "opening_penal": "hinged",
        },
        "special_wishes": "хранение документов",
    },
}


def _golden() -> dict[str, Any]:
    data = json.loads(GOLDEN_KP.read_text(encoding="utf-8"))
    return {item["title"]: item for item in data["items"]}


def _previous_stage4() -> dict[str, Any]:
    if not STAGE4_JSON.is_file():
        return {}
    data = json.loads(STAGE4_JSON.read_text(encoding="utf-8"))
    return data.get("three_orders") or {}


def _run_order(
    key: str,
    spec: dict[str, Any],
    *,
    golden: dict[str, Any],
    previous: dict[str, Any],
) -> dict[str, Any]:
    payload = {
        "room_type": spec["room_type"],
        "material": spec["material"],
        "overall": spec["overall"],
        "special_wishes": spec["special_wishes"],
    }
    started = time.perf_counter()
    result = estimate_manual_order(payload)
    elapsed = round(time.perf_counter() - started, 4)
    variants = result["variants"]
    standard = variants["standard"]
    historical = golden.get(spec["title"]) or {}
    old = previous.get(key) or {}
    old_cost = old.get("cost_price")
    deviations = {}
    for tier, variant in variants.items():
        deviations[tier] = {
            "line_total": variant["line_total"],
            "lines_match": variant["lines_match"],
            "missing_prices": variant["missing_prices"],
            "can_issue_kp": variant["can_issue_kp"],
        }
    return {
        "title": spec["title"],
        "room_type": spec["room_type"],
        "zone_type": result["room_type"],
        "material": result["material"],
        "input": {
            "external_parameters_only": True,
            "overall": spec["overall"],
            "special_wishes": spec["special_wishes"],
            "ready_details_used_as_input": False,
        },
        "price_source": result["price_source"],
        "layout_warnings": result["layout_warnings"],
        "modules": result["modules"],
        "module_count": len(result["modules"]),
        "variants": variants,
        "checks": deviations,
        "verification": {
            "historical_kp_total_rub": historical.get("kp_total"),
            "historical_kp_unit_rub": historical.get("kp_unit"),
            "previous_stage4_cost_rub": old_cost,
            "standard_cost_deviation_from_stage4_percent": (
                round((standard["cost_price"] - float(old_cost))
                      / float(old_cost) * 100, 2)
                if old_cost else None
            ),
            "detailization_used_only_for_verification": True,
        },
        "elapsed_s": elapsed,
    }


def main() -> int:
    started = time.perf_counter()
    golden = _golden()
    previous = _previous_stage4()
    orders = {
        key: _run_order(key, spec, golden=golden, previous=previous)
        for key, spec in ORDERS.items()
    }
    checks = {
        "three_real_orders": set(orders) == {"kitchen", "wardrobe", "cabinet"},
        "external_parameters_only": all(
            order["input"]["external_parameters_only"]
            and not order["input"]["ready_details_used_as_input"]
            for order in orders.values()
        ),
        "all_variants_have_purchase_lines": all(
            bool(variant["lines"])
            for order in orders.values()
            for variant in order["variants"].values()
        ),
        "all_line_totals_match_cost": all(
            check["lines_match"]
            for order in orders.values()
            for check in order["checks"].values()
        ),
        "no_missing_prices": all(
            not check["missing_prices"]
            for order in orders.values()
            for check in order["checks"].values()
        ),
        "prices_from_current_price_list": all(
            order["price_source"] == "current_price_list"
            for order in orders.values()
        ),
    }
    payload = {
        "schema_version": "sales-mvp-stage5-1.0",
        "status": "practical_calculator_check",
        "note": (
            "Вход — внешние параметры; готовая деталировка/исторические строки "
            "использованы только для сверки. Рабочая БД не изменялась."
        ),
        "orders": orders,
        "checks": checks,
        "script_elapsed_s": round(time.perf_counter() - started, 3),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    EXPERIMENT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        "# SALES MVP — этап 5: практическая проверка",
        "",
        "**Дата:** 2026-12-16",
        "",
        "Вход — только внешние параметры (габариты, количество корпусов, "
        "двери, материал, пожелания). Готовая деталировка и исторические "
        "строки закупки как вход не использовались; они применяются только "
        "для сверки. Рабочая БД, финансовая политика и оригиналы не изменялись.",
        "",
        "## Три архивных заказа",
        "",
        "| Заказ | Модулей | Стандарт, себестоимость | Стандарт, наличные | "
        "Строк закупки | missing |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for order in orders.values():
        standard = order["variants"]["standard"]
        lines.append(
            f"| {order['title']} | {order['module_count']} | "
            f"{standard['cost_price']:,.2f} | {standard['final_cash']:,.2f} | "
            f"{len(standard['lines'])} | {len(standard['missing_prices'])} |"
        )
    lines += [
        "",
        "## Проверки",
        "",
    ]
    for name, value in checks.items():
        lines.append(f"- {name}: {'да' if value else 'нет'}")
    lines += [
        "",
        "## Цены",
        "",
        "Материалы и фурнитура выбраны из активных строк действующего прайса "
        "(`data/furniture.db`, read-only). В JSON для каждого варианта "
        "сохранены `materials_used`/`hardware_used` с id, названием и ценой, "
        "а также полная закупочная спецификация `lines`.",
        "",
        "## Ограничение",
        "",
        "Расчёт остаётся предварительным: `sales_contract_issues` сохраняются "
        "в `blocking_reasons` и не снимаются наличием цены. Это не замена "
        "технологической приёмке и не разрешение на выпуск КП.",
        "",
        f"Машинный результат: `{EXPERIMENT_JSON.name}`.",
        "",
    ]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"checks": checks, "out": str(EXPERIMENT_JSON),
                      "report": str(REPORT_MD)}, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
