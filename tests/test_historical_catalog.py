"""Исторический каталог: строки, источник, отсутствие путей клиентов."""

from __future__ import annotations

import sqlite3

from scripts.historical_catalog import build


def _books():
    return [
        {
            "path": "private/client/book.xlsx",
            "mtime": "2026-05-01",
            "sheets": [
                {
                    "sheet": "Кухня",
                    "items": [
                        {
                            "metric": "ldsp",
                            "name": "EGGER ЛДСП",
                            "quantity": 2,
                            "amount": 10000,
                            "unit": "лист",
                        },
                        {
                            "metric": "edge",
                            "name": "Кромка",
                            "quantity": 100,
                            "amount": 3400,
                            "unit": "м",
                        },
                        {
                            "metric": "hdf",
                            "name": "ХДФ",
                            "quantity": 1,
                            "amount": 0,
                            "amount_inferred": True,
                        },
                    ],
                }
            ],
        }
    ]


def test_build_historical_catalog(tmp_path) -> None:
    db = tmp_path / "historical.db"
    report = build(_books(), db)
    assert report["sources"] == 1
    assert report["rows"] == 2
    connection = sqlite3.connect(db)
    try:
        rows = connection.execute(
            "select source_id, category, unit_price from historical_prices order by id"
        ).fetchall()
        assert rows[0][1:] == ("ldsp", 5000.0)
        assert rows[1][1:] == ("edge", 34.0)
        assert len(rows[0][0]) == 16
        text = " ".join(str(value) for row in rows for value in row)
        assert "private/client" not in text
    finally:
        connection.close()
