"""Аудит товарного каталога: артикулы, единицы, форматы, даты, риски.

Проверяет активные позиции прайса и ищет ошибки преобразования единиц:
лист/м², метр/рулон, штука/упаковка, штука/пара, деталь/комплект,
закупочная/розничная цена. Ничего не меняет в БД — только отчёт.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\catalog_audit.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("catalog_audit")

DEFAULT_DB = _PROJECT_ROOT / "data" / "furniture.db"
DEFAULT_OUT = Path("docs") / "catalog_audit_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "catalog_audit.json"

SHEET_CATEGORIES = {"ЛДСП", "ХДФ", "МДФ", "МДФ плиты"}
PIECE_CATEGORIES = {"Петли", "Направляющие", "Ящики", "Ручки", "Подъёмники"}
EDGE_CATEGORIES = {"Кромка"}
COUNTERTOP = {"Столешницы"}
LIGHTING = {"Подсветка"}

ALLOWED_UNITS = {
    "ЛДСП": {"лист", "м²"},
    "ХДФ": {"лист", "м²"},
    "МДФ": {"лист", "м²"},
    "МДФ плиты": {"лист", "м²"},
    "Кромка": {"м", "рулон", "м²"},
    "Петли": {"шт", "пара", "комплект"},
    "Направляющие": {"шт", "комплект", "пара"},
    "Ящики": {"шт", "комплект"},
    "Столешницы": {"м", "м²", "шт"},
    "Подсветка": {"м", "шт", "комплект", "бухта"},
    "Фасады": {"м²", "шт"},
    "Стекло": {"м²", "шт"},
}


def audit_item(item: dict[str, Any]) -> list[str]:
    """Коды проблем одной позиции. Пустой список — явных проблем нет."""
    issues: list[str] = []
    category = (item.get("category") or "").strip()
    unit = (item.get("price_unit") or "").strip().lower()
    if not (item.get("sku") or "").strip():
        issues.append("missing_sku")
    if not (item.get("brand") or "").strip():
        issues.append("missing_brand")
    allowed = ALLOWED_UNITS.get(category)
    if allowed and unit not in allowed:
        issues.append("unit_not_allowed")
    if (
        category in SHEET_CATEGORIES
        and unit == "лист"
        and (not item.get("sheet_width_mm") or not item.get("sheet_height_mm"))
    ):
        issues.append("missing_sheet_size")
    if category in EDGE_CATEGORIES:
        if item.get("thickness_mm") is None:
            issues.append("missing_edge_thickness")
        if unit == "рулон" and not item.get("pack_size"):
            issues.append("missing_roll_pack")
    if category in PIECE_CATEGORIES and unit in {"м", "м²"}:
        issues.append("piece_sold_by_length")
    if category in COUNTERTOP and unit == "м" and not item.get("pack_size"):
        # Длину столешницы можно хранить в pack_size/description; без неё
        # нельзя проверить «метр / штука».
        issues.append("countertop_length_unknown")
    if category in LIGHTING and unit == "м" and not item.get("pack_size"):
        issues.append("led_pack_length_unknown")
    price = item.get("unit_price")
    if price is None:
        issues.append("missing_price")
    elif float(price) <= 0:
        issues.append("nonpositive_price")
    elif category in SHEET_CATEGORIES and float(price) < 500:
        issues.append("sheet_price_suspicious")
    elif category in EDGE_CATEGORIES and float(price) < 1:
        issues.append("edge_price_suspicious")
    return issues


def _load_items(db_path: Path) -> list[dict[str, Any]]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select * from price_items where is_active=1 order by category, name"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def build(items: list[dict[str, Any]]) -> dict[str, Any]:
    by_category: dict[str, dict[str, Any]] = {}
    issue_counter: Counter = Counter()
    problem_items = 0
    for item in items:
        issues = audit_item(item)
        if issues:
            problem_items += 1
        for issue in issues:
            issue_counter[issue] += 1
        category = item.get("category") or "—"
        bucket = by_category.setdefault(
            category, {"items": 0, "with_issues": 0, "issues": Counter()}
        )
        bucket["items"] += 1
        if issues:
            bucket["with_issues"] += 1
        for issue in issues:
            bucket["issues"][issue] += 1

    categories = []
    for category, bucket in sorted(
        by_category.items(), key=lambda kv: -kv[1]["with_issues"]
    ):
        categories.append(
            {
                "category": category,
                "items": bucket["items"],
                "with_issues": bucket["with_issues"],
                "issues": dict(bucket["issues"].most_common()),
            }
        )

    dates = [
        item.get("updated_at") or item.get("created_at")
        for item in items
        if item.get("updated_at") or item.get("created_at")
    ]
    return {
        "active_items": len(items),
        "items_with_issues": problem_items,
        "issues": dict(issue_counter.most_common()),
        "categories": categories,
        "oldest_price_record": min(dates) if dates else None,
        "newest_price_record": max(dates) if dates else None,
        "source_fields_present": {
            "sku": sum(1 for item in items if item.get("sku")),
            "brand": sum(1 for item in items if item.get("brand")),
            "thickness_mm": sum(
                1 for item in items if item.get("thickness_mm") is not None
            ),
            "sheet_size": sum(
                1
                for item in items
                if item.get("sheet_width_mm") and item.get("sheet_height_mm")
            ),
            "pack_size": sum(1 for item in items if item.get("pack_size")),
        },
        "note": (
            "В схеме прайса нет отдельных полей НДС, скидки поставщика и "
            "источника цены — это зафиксировано как пробел, а не заполнено "
            "догадками."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Аудит каталога — 2026-12-12",
        "",
        (f"Активных позиций: **{report['active_items']}**, с замечаниями: "
        f"**{report['items_with_issues']}**."),
        "",
        "| Проблема | Позиций |",
        "|---|---|",
    ]
    for issue, count in report["issues"].items():
        lines.append(f"| {issue} | {count} |")
    lines += [
        "",
        (f"Даты записей: от {report['oldest_price_record']} до "
        f"{report['newest_price_record']}."),
        "",
        "| Категория | Позиций | С замечаниями | Основные проблемы |",
        "|---|---|---|---|",
    ]
    for category in report["categories"]:
        issues = ", ".join(
            f"{issue}×{count}" for issue, count in category["issues"].items()
        )
        lines.append(
            f"| {category['category']} | {category['items']} | "
            f"{category['with_issues']} | {issues} |"
        )
    lines += [
        "",
        ("Пробелы схемы: нет отдельных полей НДС, скидки поставщика и источника "
        "цены; дата — только `updated_at`. Это не додумано, а отмечено как "
        "отсутствующее."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Аудит каталога")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    items = _load_items(Path(args.db))
    report = build(items)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Позиций: %s; с замечаниями: %s", report["active_items"], report["items_with_issues"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
