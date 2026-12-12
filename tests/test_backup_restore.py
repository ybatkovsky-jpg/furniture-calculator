"""Резервное копирование и восстановление: проверка восстановления, а не файла."""

from __future__ import annotations

import sqlite3

import pytest

from scripts.backup_db import backup_database
from scripts.restore_db import restore_database


def _make_db(path, rows: int = 3) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("create table items (id integer primary key, name text)")
        connection.executemany(
            "insert into items (name) values (?)", [(f"позиция {i}",) for i in range(rows)]
        )
        connection.commit()
    finally:
        connection.close()


def test_backup_and_restore_round_trip(tmp_path) -> None:
    db = tmp_path / "furniture.db"
    _make_db(db, rows=5)
    backups = tmp_path / "backups"

    copy = backup_database(db, backups, keep_days=0)
    restored = tmp_path / "restored.db"
    report = restore_database(copy, restored)

    assert report["tables"] == {"items": 5}
    assert report["rows"] == 5
    assert restored.is_file()


def test_restore_refuses_to_overwrite_without_force(tmp_path) -> None:
    db = tmp_path / "furniture.db"
    _make_db(db)
    copy = backup_database(db, tmp_path / "backups", keep_days=0)

    with pytest.raises(FileExistsError):
        restore_database(copy, db)


def test_restore_with_force_keeps_previous_copy(tmp_path) -> None:
    db = tmp_path / "furniture.db"
    _make_db(db, rows=2)
    copy = backup_database(db, tmp_path / "backups", keep_days=0)

    # «Испортим» рабочую базу, затем восстановим копию.
    connection = sqlite3.connect(db)
    try:
        connection.execute("delete from items")
        connection.commit()
    finally:
        connection.close()

    report = restore_database(copy, db, force=True)

    assert report["rows"] == 2
    assert report["previous"] is not None
    assert list(tmp_path.glob("furniture.db.before-restore-*"))


def test_restore_rejects_missing_backup(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        restore_database(tmp_path / "нет.db", tmp_path / "target.db")


def test_restore_rejects_corrupted_backup(tmp_path) -> None:
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a sqlite database at all")
    with pytest.raises((RuntimeError, sqlite3.DatabaseError)):
        restore_database(broken, tmp_path / "target.db")
