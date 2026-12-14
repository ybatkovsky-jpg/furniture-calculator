"""Эксперименты хранения: путь БД, импорт JSON, потеря версий/владельца."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import settings
import app.services.order_store as store

print("=== 1. db_path при разных DATABASE_URL ===")
for url in (
    "sqlite+aiosqlite:///./data/furniture.db",
    "sqlite+aiosqlite:///D:/tmp/custom.db",
    "postgresql+psycopg://user:pass@localhost:5432/furniture",
):
    settings.database_url = url
    print(f"  {url}\n    -> {store.db_path()}")

print()
print("=== 2. Импорт JSON: версии и владелец ===")
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    db = td / "orders.db"
    src = td / "orders.json"
    payload = {
        "orders": {
            "old-1": {
                "products": [{"id": "P1", "name": "Тумба"}],
                "totals": {"final_cash": 100},
                "price_version": "price-1",
                "policy_version": "0.9",
                "meta": {"payload": {"products": [{"id": "P1", "name": "Тумба"}]}},
                "owner": "manager-A",
                "versions": [
                    {"version": 1, "reason": "initial"},
                    {"version": 2, "reason": "discount"},
                    {"version": 3, "reason": "approved"},
                ],
            }
        }
    }
    src.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    n = store.migrate_json(src, database_path=db)
    loaded = store.load_order("old-1", database_path=db)
    print(f"  imported orders: {n}")
    print(f"  versions after import: {len(loaded['versions'])} "
          f"(в исходном JSON было {len(payload['orders']['old-1']['versions'])})")
    print(f"  owner after import: {loaded['owner']!r} "
          f"(в исходном JSON {payload['orders']['old-1']['owner']!r})")
    print(f"  policy_version: {loaded['policy_version']}")
    print(f"  source json renamed: {(td / 'orders.json.migrated').exists()}, "
          f"original exists: {src.exists()}")

print()
print("=== 3. Перезапись владельца через save_order ===")
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    db = td / "orders.db"
    store.save_order("x", [{"id": "P1"}], totals={"final_cash": 1}, owner="alice",
                     database_path=db)
    store.save_order("x", [{"id": "P2"}], totals={"final_cash": 2}, owner="bob",
                     database_path=db)
    row = store.load_order("x", database_path=db)
    print(f"  owner after second save: {row['owner']!r}, products: "
          f"{[p.get('id') for p in row['products']]}")
    print(f"  versions: {[v.get('version') for v in row['versions']]}")

print()
print("=== 4. Атомарность/блокировки ===")
print("  journal_mode рабочей БД: см. inspect_db (wal)")
print("  order_store: sqlite3.connect(timeout=10), busy_timeout=5000, foreign_keys=ON")
print("  SQLAlchemy engine: foreign_keys не включён (PRAGMA foreign_keys=0)")
