"""Исторический каталог из 76 книг — отдельно от рабочего прайса.

Каждая цена хранится с источником (хеш книги/листа) и датой файла. Рабочая
таблица `price_items` не изменяется. Каталог нужен для сравнения количеств
при одинаковых исторических ценах, а не для закупки.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\historical_catalog.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sqlite3
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("historical_catalog")

DEFAULT_BOOKS = Path("temp") / "manager_workbooks.json"
DEFAULT_DB = Path("data") / "historical_catalog.db"
DEFAULT_OUT = Path("docs") / "historical_catalog_2026-12-12.md"


def _source_id(book: str, sheet: str) -> str:
    digest = hashlib.sha256(f"{book}|{sheet}".encode()).hexdigest()
    return digest[:16]


def build(books: list[dict[str, Any]], db_path: Path) -> dict[str, Any]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    try:
        connection.executescript(
            """
            create table historical_prices(
                id integer primary key autoincrement,
                source_id text not null,
                source_date text,
                category text not null,
                name text not null,
                unit_price real not null,
                unit text,
                quantity real,
                amount real
            );
            create index ix_historical_source on historical_prices(source_id);
            create index ix_historical_category on historical_prices(category);
            """
        )
        rows = 0
        sources = 0
        for book in books:
            source_date = book.get("mtime") or book.get("date")
            for sheet in book.get("sheets") or []:
                source_id = _source_id(book["path"], sheet["sheet"])
                sources += 1
                for line in sheet.get("items") or []:
                    if line.get("amount_inferred"):
                        continue
                    quantity = float(line.get("quantity") or 0)
                    amount = float(line.get("amount") or 0)
                    if quantity <= 0 or amount <= 0:
                        continue
                    connection.execute(
                        "insert into historical_prices"
                        "(source_id, source_date, category, name, unit_price, unit, quantity, amount) "
                        "values (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            source_id,
                            source_date,
                            line.get("metric") or "other",
                            line.get("name") or "",
                            round(amount / quantity, 4),
                            line.get("unit") or "",
                            quantity,
                            amount,
                        ),
                    )
                    rows += 1
        connection.commit()
        categories = [
            {"category": category, "rows": count}
            for category, count in connection.execute(
                "select category, count(*) from historical_prices "
                "group by category order by count(*) desc"
            )
        ]
    finally:
        connection.close()
    return {
        "db": str(db_path),
        "sources": sources,
        "rows": rows,
        "categories": categories,
        "note": (
            "Исторический каталог только для испытаний. Рабочий прайс не "
            "перезаписывается; имена книг заменены хешем источника."
        ),
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "# Исторический каталог — 2026-12-12",
        "",
        f"Источников: **{report['sources']}**, строк с ценой: **{report['rows']}**.",
        f"База: `{report['db']}` (в git не входит).",
        "",
        "| Категория | Строк |",
        "|---|---|",
    ]
    for row in report["categories"]:
        lines.append(f"| {row['category']} | {row['rows']} |")
    lines += [
        "",
        ("Рабочий `price_items` не изменялся. Источник каждой строки — хеш "
        "книги/листа, дата — дата файла; client-имена не сохраняются."),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Исторический каталог")
    parser.add_argument("--books", default=str(DEFAULT_BOOKS))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--json", default="temp/historical_catalog.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    books = json.loads(Path(args.books).read_text(encoding="utf-8-sig"))
    report = build(books, Path(args.db))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    json_path = Path(args.json)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Источников %s, строк %s", report["sources"], report["rows"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
