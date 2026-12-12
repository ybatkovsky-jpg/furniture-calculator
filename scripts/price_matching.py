"""Сопоставление строк книг менеджера с каталогом: A/B/C/D.

A — точное название и совместимая единица.
B — подтверждённый аналог: бренд + категория + толщина + пересечение слов.
C — приблизительное совпадение по названию (для точности прайса НЕ основание).
D — не найдено.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\price_matching.py
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("price_matching")

DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_DB = _PROJECT_ROOT / "data" / "furniture.db"
DEFAULT_OUT = Path("docs") / "price_matching_2026-12-12.md"
DEFAULT_JSON = Path("temp") / "price_matching.json"

CATEGORY_BY_METRIC = {
    "ldsp": {"ЛДСП"},
    "edge": {"Кромка"},
    "hdf": {"ХДФ"},
    "hinges": {"Петли"},
    "hinge_sets": {"Петли"},
    "drawers": {"Ящики"},
    "guides": {"Направляющие"},
    "handles": {"Ручки"},
    "glass": {"Стекло"},
    "countertop": {"Столешницы"},
    "led": {"Подсветка"},
    "led_strip": {"Подсветка"},
    "led_psu": {"Подсветка"},
    "led_sensor": {"Подсветка"},
    "led_profile": {"Подсветка"},
    "facade": {"Фасады", "МДФ", "МДФ плиты", "ЭФТРИ ПВХ", "Алюминиевый фасад", "Лакокраска"},
}

UNIT_BY_METRIC = {
    "ldsp": {"лист", "м²"},
    "edge": {"м", "рулон", "м²"},
    "hdf": {"лист", "м²"},
    "hinges": {"шт", "пара", "комплект"},
    "hinge_sets": {"шт", "пара", "комплект"},
    "drawers": {"шт", "комплект"},
    "guides": {"шт", "комплект", "пара"},
    "handles": {"шт", "комплект"},
    "glass": {"м²", "шт"},
    "countertop": {"м", "м²", "шт"},
    "led": {"м", "шт", "комплект", "бухта"},
    "led_strip": {"м", "бухта", "комплект"},
    "led_psu": {"шт", "комплект"},
    "led_sensor": {"шт", "комплект"},
    "led_profile": {"м", "шт", "комплект"},
    "facade": {"м²", "шт"},
}

BRANDS = (
    "egger", "эггер", "lamarty", "ламарти", "томлес", "томлесдрев",
    "slotex", "слотекс", "emdiway", "эмдивей", "agt", "iv ego", "ivego",
    "blum", "hettich", "хеттих", "boyard", "боярд", "firmax", "evo",
)
GENERIC = {
    "для", "под", "шт", "мм", "м", "м2", "м²", "лдсп", "мдф", "хдф",
    "фасад", "фасады", "кромка", "петля", "петли", "ящик", "ящики",
    "направляющие", "ручка", "ручки", "столешница", "подсветка",
}


def normalize(text: str) -> str:
    value = str(text or "").replace("ё", "е").replace("Ё", "Е").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-zа-я0-9]+", " ", value)).strip()


def tokens(text: str) -> set[str]:
    return {
        token
        for token in normalize(text).split()
        if len(token) >= 3 and token not in GENERIC
    }


def brand_of(text: str) -> str | None:
    lowered = normalize(text)
    for brand in BRANDS:
        if normalize(brand) in lowered:
            return normalize(brand)
    return None


def thickness_of(text: str) -> float | None:
    match = re.search(r"(\d+[.,]?\d*)\s*(?:\*|мм)", normalize(text))
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "."))
    except ValueError:
        return None


def _unit_ok(metric: str, item: dict[str, Any]) -> bool:
    allowed = UNIT_BY_METRIC.get(metric)
    if not allowed:
        return True
    unit = (item.get("price_unit") or "").strip().lower()
    return not unit or unit in allowed


def match_line(line: dict[str, Any], items: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    """Вернуть (A/B/C/D, позиция каталога)."""
    metric = line.get("metric") or ""
    categories = CATEGORY_BY_METRIC.get(metric)
    candidates = [
        item for item in items
        if (not categories or item.get("category") in categories)
        and _unit_ok(metric, item)
    ]
    if not candidates:
        return "D", None
    name = line.get("name") or ""
    normalized = normalize(name)
    line_brand = brand_of(name)
    line_thickness = thickness_of(name)
    line_tokens = tokens(name)

    exact = [item for item in candidates if normalize(item.get("name")) == normalized]
    if exact:
        return "A", exact[0]

    analogs = []
    for item in candidates:
        # B — подтверждённый аналог: нужен бренд, иначе это уже C.
        if not line_brand:
            continue
        item_name = item.get("name") or ""
        if brand_of(item_name) != line_brand:
            continue
        item_thickness = item.get("thickness_mm")
        if (
            line_thickness is not None
            and item_thickness is not None
            and abs(float(item_thickness) - line_thickness) > 0.01
        ):
            continue
        item_tokens = tokens(item_name)
        overlap = len(line_tokens & item_tokens) / max(1, len(line_tokens | item_tokens))
        if overlap >= 0.5:
            analogs.append((overlap, item))
    if analogs:
        analogs.sort(key=lambda pair: -pair[0])
        return "B", analogs[0][1]

    fuzzy = []
    for item in candidates:
        item_tokens = tokens(item.get("name") or "")
        overlap = len(line_tokens & item_tokens) / max(1, len(line_tokens | item_tokens))
        if overlap >= 0.34 or (
            normalized and (normalized in normalize(item.get("name")) or normalize(item.get("name")) in normalized)
        ):
            fuzzy.append((overlap, item))
    if fuzzy:
        fuzzy.sort(key=lambda pair: -pair[0])
        return "C", fuzzy[0][1]
    return "D", None


def _load_items(db_path: Path) -> list[dict[str, Any]]:
    import sqlite3

    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select id, sku, name, category, brand, unit_price, price_unit, thickness_mm "
            "from price_items where is_active=1"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def build(sheets: list[dict[str, Any]], items: list[dict[str, Any]]) -> dict[str, Any]:
    from app.services.price_match_store import list_matches

    saved_by_name = {
        normalize(row["source_name"]): int(row["price_item_id"])
        for row in list_matches()
    }
    items_by_id = {int(item["id"]): item for item in items}
    counts: Counter = Counter()
    by_metric: dict[str, Counter] = {}
    a_ratios: list[float] = []
    total = 0
    for sheet in sheets:
        for line in sheet["items"]:
            if line.get("amount_inferred") or float(line["quantity"] or 0) <= 0:
                continue
            total += 1
            saved_id = saved_by_name.get(normalize(line.get("name") or ""))
            saved_item = items_by_id.get(saved_id) if saved_id else None
            if saved_item is not None:
                grade, item = "A", saved_item
                counts["confirmed"] += 1
            else:
                grade, item = match_line(line, items)
            counts[grade] += 1
            by_metric.setdefault(line.get("metric") or "other", Counter())[grade] += 1
            if grade == "A" and item and item.get("unit_price") and line.get("amount"):
                manager_unit = float(line["amount"]) / float(line["quantity"])
                if manager_unit > 0:
                    a_ratios.append(float(item["unit_price"]) / manager_unit)
    return {
        "lines": total,
        "grades": dict(counts),
        "confirmed": counts.get("confirmed", 0),
        "shares": {
            grade: round(counts[grade] / total, 4) if total else 0.0
            for grade in ("A", "B", "C", "D")
        },
        "by_metric": {
            metric: dict(counter) for metric, counter in sorted(by_metric.items())
        },
        "a_price_ratio": {
            "count": len(a_ratios),
            "median": round(sorted(a_ratios)[len(a_ratios) // 2], 4) if a_ratios else None,
        },
        "note": (
            "A — точное название и совместимая единица; B — бренд+категория+"
            "толщина+слова; C — приблизительно; D — не найдено. Для цены "
            "используется прежде всего A."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Сопоставление прайса с историческими строками — 2026-12-12",
        "",
        f"Строк: **{report['lines']}**.",
        "",
        "| Категория | Строк | Доля |",
        "|---|---|---|",
    ]
    for grade in ("A", "B", "C", "D"):
        lines.append(
            f"| {grade} | {report['grades'].get(grade, 0)} | "
            f"{report['shares'].get(grade, 0):.2%} |"
        )
    lines += [
        "",
        (f"Точных (A) для проверки цены: {report['grades'].get('A', 0)}; "
        f"из них подтверждено вручную: {report.get('confirmed', 0)}; "
        f"отношение нашей цены к книге по A: медиана "
        f"{report['a_price_ratio']['median']}."),
        "",
        "| Категория | A | B | C | D |",
        "|---|---|---|---|---|",
    ]
    for metric, counter in report["by_metric"].items():
        lines.append(
            f"| {metric} | {counter.get('A', 0)} | {counter.get('B', 0)} | "
            f"{counter.get('C', 0)} | {counter.get('D', 0)} |"
        )
    lines += [
        "",
        ("Приблизительные C не считаются доказательством неправильной цены. "
        "Отсутствующие D — перечень для закупки/уточнения, а не повод "
        "подставлять цену."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сопоставление прайса A/B/C/D")
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default=str(DEFAULT_JSON))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    books = json.loads(Path(args.books).read_text(encoding="utf-8-sig"))
    sheets = [sheet for book in books for sheet in book["sheets"]]
    items = _load_items(Path(args.db))
    report = build(sheets, items)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Строк: %s; A/B/C/D: %s", report["lines"], report["grades"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
