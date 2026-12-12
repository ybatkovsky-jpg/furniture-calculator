"""Сохранение подтверждённых соответствий: upsert, список, ошибки."""

from __future__ import annotations

import sqlite3

import pytest

from app.services.price_match_store import list_matches, save_match


def _db(tmp_path):
    path = tmp_path / "matches.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        create table price_items(id integer primary key, name text);
        insert into price_items(id, name) values (1, 'Кромка'), (2, 'Петля');
        create table price_matches(
            id integer primary key autoincrement,
            source_name text not null,
            source_category text default '',
            source_unit text default '',
            price_item_id integer not null,
            grade text not null default 'confirmed',
            confirmed_by text,
            confirmed_at text,
            note text,
            unique(source_name, source_category, source_unit)
        );
        """
    )
    connection.commit()
    connection.close()
    return path


def test_save_and_list_match(tmp_path) -> None:
    path = _db(tmp_path)
    saved = save_match(
        source_name="EGGER 0,8*19",
        source_category="Кромка",
        source_unit="м",
        price_item_id=1,
        db_path=path,
    )
    assert saved["price_item_id"] == 1
    matches = list_matches(path)
    assert len(matches) == 1
    assert matches[0]["source_name"] == "EGGER 0,8*19"


def test_upsert_replaces_item(tmp_path) -> None:
    path = _db(tmp_path)
    save_match(
        source_name="Кромка",
        price_item_id=1,
        db_path=path,
    )
    save_match(
        source_name="Кромка",
        price_item_id=2,
        db_path=path,
    )
    matches = list_matches(path)
    assert len(matches) == 1
    assert matches[0]["price_item_id"] == 2


def test_unknown_item_raises(tmp_path) -> None:
    path = _db(tmp_path)
    with pytest.raises(ValueError):
        save_match(source_name="X", price_item_id=999, db_path=path)
