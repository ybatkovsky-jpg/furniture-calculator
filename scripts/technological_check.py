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
        "sheet_width_mm": 2750,
        "sheet_height_mm": 1830,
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
    "lift_mechanism": 7200.0,
    "edge_0.4": 17.5,
}


def _compare_parts(product: dict[str, Any], bom: list[Any]) -> list[str]:
    """Поэлементно: имя, размеры, количество, материал."""
    problems = []
    program = {}
    parts_by_name = {}
    for module in bom:
        for line in module.lines:
            program.setdefault(line.part, []).append(line)
        for part in getattr(module, "parts", []):
            parts_by_name.setdefault(part.name, part)
    for ref in product["parts"]:
        name = ref["name"]
        lines = program.get(name)
        if not lines:
            problems.append(f"{product['id']}: нет детали {name}")
            continue
        line = lines[0]
        if int(line.quantity) != int(ref["quantity"]):
            problems.append(f"{product['id']}/{name}: количество {line.quantity} != {ref['quantity']}")
        if int(line.width_mm) != round(ref["width_mm"]):
            problems.append(f"{product['id']}/{name}: ширина {line.width_mm} != {ref['width_mm']}")
        if int(line.height_mm) != round(ref["height_mm"]):
            problems.append(f"{product['id']}/{name}: высота {line.height_mm} != {ref['height_mm']}")
        if abs(float(line.thickness_mm) - float(ref["thickness_mm"])) > 0.01:
            problems.append(
                f"{product['id']}/{name}: толщина {line.thickness_mm} != {ref['thickness_mm']}"
            )
        expected_sides = set(ref.get("edges") or [])
        if "all" in expected_sides:
            expected_sides = {"front", "back", "left", "right"}
        visible = {
            operation.side: operation.length_mm
            for operation in getattr(parts_by_name.get(name), "edge_operations", [])
            if float(operation.thickness_mm) >= 0.75
        }
        missing_sides = expected_sides - set(visible)
        if missing_sides:
            problems.append(
                f"{product['id']}/{name}: нет кромки 0,8 на {sorted(missing_sides)}"
            )
        part = parts_by_name.get(name)
        for side in expected_sides & set(visible):
            expected_length = (
                float(part.width_mm)
                if side in {"front", "back"}
                else float(part.height_mm)
            )
            if abs(float(visible[side]) - expected_length) > 2:
                problems.append(
                    f"{product['id']}/{name}: кромка {side} "
                    f"{visible[side]} != {expected_length}"
                )
        program_material = str(line.material)
        expected_material = str(ref["material"])
        if program_material in {"pvh", "doors"}:
            program_material = "МДФ"
        if program_material != expected_material:
            problems.append(
                f"{product['id']}/{name}: материал {program_material} != {expected_material}"
            )
    expected_names = {part["name"] for part in product["parts"]}
    extra = set(program) - expected_names
    if extra:
        problems.append(f"{product['id']}: лишние детали {sorted(extra)}")
    return problems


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
        part_problems = _compare_parts(product, result.bom)
        problems.extend(part_problems)
        program_sheets = getattr(result.sheets_calc, "ldsp_sheets", None)
        if program_sheets is not None and int(program_sheets) != int(product["ldsp_sheets"]):
            problems.append(
                f"{product['id']}: листы ЛДСП {program_sheets} != {product['ldsp_sheets']}"
            )
        if int(result.hdf_sheets) != int(product["hdf_sheets"]):
            problems.append(
                f"{product['id']}: листы ХДФ {result.hdf_sheets} != {product['hdf_sheets']}"
            )
        if int(getattr(result.hardware_calc, "hinges_total", 0)) != int(
            product["hardware"]["hinges"]
        ):
            problems.append(
                f"{product['id']}: петли {result.hardware_calc.hinges_total} != "
                f"{product['hardware']['hinges']}"
            )
        if int(getattr(result.hardware_calc, "drawers_total", 0)) != int(
            product["hardware"]["drawer_systems"]
        ):
            problems.append(
                f"{product['id']}: ящики {result.hardware_calc.drawers_total} != "
                f"{product['hardware']['drawer_systems']}"
            )
        nesting = result.nesting
        ldsp_layouts = [
            layout for layout in nesting.layouts if layout.material == "ЛДСП"
        ]
        hdf_layouts = [
            layout for layout in nesting.layouts if layout.material == "ХДФ"
        ]
        if nesting.unplaced:
            problems.append(
                f"{product['id']}: раскрой не разместил {len(nesting.unplaced)} деталей"
            )
        if len(ldsp_layouts) > int(product["ldsp_sheets"]):
            problems.append(
                f"{product['id']}: раскрой ЛДСП {len(ldsp_layouts)} листов > "
                f"по площади {product['ldsp_sheets']} — площадь занижена"
            )
        if len(hdf_layouts) > int(product["hdf_sheets"]):
            problems.append(
                f"{product['id']}: раскрой ХДФ {len(hdf_layouts)} листов > "
                f"по площади {product['hdf_sheets']} — площадь занижена"
            )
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
                "program_ldsp_sheets": len(ldsp_layouts),
                "program_hdf_sheets": len(hdf_layouts),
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
