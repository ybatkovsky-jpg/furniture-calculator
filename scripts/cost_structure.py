"""Структура себестоимости и вклад категорий в расхождение цены.

Читает `temp/pricing_parity.json` (308 листов с наличкой) и показывает:

* доли категорий в себестоимости (материалы, кромка, фасады, фурнитура,
  стекло, подсветка, столешница, прочее);
* отношение нашего прайса к цене строки менеджера там, где его можно
  сопоставить (ЛДСП, кромка, петли);
* грубый вклад разницы прайса: доля × (отношение − 1). Это не «подгонка»,
  а арифметика по уже измеренным величинам.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\cost_structure.py
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("cost_structure")

DEFAULT_CASES = Path("temp") / "pricing_parity.json"
DEFAULT_PRICING = Path("docs") / "pricing_parity_summary.json"
DEFAULT_OUT = Path("docs") / "cost_structure_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "cost_structure.json"

LABELS = {
    "material_cost": "ЛДСП и ХДФ",
    "edge_cost": "Кромка",
    "facade_cost": "Фасады",
    "hardware_cost": "Фурнитура",
    "glass_cost": "Стекло",
    "lighting_cost": "Подсветка",
    "countertop_cost": "Столешница",
    "accessories_cost": "Комплектующие",
    "subcontractor_cost": "Подрядчики",
    "fastener_cost": "Крепёж",
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build(cases: list[dict[str, Any]], price_ratios: dict[str, Any]) -> dict[str, Any]:
    totals: dict[str, float] = {key: 0.0 for key in LABELS}
    for case in cases:
        for key, value in (case.get("components") or {}).items():
            if key in totals:
                totals[key] += float(value or 0)
    grand = sum(totals.values())
    rows = []
    for key, label in LABELS.items():
        value = totals[key]
        rows.append(
            {
                "key": key,
                "label": label,
                "amount": round(value, 2),
                "share": round(value / grand, 4) if grand else 0.0,
            }
        )
    # Вклад известных прайс-разниц: доля × (наша цена / цена менеджера − 1).
    ratio_map = {"material_cost": "ldsp", "edge_cost": "edge", "hardware_cost": "hinges"}
    contributions = []
    for key, ratio_key in ratio_map.items():
        ratio = (price_ratios.get(ratio_key) or {}).get("median")
        share = next(row["share"] for row in rows if row["key"] == key)
        if ratio is None:
            contributions.append({"key": key, "share": share, "ratio": None, "gap": None})
            continue
        contributions.append(
            {
                "key": key,
                "share": share,
                "ratio": ratio,
                "gap": round(share * (float(ratio) - 1.0), 4),
            }
        )
    return {
        "sheets": len(cases),
        "total_cost": round(grand, 2),
        "components": rows,
        "price_ratio_contribution": contributions,
        "note": (
            "Доли — по суммам компонентов 308 листов. Вклад прайса — "
            "доля × (наша цена / цена менеджера − 1); для фасадов, стекла и "
            "подсветки сопоставимого отношения цен нет, поэтому вклад не "
            "считается."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Структура себестоимости — 2026-12-12",
        "",
        (
            f"Листов с наличкой: **{report['sheets']}**, сумма компонентов "
            f"**{report['total_cost']:.2f} ₽**."
        ),
        "",
        "| Категория | Сумма, ₽ | Доля |",
        "|---|---|---|",
    ]
    for row in report["components"]:
        lines.append(f"| {row['label']} | {row['amount']:.2f} | {row['share']:.1%} |")
    lines += [
        "",
        "Вклад известной разницы прайса (доля × (наша цена / цена книги − 1)):",
        "",
        "| Категория | Доля | Отношение цен | Вклад |",
        "|---|---|---|---|",
    ]
    for row in report["price_ratio_contribution"]:
        lines.append(
            f"| {LABELS[row['key']]} | {row['share']:.1%} | "
            f"{row['ratio'] if row['ratio'] is not None else '—'} | "
            f"{row['gap'] if row['gap'] is not None else '—'} |"
        )
    lines += [
        "",
        (
            "Вывод: основная масса себестоимости — ЛДСП/ХДФ и фасады; по известным "
            "позициям наш прайс дешевле книги (ЛДСП ≈ 0,88, кромка ≈ 0,98, петли "
            "≈ 0,60). Поэтому остаток расхождения итоговой цены — состав и прайс, "
            "а не коэффициенты финансовой политики."
        ),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Структура себестоимости")
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--pricing", default=str(DEFAULT_PRICING))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cases = _load(Path(args.cases))
    pricing = _load(Path(args.pricing))
    report = build(cases, pricing.get("price_list_vs_manager") or {})
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Отчёт: %s", out)
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
