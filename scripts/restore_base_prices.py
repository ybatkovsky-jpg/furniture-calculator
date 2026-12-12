"""Восстановление цен из базового Excel-прайса `Расчет кухня (1).xlsx`.

Берёт расхождения из `temp/base_price_audit.json` и возвращает числовые цены
базового прайса. Позиции, где в базе цена пустая, **не обнуляются**: пустая
цена — не ноль, такие позиции остаются как есть и требуют счёта поставщика.

Ничего не деактивирует и не создаёт: только цена + запись в `price_history`.
Перед записью делает backup БД.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\restore_base_prices.py --apply
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("restore_base_prices")

LIVE_DB = _PROJECT_ROOT / "data" / "furniture.db"
AUDIT_JSON = _PROJECT_ROOT / "temp" / "base_price_audit.json"
BACKUP_DIR = _PROJECT_ROOT / "backups" / "base-price-restore-2026-12-12"
OUT_JSON = _PROJECT_ROOT / "temp" / "base_price_restore.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def restore(db_path: Path, audit: dict[str, Any], apply: bool) -> dict[str, Any]:
    changes = []
    skipped = []
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        for change in audit.get("price_changes") or []:
            new_price = change.get("new_price")
            if new_price is None:
                skipped.append({**change, "reason": "в базовом прайсе цена пустая"})
                continue
            row = connection.execute(
                "select id, name, unit_price from price_items where id=?",
                (change["id"],),
            ).fetchone()
            if row is None:
                skipped.append({**change, "reason": "позиция не найдена"})
                continue
            if float(row["unit_price"] or 0) != float(change["old_price"] or 0):
                skipped.append(
                    {
                        **change,
                        "current_price": row["unit_price"],
                        "reason": "цена изменилась после аудита",
                    }
                )
                continue
            changes.append(
                {
                    "id": change["id"],
                    "name": row["name"],
                    "old_price": row["unit_price"],
                    "new_price": new_price,
                }
            )
            if apply:
                now = datetime.now(UTC).isoformat()
                connection.execute(
                    "update price_items set unit_price=?, updated_at=? where id=?",
                    (new_price, now, change["id"]),
                )
                connection.execute(
                    "insert into price_history"
                    "(item_id, old_price, new_price, changed_by, change_reason, changed_at) "
                    "values (?, ?, ?, ?, ?, ?)",
                    (
                        change["id"],
                        row["unit_price"],
                        new_price,
                        "base-restore-2026-12-12",
                        "Возврат к базовому прайсу Расчет кухня (1).xlsx",
                        now,
                    ),
                )
        if apply:
            connection.commit()
    finally:
        connection.close()
    return {
        "applied": apply,
        "updated": len(changes),
        "skipped": skipped,
        "changes": changes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Восстановление цен из базового прайса")
    parser.add_argument("--db", default=str(LIVE_DB))
    parser.add_argument("--audit", default=str(AUDIT_JSON))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db_path = Path(args.db)
    audit = _load(Path(args.audit))
    if args.apply:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup = BACKUP_DIR / f"furniture_{datetime.now():%Y%m%d_%H%M%S}.db"
        shutil.copy2(db_path, backup)
        logger.info("Backup: %s", backup)

    before = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True).execute(
        "select count(*) from price_items where is_active=1"
    ).fetchone()[0]
    result = restore(db_path, audit, args.apply)
    after = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True).execute(
        "select count(*) from price_items where is_active=1"
    ).fetchone()[0]
    result["active_before"] = before
    result["active_after"] = after
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    logger.info(
        "%s: обновлено %s, пропущено %s, активных %s → %s",
        "Применено" if args.apply else "Черновик",
        result["updated"],
        len(result["skipped"]),
        before,
        after,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
