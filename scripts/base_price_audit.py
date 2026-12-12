"""Сверка базового Excel-прайса с действующей БД (на копии, без записи в рабочую).

Импортирует `Расчет кухня (1).xlsx` в копию БД и сравнивает позиции:
какие цены изменились, какие позиции отсутствуют, какие были деактивированы.
Рабочая `data/furniture.db` не изменяется.

Запуск:
    .\\venv\\Scripts\\python.exe scripts\\base_price_audit.py
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger("base_price_audit")

BASE_XLSX = _PROJECT_ROOT / "Расчет кухня (1).xlsx"
LIVE_DB = _PROJECT_ROOT / "data" / "furniture.db"
WORK_DIR = _PROJECT_ROOT / "temp" / "base_price_audit"
TEMP_DB = WORK_DIR / "furniture.db"
EXPECTED_SHA = "3c8ac53e4dad9899bd5b99848706f55e19e560e3126b421bb9ca0738c8bb8909"


def _read_items(db_path: Path) -> list[dict[str, Any]]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "select id, name, category, brand, unit_price, price_unit, "
            "thickness_mm, sheet_width_mm, sheet_height_mm, is_active "
            "from price_items order by id"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def _diff(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> dict[str, Any]:
    before_by_id = {item["id"]: item for item in before}
    after_by_id = {item["id"]: item for item in after}
    created = [item for item in after if item["id"] not in before_by_id]
    deactivated = [
        item
        for item_id, item in before_by_id.items()
        if item.get("is_active") and not after_by_id.get(item_id, {}).get("is_active")
    ]
    price_changes = []
    unit_changes = []
    for item_id, old in before_by_id.items():
        new = after_by_id.get(item_id)
        if not new:
            continue
        if (old.get("unit_price") or 0) != (new.get("unit_price") or 0):
            price_changes.append(
                {
                    "id": item_id,
                    "name": old["name"],
                    "category": old["category"],
                    "old_price": old.get("unit_price"),
                    "new_price": new.get("unit_price"),
                    "old_unit": old.get("price_unit"),
                    "new_unit": new.get("price_unit"),
                }
            )
        if (old.get("price_unit") or "") != (new.get("price_unit") or ""):
            unit_changes.append(
                {
                    "id": item_id,
                    "name": old["name"],
                    "old_unit": old.get("price_unit"),
                    "new_unit": new.get("price_unit"),
                }
            )
    return {
        "before_active": sum(1 for item in before if item.get("is_active")),
        "after_active": sum(1 for item in after if item.get("is_active")),
        "created": created,
        "deactivated": deactivated,
        "price_changes": price_changes,
        "unit_changes": unit_changes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сверка базового прайса с БД")
    parser.add_argument("--base", default=str(BASE_XLSX))
    parser.add_argument("--db", default=str(LIVE_DB))
    parser.add_argument("--out", default="docs/base_price_audit_2026-12-12.md")
    parser.add_argument("--json", default="temp/base_price_audit.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    base = Path(args.base)
    live = Path(args.db)
    if not base.is_file() or not live.is_file():
        logger.error("Нет базового прайса или БД")
        return 1
    digest = hashlib.sha256(base.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA:
        logger.warning("SHA базового прайса не совпадает с зафиксированным: %s", digest)

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(live, TEMP_DB)
    before = _read_items(TEMP_DB)

    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEMP_DB.as_posix()}"
    from app.db.session import AsyncSessionLocal, init_db
    from app.services.price_manager import import_price_from_xlsx

    async def _run() -> dict[str, Any]:
        await init_db()
        async with AsyncSessionLocal() as session:
            return await import_price_from_xlsx(
                str(base), session, changed_by="base-audit"
            )

    stats = asyncio.run(_run())
    after = _read_items(TEMP_DB)
    diff = _diff(before, after)
    report = {
        "base_file": base.name,
        "base_sha256": digest,
        "sha_matches_baseline": digest == EXPECTED_SHA,
        "import_stats": stats,
        "before_active": diff["before_active"],
        "after_active": diff["after_active"],
        "created": diff["created"],
        "deactivated": diff["deactivated"],
        "price_changes": diff["price_changes"],
        "unit_changes": diff["unit_changes"],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Сверка базового прайса — 2026-12-12",
        "",
        (f"Файл: `{base.name}`, SHA-256 `{digest}` "
        f"({'совпадает' if digest == EXPECTED_SHA else 'НЕ совпадает'} с baseline)."),
        "",
        (f"Активных до: **{report['before_active']}**, после импорта базового: "
        f"**{report['after_active']}**."),
        (f"Импорт: создано {stats.get('created')}, обновлено {stats.get('updated')}, "
        f"деактивировано {stats.get('deactivated')}, пропущено {stats.get('skipped')}."),
        "",
        (f"Недостающих в БД позиций: **{len(diff['created'])}**; "
        f"деактивированных базовым: **{len(diff['deactivated'])}**; "
        f"изменений цены: **{len(diff['price_changes'])}**; "
        f"изменений единицы: **{len(diff['unit_changes'])}**."),
        "",
        "## Изменения цены",
        "",
        "| id | Позиция | Было | Стало |",
        "|---|---|---|---|",
    ]
    for change in diff["price_changes"][:50]:
        lines.append(
            f"| {change['id']} | {change['name'][:60]} | "
            f"{change['old_price']} | {change['new_price']} |"
        )
    lines += [
        "",
        "## Позиции, которых нет в БД",
        "",
    ]
    for item in diff["created"][:50]:
        lines.append(
            f"- {item['category']} / {item['name']} — {item['unit_price']} "
            f"за {item['price_unit']}"
        )
    lines += [
        "",
        ("Рабочая БД не изменялась: импорт шёл в копию "
        f"`{TEMP_DB.relative_to(_PROJECT_ROOT)}`."),
        "",
    ]
    out.write_text("\n".join(lines), encoding="utf-8")
    json_path = Path(args.json)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(
        "Создано %s, изменений цены %s, единиц %s, деактивировано %s",
        len(diff["created"]),
        len(diff["price_changes"]),
        len(diff["unit_changes"]),
        len(diff["deactivated"]),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
