"""Сохранение подтверждённых соответствий товарных строк."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "furniture.db"


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path or DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def list_matches(db_path: Path | None = None) -> list[dict[str, Any]]:
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            "select id, source_name, source_category, source_unit, price_item_id, "
            "grade, confirmed_by, confirmed_at, note from price_matches "
            "order by confirmed_at desc, id desc"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()
    return [dict(row) for row in rows]


def save_match(
    *,
    source_name: str,
    price_item_id: int,
    source_category: str | None = None,
    source_unit: str | None = None,
    grade: str = "confirmed",
    confirmed_by: str = "manager",
    note: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    if not source_name.strip():
        raise ValueError("source_name пуст")
    if not price_item_id:
        raise ValueError("price_item_id не задан")
    category = source_category or ""
    unit = source_unit or ""
    connection = _connect(db_path)
    try:
        exists = connection.execute(
            "select id from price_items where id=?", (price_item_id,)
        ).fetchone()
        if not exists:
            raise ValueError(f"позиция {price_item_id} не найдена")
        connection.execute(
            "insert into price_matches"
            "(source_name, source_category, source_unit, price_item_id, grade, "
            "confirmed_by, confirmed_at, note) values (?, ?, ?, ?, ?, ?, ?, ?) "
            "on conflict(source_name, source_category, source_unit) do update set "
            "price_item_id=excluded.price_item_id, grade=excluded.grade, "
            "confirmed_by=excluded.confirmed_by, confirmed_at=excluded.confirmed_at, "
            "note=excluded.note",
            (
                source_name.strip(),
                category,
                unit,
                price_item_id,
                grade,
                confirmed_by,
                datetime.now(UTC).isoformat(),
                note,
            ),
        )
        connection.commit()
        row = connection.execute(
            "select id, source_name, source_category, source_unit, price_item_id, "
            "grade, confirmed_by, confirmed_at, note from price_matches "
            "where source_name=? and source_category=? and source_unit=?",
            (source_name.strip(), category, unit),
        ).fetchone()
    finally:
        connection.close()
    return dict(row)
