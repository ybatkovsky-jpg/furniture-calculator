"""Восстановление SQLite-базы из проверенной копии (P1-15a).

`backup_db.py` создаёт копию и проверяет `integrity_check`, но раньше не было
скрипта восстановления — процедура жила только в runbook. Проверка «бэкап
есть» ≠ «восстановление проверено», поэтому здесь есть и функция, и тест.

Запуск (из корня проекта):
    .\\venv\\Scripts\\python.exe scripts\\restore_db.py --backup ..\\backups\\furniture-calculator\\furniture_20261212_120000.db
    .\\venv\\Scripts\\python.exe scripts\\restore_db.py --backup <файл> --db data\\furniture.db --force

Безопасность: по умолчанию отказываемся перезаписывать существующую БД.
Перед заменой текущая база переименовывается в `.before-restore-<время>`,
а копия проверяется по `integrity_check` и числу строк в таблицах.
"""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("restore_db")

DEFAULT_DB = Path("data") / "furniture.db"
DEFAULT_BACKUP_DIR = Path("..") / "backups" / "furniture-calculator"


def _table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = [
        row[0]
        for row in connection.execute(
            "select name from sqlite_master where type='table' and name not like 'sqlite_%'"
        )
    ]
    counts: dict[str, int] = {}
    for name in names:
        try:
            counts[name] = int(
                connection.execute(f'select count(*) from "{name}"').fetchone()[0]
            )
        except sqlite3.Error:
            continue
    return counts


def restore_database(
    backup_path: Path,
    db_path: Path,
    *,
    force: bool = False,
    verify_counts: bool = True,
) -> dict:
    """Развернуть копию в `db_path`; вернуть отчёт проверки."""
    backup_path = Path(backup_path)
    db_path = Path(db_path)
    if not backup_path.is_file():
        raise FileNotFoundError(f"Копия не найдена: {backup_path.resolve()}")
    if db_path.exists() and not force:
        raise FileExistsError(
            f"База уже существует: {db_path.resolve()} — укажите --force для замены"
        )
    db_path.parent.mkdir(parents=True, exist_ok=True)

    source = sqlite3.connect(f"file:{backup_path.resolve()}?mode=ro", uri=True)
    try:
        check = source.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError(f"integrity_check копии: {check}")
        expected = _table_counts(source)

        previous: Path | None = None
        if db_path.exists():
            previous = db_path.with_name(
                f"{db_path.name}.before-restore-{datetime.now():%Y%m%d_%H%M%S}"
            )
            db_path.replace(previous)

        target = sqlite3.connect(db_path)
        try:
            source.backup(target)
        finally:
            target.close()

        verify = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
        try:
            check = verify.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise RuntimeError(f"integrity_check восстановленной БД: {check}")
            actual = _table_counts(verify) if verify_counts else {}
        finally:
            verify.close()
    finally:
        source.close()

    if verify_counts and actual != expected:
        raise RuntimeError(
            "Число строк не совпало после восстановления: "
            f"{ {k: (expected.get(k), actual.get(k)) for k in expected if expected[k] != actual.get(k)} }"
        )

    logger.info(
        "БД восстановлена: %s (таблиц: %s, строк: %s)",
        db_path,
        len(actual),
        sum(actual.values()),
    )
    return {
        "db_path": str(db_path),
        "backup_path": str(backup_path),
        "tables": actual,
        "rows": sum(actual.values()),
        "previous": str(previous) if previous else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Восстановление SQLite-базы из копии")
    parser.add_argument(
        "--backup",
        required=True,
        help="Путь к файлу резервной копии",
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("DB_PATH", str(DEFAULT_DB)),
        help="Куда восстановить (по умолчанию data/furniture.db)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Разрешить замену существующей базы",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        report = restore_database(Path(args.backup), Path(args.db), force=args.force)
    except Exception as exc:  # noqa: BLE001 — CLI: печатаем причину и код 1
        logger.error("Восстановление не выполнено: %s", exc)
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
