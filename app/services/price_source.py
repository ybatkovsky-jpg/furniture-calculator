"""Единый источник действующего прайса (SQLite, только чтение).

До этого модуля путь `data/furniture.db` повторялся в `kp_variants`,
`price_book` и `price_catalog`, а каждый читатель сам решал, какие колонки
брать. Из-за этого варианты КП могли опираться на один срез прайса, а смета —
на другой. Здесь одно место: путь по умолчанию, режим «только чтение» и
чтение схемы (старые копии прайса не содержат новых колонок).

Модуль ничего не пишет в базу: рабочая `data/furniture.db` не изменяется.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

# Рабочий прайс проекта. Тесты и снимки подменяют путь явно.
DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "furniture.db"


def resolve_db_path(path: str | Path | None = None) -> Path:
    """Вернуть путь к прайсу: явный или рабочий по умолчанию."""
    return Path(path) if path is not None else DEFAULT_DB_PATH


def open_readonly(path: str | Path | None = None) -> sqlite3.Connection:
    """Открыть прайс только на чтение (URI mode=ro)."""
    resolved = resolve_db_path(path)
    if not resolved.exists():
        raise FileNotFoundError(f"прайс не найден: {resolved}")
    connection = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def table_columns(connection: sqlite3.Connection, table: str = "price_items") -> set[str]:
    """Набор колонок таблицы: прайс в тестах/снимках может быть старее."""
    rows = connection.execute(f"pragma table_info({table})").fetchall()
    return {str(row[1]) for row in rows}
