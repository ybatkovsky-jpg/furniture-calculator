"""Сверка пяти технологических эталонов с расчётным ядром (P1.7).

Эталон — `tests/fixtures/technological_reference.json`, посчитанный отдельными
формулами. Здесь тот же шкаф считается через `calculate_full_cost` и
сравнивается построчно/по стоимости. Exit 1, если ошибка >5 %, есть
блокировка КП или пропущены обязательные компоненты.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\technological_check.py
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

from app.services.calc_engine import calculate_full_cost

logger = logging.getLogger("technological_check")

DEFAULT_REFERENCE = Path("tests") / "fixtures" / "technological_reference.json"
DEFAULT_OUT = Path("docs") / "technological_check_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "technological_check.json"

MATERIALS = {
    "ldsp": {
        "name": "EGGER ЛДСП",
        "price": 6650.0,
        "price_unit": "лист",
        "thickness_mm": 16.0,
        "brand": "EGGER",
        "sheet_width_mm": 2800,
        "sheet_height_mm": 2070,
    },
    "facades": {
        "name": "ФАСАДЫ ПВХ ЭФТРИ",
        "price": 4751.0,
        "price_unit": "м²",
        "thickness_mm": 18.0,
    },
    "edge": {"name": "EGGER 0,8*19", "price": 34.0, "price_unit": "м", "thickness_mm": 0.8},
}
HARDWARE = {
    "hinges": {"name": "Петля EVO", "price": 165.0},
    "handles": {"name": "Ручка торцевая", "price": 550.0},
    "drawers": {"name": "Ящик СТАРТ", "price": 1656.0},
}
PRICE_BOOK = {
    "hdf": 1380.0,
    "plinth": 1500.0,
    "adjustable_feet": 50.0,
    "confirmat": 2.0,
    "wall_mount": 120.0,
    "edge_0.4": 17.5,
}


def _bom_areas(bom: list[Any]) -> dict[str, float]:
    result = {"ЛДСП": 0.0, "ХДФ": 0.0, "МДФ": 0.0}
    for module in bom:
        for line in module.lines:
            if line.material in result:
                result[line.material] += (
                    line.width_mm * line.height_mm * line.quantity / 1_000_000
                )
    return {key: round(value, 4) for key, value in result.items()}


def check(reference: dict[str, Any]) -> dict[str, Any]:
    rows = []
    problems = []
    products = list(reference.get("products") or []) + list(
        reference.get("additional_products") or []
    )
    for product in products:
        module = dict(product["module"])
        if module.get("facades"):
            module["facades"] = {**module["facades"], "type": "pvh"}
        result = calculate_full_cost(
            [module], MATERIALS, HARDWARE, [], price_book=PRICE_BOOK
        )
        cost = float(result.cost_breakdown.cost_price)
        expected = float(product["cost_price"])
        error = abs(cost - expected) / expected if expected else None
        if error is None or error > 0.10:
            problems.append(f"{product['id']}: ошибка стоимости {error}")
        if not result.can_issue_kp:
            problems.append(f"{product['id']}: КП заблокировано")
        if result.missing_prices:
            problems.append(f"{product['id']}: нет цен {result.missing_prices}")
        bom = _bom_areas(result.bom)
        rows.append(
            {
                "id": product["id"],
                "title": product["title"],
                "expected_cost": expected,
                "program_cost": round(cost, 2),
                "error": round(error, 4) if error is not None else None,
                "can_issue_kp": result.can_issue_kp,
                "missing": list(result.missing_prices),
                "expected_ldsp_m2": product["area_ldsp_m2"],
                "program_ldsp_m2": bom["ЛДСП"],
                "expected_facade_m2": product["area_facade_m2"],
                "program_facade_m2": bom["МДФ"],
                "expected_hinges": product["hardware"]["hinges"],
                "program_hinges": getattr(result.hardware_calc, "hinges_total", None),
            }
        )
    errors = [row["error"] for row in rows if row["error"] is not None]
    mean_error = sum(errors) / len(errors) if errors else None
    max_error = max(errors) if errors else None
    if mean_error is None or mean_error > 0.05:
        problems.append(f"средняя ошибка {mean_error}")
    return {
        "products": rows,
        "problems": problems,
        "initial": len(reference.get("products") or []),
        "additional": len(reference.get("additional_products") or []),
        "mean_error": round(mean_error, 4) if mean_error is not None else None,
        "max_error": round(max_error, 4) if max_error is not None else None,
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Технологические эталоны — 2026-12-12",
        "",
        (f"Изделий: **{len(report['products'])}**, проблем: "
        f"**{len(report['problems'])}**."),
        "",
        "| Изделие | Эталон | Программа | Ошибка | КП | ЛДСП эт./прогр. | Фасад эт./прогр. | Петли эт./прогр. |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in report["products"]:
        lines.append(
            f"| {row['title']} | {row['expected_cost']:.2f} | "
            f"{row['program_cost']:.2f} | {row['error']:.1%} | "
            f"{'да' if row['can_issue_kp'] else 'нет'} | "
            f"{row['expected_ldsp_m2']}/{row['program_ldsp_m2']} | "
            f"{row['expected_facade_m2']}/{row['program_facade_m2']} | "
            f"{row['expected_hinges']}/{row['program_hinges']} |"
        )
    lines += [
        "",
        "Проблемы:" if report["problems"] else "Проблем не найдено.",
        *[f"- {problem}" for problem in report["problems"]],
        "",
        "Эталоны синтетические, не реальные заказы. Цены — базовый прайс.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сверка технологических эталонов")
    parser.add_argument("--reference", default=str(DEFAULT_REFERENCE))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    reference = json.loads(Path(args.reference).read_text(encoding="utf-8-sig"))
    report = check(reference)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Изделий: %s; проблем: %s", len(report["products"]), len(report["problems"]))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
