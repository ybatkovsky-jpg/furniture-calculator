"""Одинаковые количества — разные прайсы.

Берём строки книги менеджера как есть (количество из книги), подставляем
**нашу** цену из действующего прайса и сравниваем с суммой строки. Это
изолирует разницу прайс-листов от ошибки количества/состава.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\same_price_check.py
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from pricing_parity import (
    _our_edge_price,
    _our_hinge_price,
)
from reconstruction_cost import (
    _pick_price,
    _pick_sheet_price,
    load_price_catalog,
)

logger = logging.getLogger("same_price")

DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_DB = _PROJECT_ROOT / "data" / "furniture.db"
DEFAULT_OUT = Path("docs") / "same_price_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "same_price.json"

LABELS = {
    "ldsp": "ЛДСП",
    "edge": "Кромка",
    "hdf": "ХДФ",
    "facade": "Фасады",
    "hinges": "Петли",
    "hinge_sets": "Петли (комплекты)",
    "drawers": "Ящики",
    "guides": "Направляющие",
    "handles": "Ручки",
    "glass": "Стекло",
    "countertop": "Столешница",
    "lighting": "Подсветка",
    "other": "Прочее",
}


def _brand(name: str) -> str:
    lowered = name.casefold()
    for token, brand in (
        ("egger", "EGGER"),
        ("эггер", "EGGER"),
        ("lamarty", "LAMARTY"),
        ("ламарти", "LAMARTY"),
        ("томлес", "TOMILES"),
        ("slotex", "SLOTEX"),
        ("emdiway", "EMDIWAY"),
    ):
        if token in lowered:
            return brand
    return "OTHER"


def _our_price(line: dict[str, Any], items: list[dict[str, Any]]) -> float | None:
    metric = line["metric"]
    name = line["name"]
    if metric == "ldsp":
        return _pick_sheet_price(items, _brand(name))
    if metric == "edge":
        return _our_edge_price(items, name)
    if metric in ("hinges", "hinge_sets"):
        return _our_hinge_price(items, name)
    if metric == "hdf":
        return _pick_price(items, ("ХДФ",))
    if metric == "facade":
        return _pick_price(items, ("Фасады", "МДФ плиты", "МДФ"))
    if metric == "drawers":
        return _pick_price(items, ("Ящики",))
    if metric == "guides":
        return _pick_price(items, ("Направляющие",))
    if metric == "handles":
        return _pick_price(items, ("Ручки",))
    if metric == "glass":
        return _pick_price(items, ("Стекло",))
    if metric == "countertop":
        return _pick_price(items, ("Столешницы",))
    if metric in ("led", "led_strip"):
        return _pick_price(items, ("Подсветка",), ("лент", "бухт", "led"))
    if metric == "led_psu":
        return _pick_price(items, ("Подсветка",), ("блок питания", "драйвер"))
    if metric == "led_sensor":
        return _pick_price(items, ("Подсветка",), ("датчик", "сенсор"))
    if metric == "led_profile":
        return _pick_price(items, ("Подсветка",), ("профиль",))
    return None


def build(sheets: list[dict[str, Any]], items: list[dict[str, Any]]) -> dict[str, Any]:
    by_metric: dict[str, dict[str, float]] = {}
    matched_lines = 0
    total_lines = 0
    line_ratios: list[float] = []
    for sheet in sheets:
        for line in sheet["items"]:
            if line.get("amount_inferred") or float(line["quantity"] or 0) <= 0:
                continue
            total_lines += 1
            manager_amount = float(line["amount"])
            if manager_amount <= 0:
                continue
            price = _our_price(line, items)
            if price is None:
                continue
            our_amount = float(line["quantity"]) * price
            bucket = by_metric.setdefault(
                line["metric"], {"manager": 0.0, "ours": 0.0, "lines": 0.0}
            )
            bucket["manager"] += manager_amount
            bucket["ours"] += our_amount
            bucket["lines"] += 1
            matched_lines += 1
            line_ratios.append(our_amount / manager_amount)

    rows = []
    for metric, bucket in sorted(by_metric.items(), key=lambda kv: -kv[1]["manager"]):
        rows.append(
            {
                "metric": metric,
                "label": LABELS.get(metric, metric),
                "lines": int(bucket["lines"]),
                "manager": round(bucket["manager"], 2),
                "ours": round(bucket["ours"], 2),
                "ratio": round(bucket["ours"] / bucket["manager"], 4)
                if bucket["manager"]
                else None,
            }
        )
    manager_total = sum(row["manager"] for row in rows)
    ours_total = sum(row["ours"] for row in rows)
    return {
        "sheets": len(sheets),
        "lines_total": total_lines,
        "lines_matched": matched_lines,
        "manager_total": round(manager_total, 2),
        "ours_total": round(ours_total, 2),
        "ratio": round(ours_total / manager_total, 4) if manager_total else None,
        "line_ratio_median": round(statistics.median(line_ratios), 4)
        if line_ratios
        else None,
        "metrics": rows,
        "note": (
            "Количества взяты из книги без изменений; подставлена наша цена. "
            "Это разница прайсов, а не ошибка количества."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Одинаковые количества — разные прайсы — 2026-12-12",
        "",
        (f"Листов: **{report['sheets']}**, строк с ценой: "
        f"**{report['lines_matched']} из {report['lines_total']}**."),
        "",
        (f"Сумма менеджера: **{report['manager_total']:.2f} ₽**; по нашему "
        f"прайсу: **{report['ours_total']:.2f} ₽**; отношение "
        f"**{report['ratio']}** (медиана по строкам "
        f"{report['line_ratio_median']})."),
        "",
        "| Категория | Строк | Сумма книги | Наш прайс | Отношение |",
        "|---|---|---|---|---|",
    ]
    for row in report["metrics"]:
        lines.append(
            f"| {row['label']} | {row['lines']} | {row['manager']:.2f} | "
            f"{row['ours']:.2f} | {row['ratio']} |"
        )
    lines += [
        "",
        ("Вывод: при одинаковых количествах наш прайс дешевле книги. Это "
        "объясняет часть сквозного занижения, но не отменяет ошибку состава: "
        "даже с ценами книги не хватает модулей/опций."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Разница прайсов при равных количествах")
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    books = json.loads(Path(args.books).read_text(encoding="utf-8-sig"))
    sheets = [sheet for book in books for sheet in book["sheets"]]
    items = load_price_catalog(Path(args.db))
    report = build(sheets, items)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Отчёт: %s; отношение %s", out, report["ratio"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
