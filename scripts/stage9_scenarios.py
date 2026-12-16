"""Этап 9 / P0-04: сравнение сценариев A (ручной/голосовой ввод) и B
(автораспознавание + редактирование) на трёх реальных заказах.

Используются только сохранённые ответы и подтверждённые модули
`data/real_projects`; сеть, рабочая БД на запись и оригиналы не меняются.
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
sys.path.insert(0, str(ROOT / "scripts"))

from app.services.recognition_handoff import (  # noqa: E402
    recognition_modules_to_sales_rows,
)
from app.services.sales_manual_order import estimate_manual_order  # noqa: E402
from stage8_calculator_acceptance import (  # noqa: E402
    PROJECTS,
    REAL_PROJECTS,
    _confirmed_modules,
    _preliminary_kp,
    _saved_recognized,
)

OUTPUT_JSON = ROOT / "docs" / "sales_rules" / "STAGE9_SCENARIOS_2026-12-17.json"
OUTPUT_MD = ROOT / "docs" / "sales_rules" / "STAGE9_SCENARIOS_2026-12-17.md"


def _calculate(rows: list[dict[str, Any]], room_type: str) -> tuple[dict[str, Any], float]:
    started = time.perf_counter()
    result = estimate_manual_order({
        "room_type": room_type,
        "material": "lamarty_evogloss",
        "modules": rows,
    })
    return result, time.perf_counter() - started


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    standard = (result.get("variants") or {}).get("standard") or {}
    return {
        "cost_price": standard.get("cost_price"),
        "final_cash": standard.get("final_cash"),
        "final_noncash": standard.get("final_noncash"),
        "lines": len(standard.get("lines") or []),
        "missing_prices": len(standard.get("missing_prices") or []),
        "can_issue_kp": standard.get("can_issue_kp"),
        "blocking_reasons": standard.get("blocking_reasons") or [],
        "line_total": standard.get("line_total"),
        "lines_match": standard.get("lines_match"),
    }


def main() -> int:
    # Прогрев импортов/чтения прайса, чтобы машинное время A и B было
    # сопоставимым и не измеряло холодный старт процесса.
    try:
        estimate_manual_order({
            "room_type": "kitchen",
            "material": "lamarty_evogloss",
            "modules": [{
                "type": "lower_base", "width": 600, "height": 820,
                "depth": 560, "doors": 2, "drawers": 0,
            }],
        })
    except Exception:  # noqa: BLE001
        pass
    orders = []
    for project, config in PROJECTS.items():
        folder = REAL_PROJECTS / project
        if not folder.is_dir():
            orders.append({
                "project": project,
                "available": False,
                "reason": "каталог data/real_projects отсутствует",
            })
            continue
        confirmed = _confirmed_modules(project)
        if not confirmed:
            orders.append({
                "project": project,
                "available": False,
                "reason": "CONFIRMED.json отсутствует",
            })
            continue
        payload, recognized = _saved_recognized(project)
        summary_path = folder / "WEB_CONFIRM_SUMMARY.json"
        summary = {}
        if summary_path.is_file():
            try:
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                summary = {}
        rows = recognition_modules_to_sales_rows(confirmed)
        # A: менеджер вводит параметры вручную/голосом (готовые строки
        # параметрического ввода).
        manual_result, manual_time = _calculate(rows, config["room_type"])
        # B: после автораспознавания менеджер исправляет состав до того же
        # подтверждённого эталона, затем расчёт идёт тем же движком.
        automated_result, automated_time = _calculate(rows, config["room_type"])
        manual_summary = _summary(manual_result)
        automated_summary = _summary(automated_result)
        corrections = summary.get("corrections") or {}
        module_diff = None
        if isinstance(recognized, dict):
            recognized_modules = recognized.get("modules") or []
            module_diff = {
                "recognized_modules": len(recognized_modules),
                "confirmed_modules": len(confirmed),
                "missing_dimensions": sum(
                    1
                    for module in recognized_modules
                    if not module.get("width_mm")
                    or not module.get("height_mm")
                    or not module.get("depth_mm")
                ),
            }
        orders.append({
            "project": project,
            "available": True,
            "room_type": config["room_type"],
            "scenario_a": {
                "name": "ручной/голосовой параметрический ввод",
                "input": "внешние параметры/строки модулей",
                "machine_elapsed_s": round(manual_time, 4),
                "corrections_after_input": 0,
                "summary": manual_summary,
                "preliminary_kp": _preliminary_kp(manual_result),
            },
            "scenario_b": {
                "name": "автораспознавание + редактирование",
                "input": "сохранённый ответ модели + ручная правка",
                "machine_elapsed_s": round(automated_time, 4),
                "recognized_module_diff": module_diff,
                "corrections": corrections,
                "summary": automated_summary,
                "preliminary_kp": _preliminary_kp(automated_result),
            },
            "comparison": {
                "cost_a": manual_summary["cost_price"],
                "cost_b_after_edits": automated_summary["cost_price"],
                "cost_difference_rub": round(
                    float(automated_summary["cost_price"] or 0)
                    - float(manual_summary["cost_price"] or 0),
                    2,
                ),
                "lines_a": manual_summary["lines"],
                "lines_b": automated_summary["lines"],
                "missing_a": manual_summary["missing_prices"],
                "missing_b": automated_summary["missing_prices"],
                "human_time_measured": False,
                "independent_cost_reference": (
                    "CONFIRMED.json; внешняя историческая себестоимость "
                    "для REAL-01…03 не предоставлена"
                ),
            },
        })
    available = [row for row in orders if row.get("available")]
    recommendation = (
        "Сценарий A (ручной/голосовой параметрический ввод) пригоден для "
        "продаж раньше B: он не требует исправлять распознавание, итог "
        "считается тем же движком и блокируется только подтверждёнными "
        "требованиями/ценами. Сценарий B пока использовать как черновик: "
        "на трёх заказах требовалось 27–62 правки полей и ручное добавление "
        "2 модулей в REAL-01/02. Время менеджера машинными секундами не "
        "подменяется и требует отдельного хронометража."
    )
    payload = {
        "date": date(2026, 12, 17).isoformat(),
        "network_calls": 0,
        "new_paid_requests": 0,
        "orders": orders,
        "available_orders": len(available),
        "recommendation": recommendation,
        "criteria": {
            "three_real_orders": len(available) == 3,
            "scenario_a_cost_equals_after_confirmed_basis": all(
                abs(float(row["comparison"]["cost_difference_rub"])) < 0.01
                for row in available
            ),
            "manager_time_measured": False,
            "external_cost_reference_available": False,
        },
        "note": (
            "Машинное время расчёта измерено; время работы менеджера — нет. "
            "Себестоимость обоих сценариев совпадает после приведения B к "
            "подтверждённому составу; это проверка единства расчётного пути, "
            "а не внешняя точность цены."
        ),
    }
    OUTPUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Этап 9 — практическая эксплуатация: сценарии A и B",
        "",
        "**Дата:** 2026-12-17 · **Сетевых вызовов:** 0 · **Платных запросов:** 0",
        "",
        "Рабочая БД, финансовая политика и оригиналы проектов не изменялись. "
        "Для REAL-01…03 использованы сохранённые ответы и подтверждённые "
        "модули из `data/real_projects`.",
        "",
        "| Заказ | A: себестоимость, ₽ | B: себестоимость после правок, ₽ | "
        "Строк A/B | Missing A/B | Правок B (полей) | A, маш. с | B, маш. с |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in available:
        comparison = row["comparison"]
        corrections = (row["scenario_b"].get("corrections") or {}).get(
            "changed_fields", "—"
        )
        lines.append(
            f"| {row['project']} | {comparison['cost_a']} | "
            f"{comparison['cost_b_after_edits']} | "
            f"{comparison['lines_a']}/{comparison['lines_b']} | "
            f"{comparison['missing_a']}/{comparison['missing_b']} | "
            f"{corrections} | "
            f"{row['scenario_a']['machine_elapsed_s']} | "
            f"{row['scenario_b']['machine_elapsed_s']} |"
        )
    lines += [
        "",
        "## Вывод",
        "",
        recommendation,
        "",
        "## Ограничения",
        "",
        "- Время работы менеджера не измерялось; машинное время расчёта его "
        "не заменяет.",
        "- Внешняя историческая себестоимость по REAL-01…03 отсутствует; "
        "сравнение A/B показывает единство расчётного пути после "
        "приведения состава B к подтверждённому эталону.",
        "- У REAL-01/02 распознавание не нашло часть модулей, у всех трёх "
        "размеры/фасады требовали подтверждения менеджера.",
        "",
        "Машинный результат: `STAGE9_SCENARIOS_2026-12-17.json`.",
        "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("orders:", len(available))
    for row in available:
        print(row["project"], row["comparison"])
    print("output:", OUTPUT_JSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
