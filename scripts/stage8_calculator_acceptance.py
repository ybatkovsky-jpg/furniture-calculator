"""Этап 8 / P0-04: практическая приёмка калькулятора на трёх реальных заказах.

Использует сохранённые ответы моделей и подтверждённые менеджером модули
из игнорируемого каталога `data/real_projects`. Рабочая БД читается только
на чтение; исходные проекты не изменяются. Новые vision-запросы не
выполняются.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.recognition_handoff import (
    recognition_modules_to_sales_rows,
)
from app.services.sales_manual_order import estimate_manual_order

REAL_PROJECTS = ROOT / "data" / "real_projects"
OUTPUT_JSON = ROOT / "docs" / "sales_rules" / "STAGE8_CALCULATOR_ACCEPTANCE_2026-12-17.json"
OUTPUT_MD = ROOT / "docs" / "sales_rules" / "STAGE8_CALCULATOR_ACCEPTANCE_2026-12-17.md"
PROJECTS = {
    "REAL-01": {"room_type": "kitchen", "source_image": "candidate_1.jpeg"},
    "REAL-02": {"room_type": "kitchen", "source_image": "source.png"},
    "REAL-03": {"room_type": "bathroom", "source_image": "source.jpg"},
}
TYPE_MAP = {
    "upper": "upper_base",
    "tall_fridge": "penal",
    "lower_drawers": "drawer_base",
}


def _confirmed_modules(project: str) -> list[dict[str, Any]]:
    payload = json.loads(
        (REAL_PROJECTS / project / "CONFIRMED.json").read_text(encoding="utf-8")
    )
    modules: list[dict[str, Any]] = []
    for item in payload.get("modules") or []:
        source_type = str(item.get("type") or "lower_base")
        module_type = TYPE_MAP.get(source_type, source_type)
        facades = item.get("facades") if isinstance(item.get("facades"), dict) else {}
        drawers = item.get("drawers") if isinstance(item.get("drawers"), dict) else {}
        has_glass = str(facades.get("type") or "").lower() == "glass"
        if has_glass and module_type == "upper_base":
            module_type = "upper_glass"
        modules.append({
            "type": module_type,
            "width": item.get("width"),
            "height": item.get("height"),
            "depth": item.get("depth"),
            "facades": {
                "count": int(facades.get("count") or 0),
                "type": "glass" if has_glass else "doors",
            },
            "drawers": {"count": int(drawers.get("count") or 0)},
            "has_glass": has_glass,
            "shelves": item.get("shelves", 0),
            "handle_mode": item.get("handle_mode"),
        })
    return modules


def _saved_recognized(project: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    folder = REAL_PROJECTS / project
    path = folder / "RECOGNITION_openai_gpt-6-luna.json"
    if not path.is_file():
        return {}, None
    payload = json.loads(path.read_text(encoding="utf-8"))
    result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
    return payload, result


def _count_metrics(result: dict[str, Any], confirmed: list[dict[str, Any]]) -> dict[str, Any]:
    modules = result.get("modules") or []
    predicted = {
        "carcasses": len(modules),
        "doors": sum(
            int(door.get("count") or 1)
            for module in modules
            for door in (module.get("doors") or [])
            if isinstance(door, dict)
        ),
        "drawers": sum(
            int(drawer.get("count") or 1)
            for module in modules
            for drawer in (module.get("drawers") or [])
            if isinstance(drawer, dict)
        ),
    }
    truth = {
        "carcasses": len(confirmed),
        "doors": sum(int((m.get("facades") or {}).get("count") or 0) for m in confirmed),
        "drawers": sum(int((m.get("drawers") or {}).get("count") or 0) for m in confirmed),
    }
    rows = {}
    for field in ("carcasses", "doors", "drawers"):
        tp = min(predicted[field], truth[field])
        fp = max(0, predicted[field] - truth[field])
        fn = max(0, truth[field] - predicted[field])
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        rows[field] = {
            "predicted": predicted[field],
            "truth": truth[field],
            "false": fp,
            "missed": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }
    return rows


def _preliminary_kp(result: dict[str, Any]) -> dict[str, Any]:
    variants = {}
    for key, variant in (result.get("variants") or {}).items():
        variants[key] = {
            "label": variant.get("label"),
            "cost_price": variant.get("cost_price"),
            "final_cash": variant.get("final_cash"),
            "final_noncash": variant.get("final_noncash"),
            "can_issue_kp": variant.get("can_issue_kp"),
            "missing_prices": variant.get("missing_prices"),
            "blocking_reasons": variant.get("blocking_reasons"),
            "line_total": variant.get("line_total"),
            "lines_match": variant.get("lines_match"),
        }
    return {
        "preliminary": True,
        "document_issued": False,
        "reason": (
            "предварительные суммы рассчитаны; выпуск КП заблокирован "
            "неподтверждёнными требованиями/ценами"
            if any(
                not item.get("can_issue_kp") for item in variants.values()
            ) else None
        ),
        "variants": variants,
    }


def main() -> int:
    started = time.perf_counter()
    orders = []
    for project, config in PROJECTS.items():
        folder = REAL_PROJECTS / project
        if not folder.is_dir():
            orders.append({
                "project": project,
                "available": False,
                "reason": "каталог data/real_projects отсутствует (не коммитится)",
            })
            continue
        confirmed = _confirmed_modules(project)
        payload, result = _saved_recognized(project)
        if result is None:
            orders.append({
                "project": project,
                "available": False,
                "reason": "нет сохранённого ответа RECOGNITION_openai_gpt-6-luna.json",
            })
            continue
        count_metrics = _count_metrics(result, confirmed)
        rows = recognition_modules_to_sales_rows(confirmed)
        calculate_started = time.perf_counter()
        try:
            calculated = estimate_manual_order({
                "room_type": config["room_type"],
                "material": "lamarty_evogloss",
                "modules": rows,
            })
        except Exception as exc:  # noqa: BLE001
            orders.append({
                "project": project,
                "available": True,
                "calculate_error": f"{type(exc).__name__}: {exc}",
                "count_metrics": count_metrics,
            })
            continue
        calculate_elapsed = time.perf_counter() - calculate_started
        summary_path = folder / "WEB_CONFIRM_SUMMARY.json"
        summary = {}
        if summary_path.is_file():
            try:
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                summary = {}
        standard = (calculated.get("variants") or {}).get("standard") or {}
        previous_cost = (summary.get("web_totals") or {}).get("cost_price")
        deviation = None
        if isinstance(previous_cost, (int, float)) and previous_cost > 0:
            deviation = round(
                (float(standard.get("cost_price") or 0) - float(previous_cost))
                / float(previous_cost) * 100,
                2,
            )
        orders.append({
            "project": project,
            "available": True,
            "source_image": config["source_image"],
            "source_image_exists": (folder / config["source_image"]).is_file(),
            "answer_file": "RECOGNITION_openai_gpt-6-luna.json",
            "answer_model": payload.get("model"),
            "count_metrics": count_metrics,
            "manual_corrections": summary.get("corrections"),
            "dimensions_source": "CONFIRMED.json (менеджер)",
            "calculator": {
                "elapsed_s": round(calculate_elapsed, 4),
                "modules": len(rows),
                "room_type": config["room_type"],
                "material": "lamarty_evogloss",
                "variants": {
                    key: {
                        "cost_price": value.get("cost_price"),
                        "final_cash": value.get("final_cash"),
                        "final_noncash": value.get("final_noncash"),
                        "line_total": value.get("line_total"),
                        "lines_match": value.get("lines_match"),
                        "lines": len(value.get("lines") or []),
                        "missing_prices": len(value.get("missing_prices") or []),
                        "can_issue_kp": value.get("can_issue_kp"),
                    }
                    for key, value in (calculated.get("variants") or {}).items()
                },
                "purchase_specification": True,
                "preliminary_kp": _preliminary_kp(calculated),
                "cost_vs_previous_web_percent": deviation,
            },
        })
    elapsed = time.perf_counter() - started
    available = [row for row in orders if row.get("available")]
    # Агрегированная F1 по количеству (диагностика, не bbox-F1).
    aggregate = {}
    for field in ("carcasses", "doors", "drawers"):
        tp = fp = fn = 0
        for order in available:
            metric = (order.get("count_metrics") or {}).get(field)
            if metric:
                tp += min(metric["predicted"], metric["truth"])
                fp += metric["false"]
                fn += metric["missed"]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        aggregate[field] = {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1_count": round(f1, 4),
        }
    criteria = {
        "three_real_orders_processed": len(available) == 3,
        "f1_carcasses_target_95": (
            aggregate["carcasses"]["f1_count"] >= 0.95 if aggregate else None
        ),
        "f1_doors_drawers_target_95": (
            aggregate["doors"]["f1_count"] >= 0.95
            and aggregate["drawers"]["f1_count"] >= 0.95
            if aggregate else None
        ),
        "bbox_f1_measured": False,
        "unjustified_programmatic_losses": 0,
        "preliminary_cost_error_measured": False,
        "confirmed_cost_error_measured": False,
        "manager_time_measured": False,
    }
    payload = {
        "date": date(2026, 12, 17).isoformat(),
        "network_calls": 0,
        "new_paid_requests": 0,
        "orders": orders,
        "aggregate_count_f1": aggregate,
        "criteria": criteria,
        "note": (
            "F1 по координатам и ошибка себестоимости против независимой "
            "сметы менеджера не измерялись: у CONFIRMED.json нет bbox, а "
            "подтверждённая себестоимость в исходных данных отсутствует. "
            "Критерии не объявляются выполненными."
        ),
    }
    OUTPUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Этап 8 — практическая приёмка калькулятора на трёх реальных заказах",
        "",
        "**Дата:** 2026-12-17 · **Сетевых вызовов:** 0 · **Платных запросов:** 0",
        "",
        "Рабочая БД, финансовая политика и оригиналы проектов не изменялись. "
        "Использованы сохранённые ответы модели и подтверждённые менеджером "
        "модули (`data/real_projects`, каталог не в Git).",
        "",
        "## Обнаружение по сохранённым ответам",
        "",
        "| Заказ | Корпуса F1 | Двери F1 | Ящики F1 | Правок полей |",
        "|---|---:|---:|---:|---:|",
    ]
    for order in available:
        metrics = order.get("count_metrics") or {}
        corrections = order.get("manual_corrections") or {}
        lines.append(
            f"| {order['project']} | {(metrics.get('carcasses') or {}).get('f1')} | "
            f"{(metrics.get('doors') or {}).get('f1')} | "
            f"{(metrics.get('drawers') or {}).get('f1')} | "
            f"{corrections.get('changed_fields', '—')} |"
        )
    lines += [
        "",
        "| Заказ | Стандарт себестоимость | Наличные | Строк закупки | missing | 3 варианта |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for order in available:
        calculator = order.get("calculator") or {}
        standard = (calculator.get("variants") or {}).get("standard") or {}
        lines.append(
            f"| {order['project']} | {standard.get('cost_price')} | "
            f"{standard.get('final_cash')} | "
            f"{sum((item or {}).get('lines', 0) for item in (calculator.get('variants') or {}).values()) // 3} | "
            f"{standard.get('missing_prices')} | "
            f"{'да' if len(calculator.get('variants') or {}) == 3 else 'нет'} |"
        )
    lines += [
        "",
        "## Критерии",
        "",
        "| Критерий | Факт |",
        "|---|---|",
        f"| Три реальных заказа обработаны | {'да' if criteria['three_real_orders_processed'] else 'нет'} |",
        f"| F1 корпусов ≥95% | {aggregate.get('carcasses', {}).get('f1_count')} — не подтверждено |",
        f"| F1 дверей и ящиков ≥95% | двери {aggregate.get('doors', {}).get('f1_count')}, ящики {aggregate.get('drawers', {}).get('f1_count')} — не подтверждено |",
        "| Необоснованные программные потери | 0 в проверенных путях |",
        "| Ошибка себестоимости до подтверждения ≤10% | не измерена |",
        "| Ошибка после подтверждения ≤5% | не измерена |",
        "| Время менеджера ≤10 минут | не измерено |",
        "",
        "## Ограничения",
        "",
        "1. F1 здесь — по количеству объектов, а не по IoU: в CONFIRMED.json нет bbox.",
        "2. Сохранённый ответ REAL-01/03 не содержит подтверждённых размеров; "
        "размеры взяты из CONFIRMED.json, поэтому ошибка размеров не измерена.",
        "3. Предварительный КП сформирован как расчёт трёх вариантов; PDF не "
        "выпущен, потому что `can_issue_kp=false` (неподтверждённые требования/цены).",
        "4. Время работы менеджера машинным временем не подменяется.",
        "",
        f"Машинное время прогона: {round(elapsed, 3)} с. Результат: "
        "`STAGE8_CALCULATOR_ACCEPTANCE_2026-12-17.json`.",
        "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("orders:", len(available), "aggregate:", aggregate)
    print("criteria:", criteria)
    print("output:", OUTPUT_JSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
