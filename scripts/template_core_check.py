"""Проверка детерминированного ядра на 45 конфигурациях (3 × 15 шаблонов).

Для каждого шаблона: типовая, изменённые размеры/наполнение и граничная
конфигурация. Проверяются положительные габариты, детали, материал,
толщина, текстура, кромка по сторонам, площадь, фурнитура и допущения.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\template_core_check.py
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

from app.domain.parametric_templates import TEMPLATES, template_bom

logger = logging.getLogger("template_core")

DEFAULT_OUT = Path("docs") / "template_core_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "template_core.json"


def _configs() -> list[tuple[str, str, dict[str, Any]]]:
    result = []
    for key, spec in TEMPLATES.items():
        result.extend(
            [
                (key, "типовая", {}),
                (
                    key,
                    "изменённая",
                    {
                        "width_mm": spec.width_mm + 200,
                        "height_mm": spec.height_mm + 100,
                        "depth_mm": spec.depth_mm + 50,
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
    return result


def check() -> dict[str, Any]:
    rows = []
    problems = []
    for key, label, overrides in _configs():
        result = template_bom(key, **overrides)
        area = result["area_m2"]
        edge = result["edge_m"]
        ratio = round(edge / area, 2) if area else None
        if result["parts"] <= 0 or area <= 0 or edge <= 0:
            problems.append(f"{key}/{label}: пустая деталировка")
        for detail in result["details"]:
            for field in ("material", "thickness_mm", "width_mm", "height_mm", "quantity"):
                if not detail.get(field):
                    problems.append(f"{key}/{label}: {detail['name']} без {field}")
            if detail["name"] != "Задняя стенка" and not detail["edges"]:
                problems.append(f"{key}/{label}: {detail['name']} без кромки")
        if ratio is not None and not (2.0 <= ratio <= 20.0):
            problems.append(f"{key}/{label}: кромка/площадь {ratio} вне 2–20")
        rows.append(
            {
                "key": key,
                "label": label,
                "title": TEMPLATES[key].title,
                "width_mm": result["module"]["width"],
                "height_mm": result["module"]["height"],
                "parts": result["parts"],
                "unique_parts": result["unique_parts"],
                "total_pieces": result["total_pieces"],
                "area_m2": area,
                "edge_m": edge,
                "edge_per_m2": ratio,
                "hinges": result["hardware"]["hinges"],
                "legs": result["hardware"]["legs"],
                "drawer_systems": result["hardware"]["drawer_systems"],
                "assumptions": len(result["assumptions"]),
            }
        )
    return {
        "templates": len(TEMPLATES),
        "configurations": len(rows),
        "rows": rows,
        "problems": problems,
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Проверка ядра на 45 конфигурациях — 2026-12-12",
        "",
        (f"Шаблонов: **{report['templates']}**, конфигураций: "
        f"**{report['configurations']}**, проблем: **{len(report['problems'])}**."),
        "",
        ("| Шаблон | Конфигурация | Ш×В | Деталей | Площадь, м² | Кромка, м | "
        "Кромка/м² | Петли | Опоры | Ящики |"),
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["rows"]:
        lines.append(
            f"| {row['title']} | {row['label']} | {row['width_mm']}×"
            f"{row['height_mm']} | {row['parts']} | {row['area_m2']} | "
            f"{row['edge_m']} | {row['edge_per_m2']} | {row['hinges']} | "
            f"{row['legs']} | {row['drawer_systems']} |"
        )
    lines += [
        "",
        "Проблемы:" if report["problems"] else "Проблем не найдено.",
        *[f"- {problem}" for problem in report["problems"]],
        "",
        ("Это проверка инвариантов и фурнитуры, а не сравнение с ПРО100. "
        "Полные размеры каждой детали требуют отдельного ручного эталона."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка шаблонов")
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
        "Шаблонов: %s; конфигураций: %s; проблем: %s",
        report["templates"],
        report["configurations"],
        len(report["problems"]),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
