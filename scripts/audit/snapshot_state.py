"""Этап 0: снимок состояния перед исправлениями.

Создаёт резервные копии БД, заказов, прайса и конфигурации в
`backups/audit_2026-12-14/` и манифест с SHA-256. Каталог `backups/`
исключён из Git, поэтому секреты не публикуются.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "backups" / "audit_2026-12-14"
DB = ROOT / "data" / "furniture.db"
HIST = ROOT / "data" / "historical_catalog.db"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_db(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def export_table(connection: sqlite3.Connection, table: str, target: Path) -> int:
    cursor = connection.execute(f"select * from {table}")
    columns = [row[1] for row in connection.execute(f"pragma table_info({table})")]
    rows = cursor.fetchall()
    with target.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        writer.writerows(rows)
    return len(rows)


def main() -> int:
    if not DB.exists():
        print(f"Нет БД: {DB}", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    copy_db(DB, OUT / "furniture.db")
    created.append(OUT / "furniture.db")
    if HIST.exists():
        copy_db(HIST, OUT / "historical_catalog.db")
        created.append(OUT / "historical_catalog.db")

    for relative in ("data/orders.json", ".env", ".env.example", "app/config.py", "alembic.ini"):
        source = ROOT / relative
        if source.exists():
            target = OUT / relative.replace("/", "__")
            shutil.copy2(source, target)
            created.append(target)

    connection = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        n_items = export_table(connection, "price_items", OUT / "price_items.csv")
        n_history = export_table(connection, "price_history", OUT / "price_history.csv")
        counts = {
            table: connection.execute(f"select count(*) from {table}").fetchone()[0]
            for table in (
                "calculations", "orders", "order_versions", "order_approvals",
                "price_items", "price_history", "projects", "web_quotes",
            )
        }
        integrity = connection.execute("pragma integrity_check").fetchone()[0]
    finally:
        connection.close()
    created.extend([OUT / "price_items.csv", OUT / "price_history.csv"])

    git = {}
    for key, command in {
        "branch": ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        "sha": ["git", "rev-parse", "HEAD"],
        "status": ["git", "status", "--porcelain"],
    }.items():
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        git[key] = result.stdout.strip()

    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "git": git,
        "database": str(DB),
        "integrity_check": integrity,
        "counts": counts,
        "price_items_exported": n_items,
        "price_history_exported": n_history,
        "files": [
            {
                "path": str(path.relative_to(ROOT)),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in created
        ],
    }
    (OUT / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
