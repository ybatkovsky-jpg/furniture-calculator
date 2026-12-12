"""Себестоимость 45 шаблонных конфигураций на действующем прайсе.

Считает каждый модуль через `calculate_full_cost` с материалами по умолчанию.
Это проверка, что шаблон вообще считает стоимость и не имеет молчаливых нулей.
Цены и финансовая политика не меняются.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\template_cost_check.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.domain.parametric_templates import TEMPLATES, build_template
from app.services.calc_engine import calculate_full_cost

logger = logging.getLogger("template_cost")

DEFAULT_OUT = Path("docs") / "template_cost_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "template_cost.json"


def _configs() -> list[tuple[str, str, dict[str, Any]]]:
    rows = []
    for key, spec in TEMPLATES.items():
        rows.extend(
            [
                (key, "типовая", {}),
                (
                    key,
                    "изменённая",
                    {
                        "width_mm": spec.width_mm + 200,
                        "height_mm": spec.height_mm + 100,
                    },
                ),
                (
                    key,
                    "граничная",
                    {
                        "width_mm": 1800 if spec.width_mm <= 1200 else 300,
                        "height_mm": 2400 if spec.height_mm < 2000 else 900,
                    },
                ),
            ]
        )
    return rows


def validate_configuration(
    module: dict[str, Any], result: Any
) -> tuple[list[str], float, float, list[str]]:
    """Проверить обязательные компоненты одной конфигурации.

    Возвращает (проблемы, себестоимость, наличка, причины блокировки).
    """
    problems: list[str] = []
    cost = float(result.cost_breakdown.cost_price)
    cash = float(result.cost_breakdown.final_cash)
    doors = int((module.get("facades") or {}).get("count") or 0)
    drawers = int((module.get("drawers") or {}).get("count") or 0)
    reasons = list(result.warnings) + list(result.missing_prices)
    if cost <= 0 or cash <= 0:
        problems.append("нулевая стоимость")
    if result.cost_breakdown.material_cost <= 0:
        problems.append("нулевой материал")
    if result.cost_breakdown.edge_cost <= 0:
        problems.append("нулевая кромка")
    if doors and result.cost_breakdown.facade_cost <= 0:
        problems.append("нулевые фасады при дверях")
    if (doors or drawers) and result.cost_breakdown.hardware_cost <= 0:
        problems.append("нулевая фурнитура")
    if any("Ручки не выбраны" in reason for reason in reasons):
        problems.append("не выбраны обязательные ручки")
    return problems, cost, cash, reasons


def check() -> dict[str, Any]:
    # Комплектные материалы/фурнитура с подтверждёнными характеристиками:
    # EGGER 2750×1830, ПВХ-фасад, ручки и крепёж с ценами.
    from scripts.technological_check import HARDWARE, MATERIALS, PRICE_BOOK

    materials, hardware, price_book = MATERIALS, HARDWARE, PRICE_BOOK
    rows = []
    problems = []
    blocked = 0
    for key, label, overrides in _configs():
        module = build_template(key, **overrides)
        result = calculate_full_cost(
            [module],
            materials,
            hardware,
            [],
            price_book=price_book,
        )
        problems_here, cost, cash, reasons = validate_configuration(module, result)
        problems.extend(f"{key}/{label}: {problem}" for problem in problems_here)
        if not result.can_issue_kp:
            blocked += 1
        rows.append(
            {
                "key": key,
                "label": label,
                "title": TEMPLATES[key].title,
                "width_mm": module["width"],
                "height_mm": module["height"],
                "cost_price": round(cost, 2),
                "final_cash": round(cash, 2),
                "blocking": not result.can_issue_kp,
                "reasons": reasons,
            }
        )
    return {
        "configurations": len(rows),
        "blocked": blocked,
        "rows": rows,
        "problems": problems,
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Себестоимость 45 шаблонных конфигураций — 2026-12-12",
        "",
        (f"Конфигураций: **{report['configurations']}**, проблем: "
        f"**{len(report['problems'])}**, заблокировано КП: "
        f"**{report.get('blocked', 0)}**."),
        "",
        "| Шаблон | Конфигурация | Ш×В | Себестоимость | Наличка | Блокировки |",
        "|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        lines.append(
            f"| {row['title']} | {row['label']} | {row['width_mm']}×"
            f"{row['height_mm']} | {row['cost_price']:.2f} | "
            f"{row['final_cash']:.2f} | {len(row['reasons'])} |"
        )
    lines += [
        "",
        "Проблемы:" if report["problems"] else "Проблем не найдено.",
        *[f"- {problem}" for problem in report["problems"]],
        "",
        ("Блокировки КП — это отсутствующие цены/опции, а не ошибка шаблона. "
        "Финансовая политика и прайс не менялись."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Себестоимость шаблонов")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    report = check()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(
        "Конфигураций: %s; проблем: %s; заблокировано: %s",
        report["configurations"],
        len(report["problems"]),
        report.get("blocked", 0),
    )
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
