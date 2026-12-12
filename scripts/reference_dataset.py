"""Расширенный эталонный датасет: три уровня, без имён клиентов.

Собирает 20+ подтверждённых единиц из трёх независимых источников:

* **C — распознавание:** 12 листов альбома, эталон габарита/дверей задан
  собственником (`album_golden.json`);
* **A — деталировка:** уникальные выгрузки ПРО100 (панели, площадь, толщины,
  фурнитура модели);
* **B — цена:** листы книг менеджера с себестоимостью и наличкой.

Каждое поле имеет источник. Если параметра нет в источнике — `null` и
`unknown_reason`, а не выдуманное значение. Имена клиентов, пути и названия
файлов в датасет не попадают: только обезличенные id.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\reference_dataset.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("reference_dataset")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

DEFAULT_OUT = Path("tests") / "fixtures" / "reference_dataset.json"
DEFAULT_ALBUM = Path("tests") / "fixtures" / "album_golden.json"
DEFAULT_PRO100 = Path("temp") / "pro100_projects.json"
DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"

ALBUM_SOURCE = "album_golden (разметка собственника 17.11.2026)"
PRO100_SOURCE = "pro100_details (список деталей ПРО100)"
BOOK_SOURCE = "manager_workbook (расчёт менеджера)"

UNKNOWN = {
    "carcasses": "нет независимой разметки корпусов",
    "doors": "нет независимой разметки дверей",
    "drawers": "нет независимой разметки ящиков",
    "decor_panels": "нет независимой разметки декоративных панелей",
    "glass_facades": "нет независимой разметки стеклянных фасадов",
    "open_niches": "нет независимой разметки открытых ниш",
    "internals": "внутреннее наполнение не подтверждено",
    "materials": "материалы не подтверждены независимо",
    "hardware": "фурнитура не подтверждена независимо",
    "cost_price": "в источнике нет себестоимости",
    "cash": "в источнике нет цены наличными",
    "width_mm": "габарит в источнике не указан",
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _pick_evenly(items: list[Any], count: int) -> list[Any]:
    if len(items) <= count:
        return list(items)
    step = (len(items) - 1) / (count - 1)
    return [items[round(index * step)] for index in range(count)]


def album_items(path: Path) -> list[dict[str, Any]]:
    golden = _load(path)
    items = []
    for page in golden["pages"]:
        width = page.get("width_mm")
        doors = page.get("doors")
        item = {
            "id": f"album_{page['page']}",
            "level": "C",
            "source": ALBUM_SOURCE,
            "confirmed": bool(width is not None or doors is not None),
            "width_mm": width,
            "doors": doors,
            "zone": page.get("zone"),
            "carcasses": None,
            "drawers": None,
            "decor_panels": None,
            "glass_facades": None,
            "open_niches": None,
            "internals": None,
            "materials": None,
            "hardware": None,
            "cost_price": None,
            "cash": None,
            "sources": {
                "width_mm": ALBUM_SOURCE if width is not None else None,
                "doors": ALBUM_SOURCE if doors is not None else None,
                "zone": ALBUM_SOURCE if page.get("zone") else None,
            },
            "unknown_reason": {},
        }
        for key in (
            "carcasses",
            "drawers",
            "decor_panels",
            "glass_facades",
            "open_niches",
            "internals",
            "materials",
            "hardware",
            "cost_price",
            "cash",
        ):
            item["unknown_reason"][key] = UNKNOWN[key]
        if width is None:
            item["unknown_reason"]["width_mm"] = "собственник не разметил"
        if doors is None:
            item["unknown_reason"]["doors"] = "собственник не разметил"
        items.append(item)
    return items


def pro100_items(path: Path, count: int = 10) -> list[dict[str, Any]]:
    projects = [project for project in _load(path) if project.get("unique")]
    selected = _pick_evenly(projects, count)
    items = []
    for index, project in enumerate(selected, start=1):
        total = project.get("total") or {}
        thicknesses = project.get("by_thickness") or {}
        items.append(
            {
                "id": f"pro100_{index:02d}",
                "level": "A",
                "source": PRO100_SOURCE,
                "confirmed": True,
                "width_mm": None,
                "doors": None,
                "zone": None,
                "carcasses": None,
                "drawers": None,
                "decor_panels": None,
                "glass_facades": None,
                "open_niches": None,
                "internals": None,
                "materials": {
                    "thickness_mm": sorted(thicknesses),
                    "area_m2": total.get("area_m2"),
                },
                "hardware": {
                    "hinges": project.get("hinges_model"),
                    "drawer_systems": project.get("drawer_systems_model"),
                },
                "cost_price": None,
                "cash": None,
                "panel_rows": project.get("panel_rows"),
                "pieces": total.get("pieces"),
                "area_m2": total.get("area_m2"),
                "perimeter_m": total.get("perimeter_m"),
                "sources": {
                    "panel_rows": PRO100_SOURCE,
                    "pieces": PRO100_SOURCE,
                    "area_m2": PRO100_SOURCE,
                    "perimeter_m": PRO100_SOURCE,
                    "materials": PRO100_SOURCE,
                    "hardware": PRO100_SOURCE,
                },
                "unknown_reason": {
                    "width_mm": UNKNOWN["width_mm"],
                    "doors": UNKNOWN["doors"],
                    "carcasses": UNKNOWN["carcasses"],
                    "drawers": UNKNOWN["drawers"],
                    "decor_panels": UNKNOWN["decor_panels"],
                    "glass_facades": UNKNOWN["glass_facades"],
                    "open_niches": UNKNOWN["open_niches"],
                    "internals": UNKNOWN["internals"],
                    "cost_price": UNKNOWN["cost_price"],
                    "cash": UNKNOWN["cash"],
                },
            }
        )
    return items


def book_items(path: Path, count: int = 10) -> list[dict[str, Any]]:
    rows = []
    for book in _load(path):
        for sheet in book["sheets"]:
            totals = sheet.get("totals") or {}
            if not totals.get("cost_price") or not totals.get("cash"):
                continue
            rows.append((sheet, totals))
    rows.sort(key=lambda item: (item[1]["cost_price"], item[0]["sheet"]))
    selected = _pick_evenly(rows, count)
    items = []
    for index, (sheet, totals) in enumerate(selected, start=1):
        summary = sheet["summary"]
        items.append(
            {
                "id": f"book_{index:02d}",
                "level": "B",
                "source": BOOK_SOURCE,
                "confirmed": True,
                "width_mm": None,
                "doors": None,
                "zone": None,
                "carcasses": None,
                "drawers": summary.get("drawers"),
                "decor_panels": None,
                "glass_facades": None,
                "open_niches": None,
                "internals": None,
                "materials": {
                    "ldsp_sheets": summary.get("ldsp"),
                    "hdf_sheets": summary.get("hdf"),
                },
                "hardware": {
                    "hinges": summary.get("hinges"),
                    "drawers": summary.get("drawers"),
                    "guides": summary.get("guides"),
                },
                "cost_price": totals.get("cost_price"),
                "cash": totals.get("cash"),
                "noncash": totals.get("noncash"),
                "edge_m": summary.get("edge"),
                "sources": {
                    "cost_price": BOOK_SOURCE,
                    "cash": BOOK_SOURCE,
                    "noncash": BOOK_SOURCE,
                    "materials": BOOK_SOURCE,
                    "hardware": BOOK_SOURCE,
                    "edge_m": BOOK_SOURCE,
                },
                "unknown_reason": {
                    "width_mm": UNKNOWN["width_mm"],
                    "doors": UNKNOWN["doors"],
                    "carcasses": UNKNOWN["carcasses"],
                    "decor_panels": UNKNOWN["decor_panels"],
                    "glass_facades": UNKNOWN["glass_facades"],
                    "open_niches": UNKNOWN["open_niches"],
                    "internals": UNKNOWN["internals"],
                },
            }
        )
    return items


def build(album: Path, pro100: Path, books: Path) -> dict[str, Any]:
    items = album_items(album) + pro100_items(pro100) + book_items(books)
    return {
        "version": "1.0",
        "generated_at": "2026-12-12",
        "note": (
            "Обезличенный датасет: id вместо имён, источник у каждого поля, "
            "неизвестное — null + unknown_reason. Уровни: A — деталировка, "
            "B — цена книги, C — распознавание по альбому."
        ),
        "counts": {
            "total": len(items),
            "level_A": sum(1 for item in items if item["level"] == "A"),
            "level_B": sum(1 for item in items if item["level"] == "B"),
            "level_C": sum(1 for item in items if item["level"] == "C"),
        },
        "items": items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Эталонный датасет")
    parser.add_argument("--album", default=str(DEFAULT_ALBUM))
    parser.add_argument("--pro100", default=str(DEFAULT_PRO100))
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    dataset = build(Path(args.album), Path(args.pro100), Path(args.books))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Единиц: %s (%s)", dataset["counts"]["total"], dataset["counts"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
