"""Восстановление базовых цен: числовые меняются, пустые не обнуляются."""

from __future__ import annotations

import sqlite3

from scripts.restore_base_prices import restore


def _db(tmp_path):
    path = tmp_path / "price.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        create table price_items(
            id integer primary key,
            name text,
            unit_price real,
            is_active integer default 1,
            updated_at text
        );
        create table price_history(
            id integer primary key autoincrement,
            item_id integer,
            old_price real,
            new_price real,
            changed_by text,
            change_reason text,
            changed_at text
        );
        insert into price_items(id, name, unit_price, is_active)
        values (1, 'Кромка', 41.0, 1), (2, 'Ящик', 2270.0, 1);
        """
    )
    connection.commit()
    connection.close()
    return path


def test_restore_updates_numeric_and_skips_empty(tmp_path) -> None:
    path = _db(tmp_path)
    audit = {
        "price_changes": [
            {"id": 1, "name": "Кромка", "old_price": 41.0, "new_price": 34.0},
            {"id": 2, "name": "Ящик", "old_price": 2270.0, "new_price": None},
        ]
    }
    result = restore(path, audit, apply=True)
    assert result["updated"] == 1
    assert len(result["skipped"]) == 1
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "select unit_price from price_items where id=1"
        ).fetchone()[0] == 34.0
        assert connection.execute(
            "select unit_price from price_items where id=2"
        ).fetchone()[0] == 2270.0
        assert connection.execute("select count(*) from price_history").fetchone()[0] == 1
        assert connection.execute(
            "select count(*) from price_items where is_active=1"
        ).fetchone()[0] == 2
    finally:
        connection.close()


def test_dry_run_does_not_change_prices(tmp_path) -> None:
    path = _db(tmp_path)
    audit = {
        "price_changes": [
            {"id": 1, "name": "Кромка", "old_price": 41.0, "new_price": 34.0},
        ]
    }
    result = restore(path, audit, apply=False)
    assert result["updated"] == 1
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "select unit_price from price_items where id=1"
        ).fetchone()[0] == 41.0
        assert connection.execute("select count(*) from price_history").fetchone()[0] == 0
    finally:
        connection.close()
